"""Monte Carlo simulation of the rest of a season: standings, seeds, the play-in and the playoffs.

Inputs are played games (any seasons, for Elo) and the target season's regular-season schedule.
Only games before ``as_of`` count as played, so the same code backtests past seasons without
seeing the future (``tests/test_simulate.py`` checks this).

- **Ratings:** each team's current Elo rating and the season's home edge (``features/elo.py``,
  the tuned ``EloParams``).
- **Game probabilities:** Elo, except where ``overrides`` gives one (the daily job passes the
  model's published probabilities for today's games, which know about injuries and lineups).
- **Roster shift** (``SimConfig.roster``, given ``rosters``): Elo points for the players each team
  is expected to have in its next games against the ones its rating was earned with
  (``roster.py``: long absences, returns, trades).
- **Hot simulation** (``SimConfig.hot``): after each simulated result both teams' ratings move by
  the Elo update with the average margin-of-victory multiplier, so a team that gets hot in one
  simulated season stays hot in it. This carries the uncertainty in the ratings themselves.
- **Missing games:** until the NBA Cup knockout games are on the schedule, teams have fewer than
  82 games. Each missing game is played against a league-average opponent at a neutral site; it
  counts for wins only (not head-to-head or conference record).
- **Standings:** ``tiebreak.rank`` per division (division winners) and per conference (seeds).
- **Postseason:** ``bracket.postseason``, with the real seeds once play-in or round-1 games
  are played or on the schedule (``bracket.real_seeds``), keeping the season's real play-in
  and playoff results played before ``as_of`` (``bracket.Known``) and simulating only the
  rest. Ratings going into the postseason include the real postseason games (Elo runs through
  every game).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import numpy as np
import pandas as pd

from tipoff.features.elo import (
    MEAN_RATING,
    EloParams,
    current_ratings,
    run_elo,
    season_home_adv,
)
from tipoff.simulate import bracket, tiebreak
from tipoff.simulate.roster import RosterParams, Rosters, ahead_group, shifts
from tipoff.teams import load_teams

SEASON_GAMES = 82
REGULAR_PREFIX = "002"  # the Cup final (006) and the postseason don't count
N_SEEDS = 15
POSTSEASON_AHEAD = 4  # games past the last regular-season one: the middle of a first series


@dataclass(frozen=True)
class SimConfig:
    n_sims: int = 10_000
    hot: bool = True
    seed: int = 2627
    season_games: int = SEASON_GAMES
    roster: bool = False  # shift ratings by the expected roster (needs ``rosters``)
    flat: bool = False  # baseline: every team rated the same (home edge kept), no updates

    @property
    def method(self) -> str:
        if self.flat:
            return "flat-v1"
        kind = "hot" if self.hot else "cold"
        return f"elo-{kind}-roster-v2" if self.roster else f"elo-{kind}-v1"


@dataclass(frozen=True)
class League:
    team_ids: list[int]
    conference: list[str]
    division: list[str]

    @classmethod
    def load(cls) -> League:
        teams = sorted(load_teams(), key=lambda t: t["team_id"])
        return cls([t["team_id"] for t in teams], [t["conference"] for t in teams],
                   [t["division"] for t in teams])  # fmt: skip

    @property
    def index(self) -> dict[int, int]:
        return {t: i for i, t in enumerate(self.team_ids)}


def mov_multiplier(played: pd.DataFrame, params: EloParams, seasons: int = 3) -> float:
    """The average Elo margin-of-victory multiplier over the last ``seasons`` seasons played."""
    if not params.mov or played.empty:
        return 1.0
    recent = played[played["season"].isin(sorted(played["season"].unique())[-seasons:])]
    elo = run_elo(played, params).set_index("game_id").reindex(recent["game_id"])
    home_won = (recent["home_pts"] > recent["away_pts"]).to_numpy()
    edge = (elo["elo_home"] + elo["elo_hfa"] - elo["elo_away"]).to_numpy()
    winner_diff = np.where(home_won, edge, -edge)
    mov = (recent["home_pts"] - recent["away_pts"]).abs().to_numpy()
    return float(np.mean(((mov + 3.0) ** 0.8) / (7.5 + 0.006 * winner_diff)))


def _standings(games: pd.DataFrame, idx: dict[int, int], conf: list[str]):
    n = len(idx)
    wins, played, conf_wins = np.zeros(n, int), np.zeros(n, int), np.zeros(n, int)
    h2h = np.zeros((n, n), int)
    for h, a, hp, ap in games[["home_team_id", "away_team_id", "home_pts", "away_pts"]].itertuples(
        index=False
    ):
        hi, ai = idx[h], idx[a]
        w, lo = (hi, ai) if hp > ap else (ai, hi)
        wins[w] += 1
        played[hi] += 1
        played[ai] += 1
        h2h[w, lo] += 1
        if conf[hi] == conf[ai]:
            conf_wins[w] += 1
    return wins, played, conf_wins, h2h


def simulate_season(
    history: pd.DataFrame,
    schedule: pd.DataFrame,
    season: str,
    as_of: date,
    params: EloParams | None = None,
    config: SimConfig = SimConfig(),
    overrides: dict[str, float] | None = None,
    league: League | None = None,
    rosters: Rosters | None = None,
    roster_params: RosterParams | None = None,
) -> pd.DataFrame:
    """One row per team: current record, projected wins, seed chances and postseason odds.

    ``history``: played games in the staged format (game_id, season, season_type, game_date,
    home_team_id, away_team_id, home_pts, away_pts, home_win, is_neutral). ``schedule``: the
    season's regular-season games (game_id, game_date, home_team_id, away_team_id, is_neutral);
    rows without both teams are placeholders and ignored, and only regular-season ids (``002``)
    count.
    """
    params = params or EloParams.load()
    league = league or League.load()
    idx, conf, div = league.index, league.conference, league.division
    n_teams, n = len(idx), config.n_sims
    rng = np.random.default_rng(config.seed)
    cutoff = pd.Timestamp(as_of)

    hist = history[pd.to_datetime(history["game_date"]) < cutoff].assign(played=True)
    current = hist[(hist["season"] == season) & (hist["season_type"] == "regular")]
    post_played = hist[(hist["season"] == season)
                       & hist["season_type"].isin(["playin", "playoffs"])]  # fmt: skip
    ratings0 = current_ratings(hist, params, season)
    hfa = season_home_adv(hist, params, season)
    k_eff = params.k * mov_multiplier(hist[hist["season_type"] == "regular"], params)

    wins0, played0, conf0, h2h0 = _standings(current, idx, conf)
    sched = schedule[schedule["game_id"].str.startswith(REGULAR_PREFIX)]
    sched = sched.dropna(subset=["home_team_id", "away_team_id"])
    sched = sched[~sched["game_id"].isin(current["game_id"])]
    sched = sched[sched["home_team_id"].isin(idx) & sched["away_team_id"].isin(idx)]
    sched = sched.assign(game_date=pd.to_datetime(sched["game_date"])).sort_values(
        ["game_date", "game_id"]
    )
    home = sched["home_team_id"].map(idx).to_numpy(int)
    away = sched["away_team_id"].map(idx).to_numpy(int)
    neutral = sched["is_neutral"].fillna(False).to_numpy(bool)
    over = sched["game_id"].map(overrides or {}).to_numpy(float)

    if config.flat:
        ratings0 = dict.fromkeys(league.team_ids, MEAN_RATING)
    ratings = np.tile([ratings0.get(t, MEAN_RATING) for t in league.team_ids], (n, 1))
    use_roster = config.roster and not config.flat and rosters is not None
    if config.roster and not use_roster:
        config = replace(config, roster=False)
    shift = np.zeros((n_teams, 1))
    if use_roster:
        shift = shifts(
            rosters, season, as_of, league.team_ids, roster_params or RosterParams.load()
        )
    nth = np.zeros(n_teams, int)  # each team's games simulated so far

    def shift_now(t: int) -> float:
        return shift[t, ahead_group(max(nth[t], 1))] if use_roster else 0.0

    wins = np.tile(wins0, (n, 1))
    conf_wins = np.tile(conf0, (n, 1))
    h2h = np.tile(h2h0.astype(np.int16), (n, 1, 1))
    for g in range(len(home)):
        h, a = home[g], away[g]
        nth[[h, a]] += 1
        edge = (0.0 if neutral[g] else hfa) + shift_now(h) - shift_now(a)
        p_elo = bracket.win_prob(ratings[:, h], ratings[:, a], edge)
        p = p_elo if np.isnan(over[g]) else np.full(n, over[g])
        hw = rng.random(n) < p
        wins[:, h] += hw
        wins[:, a] += ~hw
        h2h[:, h, a] += hw
        h2h[:, a, h] += ~hw
        if conf[h] == conf[a]:
            conf_wins[:, h] += hw
            conf_wins[:, a] += ~hw
        if config.hot and not config.flat:
            delta = k_eff * (hw - p_elo)
            ratings[:, h] += delta
            ratings[:, a] -= delta

    # The postseason is played with the roster expected a few games into it.
    nth += POSTSEASON_AHEAD
    ratings = ratings + np.array([shift_now(t) for t in range(n_teams)])

    left = np.bincount(home, minlength=n_teams) + np.bincount(away, minlength=n_teams)
    scheduled = played0 + left
    short = np.maximum(config.season_games - scheduled, 0)
    total = scheduled + short
    for t in np.flatnonzero(short):
        p = bracket.win_prob(ratings[:, t], ratings.mean(axis=1), 0.0)
        wins[:, t] += rng.binomial(short[t], p)

    key = rng.random((n, n_teams))
    seeds = _seed_all(wins, conf_wins, h2h, key, conf, div)
    # Once the postseason is set, its real seeds (ties the simulation can't break the NBA's way):
    # from games played, and from the schedule once no regular-season game is left (a backfilled
    # day earlier in the season must not see a bracket that was drawn later).
    bracket_games = [post_played]
    if len(home) == 0:
        bracket_games.append(schedule[schedule["game_id"].str[:3].isin(["004", "005"])])
    fixed = bracket.real_seeds(pd.concat(bracket_games), idx)
    seeds = {c: bracket.fix_seeds(order, fixed) for c, order in seeds.items()}
    known = bracket.Known.from_games(post_played, idx)
    post = bracket.postseason(seeds["East"], seeds["West"], wins, ratings, hfa, key, rng, known)

    rows = []
    for t, team_id in enumerate(league.team_ids):
        seed_probs = (seeds[conf[t]] == t).mean(axis=0)
        w = wins[:, t]
        rows.append({
            "team_id": team_id,
            "conference": conf[t],
            "wins_now": int(wins0[t]),
            "losses_now": int(played0[t] - wins0[t]),
            "wins_mean": float(w.mean()),
            "losses_mean": float(total[t] - w.mean()),
            "wins_p10": float(np.percentile(w, 10)),
            "wins_p90": float(np.percentile(w, 90)),
            "seed_probs": [float(x) for x in seed_probs],
            "top6_prob": float(seed_probs[:6].sum()),
            "playin_prob": float(seed_probs[6:10].sum()),
            "playoff_prob": float(post.playoffs[:, t].mean()),
            "round2_prob": float(post.round2[:, t].mean()),
            "conf_finals_prob": float(post.conf_finals[:, t].mean()),
            "finals_prob": float(post.finals[:, t].mean()),
            "title_prob": float(post.champion[:, t].mean()),
            "rating": float(ratings0.get(team_id, MEAN_RATING)),
        })  # fmt: skip
    out = pd.DataFrame(rows)
    out.attrs.update(season=season, as_of=as_of, n_sims=n, method=config.method,
                     remaining_games=len(home), missing_games=int(short.sum()),
                     postseason_games=len(post_played))  # fmt: skip
    return out


def _seed_all(wins, conf_wins, h2h, key, conf, div) -> dict[str, np.ndarray]:
    """Conference order (sims x 15 team indices, best first) for every simulation."""
    n, n_teams = wins.shape
    divisions: dict[str, list[int]] = {}
    conferences: dict[str, list[int]] = {}
    for t in range(n_teams):
        divisions.setdefault(div[t], []).append(t)
        conferences.setdefault(conf[t], []).append(t)
    out = {c: np.empty((n, len(ts)), dtype=int) for c, ts in conferences.items()}
    no_div = [False] * n_teams
    for s in range(n):
        w, cw, k, hh = wins[s].tolist(), conf_wins[s].tolist(), key[s].tolist(), h2h[s].tolist()
        winner = [False] * n_teams
        for ts in divisions.values():
            winner[tiebreak.rank(ts, w, hh, cw, no_div, k)[0]] = True
        for c, ts in conferences.items():
            out[c][s] = tiebreak.rank(ts, w, hh, cw, winner, k)
    return out
