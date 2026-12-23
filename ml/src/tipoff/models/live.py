"""Live win probability (Phase 20): each game's chance moving with the score.

The inputs at each play are the time left, the home margin, who has the ball and the **pregame
chance**, so a game starts at its pick and ends at 0 or 1. Training rows come from cdn.nba.com
play-by-play (``ingest/pbp.py``), which starts in 2019-20: train 2019-20..2023-24, validate 2024-25,
and a one-time test on 2025-26 (the win model's own splits are unchanged).

The pregame chance for every game is out of time: the weekly walk-forward recipe for the regular
season (``predict/backfill.backfill_predictions``, what the published picks follow) and one fit per
season for the postseason (``backfill_postseason``). No row's prior comes from a model that saw
its game.

Phase 25 adds the **floor**: how much stronger the home five on the floor is than the away five
(``ingest/pbp_floor.py``, from plays so far and players' earlier games).

Evaluation is on a grid: each game's state at every minute of play (0, 1, ..., 47, then the end of
each overtime minute), so every game and every minute weigh the same. Training weighs each game
the same however many plays it has.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import norm

from tipoff.config import DATA_DIR, TEST_SEASON, VALID_SEASON
from tipoff.ingest.pbp import FIRST_PBP_SEASON, REGULATION

log = logging.getLogger(__name__)

LIVE_DIR = DATA_DIR / "live"
PRIORS_PATH = LIVE_DIR / "priors.parquet"
LIVE_TRAIN_SEASONS = ("2019-20", "2020-21", "2021-22", "2022-23", "2023-24")
LIVE_VALID_SEASON = VALID_SEASON
LIVE_TEST_SEASON = TEST_SEASON
PRIOR_CLIP = 0.005  # keep the prior's probit finite


# ---------------------------------------------------------------------------- priors


def compute_priors(seasons: list[str]) -> pd.DataFrame:
    """Out-of-time pregame home-win chances for every regular-season and postseason game."""
    from tipoff.predict.backfill import backfill_postseason, backfill_predictions

    regular = backfill_predictions(seasons, "prior-wf")
    post = backfill_postseason(seasons, "prior-ps")
    cols = ["game_id", "season", "home_win_prob"]
    out = pd.concat([regular[cols], post[cols]], ignore_index=True)
    return out.rename(columns={"home_win_prob": "prior"})


def load_priors(seasons: list[str] | None = None, refresh: bool = False) -> pd.DataFrame:
    """Cached priors (``data/live/priors.parquet``); seasons missing from the cache are computed."""
    cached = pd.read_parquet(PRIORS_PATH) if PRIORS_PATH.exists() and not refresh else None
    want = list(seasons) if seasons is not None else None
    have = set(cached["season"]) if cached is not None else set()
    todo = [s for s in (want or []) if s not in have]
    if todo:
        new = compute_priors(todo)
        cached = new if cached is None else pd.concat([cached, new], ignore_index=True)
        LIVE_DIR.mkdir(parents=True, exist_ok=True)
        cached.drop_duplicates("game_id", keep="last").to_parquet(PRIORS_PATH, index=False)
    if cached is None:
        return pd.DataFrame(columns=["game_id", "season", "prior"])
    return cached[cached["season"].isin(want)] if want is not None else cached


# ---------------------------------------------------------------------------- rows


def _prior_probit(prior: pd.Series | np.ndarray) -> np.ndarray:
    return norm.ppf(np.clip(np.asarray(prior, dtype=float), PRIOR_CLIP, 1 - PRIOR_CLIP))


def model_inputs(state: pd.DataFrame) -> pd.DataFrame:
    """The model's columns from a game state: ``margin`` (home minus away), ``seconds_left``,
    ``possession`` (+1 home, -1 away, 0 unknown), ``period`` and ``prior``; ``floor`` (home five's
    strength minus the away five's) counts as even when it isn't there. Usable live."""
    t = state["seconds_left"].to_numpy(dtype=float)
    m = (state["home_score"] - state["away_score"]).to_numpy(dtype=float)
    p = state["possession"].to_numpy(dtype=float)
    share = np.clip(t / REGULATION, 0, 1) * (state["period"].to_numpy() <= 4)
    root = np.sqrt(t + 15.0)  # seconds; keeps the last seconds finite
    q = _prior_probit(state["prior"])
    floor = state["floor"].to_numpy(dtype=float) if "floor" in state else np.zeros(len(state))
    return pd.DataFrame({
        "margin": m, "seconds_left": t, "possession": p, "share_left": share,
        "overtime": (state["period"].to_numpy() > 4).astype(float),
        "prior_probit": q,
        "margin_scaled": m / root,
        "possession_scaled": p / root,
        "prior_scaled": q * np.sqrt(share),
        # A stronger five is worth points per second still to play, over the margin's spread.
        "floor_scaled": floor * root,
    }, index=state.index)  # fmt: skip


def training_rows(pbp: pd.DataFrame, priors: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Play-by-play states joined to their prior and the result, with a per-game weight."""
    df = pbp.merge(priors[["game_id", "prior"]], on="game_id", how="inner")
    df = df.merge(games[["game_id", "home_win", "season_type"]], on="game_id", how="inner")
    df["home_win"] = df["home_win"].astype(int)
    df["weight"] = 1.0 / df.groupby("game_id")["game_id"].transform("size")
    return df.reset_index(drop=True)


def minute_grid(rows: pd.DataFrame) -> pd.DataFrame:
    """Each game's state at every whole minute of play: the last state at or before that moment
    (minute 0 is tip-off, before any play). Overtime minutes continue the count (49, 50, ...)."""
    rows = rows.sort_values(["game_id", "order"])
    out = []
    for _, g in rows.groupby("game_id", sort=False):
        end = g["elapsed"].iloc[-1]
        marks = np.arange(0, np.floor(end / 60) + 1) * 60.0
        idx = np.searchsorted(g["elapsed"].to_numpy(), marks, side="right") - 1
        snap = g.iloc[np.clip(idx, 0, None)].copy()
        snap["minute"] = (marks / 60).astype(int)
        start = idx < 0  # before the first recorded play: tip-off
        if start.any():
            snap.loc[snap.index[start], ["home_score", "away_score", "possession"]] = 0
            snap.loc[snap.index[start], "seconds_left"] = REGULATION
            snap.loc[snap.index[start], "period"] = 1
        snap = snap[snap["seconds_left"] > 0]  # the game's last moment is graded by the result
        out.append(snap)
    grid = pd.concat(out, ignore_index=True)
    return grid


# ---------------------------------------------------------------------------- models


SCALED = ["margin_scaled", "possession_scaled", "prior_scaled"]
FLOOR = [*SCALED, "floor_scaled"]
NO_PRIOR = ["margin_scaled", "possession_scaled"]
TREE = ["margin", "seconds_left", "possession", "share_left", "overtime", "prior_probit",
        "margin_scaled", "prior_scaled"]  # fmt: skip


@dataclass
class LiveModel:
    """A fitted live model: ``kind`` is ``logistic``, ``logistic_floor`` (with who's on the floor),
    ``no_prior`` (the margin-and-time baseline), ``lgbm`` or ``prior`` (the pregame chance
    alone)."""

    kind: str
    params: dict = field(default_factory=dict)
    estimator: object | None = None
    version: str = "live-v1"

    @property
    def columns(self) -> list[str]:
        kinds = {"logistic": SCALED, "logistic_floor": FLOOR, "no_prior": NO_PRIOR, "lgbm": TREE}
        return kinds.get(self.kind, [])

    def fit(self, rows: pd.DataFrame) -> LiveModel:
        if self.kind == "prior":
            return self
        X = model_inputs(rows)[self.columns]
        y, w = rows["home_win"].to_numpy(), rows["weight"].to_numpy()
        if self.kind in ("logistic", "logistic_floor", "no_prior"):
            from sklearn.linear_model import LogisticRegression

            self.estimator = LogisticRegression(C=self.params.get("C", 10.0), max_iter=2000)
        else:
            from lightgbm import LGBMClassifier

            mono = [1 if c in ("margin", "prior_probit", "margin_scaled", "prior_scaled",
                               "possession") else 0 for c in self.columns]  # fmt: skip
            self.estimator = LGBMClassifier(**{"n_estimators": 400, "learning_rate": 0.05,
                                               "num_leaves": 31, "min_child_samples": 200,
                                               "verbose": -1, **self.params},
                                            monotone_constraints=mono)  # fmt: skip
        self.estimator.fit(X, y, sample_weight=w * len(rows["game_id"].unique()) / w.sum())
        return self

    def predict(self, state: pd.DataFrame) -> np.ndarray:
        """Home win chance for each state (columns as in ``model_inputs``)."""
        if self.kind == "prior":
            return np.clip(state["prior"].to_numpy(dtype=float), PRIOR_CLIP, 1 - PRIOR_CLIP)
        X = model_inputs(state)[self.columns]
        return np.clip(self.estimator.predict_proba(X)[:, 1], 1e-4, 1 - 1e-4)


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def by_minute(grid: pd.DataFrame, preds: dict[str, np.ndarray], step: int = 6) -> pd.DataFrame:
    """Log loss per stretch of ``step`` minutes (overtime pooled) for each model."""
    band = np.where(grid["minute"] >= 48, "OT", (grid["minute"] // step * step).astype(str))
    rows = []
    for b in pd.unique(band):
        mask = band == b
        y = grid["home_win"].to_numpy()[mask]
        label = "overtime" if b == "OT" else f"{int(b)}-{int(b) + step}"
        rows.append({"minutes": label, "states": int(mask.sum()),
                     **{k: log_loss(y, p[mask]) for k, p in preds.items()}})  # fmt: skip
    order = {f"{m}-{m + step}": m for m in range(0, 48, step)} | {"overtime": 99}
    return pd.DataFrame(rows).sort_values("minutes", key=lambda s: s.map(order)).reset_index(
        drop=True)  # fmt: skip


def calibration(y: np.ndarray, p: np.ndarray, bins: int = 10) -> pd.DataFrame:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    df = pd.DataFrame({"bin": idx, "p": p, "y": y})
    out = df.groupby("bin").agg(predicted=("p", "mean"), actual=("y", "mean"), n=("y", "size"))
    return out.reset_index(drop=True)


SEASONS = tuple(f"{y}-{(y + 1) % 100:02d}" for y in range(2019, 2027))
assert SEASONS[0] == FIRST_PBP_SEASON
