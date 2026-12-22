"""Who a team will have for the rest of the season, as a shift on its Elo rating.

Elo only knows results. When a star goes down, comes back or is traded, the rating catches up over
weeks, while the simulator plays the whole rest of the season from it. This compares the roster a
team is expected to have in its ``h``-th next game with the one its rating was earned with:

- **Roster:** the players whose latest appearance this season was for the team (so a traded player
  moves with his first game for the new one), each with his minutes over his last 10 appearances
  and his lineup rating (``features/lineup.py``).
- **Chance of playing** in the ``h``-th next game, by how many team games in a row he has missed:
  measured on past seasons (``fit``). A player who has just gone out is likely back in a month; one
  who has missed 20 games usually isn't. No injury report is needed, so it covers every season.
- **Expected strength:** the average rating over those minutes, times 240.
- **Earned strength:** the same number for the lineups that really played, averaged over past games
  with weights that halve every ``half_life`` games and the Elo season carry-over.
- **Shift:** ``points`` Elo points per unit of (expected - earned), fit on past seasons' results
  with Elo itself held fixed.

Everything is read as of a date: only games before it count (``tests/test_simulate.py``).
Fit on 2015-16..2020-21, before the first backtest season (``ml/config/season_roster.json``).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date

import numpy as np
import pandas as pd

from tipoff.config import CONFIG_DIR
from tipoff.features.elo import EloParams, current_ratings, season_home_adv
from tipoff.features.lineup import LEAGUE_GS_PER_MIN, player_ratings
from tipoff.seasons import season_start_year

CONFIG_PATH = CONFIG_DIR / "season_roster.json"
FIT_SEASONS = tuple(f"{y}-{(y + 1) % 100:02d}" for y in range(2015, 2021))
FIT_MONTHS = (11, 12, 1, 2, 3, 4)
MISSED = (0, 1, 3, 6, 11, 21)  # team games in a row missed: lower edges of the groups
AHEAD = (1, 2, 4, 8, 16, 31)  # games ahead: lower edges
MIN_MINUTES = 5.0  # a player below this isn't part of the roster
ROTATION_MINUTES = 12.0  # the players the chances of playing are measured on
AVERAGE = 240 * LEAGUE_GS_PER_MIN
HALF_LIVES = (30.0, 60.0, 120.0, 240.0)
LOG10_400 = np.log(10) / 400


def _group(edges: tuple[int, ...], x) -> np.ndarray:
    return np.searchsorted(edges, x, side="right") - 1


@dataclass(frozen=True)
class RosterParams:
    points: float
    half_life: float
    play: list[list[float]]  # chance of playing: MISSED group x AHEAD group

    @classmethod
    def load(cls, path=CONFIG_PATH) -> RosterParams:
        d = json.loads(path.read_text())
        return cls(d["points"], d["half_life"], d["play"])


class Rosters:
    """Appearances prepared once, then read as of any date."""

    def __init__(self, player_games: pd.DataFrame, carryover: float):
        pg = player_games[player_games["minutes"] > 0]
        pg = pg.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
        after = pd.Series(player_ratings(pg)["rating"].to_numpy())
        pg = pg.assign(
            game_date=pd.to_datetime(pg["game_date"]),
            rating=after,
            before=after.groupby(pg["player_id"]).shift(1).fillna(LEAGUE_GS_PER_MIN),
            recent=pg.groupby(["player_id", "team_id"])["minutes"].transform(
                lambda s: s.rolling(10, min_periods=1).mean()),
        )  # fmt: skip
        self.carryover = carryover
        self.games = pg
        self.regular = pg[pg["season_type"] == "regular"]
        g = pg.assign(x=pg["minutes"] * pg["before"]).groupby(
            ["team_id", "season", "game_date", "game_id"], as_index=False
        ).agg(x=("x", "sum"), m=("minutes", "sum"))  # fmt: skip
        self.strength = g.assign(s=240 * g["x"] / g["m"]).sort_values(["team_id", "game_date"])

    def roster(self, season: str, as_of: date) -> pd.DataFrame:
        """team_id, player_id, recent minutes, rating, team games missed in a row (play-in and
        playoff games included, once they've been played)."""
        pg = self.games
        pg = pg[(pg["season"] == season) & (pg["game_date"] < pd.Timestamp(as_of))]
        last = pg.groupby("player_id").tail(1)
        last = last[["player_id", "team_id", "game_date", "rating", "recent"]].copy()
        days = {t: np.sort(g.unique()) for t, g in pg.groupby("team_id")["game_date"]}
        seen = zip(last["team_id"], last["game_date"], strict=True)
        last["missed"] = [int((days[t] > d).sum()) for t, d in seen]
        return last[last["recent"] >= MIN_MINUTES]

    def earned(self, season: str, as_of: date, half_life: float) -> dict[int, float]:
        g = self.strength
        g = g[g["game_date"] < pd.Timestamp(as_of)]
        year = season_start_year(season)
        out = {}
        for team, t in g.groupby("team_id"):
            decay = 0.5 ** (np.arange(len(t))[::-1] / half_life)
            seasons_ago = year - t["season"].map(season_start_year).to_numpy()
            w = decay * self.carryover**seasons_ago
            # What the carry-over takes off goes to an average team, as in Elo.
            total = (w * t["s"].to_numpy()).sum() + (decay - w).sum() * AVERAGE
            out[int(team)] = float(total / decay.sum())
        return out

    def gaps(self, season: str, as_of: date, half_life: float, play) -> dict[int, np.ndarray]:
        """Expected minus earned strength per team, for each AHEAD group."""
        play = np.asarray(play)
        earned = self.earned(season, as_of, half_life)
        out = {}
        for team, r in self.roster(season, as_of).groupby("team_id"):
            m = play[_group(MISSED, r["missed"])] * r["recent"].to_numpy()[:, None]
            total = m.sum(axis=0)
            if (total <= 0).any():
                continue
            expected = 240 * (m * r["rating"].to_numpy()[:, None]).sum(axis=0) / total
            out[int(team)] = expected - earned[int(team)]
        return out


def shifts(rosters: Rosters, season: str, as_of: date, team_ids: list[int],
           params: RosterParams) -> np.ndarray:  # fmt: skip
    """Elo points to add per team (rows) and AHEAD group (columns); 0 without a roster yet."""
    gaps = rosters.gaps(season, as_of, params.half_life, params.play)
    zero = np.zeros(len(AHEAD))
    return params.points * np.array([gaps.get(t, zero) for t in team_ids])


def ahead_group(n: int) -> int:
    """The AHEAD group of a team's ``n``-th next game (1 = its next)."""
    return int(_group(AHEAD, n))


# --- Fit -----------------------------------------------------------------------------------------


def fit_dates(season: str) -> list[date]:
    y = season_start_year(season)
    return [date(y if m >= 10 else y + 1, m, 1) for m in FIT_MONTHS]


def play_chances(rosters: Rosters, seasons: tuple[str, ...]) -> np.ndarray:
    hits, n = np.zeros((len(MISSED), len(AHEAD))), np.zeros((len(MISSED), len(AHEAD)))
    for s in seasons:
        pg = rosters.regular[rosters.regular["season"] == s]
        played = set(zip(pg["player_id"], pg["game_id"], strict=True))
        games = pg[["team_id", "game_date", "game_id"]].drop_duplicates().sort_values("game_date")
        for d in fit_dates(s):
            nxt = games[games["game_date"] >= pd.Timestamp(d)]
            nxt = {t: g["game_id"].tolist() for t, g in nxt.groupby("team_id")}
            r = rosters.roster(s, d)
            for p in r[r["recent"] >= ROTATION_MINUTES].itertuples():
                i = int(_group(MISSED, p.missed))
                for h, gid in enumerate(nxt.get(p.team_id, []), 1):
                    j = ahead_group(h)
                    hits[i, j] += (p.player_id, gid) in played
                    n[i, j] += 1
    return hits / np.maximum(n, 1)


def rest_of_season(rosters: Rosters, games: pd.DataFrame, seasons: tuple[str, ...], play,
                   half_life: float, elo: EloParams) -> pd.DataFrame:  # fmt: skip
    """Every remaining game from each fit date: the Elo edge, the roster gap (home minus away)
    and the result."""
    games = games.assign(played=True, game_date=pd.to_datetime(games["game_date"]))
    zero = np.zeros(len(AHEAD))
    out = []
    for s in seasons:
        reg = games[(games["season"] == s) & (games["season_type"] == "regular")]
        for d in fit_dates(s):
            hist = games[games["game_date"] < pd.Timestamp(d)]
            left = reg[reg["game_date"] >= pd.Timestamp(d)].sort_values(["game_date", "game_id"])
            if left.empty or hist.empty:
                continue
            r, hfa = current_ratings(hist, elo, s), season_home_adv(hist, elo, s)
            gaps, n = rosters.gaps(s, d, half_life, play), {}
            for g in left.itertuples():
                h, a = g.home_team_id, g.away_team_id
                n[h], n[a] = n.get(h, 0) + 1, n.get(a, 0) + 1
                gap = gaps.get(h, zero)[ahead_group(n[h])] - gaps.get(a, zero)[ahead_group(n[a])]
                out.append((s, d, r[h] - r[a] + (0 if g.is_neutral else hfa), gap,
                            int(g.home_win)))  # fmt: skip
    return pd.DataFrame(out, columns=["season", "as_of", "elo", "gap", "home_win"])


def log_loss(x: pd.DataFrame, points: float) -> float:
    """Each date's remaining games weigh the same in total."""
    p = 1 / (1 + np.exp(-LOG10_400 * (x["elo"] + points * x["gap"])))
    p = np.clip(p, 1e-9, 1 - 1e-9)
    loss = -np.where(x["home_win"] == 1, np.log(p), np.log(1 - p))
    return float(pd.Series(loss).groupby([x["season"].to_numpy(), x["as_of"].to_numpy()]).mean()
                 .mean())  # fmt: skip


def fit(games: pd.DataFrame, player_games: pd.DataFrame,
        seasons: tuple[str, ...] = FIT_SEASONS) -> tuple[RosterParams, dict]:  # fmt: skip
    """``points`` and ``half_life`` by log loss on every remaining game of ``seasons``."""
    from scipy.optimize import minimize_scalar

    elo = EloParams.load()
    rosters = Rosters(player_games, elo.carryover)
    play = play_chances(rosters, seasons)
    tried = []
    for hl in HALF_LIVES:
        x = rest_of_season(rosters, games, seasons, play, hl, elo)
        best = minimize_scalar(lambda b, x=x: log_loss(x, b), bounds=(0, 30), method="bounded")
        tried.append((float(best.fun), hl, float(best.x), log_loss(x, 0.0)))
    loss, hl, points, plain = min(tried)
    params = RosterParams(round(points, 3), hl, np.round(play, 3).tolist())
    return params, {"seasons": list(seasons), "log_loss": round(loss, 5),
                    "elo_log_loss": round(plain, 5),
                    "tried": {str(h): round(v, 5) for v, h, _, _ in tried}}  # fmt: skip


def save(params: RosterParams, info: dict, path=CONFIG_PATH) -> None:
    path.write_text(json.dumps({**asdict(params), **info}, indent=2) + "\n")
