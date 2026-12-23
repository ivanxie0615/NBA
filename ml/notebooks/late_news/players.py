"""Late injury news study, step 3: player lines for those who played, 2024-25.

The current recipe (ml/config/player_model.json) trained on 2015-16..2023-24 with the morning
reports, scored on 2024-25 with three versions of the injury inputs: the report the site used, the
last one before tip-off, and that one with the late odds of playing (fit through 2023-24). The
2025-26 test season is never touched.

Usage: uv run python notebooks/late_news/players.py   (after fetch.py and compare.py)
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from compare import SITE_PM_FROM, late_table

from tipoff.config import DATA_DIR, REPORTS_DIR, STAGED_DIR
from tipoff.features.build import build_tables
from tipoff.features.elo import EloParams
from tipoff.features.injury import LATE_PLAY_PROBS_PATH, load_play_probs
from tipoff.features.players import build_player_features
from tipoff.ingest import injury_report as ir
from tipoff.models.players import (
    from_config,
    load_config,
    load_player_features,
    player_split,
    player_train_valid,
)

SEASON = "2024-25"
TARGETS = ["minutes", "pts", "reb", "ast"]


def features(inj: pd.DataFrame) -> pd.DataFrame:
    g, t, p = (pd.read_parquet(STAGED_DIR / f"{n}.parquet").query("season <= @SEASON")
               for n in ("games", "team_games", "player_games"))  # fmt: skip
    tables = build_tables(g, t, p, elo_params=EloParams.load(), injuries=inj)
    return build_player_features(tables, t, p).query("season == @SEASON")


def main() -> None:
    cut = pd.read_parquet(DATA_DIR / "late_news" / "cutoffs.parquet")
    cut = cut[cut["late_file"].notna() & (cut["game_date"] >= "2024-10-01")]
    pg = pd.read_parquet(STAGED_DIR / "player_games.parquet").query("season <= @SEASON")
    late = late_table(cut, ir.known_games(STAGED_DIR), pg)
    evening = (cut["tip_et"] - cut["game_date"]) >= SITE_PM_FROM
    which = cut[["game_date", "matchup"]].assign(snapshot=np.where(evening, "pm", "am"))
    staged = pd.read_parquet(STAGED_DIR / ir.INJURY_FILE).query("game_date < '2025-07-01'")
    site = staged.merge(which, on=["game_date", "matchup", "snapshot"])
    own = late.assign(play_prob=late["status"].map(load_play_probs(LATE_PLAY_PROBS_PATH)))

    df, _ = load_player_features()
    train, _ = player_train_valid(df)
    model = from_config(load_config()).fit(train.meta, train.y)
    names = ("site", "late", "late_odds")
    with ProcessPoolExecutor(3) as ex:
        feats = dict(zip(names, ex.map(features, (site, late, own)), strict=True))
    key = ["game_id", "player_id"]
    ids, err, moved = None, {}, None
    for name in names:
        s = player_split(feats[name], name, (SEASON,))
        idx = pd.MultiIndex.from_frame(s.meta[key])
        e = np.abs(model.predict(s.meta)[TARGETS].to_numpy() - s.y[TARGETS].to_numpy(float))
        err[name] = pd.DataFrame(e, columns=TARGETS, index=idx)
        out = pd.Series(s.meta["team_ir_out_min"].to_numpy(), index=idx)
        ids = idx if ids is None else ids.intersection(idx)
        moved = out if moved is None else moved if name != "late" else (out - moved)
    hit = moved.reindex(ids).abs() >= 10
    res = {"player_games": len(ids), "teammate_news_rows": int(hit.sum())}
    for label, rows in (("all", ids), ("teammate_news", ids[hit.to_numpy()])):
        res[label] = {n: err[n].loc[rows].mean().round(4).to_dict() for n in names}
        for n in names[1:]:
            d = (err[n].loc[rows] - err["site"].loc[rows]).groupby(level="game_id").mean()
            res[label][f"{n}_vs_site"] = {
                t: [round(float(d[t].mean()), 4), round(float(1.96 * d[t].sem()), 4)]
                for t in TARGETS
            }
    (REPORTS_DIR / "late_news_players.json").write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
