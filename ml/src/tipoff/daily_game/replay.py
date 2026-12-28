"""Play the daily game over past seasons with simple strategies.

``options``: one row per possible answer to every question, with its chances (from before the day)
and what really happened. ``evaluate`` scores the strategies under any ``Rules``, so thresholds and
points can be compared without simulating again.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from tipoff.daily_game.chances import Simulator, add_count_means
from tipoff.daily_game.history import CACHE_DIR, check_seasons, load_season
from tipoff.daily_game.questions import day_seed, pick_day
from tipoff.daily_game.scoring import PLACES, TIERS, Rules, places, share

STRATEGIES = ("favorite", "longest shot", "random", "best expected score")
EXTRA_STRATEGY = "likeliest Legendary"


def season_options(season: str, player_games: pd.DataFrame, tips: pd.Series | None = None,
                   sims: int = 5000, count_suffix: str = "_mean") -> pd.DataFrame:  # fmt: skip
    check_seasons((season,))
    data = load_season(season)
    pl = add_count_means(data["players"], player_games)
    sim = Simulator.fit(pl[pl["role"] == "cal"], sims, count_suffix)
    now, wins = pl[pl["role"] == "replay"], data["wins"].set_index("game_id")
    by_day = dict(tuple(now.groupby("game_date")))
    out = []
    for day, games in data["wins"].groupby("game_date"):
        eligible = by_day.get(day)
        if eligible is None:
            continue
        tip = games["game_id"].map(tips) if tips is not None else pd.NaT
        qs = pick_day(day, pd.DataFrame({"game_id": games["game_id"], "tipoff_utc": tip}), eligible)
        rng = np.random.default_rng(day_seed(day))
        for i, q in enumerate(qs):
            if q.kind == "winner":
                g = wins.loc[q.game_ids[0]]
                won = np.array([g["home_win"], 1 - g["home_win"]], dtype=int)
                f = pd.DataFrame({
                    "answer": [int(g["home_team_id"]), int(g["away_team_id"])],
                    "p1": [g["home_win_prob"], 1 - g["home_win_prob"]], "p23": 0.0, "p45": 0.0,
                    "plays": 1.0, "played": True, "value": won,
                    "place": np.where(won == 1, 1.0, np.nan),
                })  # fmt: skip
            else:
                rows = eligible[eligible["game_id"].isin(q.game_ids)
                                & eligible["player_id"].isin(q.player_ids)]  # fmt: skip
                f = sim.question(q.kind, q.stat, rows, rng)
                played = rows["played"].astype(bool).to_numpy()
                real = [float(v) if on else None
                        for v, on in zip(rows[q.stat], played, strict=True)]  # fmt: skip
                place = places(dict(zip(rows["player_id"], real, strict=True)), q.kind)
                where = [place.get(p) for p in rows["player_id"]]
                f = f.assign(answer=rows["player_id"], name=rows["player_name"], played=played,
                             value=real, place=where)  # fmt: skip
            out.append(f.assign(season=season, game_date=day, n_games=len(games), q=i, kind=q.kind,
                                stat=q.stat or "win", games=",".join(q.game_ids),
                                lock=q.lock))  # fmt: skip
    o = pd.concat(out, ignore_index=True)
    return o.astype({"place": float, "value": float})


def load_options(season: str, player_games: pd.DataFrame, tips: pd.Series | None = None,
                 refresh: bool = False, **kw) -> pd.DataFrame:  # fmt: skip
    check_seasons((season,))
    path = CACHE_DIR / f"options_{season}.parquet"
    if refresh or not path.exists():
        season_options(season, player_games, tips, **kw).to_parquet(path, index=False)
    return pd.read_parquet(path)


def price(o: pd.DataFrame, rules: Rules) -> pd.DataFrame:
    """Each option's tier, full score, expected score and real score under ``rules``. A pick on a
    player who sat out is void: 0 points, and out of the maximum."""
    o = o.copy()
    o["tier"], o["full"] = 0, 0.0
    for kind in PLACES:
        k = o["kind"] == kind
        t = rules.of(kind)
        o.loc[k, "tier"] = t.tier(o.loc[k, "p1"])
        o.loc[k, "full"] = t.full(o.loc[k, "p1"]).astype(float)
    half, quarter = (o["kind"].map(lambda k, p=p: share(k, p)) for p in (2, 4))
    o["ev"] = o["plays"] * o["full"] * (o["p1"] + half * o["p23"] + quarter * o["p45"])
    s = [share(k, None if np.isnan(p) else int(p))
         for k, p in zip(o["kind"], o["place"], strict=True)]  # fmt: skip
    o["score"] = np.where(o["played"], np.floor(o["full"] * np.array(s) + 0.5), 0.0)
    o["max"] = np.where(o["played"], o["full"], 0.0)
    return o


def picks(o: pd.DataFrame, strategy: str) -> pd.DataFrame:
    """One option per question (``o`` priced). Ties between options are broken at random."""
    noise = np.random.default_rng(7).random(len(o))
    if strategy == "favorite":
        key = o["p1"]
    elif strategy == "longest shot":
        key = -o["p1"]
    elif strategy == "random":
        key = pd.Series(0.0, index=o.index)
    elif strategy == "best expected score":
        key = o["ev"]
    else:  # the Legendary with the best chance of finishing first; the rarest answer if none
        key = np.where(o["tier"] == 3, 1 + o["p1"], -o["p1"])
    d = o.assign(_k=np.asarray(key, dtype=float), _n=noise)
    d = d.sort_values(["game_date", "q", "_k", "_n"], ascending=[True, True, False, False])
    return d.drop_duplicates(["game_date", "q"]).drop(columns=["_k", "_n"])


def evaluate(o: pd.DataFrame, strategies: tuple[str, ...] = STRATEGIES) -> pd.DataFrame:
    """Average day per strategy: points, share of the maximum, full scores, voids, and the
    day-to-day spread. ``random`` is averaged over every option instead of drawing one."""
    rows = {}
    for s in strategies:
        if s == "random":
            g = o.groupby(["game_date", "q"])[["score", "max"]].mean()
            first = (o["place"] == 1).groupby([o["game_date"], o["q"]]).mean()
            void = (~o["played"]).groupby([o["game_date"], o["q"]]).mean()
        else:
            p = picks(o, s).set_index(["game_date", "q"])
            g, first, void = p[["score", "max"]], p["place"] == 1, ~p["played"]
        day = g.groupby("game_date").sum()
        rows[s] = {"points": day["score"].mean(), "se": day["score"].std() / len(day) ** 0.5,
                   "max": day["max"].mean(), "of max": day["score"].sum() / day["max"].sum(),
                   "firsts of 7": 7 * first.mean(), "voids of 7": 7 * void.mean()}  # fmt: skip
    return pd.DataFrame(rows).T


def tier_table(o: pd.DataFrame) -> pd.DataFrame:
    """Per kind of question and tier: options per question, how many questions offer the tier, and
    the predicted chance of finishing first against what happened (players who played)."""
    out = []
    n_q = o.groupby("kind").apply(lambda d: d[["game_date", "q"]].drop_duplicates().shape[0],
                                  include_groups=False)  # fmt: skip
    for (kind, tier), d in o.groupby(["kind", "tier"]):
        on = d[d["played"]]
        having = d[["game_date", "q"]].drop_duplicates().shape[0]
        out.append({"question": kind, "tier": TIERS[tier],
                    "options per question": len(d) / n_q[kind],
                    "questions with one": having / n_q[kind],
                    "predicted": on["p1"].mean(), "really": (on["place"] == 1).mean(),
                    "options": len(on)})  # fmt: skip
    return pd.DataFrame(out)
