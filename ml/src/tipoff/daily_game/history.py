"""Past seasons as the daily game would have seen them on each morning.

Every season is predicted from earlier data only:

- **Injury play rates** (Questionable = 51%, ...) are refit on the seasons before it, and the
  features rebuilt with them, instead of using the shipped rates (fit on 2019-20..2023-24).
- **Win chances:** the champion's recipe, weekly walk-forward (``predict.backfill``).
- **Player lines:** the champion's recipe fit once on every earlier season. The site refits weekly,
  so this is slightly pessimistic.
- **Eligible players:** the pipeline's real candidate rule on the 09:00 ET injury report, so players
  who then sat out are included and surprise returns aren't.

The model settings themselves (features, sizes, Elo parameters) were chosen on seasons up to
2024-25. ``TEST_SEASON`` rows are dropped as soon as the files are read.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from tipoff.config import DATA_DIR, STAGED_DIR, TEST_SEASON, VALID_SEASON
from tipoff.features.build import build_features, build_tables
from tipoff.features.elo import EloParams
from tipoff.features.injury import fit_play_probs, listed_players
from tipoff.features.players import (
    FEATURE_COLUMNS,
    build_player_features,
    projection_candidates,
)
from tipoff.models.players import STATS, TARGETS, from_config, load_config
from tipoff.predict.players import top_players

REPLAY_SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25")
LAST_ALLOWED = VALID_SEASON
CACHE_DIR = DATA_DIR / "daily_game"
EXTRA = ["blk", "stl", "fg3m"]


def prev_season(season: str, n: int = 1) -> str:
    y = int(season[:4]) - n
    return f"{y}-{(y + 1) % 100:02d}"


def check_seasons(seasons: tuple[str, ...]) -> None:
    """The held-out test season (and anything later) can't be replayed."""
    late = [s for s in seasons if s > LAST_ALLOWED]
    if late:
        raise ValueError(f"{late}: the replay stops at {LAST_ALLOWED}; {TEST_SEASON} is held out")


@dataclass
class Staged:
    games: pd.DataFrame
    team_games: pd.DataFrame
    player_games: pd.DataFrame
    injuries: pd.DataFrame

    @classmethod
    def load(cls, through: str, root: Path = STAGED_DIR) -> Staged:
        check_seasons((through,))
        t = {n: pd.read_parquet(root / f"{n}.parquet", filters=[("season", "<=", through)])
             for n in ("games", "team_games", "player_games")}  # fmt: skip
        inj = pd.read_parquet(root / "injury_reports.parquet")
        end = t["games"]["game_date"].max()
        inj = inj[(inj["snapshot"] == "am") & (pd.to_datetime(inj["game_date"]) <= end)]
        return cls(t["games"], t["team_games"], t["player_games"], inj.reset_index(drop=True))


def season_injuries(staged: Staged, season: str) -> tuple[pd.DataFrame, dict[str, float]]:
    """The report rows with each status's play rate measured before ``season`` began."""
    start = staged.games.loc[staged.games["season"] == season, "game_date"].min()
    past = staged.player_games[staged.player_games["game_date"] < start]
    probs = fit_play_probs(staged.injuries, past, str(start.date()))["play_probs"]
    inj = staged.injuries
    return inj.assign(play_prob=inj["status"].map(probs).astype(float)), probs


def candidates(staged: Staged, injuries: pd.DataFrame, seasons: tuple[str, ...]) -> pd.DataFrame:
    """The pipeline's projection candidates for every regular-season day of ``seasons``."""
    g = staged.games[staged.games["season"].isin(seasons)
                     & (staged.games["season_type"] == "regular")]  # fmt: skip
    pg = staged.player_games
    by_day = dict(tuple(injuries.groupby(pd.to_datetime(injuries["game_date"]))))
    out = []
    for day, games in g.groupby("game_date"):
        before = pg[(pg["game_date"] < day) & (pg["game_date"] >= day - pd.Timedelta(days=500))]
        out.append(projection_candidates(games, before, by_day.get(day)))
    return pd.concat(out, ignore_index=True)


def candidate_features(staged: Staged, tables, cand: pd.DataFrame,
                       played: pd.DataFrame) -> pd.DataFrame:  # fmt: skip
    """Feature rows for every candidate. Those who played have a row in ``played`` already (built
    from earlier games only). Those who sat out get theirs one absence per player at a time, so
    an absence never sits inside another row's windows."""
    key = ["game_id", "player_id"]
    have = cand[key].merge(played, on=key)
    out = [have]
    known = pd.MultiIndex.from_frame(have[key])
    dnp = cand[~pd.MultiIndex.from_frame(cand[key]).isin(known)].copy()
    dnp["n"] = dnp.sort_values("game_date").groupby("player_id").cumcount()
    for _, batch in dnp.groupby("n"):
        f = build_player_features(tables, staged.team_games, staged.player_games,
                                  batch.drop(columns="n"))  # fmt: skip
        out.append(batch[key].merge(f[~f["played"]], on=key))
    return pd.concat(out, ignore_index=True)


def decayed_rates(player_games: pd.DataFrame, rows: pd.DataFrame, halflife: float,
                  prior_min: float) -> pd.DataFrame:  # fmt: skip
    """Per-minute blocks, steals and threes for each row (player_id, game_date), from appearances
    on strictly earlier dates: exponentially weighted by game, shrunk toward the league's rate over
    the previous 365 days with ``prior_min`` minutes. Also the last-10 averages (the baseline)."""
    pg = player_games[player_games["minutes"] > 0].sort_values(["player_id", "game_date"])
    pg = pg[["player_id", "game_date", "minutes", *EXTRA]].reset_index(drop=True)
    # One time precision on both sides, or merge_asof refuses.
    pg["game_date"] = pg["game_date"].astype("datetime64[ns]")
    by, cols = pg["player_id"], ["minutes", *EXTRA]
    x = pg[cols].astype(float)
    # Weighted sums: ewm mean x ewm weight total, per player.
    lam = 0.5 ** (1 / halflife)
    n = by.groupby(by).cumcount() + 1
    weight = (1 - lam**n) / (1 - lam)
    mean = x.groupby(by).ewm(halflife=halflife).mean().reset_index(level=0, drop=True)
    sums = mean.mul(weight, axis=0).add_prefix("w_")
    l10 = x[EXTRA].groupby(by).rolling(10, min_periods=1).mean().reset_index(level=0, drop=True)
    state = pd.concat([pg[["player_id", "game_date"]], sums, l10.add_suffix("_l10")], axis=1)

    day = pg.groupby("game_date")[cols].sum()
    year = day.rolling("365D", closed="left").sum()
    league = year[EXTRA].div(year["minutes"], axis=0).add_prefix("lg_").reset_index()

    want = rows[["player_id", "game_date"]].assign(i=np.arange(len(rows)))
    want["game_date"] = want["game_date"].astype("datetime64[ns]")
    want = want.sort_values("game_date")
    got = pd.merge_asof(want, state.sort_values("game_date"), on="game_date", by="player_id",
                        allow_exact_matches=False)  # fmt: skip
    got = pd.merge_asof(got, league, on="game_date").sort_values("i")
    out = pd.DataFrame(index=rows.index)
    for s in EXTRA:
        rate = (got[f"w_{s}"] + prior_min * got[f"lg_{s}"]) / (got["w_minutes"] + prior_min)
        out[f"{s}_rate"] = rate.to_numpy()
        out[f"{s}_l10"] = got[f"{s}_l10"].to_numpy()
    return out


def build_season(staged_all: Staged, season: str) -> dict[str, pd.DataFrame]:
    """Everything the game needs to replay ``season``: the eligible players with their projections
    (this season's, and the season before's from a model that never saw it, to learn the spread of
    results and how often players sit), and the win chances."""
    from tipoff.predict.backfill import backfill_predictions

    check_seasons((season,))
    keep = {n: getattr(staged_all, n) for n in ("games", "team_games", "player_games")}
    end = keep["games"].loc[keep["games"]["season"] == season, "game_date"].max()
    inj = staged_all.injuries
    staged = Staged(*(d[d["season"] <= season] for d in keep.values()),
                    inj[pd.to_datetime(inj["game_date"]) <= end])  # fmt: skip
    injuries, probs = season_injuries(staged, season)
    tables = build_tables(staged.games, staged.team_games, staged.player_games,
                          elo_params=EloParams.load(), injuries=injuries)  # fmt: skip
    played = build_player_features(tables, staged.team_games, staged.player_games)
    cal = prev_season(season)
    cand = candidates(staged, injuries, (cal, season))
    feats = candidate_features(staged, tables, cand, played)
    feats = feats[feats["in_scope"]].reset_index(drop=True)

    fit_on = played[played["in_scope"] & played["played"]]
    cfg = load_config()
    lines = []
    past = fit_on[fit_on["season"] < cal]
    cal_model = from_config(cfg).fit(past[FEATURE_COLUMNS], past[TARGETS])
    cal_played = fit_on[fit_on["season"] == cal]
    widen = cal_model.calibrate(cal_played[FEATURE_COLUMNS], cal_played[TARGETS])
    now = feats[feats["season"] == cal]
    lines.append(top_players(now, cal_model.predict(now[FEATURE_COLUMNS])).assign(role="cal"))
    past = fit_on[fit_on["season"] < season]
    model = from_config(cfg).fit(past[FEATURE_COLUMNS], past[TARGETS])
    model.widen = widen
    now = feats[feats["season"] == season]
    lines.append(top_players(now, model.predict(now[FEATURE_COLUMNS])).assign(role="replay"))
    players = pd.concat(lines, ignore_index=True)

    box = staged.player_games[["game_id", "player_id", *EXTRA]]
    players = players.merge(box, on=["game_id", "player_id"], how="left")
    status = listed_players(injuries.assign(game_date=pd.to_datetime(injuries["game_date"])), probs)
    players = players.merge(status[["game_date", "team_id", "player_id", "status"]],
                            on=["game_date", "team_id", "player_id"], how="left")  # fmt: skip
    # own_play_prob is missing when his team hadn't filed (or there was no report).
    players["availability"] = players["status"].where(
        players["status"].notna(), np.where(players["own_play_prob"].isna(), "No report", "Clear")
    )
    keep_cols = ["role", "season", "game_id", "game_date", "team_id", "opp_team_id", "player_id",
                 "player_name", "played", "availability", *TARGETS, *EXTRA,
                 *(f"{s}_l10" for s in STATS), "min_l10",
                 *(c for c in players if c.startswith("proj_"))]  # fmt: skip
    wins = backfill_predictions([season], "replay", df=build_features(
        staged.games, staged.team_games, staged.player_games, tables=tables, injuries=injuries,
    ), features_hash="replay")  # fmt: skip
    wins = wins[["game_id", "season", "game_date", "home_team_id", "away_team_id",
                 "home_win_prob", "elo_home_win_prob", "home_win"]]  # fmt: skip
    return {"players": players[keep_cols], "wins": wins}


def load_season(season: str, refresh: bool = False,
                staged: Staged | None = None) -> dict[str, pd.DataFrame]:  # fmt: skip
    check_seasons((season,))
    paths = {k: CACHE_DIR / f"{k}_{season}.parquet" for k in ("players", "wins")}
    if refresh or not all(p.exists() for p in paths.values()):
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        built = build_season(staged or Staged.load(season), season)
        for k, p in paths.items():
            built[k].to_parquet(p, index=False)
    return {k: pd.read_parquet(p) for k, p in paths.items()}


def tipoffs(seasons: tuple[str, ...], games: pd.DataFrame) -> pd.Series:
    """Real start times (the first play's clock time) from the cached play-by-play: past
    schedules' tip-off times aren't stored. Used only to test the lock rules."""
    from tipoff.ingest.pbp import PBP_RAW_DIR

    check_seasons(seasons)
    path = CACHE_DIR / "tipoffs.parquet"
    if path.exists():
        return pd.read_parquet(path)["tipoff_utc"]
    out = {}
    for season in seasons:
        ids = set(games.loc[games["season"] == season, "game_id"])
        for f in sorted((PBP_RAW_DIR / season).glob("*.json.gz")):
            gid = f.name.split(".")[0]
            if gid not in ids:
                continue
            with gzip.open(f) as fh:
                actions = json.load(fh)["game"]["actions"]
            t = next((a["timeActual"] for a in actions if a.get("timeActual")), None)
            if t:
                out[gid] = pd.Timestamp(t)
    s = pd.Series(out, name="tipoff_utc")
    s.index.name = "game_id"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    s.to_frame().to_parquet(path)
    return s
