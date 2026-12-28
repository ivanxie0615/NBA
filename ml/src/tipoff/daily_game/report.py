"""Writes ``ml/reports/daily_game.md``: the replay's results, checks and three sample days."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tipoff.config import REPORTS_DIR, STAGED_DIR
from tipoff.daily_game.history import EXTRA, REPLAY_SEASONS, load_season
from tipoff.daily_game.questions import _early
from tipoff.daily_game.replay import (
    EXTRA_STRATEGY,
    STRATEGIES,
    evaluate,
    load_options,
    picks,
    price,
    season_options,
    tier_table,
)
from tipoff.daily_game.scoring import TIERS, Rules, TierSet
from tipoff.teams import load_teams

TUNE, CHECK = REPLAY_SEASONS[:-1], REPLAY_SEASONS[-1]
STARTING = Rules()
SUGGESTED = Rules(winner=TierSet(cuts=(0.45, 0.15, 0.05)))
PATH = REPORTS_DIR / "daily_game.md"
LABEL = {"win": "Winner", "pts": "points", "reb": "rebounds", "ast": "assists", "blk": "blocks",
         "stl": "steals", "fg3m": "threes"}  # fmt: skip
ALL = (*STRATEGIES, EXTRA_STRATEGY)


def md(df: pd.DataFrame, pct: tuple[str, ...] = (), digits: int = 1) -> str:
    def cell(c, v):
        if isinstance(v, str):
            return v
        if c in ("options", "player-games"):
            return f"{v:,.0f}"
        return f"{100 * v:.1f}%" if c in pct else f"{v:,.{digits}f}"

    head = f"| {' | '.join(map(str, df.columns))} |\n|{'---|' * df.shape[1]}\n"
    return head + "\n".join(
        "| " + " | ".join(cell(c, v) for c, v in zip(df.columns, r, strict=True)) + " |"
        for r in df.itertuples(index=False)
    )


def _strategies(o: pd.DataFrame) -> str:
    e = evaluate(o, ALL).reset_index(names="strategy")
    e["strategy"] = e["strategy"].str[0].str.upper() + e["strategy"].str[1:]
    e = e.rename(columns={"points": "points a day", "se": "± (s.e.)", "max": "own maximum"})
    return md(e, ("of max",))


def _by_kind(o: pd.DataFrame) -> str:
    rows = []
    for k, d in o.groupby("kind"):
        per_day = d[["game_date", "q"]].drop_duplicates().shape[0] / d["game_date"].nunique()
        rows.append({"points per question": k, **(evaluate(d)["points"] / per_day).to_dict()})
    return md(pd.DataFrame(rows))


def reliability(o: pd.DataFrame) -> pd.DataFrame:
    d = o[o["played"] & (o["kind"] != "winner")]
    b = pd.cut(d["p1"], [-1, 0.01, 0.02, 0.05, 0.1, 0.15, 0.25, 0.35, 0.5, 1],
               labels=["0-1%", "1-2%", "2-5%", "5-10%", "10-15%", "15-25%", "25-35%", "35-50%",
                       "50%+"])  # fmt: skip
    g = d.groupby(b, observed=True)
    return pd.DataFrame({"chance": g.size().index.astype(str), "options": g.size().astype(float),
                         "predicted": g["p1"].mean(), "really": g["place"].agg(
                             lambda s: (s == 1).mean())})  # fmt: skip


def by_stat(o: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (k, s), d in o[o["played"]].groupby(["kind", "stat"]):
        won = (d["place"] == 1).astype(float)
        for t, x in d.groupby("tier"):
            rows.append({"question": f"{k} {LABEL[s]}" if s != "win" else "winner",
                         "tier": TIERS[t], "options": float(len(x)), "predicted": x["p1"].mean(),
                         "really": won[x.index].mean()})  # fmt: skip
    return pd.DataFrame(rows)


def count_baseline(player_games: pd.DataFrame, season: str, tips: pd.Series | None) -> pd.DataFrame:
    """Blocks, steals and threes: the estimate against the last-10 average, same simulator."""
    a = load_options(season, player_games, tips)
    b = season_options(season, player_games, tips, count_suffix="_base")
    rows = []
    for s in EXTRA:
        x, y = (d[(d["stat"] == s) & d["played"]] for d in (a, b))
        won, m = (x["place"] == 1).astype(float), x["p1"].mean()
        rows.append({"stat": s, "n": len(x), "model": ((x["p1"] - won) ** 2).sum(),
                     "base": ((y["p1"].to_numpy() - won) ** 2).sum(),
                     "flat": ((m - won) ** 2).sum()})  # fmt: skip
    return pd.DataFrame(rows)


def outsiders(o: pd.DataFrame, player_games: pd.DataFrame) -> float:
    """Share of "most" questions where someone off the list beat everyone on it."""
    q = o[o["kind"] == "most"]
    beat = []
    pg = {k: v for k, v in player_games.groupby("game_id")}
    for _, d in q.groupby(["game_date", "q"]):
        box = pd.concat([pg[g] for g in d["games"].iloc[0].split(",")])
        beat.append(box[d["stat"].iloc[0]].max() > d["value"].max())
    return float(np.mean(beat))


def sample_day(o: pd.DataFrame, day: pd.Timestamp, title: str, games: pd.DataFrame) -> str:
    teams = {t["team_id"]: t for t in load_teams()}
    g = games.set_index("game_id")

    def match(ids: str) -> str:
        return ", ".join(f"{teams[g.loc[i, 'away_team_id']]['abbr']} at "
                         f"{teams[g.loc[i, 'home_team_id']]['abbr']}"
                         for i in ids.split(","))  # fmt: skip

    def who(r) -> str:
        return teams[r.answer]["name"] if r.kind == "winner" else str(r.name_)

    def told(r) -> str:
        if not r.played:
            res = "void, sat out"
        elif r.kind == "winner":
            res = f"{'won' if r.place == 1 else 'lost'}, {r.score:.0f}"
        else:
            place = "no place" if np.isnan(r.place) else f"#{r.place:.0f}"
            res = f"{r.value:.0f}, {place}, {r.score:.0f}"
        return f"{who(r)}: {TIERS[r.tier]} {100 * r.p1:.0f}% ({res} pts)"

    d = o[o["game_date"] == day].rename(columns={"name": "name_"})
    chosen = {s: picks(d.rename(columns={"name_": "name"}), s)
              .rename(columns={"name": "name_"}).set_index("q") for s in
              ("favorite", "best expected score", "longest shot")}  # fmt: skip
    n = int(d["n_games"].iloc[0])
    out = [f"### {title}: {day:%a %b %-d, %Y} ({n} game{'s' if n > 1 else ''})\n"]
    rows = []
    for q, x in d.groupby("q"):
        r = x.iloc[0]
        ask = {"winner": "Who wins?", "fewest": "Fewest points of these 5"}.get(
            r["kind"], f"Most {LABEL[r['stat']]}")  # fmt: skip
        counts = x["tier"].value_counts().reindex(range(4), fill_value=0)
        first = x[x["place"] == 1]
        rows.append({
            "": f"{q + 1}", "question": f"**{ask}** {match(r['games'])}",
            "answers C/U/R/L": "/".join(str(c) for c in counts),
            "favorite": told(chosen["favorite"].loc[[q]].iloc[0]),
            "best expected": told(chosen["best expected score"].loc[[q]].iloc[0]),
            "came first": ", ".join(f"{who(r)} ({TIERS[r.tier]}, {r.full:.0f} pts)"
                                    for r in first.itertuples()) or "nobody",
        })  # fmt: skip
    out.append(md(pd.DataFrame(rows)))
    s = {k: (v["score"].sum(), v["max"].sum()) for k, v in chosen.items()}
    out.append("\nScores: " + "; ".join(f"{k} {a:.0f} of {b:.0f}" for k, (a, b) in s.items()))
    return "\n".join(out)


def write(tips: pd.Series | None) -> str:
    pg = pd.read_parquet(STAGED_DIR / "player_games.parquet", filters=[("season", "<=", CHECK)])
    games = pd.read_parquet(STAGED_DIR / "games.parquet", filters=[("season", "<=", CHECK)])
    raw = {s: load_options(s, pg, tips) for s in REPLAY_SEASONS}
    tune = pd.concat([raw[s] for s in TUNE], ignore_index=True)
    check = raw[CHECK]
    everything = pd.concat([tune, check], ignore_index=True)
    st, su = price(tune, STARTING), price(tune, SUGGESTED)
    cs, cu = price(check, STARTING), price(check, SUGGESTED)
    eu = price(everything, SUGGESTED)
    pct = ("questions with one", "predicted", "really")
    skill = pd.concat([count_baseline(pg, s, tips) for s in REPLAY_SEASONS]).groupby("stat").sum()
    skill = pd.DataFrame({
        "question": [f"most {LABEL[s]}" for s in EXTRA],
        "estimate": [1 - skill.loc[s, "model"] / skill.loc[s, "flat"] for s in EXTRA],
        "last-10 average": [1 - skill.loc[s, "base"] / skill.loc[s, "flat"] for s in EXTRA],
    })  # fmt: skip
    light = eu[eu["n_games"] <= 2]
    day_q = eu.drop_duplicates(["game_date", "q"])
    early_days = []
    if tips is not None:
        g = games[games["season"].isin(REPLAY_SEASONS) & (games["season_type"] == "regular")]
        g = g.assign(tipoff_utc=g["game_id"].map(tips))
        early_days = [d for d, x in g.groupby("game_date") if _early(x)]
    locks = day_q.dropna(subset=["lock"])
    first_lock = locks.groupby("game_date")["lock"].transform("min")
    at_first = (locks["lock"] - first_lock < pd.Timedelta(minutes=45)).groupby(
        locks["game_date"]).sum()  # fmt: skip
    elig = pd.concat([load_season(s)["players"].query("role == 'replay'") for s in REPLAY_SEASONS])
    sat = elig.groupby("availability")["played"].agg(["size", "mean"]).reset_index()
    sat = sat.rename(columns={"availability": "injury report at 9 AM", "size": "player-games",
                              "mean": "played"}).astype({"player-games": float})  # fmt: skip

    in_check = check.drop_duplicates("game_date").set_index("game_date")["n_games"]
    jan = in_check[(in_check.index >= "2025-01-10")]
    normal = jan[jan == 8].index[0]
    few = in_check[(in_check <= 2) & (in_check.index >= "2024-12-01")].index[0]
    early_day = next((d for d in early_days if d >= pd.Timestamp("2025-01-12")), jan.index[3])
    parts = [
        "# The daily game's scoring, replayed on past seasons\n",
        "Generated by `tipoff game-replay` (`ml/src/tipoff/daily_game/`). Regular seasons "
        f"{REPLAY_SEASONS[0]} to {CHECK}: {eu['game_date'].nunique()} game days, "
        f"{len(day_q):,} questions, {len(eu):,} possible answers. Each season is predicted only "
        "from earlier data, on the 9 AM injury report. Settings were chosen on "
        f"{TUNE[0]} to {TUNE[-1]} and then checked on {CHECK}. 2025-26 is never loaded.\n",
        "\"Best expected score\" picks the answer worth the most on average, using the site's own "
        "chances. A visitor never sees those, so it's a ceiling, not a typical player. "
        "\"Likeliest Legendary\" always takes the Legendary answer with the best chance.\n",
        f"## Starting scores, {TUNE[0]} to {TUNE[-1]}\n", _strategies(st), "", _by_kind(st),
        "\n## Suggested: winners are Common from 45% instead of 35%\n",
        _strategies(su), "", _by_kind(su),
        f"\n## The check: {CHECK}\n", "Starting scores:\n", _strategies(cs), "",
        "Suggested:\n", _strategies(cu), "", _by_kind(cu),
        "\n## How often each tier appears (suggested, all four seasons)\n",
        md(tier_table(eu).drop(columns=["predicted", "really", "options"]), pct),
        "\n## Do the chances match reality?\n",
        "Chance of finishing first (ties included) against how often it happened, for players "
        "who played.\n", md(tier_table(eu)[["question", "tier", "options", "predicted", "really"]]
                            .astype({"options": float}), pct),
        "\nFiner steps, player questions only:\n", md(reliability(eu), pct),
        "\nBy stat:\n", md(by_stat(eu), pct),
        "\n## Blocks, steals and threes against a simple baseline\n",
        "How much of the uncertainty about who finishes first each one removes, compared with "
        "giving every player the same chance (higher is better).\n",
        md(skill, ("estimate", "last-10 average")),
        "\n## Players sitting out\n", md(sat, ("played",)),
        f"\nSomeone off the list (not among a team's top 8) beat everyone on it in "
        f"{100 * outsiders(everything, pg):.1f}% of \"most\" questions. Places count listed "
        "players only.\n",
        "## Days with 1 or 2 games (suggested)\n",
        f"{light['game_date'].nunique()} days.\n", _strategies(light),
        "\n## Locks\n",
        f"Real tip-off times (first play). {len(early_days)} days had a game more than 2 hours "
        f"before the day's middle tip-off. On average {at_first.mean():.1f} of 7 questions lock "
        "within 45 minutes of the first one.\n",
        "\n## Three sample days (suggested scores)\n",
        "C/U/R/L = how many answers are Common, Uncommon, Rare, Legendary. Percentages are chances "
        "of finishing first; visitors never see them before the lock.\n",
        sample_day(cu, normal, "A normal night", games), "",
        sample_day(cu, few, "A light night", games), "",
        sample_day(cu, early_day, "A day with an early game", games), "",
    ]  # fmt: skip
    text = "\n".join(parts)
    PATH.write_text(text)
    return text
