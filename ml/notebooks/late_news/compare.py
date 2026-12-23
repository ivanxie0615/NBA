"""Late injury news study, step 2: how often does news arrive after the report the site uses, and
do win chances improve when they follow it? (rolling validation; 2025-26 never touched)

Two reports per game:
- site: what the site used for its last update before this study: the 17:45 ET report, or the
  09:00 ET one for games tipping before 18:05 (the evening refresh starts at 17:50)
- late: the latest report published at least 15 minutes before tip-off (fetch.py)

Each season 2021-22..2024-25 is predicted by the current recipe (Elo-anchored, 37 adjustments,
lambda 100) trained on the morning snapshots of all earlier seasons. Third variant, "late, own
odds": the chance of playing by status measured on earlier seasons' late reports, because
"Questionable" and "Available" mean something else 15 minutes before tip-off.

Usage: uv run python notebooks/late_news/compare.py   (after fetch.py; partial fetches are fine)
"""

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.special import expit

from tipoff.config import DATA_DIR, REPORTS_DIR, STAGED_DIR
from tipoff.features import injury
from tipoff.features.build import build_features
from tipoff.features.elo import EloParams
from tipoff.ingest import injury_report as ir
from tipoff.models.data import make_split, seasons_through
from tipoff.models.game_outcome import GameModel
from tipoff.models.train_game import _prev

SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25")
SITE_PM_FROM = pd.Timedelta(hours=18, minutes=5)
LAMBDA = 100.0
RNG = np.random.default_rng(0)


def parse(name: str) -> pd.DataFrame:
    return ir.parse_report((ir.RAW_INJURY_DIR / name).read_bytes()).assign(report_file=name)


def late_table(cut: pd.DataFrame, games: pd.DataFrame, pg: pd.DataFrame) -> pd.DataFrame:
    """Each game's rows from its own late report, resolved like the staged snapshots."""
    with ProcessPoolExecutor(6) as ex:
        parsed = pd.concat(ex.map(parse, cut["late_file"].unique(), chunksize=8))
    keys = cut[["game_date", "matchup", "late_file"]].rename(columns={"late_file": "report_file"})
    return ir.resolve(parsed.merge(keys, on=["game_date", "matchup", "report_file"]), games, pg)


def features(args: tuple[pd.DataFrame, dict | None]) -> pd.DataFrame:
    inj, probs = args
    if probs is not None:
        injury.load_play_probs = lambda path=None: probs
    staged = [pd.read_parquet(STAGED_DIR / f"{n}.parquet")
              for n in ("games", "team_games", "player_games")]  # fmt: skip
    staged = [t[t["season"] <= "2024-25"] for t in staged]
    return build_features(*staged, elo_params=EloParams.load(), injuries=inj)


def ll(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def gap(d: pd.Series) -> dict:
    return {"n": len(d), "mean": round(float(d.mean()), 5),
            "ci95": round(float(1.96 * d.std() / np.sqrt(len(d))), 5)}  # fmt: skip


def statuses(t: pd.DataFrame) -> pd.Series:
    t = t[t["player_id"].notna() & t["game_id"].notna()]
    return t.drop_duplicates(["game_id", "player_id"], keep="last").set_index(
        ["game_id", "player_id"])["status"]  # fmt: skip


def rotation(rows: pd.DataFrame, pg: pd.DataFrame) -> pd.DataFrame:
    """``rows`` (game_id, player_id, game_date, ...) for players with 15+ minutes a game over their
    last 10 appearances, the latest within 30 days, with whether they played."""
    played = pg[pg["minutes"] > 0].sort_values("game_date")
    hist = played[["player_id", "game_date", "minutes"]].copy()
    hist["game_date"] = hist["game_date"].astype("datetime64[ns]")
    hist["l10"] = hist.groupby("player_id")["minutes"].transform(
        lambda s: s.rolling(10, min_periods=1).mean()
    )
    x = rows.assign(game_date=rows["game_date"].astype("datetime64[ns]"),
                    player_id=rows["player_id"].astype("int64")).sort_values("game_date")  # fmt: skip
    x = pd.merge_asof(x, hist[["player_id", "game_date", "l10"]], on="game_date", by="player_id",
                      allow_exact_matches=False, tolerance=pd.Timedelta(days=30))  # fmt: skip
    x = x[x["l10"] >= 15].merge(played[["game_id", "player_id"]].assign(played=True),
                                on=["game_id", "player_id"], how="left")  # fmt: skip
    return x.assign(played=x["played"].fillna(False).astype(bool))


def odds(late: pd.DataFrame, pg: pd.DataFrame) -> dict[str, dict]:
    """Chance of playing by status, for rotation players on the late reports."""
    x = late[late["player_id"].notna() & late["game_id"].notna()
             & late["status"].isin(injury.LISTED)]  # fmt: skip
    g = rotation(x.drop_duplicates(["game_id", "player_id"], keep="last"), pg).groupby("status")
    rates = g["played"].agg(["mean", "size"])
    return {"play_probs": {k: round(float(v), 3) for k, v in rates["mean"].items()},
            "counts": {k: int(v) for k, v in rates["size"].items()}}  # fmt: skip


def news(site: pd.DataFrame, late: pd.DataFrame, pg: pd.DataFrame, n_games: int) -> dict:
    """Status changes from the site's report to the late one, for rotation players."""
    both = pd.concat({"site": statuses(site), "late": statuses(late)}, axis=1)
    both = both.fillna("Not listed").reset_index()
    dates = pd.concat([site, late]).drop_duplicates("game_id").set_index("game_id")["game_date"]
    rot = rotation(both.assign(game_date=both["game_id"].map(dates)), pg)
    ch = rot[rot["site"] != rot["late"]]
    gone = ch[ch["late"].isin(["Out", "Doubtful"]) & ~ch["site"].isin(["Out", "Doubtful"])]
    table = ch.groupby(["site", "late"])["played"].agg(["size", "mean"]).reset_index()
    return {
        "games": n_games,
        "games_with_a_change": int(ch["game_id"].nunique()),
        "games_with_a_projected_player_ruled_out": int(gone["game_id"].nunique()),
        "projected_players_ruled_out": len(gone),
        "ruled_out_who_played": int(gone["played"].sum()),
        "questionable_on_site": int((rot["site"] == "Questionable").sum()),
        "questionable_on_site_resolved": int(
            ((rot["site"] == "Questionable") & (rot["late"] != "Questionable")).sum()
        ),
        "played_by_late_status": {
            k: [int(v["size"]), round(float(v["mean"]), 3)]
            for k, v in rot.groupby("late")["played"].agg(["size", "mean"]).iterrows()
        },
        "changes": [[r.site, r.late, int(r.size_), round(float(r.mean_), 3)] for r in table.rename(
            columns={"size": "size_", "mean": "mean_"}).sort_values("size_", ascending=False)
            .head(14).itertuples()],
    }  # fmt: skip


def main() -> None:
    cut = pd.read_parquet(DATA_DIR / "late_news" / "cutoffs.parquet")
    cut = cut[cut["late_file"].notna()]
    games = ir.known_games(STAGED_DIR)
    pg = pd.read_parquet(STAGED_DIR / "player_games.parquet")
    pg = pg[pg["season"] <= "2024-25"]
    late = late_table(cut, games, pg)
    staged = pd.read_parquet(STAGED_DIR / ir.INJURY_FILE)
    staged = staged[staged["game_date"] < "2025-07-01"]
    evening = (cut["tip_et"] - cut["game_date"]) >= SITE_PM_FROM
    which = cut[["game_date", "matchup"]].assign(snapshot=np.where(evening, "pm", "am"))
    site = staged.merge(which, on=["game_date", "matchup", "snapshot"])
    season_of = games.assign(season=pd.read_parquet(STAGED_DIR / "games.parquet").set_index(
        "game_id")["season"].reindex(games["game_id"]).to_numpy())  # fmt: skip
    season = season_of.set_index("game_id")["season"]
    late["season"] = late["game_id"].map(season)

    # Own odds for season S: from the late reports of the seasons before it.
    own = {}
    for s in SEASONS[1:]:
        fit = odds(late[late["season"] < s], pg)
        own[s] = injury.load_play_probs() | fit["play_probs"]
        print("own odds for", s, fit)

    am = staged[staged["snapshot"] == "am"]
    jobs = [(am, None), (site, None), (late, None), *[(late, own[s]) for s in SEASONS[1:]]]
    with ProcessPoolExecutor(3) as ex:
        f_am, f_site, f_late, *f_own = ex.map(features, jobs)
    ids = set(late["game_id"].dropna()) & set(site["game_id"].dropna())
    rows = []
    for i, s in enumerate(SEASONS):
        fit = make_split(f_am, "fit", seasons_through(_prev(s)))
        m = GameModel("anchored", anchor_lambda=LAMBDA).fit(fit.X, fit.y)
        variants = {"site": f_site, "late": f_late}
        if i:
            variants["own"] = f_own[i - 1]
        out = {}
        for name, f in variants.items():
            t = make_split(f, "target", (s,))
            p = pd.Series(expit(m.raw(t.X)), index=t.meta["game_id"].to_numpy())
            out[name] = p
            out["y"] = pd.Series(t.y.to_numpy(), index=t.meta["game_id"].to_numpy())
            if name == "site":
                out["elo"] = pd.Series(t.meta["elo_prob_home"].to_numpy(), index=p.index)
        r = pd.DataFrame(out).assign(season=s)
        rows.append(r[r.index.isin(ids)])
    r = pd.concat(rows)
    ev = late.drop_duplicates("game_id").merge(
        cut.assign(evening=evening)[["game_date", "matchup", "evening", "tip_et"]],
        on=["game_date", "matchup"]).set_index("game_id")  # fmt: skip
    r["evening"] = ev["evening"].reindex(r.index)
    r["hour"] = ev["tip_et"].reindex(r.index).dt.hour
    y = r["y"].to_numpy()
    for c in ("site", "late", "own", "elo"):
        r[f"ll_{c}"] = ll(y, r[c].to_numpy())
    d = r["ll_late"] - r["ll_site"]
    o = r[r["own"].notna()]
    moved = (r["late"] - r["site"]).abs()
    through = "2023-24"  # what serving would use: never the validation season
    res = {
        "late_odds": {"through": through, **odds(late[late["season"] <= through], pg)},
        "news_evening": news(site[site["game_id"].map(ev["evening"]).eq(True)],
                             late[late["game_id"].map(ev["evening"]).eq(True)], pg,
                             int(r["evening"].sum())),
        "news_early": news(site[site["game_id"].map(ev["evening"]).eq(False)],
                           late[late["game_id"].map(ev["evening"]).eq(False)], pg,
                           int((~r["evening"].astype(bool)).sum())),
        "log_loss": {c: round(float(r[f"ll_{c}"].mean()), 5) for c in ("elo", "site", "late")},
        "accuracy": {c: round(float(((r[c] >= 0.5) == (r["y"] == 1)).mean()), 4)
                     for c in ("elo", "site", "late")},
        "late_vs_site": gap(d),
        "late_vs_site_by_season": {k: gap(v) for k, v in d.groupby(r["season"])},
        "late_vs_site_evening": gap(d[r["evening"].astype(bool)]),
        "late_vs_site_early": gap(d[~r["evening"].astype(bool)]),
        "late_vs_site_where_moved_3pts": gap(d[moved >= 0.03]),
        "own_vs_site": gap(o["ll_own"] - o["ll_site"]),
        "own_vs_late": gap(o["ll_own"] - o["ll_late"]),
        "own_vs_late_by_season": {k: gap(v) for k, v in (o["ll_own"] - o["ll_late"]).groupby(
            o["season"])},
        "moved": {f"{t:g}": int((moved >= t).sum()) for t in (0.01, 0.03, 0.05, 0.1)},
        "pick_flipped": int(((r["late"] >= 0.5) != (r["site"] >= 0.5)).sum()),
    }  # fmt: skip
    serve = {"fit_on": "last report 15+ minutes before tip-off, rotation players, 2021-22..2023-24",
             "play_probs": injury.load_play_probs() | res["late_odds"]["play_probs"],
             "counts": res["late_odds"]["counts"]}  # fmt: skip
    injury.LATE_PLAY_PROBS_PATH.write_text(json.dumps(serve, indent=2) + "\n")
    (REPORTS_DIR / "late_news_study.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
