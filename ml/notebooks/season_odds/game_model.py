"""Study: would the game model's view of the teams beat Elo + expected rosters in the season odds?

    uv run python notebooks/season_odds/game_model.py     # about a minute

Writes reports/season_game_model_study.md. Nothing imports from here, and 2025-26 is never read.

1. **What could be added.** As of the 1st of each month, per team: the game model's adjustments on
   top of Elo that describe the team and not one night (``model``: last-10 form, venue record,
   lineup strength, players missing; each season's weights fit on the seasons before it), its season
   net rating (``net``), its lineup strength (``lineup``), and shrinking Elo itself (``elo``).
2. **Pick** on 2017-18..2020-21 by leave-one-season-out log loss of every remaining game, each
   (season, date) weighing the same.
3. **Backtest** the best one, and the plain game-model version the question was about, on
   2021-22..2024-25 with the adoption rule of simulate/backtest.py: lower Brier than what's live
   on making the playoffs and on the average of the four events.
"""

from __future__ import annotations

import itertools
from dataclasses import replace

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from tipoff.config import REPORTS_DIR, STAGED_DIR
from tipoff.features.build import build_features, build_tables
from tipoff.features.elo import MEAN_RATING, EloParams, current_ratings, season_home_adv
from tipoff.models.data import make_split, seasons_through
from tipoff.models.game_outcome import GameModel
from tipoff.models.train_game import _prev
from tipoff.simulate import backtest as bt
from tipoff.simulate import season as sim
from tipoff.simulate.roster import AHEAD, RosterParams, Rosters, ahead_group

L = np.log(10) / 400  # logit per Elo point
FIT = ("2017-18", "2018-19", "2019-20", "2020-21")
# One night's inputs: they say nothing about games weeks away.
ONE_NIGHT = ("rest_days", "b2b", "three_in_four", "travel_km", "tz_crossed", "games_last7",
             "injury_adj", "listed_out")  # fmt: skip
TERMS = ["model", "net", "lineup", "elo"]

games, team_games, player_games = (
    pd.read_parquet(STAGED_DIR / f"{n}.parquet").query("season <= '2024-25'")
    for n in ("games", "team_games", "player_games")
)
games = games.assign(game_date=pd.to_datetime(games["game_date"]), played=True)
params, roster_params = EloParams.load(), RosterParams.load()
tables = build_tables(games, team_games, player_games, elo_params=params)
features = build_features(games, team_games, player_games, tables=tables)
rosters = Rosters(player_games, params.carryover)


def team_weights(season: str) -> dict[str, float]:
    """The game model's logit weight per unit of each team-level input, fit before ``season``."""
    train = make_split(features, "fit", seasons_through(_prev(season)))
    anchor = GameModel("anchored", anchor_lambda=100.0).fit(train.X, train.y).anchor
    out: dict[str, float] = {}
    for name, w, sd in zip(anchor.features, anchor.coef, anchor.scaler.scale_, strict=True):
        if any(k in name for k in ONE_NIGHT):
            continue
        side, col = name.split("_", 1)
        out[col] = out.get(col, 0.0) + w / sd * {"diff": 1.0, "home": 0.5, "away": -0.5}[side]
    return out


def team_terms(season: str, day, weights: dict[str, float]) -> pd.DataFrame:
    """team_id -> model, net, lineup as of ``day`` (each team's values before its next game)."""
    reg = games[(games["season"] == season) & (games["season_type"] == "regular")
                & (games["game_date"] >= pd.Timestamp(day))]  # fmt: skip
    sides = [reg[["game_id", "game_date", c]].rename(columns={c: "team_id"})
             for c in ("home_team_id", "away_team_id")]  # fmt: skip
    nxt = pd.concat(sides).sort_values("game_date").groupby("team_id").head(1)
    x = tables.team.loc[pd.MultiIndex.from_frame(nxt[["game_id", "team_id"]])]
    x = x.reset_index("team_id").set_index("team_id")
    centred = {c: (x[c].astype(float) - x[c].astype(float).mean()).fillna(0.0)
               for c in {*weights, "net_rating_std", "lineup_strength"}}  # fmt: skip
    return pd.DataFrame(
        {
            "model": sum(centred[c] * w for c, w in weights.items()),
            "net": centred["net_rating_std"],
            "lineup": centred["lineup_strength"],
        }
    )


def remaining_games(season: str) -> pd.DataFrame:
    weights = team_weights(season)
    reg = games[(games["season"] == season) & (games["season_type"] == "regular")]
    out = []
    zero = np.zeros(len(AHEAD))
    for day in bt.as_of_dates(season):
        left = reg[reg["game_date"] >= pd.Timestamp(day)].sort_values(["game_date", "game_id"])
        if left.empty:
            continue
        t = team_terms(season, day, weights)
        past = games[games["game_date"] < pd.Timestamp(day)]
        elo, hfa = current_ratings(past, params, season), season_home_adv(past, params, season)
        gaps = rosters.gaps(season, day, roster_params.half_life, roster_params.play)
        nth: dict[int, int] = {}
        for g in left.itertuples():
            h, a = g.home_team_id, g.away_team_id
            nth[h], nth[a] = nth.get(h, 0) + 1, nth.get(a, 0) + 1
            shift = (gaps.get(h, zero)[ahead_group(nth[h])]
                     - gaps.get(a, zero)[ahead_group(nth[a])])  # fmt: skip
            edge = L * (elo[h] - elo[a] + (0.0 if g.is_neutral else hfa))
            out.append((season, day, int(g.home_win), edge, L * roster_params.points * shift,
                        *(t.loc[h] - t.loc[a])))  # fmt: skip
    cols = ["season", "day", "y", "elo", "roster", "model", "net", "lineup"]
    df = pd.DataFrame(out, columns=cols)
    return df.assign(w=1.0 / df.groupby("day")["y"].transform("size"))


def loss(df: pd.DataFrame, s: np.ndarray) -> float:
    each = np.logaddexp(0.0, s) - df["y"] * s
    return float((each * df["w"]).sum() / df["w"].sum())


def base(df: pd.DataFrame, roster: bool) -> np.ndarray:
    return (df["elo"] + (df["roster"] if roster else 0.0)).to_numpy(float)


def fit(df: pd.DataFrame, terms: list[str], roster: bool) -> np.ndarray:
    X, b = df[terms].to_numpy(float), base(df, roster)
    return minimize(lambda w: loss(df, b + X @ w), np.zeros(len(terms)), method="BFGS").x


def simulate(season: str, day, terms: list[str], w: np.ndarray, roster: bool, weights):
    """The live simulator with the terms added to the ratings going in."""
    add = dict(zip(terms, w, strict=True))
    keep = 1.0 + add.get("elo", 0.0)  # shrunk Elo: ratings, home edge and updates alike
    t = team_terms(season, day, weights)
    extra = sum((t[c] * add[c] for c in terms if c != "elo"), pd.Series(0.0, index=t.index)) / L

    def ratings(hist, _params, s):
        now = current_ratings(hist, params, s)
        return {k: MEAN_RATING + keep * (r - MEAN_RATING) + float(extra.get(k, 0.0))
                for k, r in now.items()}  # fmt: skip

    old = sim.current_ratings, sim.season_home_adv
    sim.current_ratings = ratings
    sim.season_home_adv = lambda hist, _p, s: keep * season_home_adv(hist, params, s)
    try:
        reg = games[(games["season"] == season) & (games["season_type"] == "regular")]
        return sim.simulate_season(games, reg, season, day, replace(params, k=params.k * keep),
                                   bt.CONFIGS["roster" if roster else "hot"],
                                   rosters=rosters)  # fmt: skip
    finally:
        sim.current_ratings, sim.season_home_adv = old


def label(terms: list[str], roster: bool) -> str:
    return " + ".join(["Elo", *(["rosters"] if roster else []),
                       *("Elo shrunk" if t == "elo" else t for t in terms)])  # fmt: skip


def main() -> None:
    df = pd.concat([remaining_games(s) for s in FIT], ignore_index=True)
    by = {s: g for s, g in df.groupby("season")}
    now = float(np.mean([loss(g, base(g, True)) for g in by.values()]))
    tried = []
    for roster in (True, False):
        for n in range(1, 4):
            for terms in map(list, itertools.combinations(TERMS, n)):
                out = [loss(g, base(g, roster) + g[terms].to_numpy(float)
                            @ fit(df[df["season"] != s], terms, roster))
                       for s, g in by.items()]  # fmt: skip
                tried.append((float(np.mean(out)), terms, roster))
    tried.sort(key=lambda t: t[0])
    best = tried[0]
    asked = next(t for t in tried if t[1] == ["model"] and t[2])
    rows = []
    for season in bt.BACKTEST_SEASONS:
        truth = bt.outcomes(games, season).set_index("team_id")
        weights = team_weights(season)
        for day in bt.as_of_dates(season):
            runs = {name: simulate(season, day, [], np.array([]), True, weights)
                    if name == "roster" else
                    sim.simulate_season(games, games[(games["season"] == season) & (
                        games["season_type"] == "regular")], season, day, params,
                        bt.CONFIGS["flat"])
                    for name in ("roster", "flat")}  # fmt: skip
            for _, terms, roster in (best, asked):
                w = fit(df, terms, roster)
                runs[label(terms, roster)] = simulate(season, day, terms, w, roster, weights)
            rows += [o.join(truth, on="team_id").assign(config=k, season=season)
                     for k, o in runs.items()]  # fmt: skip
    preds = pd.concat(rows, ignore_index=True)
    cols = [f"{e}_brier" for e in bt.EVENTS]
    pooled = bt.score(preds, ["config"]).set_index("config")[cols]
    pooled["avg"] = pooled.mean(axis=1)
    live = pooled.loc["roster"]
    ok = {k: bool(r["playoffs_brier"] < live["playoffs_brier"] and r["avg"] < live["avg"])
          for k, r in pooled.iterrows() if k not in ("roster", "flat")}  # fmt: skip
    names = {"roster": "**Elo + rosters (live)**", "flat": "Standings only (flat)"}
    table = "\n".join(f"| {names.get(k, k)} | " + " | ".join(f"{v:.4f}" for v in r) + " |"
                      for k, r in pooled.iterrows())  # fmt: skip
    cv = "\n".join(f"| {label(t, r)} | {v:.4f} |" for v, t, r in tried[:6])
    if asked not in tried[:6]:
        cv += f"\n| {label(asked[1], asked[2])} | {asked[0]:.4f} |"
    adopted = [k for k, v in ok.items() if v]
    (REPORTS_DIR / "season_game_model_study.md").write_text(
        "# Season odds: the game model's view of each team (Phase 25)\n\n"
        "Would the odds improve if future games used what the game model knows about the teams "
        "instead of mainly Elo? Terms, as of the 1st of each month: **model** (the game model's "
        "team-level adjustments: last-10 form, venue record, lineup strength, players missing), "
        "**net** (season net rating), **lineup** (lineup strength), **Elo shrunk** (ratings "
        "pulled toward the average). Script: `notebooks/season_odds/game_model.py`. 2025-26 isn't "
        "used.\n\n"
        f"## Picking a version on {FIT[0]}..{FIT[-1]}\n\n"
        "Leave-one-season-out log loss of every remaining game (the best six of "
        f"{len(tried)} tried, and the plain game-model version).\n\n"
        f"| Version | Log loss |\n|---|---:|\n| **Elo + rosters (live)** | {now:.4f} |\n{cv}\n\n"
        f"## Backtest on {bt.BACKTEST_SEASONS[0]}..{bt.BACKTEST_SEASONS[-1]} (Brier)\n\n"
        "| Version | Playoffs | Top 6 | Conference finals | Title | Average |\n"
        f"|---|---:|---:|---:|---:|---:|\n{table}\n\n"
        "Rule: replaces the live version only if it's lower on making the playoffs and on the "
        f"average. **{'Adopted: ' + ', '.join(adopted) if adopted else 'None adopted'}.**\n"
    )
    print((REPORTS_DIR / "season_game_model_study.md").read_text())


if __name__ == "__main__":
    main()
