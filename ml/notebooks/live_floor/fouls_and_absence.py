"""Study: do fouls, or a star who has gone missing mid-game, add to the live win probability?

    uv run python notebooks/live_floor/fouls_and_absence.py     # about a minute

Writes reports/live_floor_study.md. Nothing imports from here, and 2025-26 is never read. At each
minute of play, home minus away, each player weighed by the production his team would miss
(expected minutes x how far his rating is above a replacement player's, from earlier games only):

- **fouls:** in foul trouble (2 in the first quarter, 3 in the second, ...), fouled out, all
  personal fouls, and the team's fouls this quarter with the bonus;
- **absence:** a 20-minute player who has played tonight but hasn't been on the floor for 8 or 12
  minutes of play, and minutes played short of what's usual by now.

Each group is added to the time-scaled logistic, with and without who's on the floor, and scored on
2022-23..2024-25, each season predicted by a fit on the seasons before it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from tipoff.config import REPORTS_DIR, STAGED_DIR
from tipoff.features.lineup import LEAGUE_GS_PER_MIN
from tipoff.ingest.pbp_floor import ratings_before
from tipoff.ingest.pbp_players import load_player_lines
from tipoff.models.live import FLOOR, SCALED, minute_grid, model_inputs
from tipoff.models.train_live import ROLLING_SEASONS, season_rows

SEASONS = [f"{y}-{(y + 1) % 100:02d}" for y in range(2019, 2025)]
REPLACEMENT = 0.25  # Game Score per minute
GROUPS = {"fouls": ["trouble", "fouled_out", "fouls", "team_fouls", "bonus"],
          "absence": ["gone8", "gone12", "short"]}  # fmt: skip


def player_values() -> pd.DataFrame:
    pg = pd.read_parquet(STAGED_DIR / "player_games.parquet").query("season <= '2024-25'")
    rate = ratings_before(pg).rename("rate").reset_index()
    pg = pg[pg["minutes"] > 0].sort_values(["player_id", "game_date", "game_id"])
    usual = pg.groupby("player_id")["minutes"].transform(
        lambda m: m.shift(1).ewm(halflife=5).mean()
    )
    return rate.merge(pg.assign(usual=usual)[["game_id", "player_id", "usual"]])


def situation(season: str, values: pd.DataFrame, home: pd.Series) -> pd.DataFrame:
    d = pd.concat([load_player_lines([season]), load_player_lines([season], postseason=True)])
    d = d.merge(values, on=["game_id", "player_id"], how="left")
    d = d.fillna({"rate": LEAGUE_GS_PER_MIN, "usual": 8.0})
    d = d.sort_values(["game_id", "player_id", "elapsed"])
    above = d["rate"] - REPLACEMENT
    worth = d["usual"] * above.clip(lower=0)
    quarter = (d["elapsed"] // 720).clip(upper=3)
    last_on = d["elapsed"].where(d["on_floor"]).groupby([d["game_id"], d["player_id"]]).ffill()
    away_for = (d["elapsed"] - last_on).fillna(0) / 60  # 0 until he has played
    regular = d["usual"] >= 20
    due = d["usual"] * np.minimum(d["elapsed"] / 2880, 1)
    d = d.assign(
        trouble=worth * ((d["pf"] >= quarter + 2) & (d["pf"] < 6)),
        fouled_out=worth * (d["pf"] >= 6), fouls=worth * d["pf"] / 6, team_fouls=d["pf"],
        gone8=worth * (regular & (away_for >= 8)), gone12=worth * (regular & (away_for >= 12)),
        short=above * (d["minutes"] > 0) * (due - d["minutes"]),
    )  # fmt: skip
    cols = ["trouble", "fouled_out", "fouls", "team_fouls", "gone8", "gone12", "short"]
    t = d.groupby(["game_id", "team_id", "elapsed"])[cols].sum().reset_index()
    period = (t["elapsed"] // 720).where(t["elapsed"] < 2880, 4 + (t["elapsed"] - 2880) // 300)
    opened = t.groupby(["game_id", "team_id", period])["team_fouls"].transform("first")
    t["team_fouls"] = (t["team_fouls"] - opened).clip(upper=5)
    t["bonus"] = (t["team_fouls"] >= 5).astype(float)
    side = np.where(t["team_id"] == t["game_id"].map(home), 1.0, -1.0)
    t[[*cols, "bonus"]] = t[[*cols, "bonus"]].mul(side, axis=0)
    out = t.groupby(["game_id", "elapsed"])[[*cols, "bonus"]].sum().reset_index()
    return out.assign(minute=(out["elapsed"] // 60).astype(int)).drop(columns="elapsed")


def main() -> None:
    values = player_values()
    home = pd.read_parquet(STAGED_DIR / "games.parquet").set_index("game_id")["home_team_id"]
    extra = [c for g in GROUPS.values() for c in g]
    grids = []
    for s in SEASONS:
        g = minute_grid(season_rows([s])).assign(season=s)
        grids.append(g.merge(situation(s, values, home), on=["game_id", "minute"], how="left"))
    grid = pd.concat(grids, ignore_index=True).fillna(dict.fromkeys(extra, 0.0))
    X = model_inputs(grid)
    root = np.sqrt(X["seconds_left"] + 15.0)
    for c in extra:  # worth something per second left, or at once
        X[f"{c}_later"], X[f"{c}_now"] = grid[c] * root, grid[c] / root
    y, season = grid["home_win"].to_numpy(), grid["season"].to_numpy()
    w = (48.0 / grid.groupby("game_id")["minute"].transform("size")).to_numpy()

    def terms(*groups: str) -> list[str]:
        return [f"{c}_{k}" for g in groups for c in GROUPS[g] for k in ("later", "now")]

    models = {
        "Logistic": (SCALED, None),
        "+ fouls": ([*SCALED, *terms("fouls")], "Logistic"),
        "+ absence": ([*SCALED, *terms("absence")], "Logistic"),
        "Logistic + floor (live-v2)": (FLOOR, "Logistic"),
        "live-v2 + fouls": ([*FLOOR, *terms("fouls")], "Logistic + floor (live-v2)"),
        "live-v2 + absence": ([*FLOOR, *terms("absence")], "Logistic + floor (live-v2)"),
    }
    held = np.isin(season, ROLLING_SEASONS)
    codes, ids = pd.factorize(grid["game_id"][held])
    size = np.bincount(codes)
    pick = np.random.default_rng(25).integers(0, len(ids), (1000, len(ids)))
    loss: dict[str, np.ndarray] = {}
    lines = []
    for name, (cols, against) in models.items():
        p = np.full(len(grid), np.nan)
        for s in ROLLING_SEASONS:
            tr, te = season < s, season == s
            m = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=2000))
            m.fit(X.loc[tr, cols], y[tr], logisticregression__sample_weight=w[tr])
            p[te] = m.predict_proba(X.loc[te, cols])[:, 1]
        p = np.clip(p, 1e-4, 1 - 1e-4)
        loss[name] = -(y * np.log(p) + (1 - y) * np.log(1 - p))
        cells = f"| {name} | {loss[name][held].mean():.4f} |"
        if against:
            gap = np.bincount(codes, (loss[name] - loss[against])[held])
            lo, hi = np.quantile(gap[pick].sum(1) / size[pick].sum(1), [0.025, 0.975])
            cells += f" {gap.sum() / size.sum():+.4f} ({lo:+.4f} to {hi:+.4f}) vs {against} |"
        else:
            cells += " |"
        lines.append(cells)
    table = "\n".join(lines)
    (REPORTS_DIR / "live_floor_study.md").write_text(
        "# Live win probability: fouls and a star who goes missing (Phase 25)\n\n"
        "What a game's situation adds to the margin, the clock and the pregame chance, at every "
        f"minute of {len(ids):,} games in {ROLLING_SEASONS[0]}..{ROLLING_SEASONS[-1]}, each "
        "season predicted by a fit on the seasons before it. Gaps in log loss with 95% "
        "intervals over games. Definitions: `notebooks/live_floor/fouls_and_absence.py`. "
        "2025-26 isn't used.\n\n"
        f"| Model | Log loss | Gap |\n|---|---:|---|\n{table}\n\n"
        "Who's on the floor is the only one adopted. An addition needs its interval below zero.\n"
    )
    print(table)


if __name__ == "__main__":
    main()
