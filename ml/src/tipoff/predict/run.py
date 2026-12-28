"""Predict one schedule date with the registered champion.

Scheduled games for the date come from the cached cdn schedule and go through the same feature
code as training (``build_features(..., upcoming=...)``). Output: one row per game with the
home win probability, Elo's own probability (the challenger), the top factors and provenance.
The same rows get the projected score from the score champion (data/predictions/scores); a missing
score champion is reported and skipped, never fatal (the win predictions come first).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd

from tipoff.config import CURRENT_SEASON, PREDICTIONS_DIR, RAW_CDN_DIR, STAGED_DIR
from tipoff.features.build import build_features, features_hash
from tipoff.features.columns import FEATURE_COLUMNS
from tipoff.features.elo import EloParams
from tipoff.features.schemas import GameFeatures
from tipoff.models.final import REGISTERED_MODEL, load_champion
from tipoff.predict.explain import top_factors

log = logging.getLogger(__name__)

PREFIX_TO_TYPE = {"002": "regular", "005": "playin", "004": "playoffs"}
UPCOMING_COLS = ["game_id", "season", "season_type", "game_date", "home_team_id",
                 "away_team_id", "is_neutral"]  # fmt: skip


def champion_info() -> dict:
    import mlflow

    from tipoff.models.train_baselines import setup_mlflow

    setup_mlflow()
    client = mlflow.MlflowClient()
    mv = client.get_model_version_by_alias(REGISTERED_MODEL, "champion")
    run = client.get_run(mv.run_id)
    return {
        "model_version": f"game-v{mv.version}",
        "run_id": mv.run_id,
        "trained_at": datetime.fromtimestamp(run.info.start_time / 1000, tz=UTC),
        "trained_through": mv.tags.get("trained_through"),
        "model_kind": mv.tags.get("model_kind"),
    }


def scheduled_games(day: date, postseason: bool = False) -> pd.DataFrame:
    """The cdn schedule's games on ``day``: regular season, and with ``postseason`` the play-in
    and playoffs too (Phase 19). The NBA Cup final (006) never counts."""
    sched = pd.read_parquet(RAW_CDN_DIR / "schedule" / f"{CURRENT_SEASON}.parquet")
    types = {p: t for p, t in PREFIX_TO_TYPE.items() if postseason or t == "regular"}
    sched = sched[(sched["game_date"] == day) & sched["game_id"].str[:3].isin(types)]
    return sched.assign(season_type=sched["game_id"].str[:3].map(types),
                        game_date=pd.to_datetime(sched["game_date"]))  # fmt: skip


def drop_decided_series(sched: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Drop playoff games whose series is already over: an "if necessary" game (5-7) stays on the
    schedule until it's cancelled, but once a team has 4 wins over the other in this postseason
    it won't be played. ``history``: staged played games."""
    po = history[history["game_id"].str.startswith("004")]
    keep = []
    for g in sched.itertuples(index=False):
        if not g.game_id.startswith("004"):
            keep.append(True)
            continue
        teams = {g.home_team_id, g.away_team_id}
        pair = po[(po["season"] == g.season) & po["home_team_id"].isin(teams)
                  & po["away_team_id"].isin(teams)]  # fmt: skip
        winners = np.where(pair["home_win"].astype(bool), pair["home_team_id"],
                           pair["away_team_id"])  # fmt: skip
        wins = pd.Series(winners).value_counts()
        keep.append(not (len(wins) and wins.max() >= 4))
    return sched[np.array(keep, dtype=bool)] if len(sched) else sched


def load_model(model_source: str = "mlflow", engine=None):
    """The champion GameModel and its provenance, from MLflow (local) or pipeline_state (cloud)."""
    if model_source == "db":
        from tipoff.state import pull_champion

        model, info = pull_champion(engine)
        info["trained_at"] = pd.Timestamp(info["trained_at"]).to_pydatetime()
        return model, info
    return load_champion(), champion_info()


def predict_date(
    day: date,
    model_source: str = "mlflow",
    engine=None,
    injuries: pd.DataFrame | None = None,
    snapshot: str = "am",
    save: bool = True,
) -> pd.DataFrame:
    """Predictions for the games scheduled on ``day`` that haven't been played: regular season,
    play-in and playoffs (a playoff game is dropped once its series is over).
    ``save=False`` (the daily game, for a future day) writes no files, so nothing can publish them.
    ``injuries``: the staged injury report snapshots including ``day``'s
    (``ingest.injury_report.day_snapshot``); None means no report."""
    staged_games = pd.read_parquet(STAGED_DIR / "games.parquet")
    sched = drop_decided_series(scheduled_games(day, postseason=True), staged_games)
    if sched.empty:
        return pd.DataFrame()
    params = EloParams.load()
    feats = build_features(
        staged_games,
        pd.read_parquet(STAGED_DIR / "team_games.parquet"),
        pd.read_parquet(STAGED_DIR / "player_games.parquet"),
        upcoming=sched[UPCOMING_COLS],
        elo_params=params,
        injuries=injuries,
        postseason=True,
    )
    feats = GameFeatures.validate(feats, lazy=True)
    digest = features_hash(feats, params)
    rows = feats[(feats["game_date"] == pd.Timestamp(day)) & ~feats["played"]].set_index("game_id")
    if rows.empty:
        return pd.DataFrame()

    model, info = load_model(model_source, engine)
    X = rows[FEATURE_COLUMNS]
    contrib, base = model.contributions(X)
    meta = sched.set_index("game_id").loc[rows.index]
    out = pd.DataFrame({
        "game_id": rows.index,
        "season": meta["season"].to_numpy(),
        "season_type": rows["season_type"].to_numpy(),
        "game_date": day,
        "tipoff_utc": meta["tipoff_utc"].to_numpy(),
        "home_team_id": rows["home_team_id"].to_numpy(),
        "away_team_id": rows["away_team_id"].to_numpy(),
        "is_neutral": rows["is_neutral"].to_numpy(),
        "home_win_prob": model.predict_proba(X),
        "elo_home_win_prob": rows["elo_prob_home"].to_numpy(),
        "factors": [json.dumps(f) for f in top_factors(contrib, base)],
        "features_hash": digest,
        "model_version": info["model_version"],
        "mlflow_run_id": info["run_id"],
        "trained_at": info["trained_at"],
        "train_window": f"2015-16..{info['trained_through']}",
        "generated_at": datetime.now(UTC),
        "source": "live",
        "injury_snapshot": snapshot if injuries is not None else None,
    })  # fmt: skip
    if not save:
        return out
    PREDICTIONS_DIR.mkdir(parents=True, exist_ok=True)
    (PREDICTIONS_DIR / "live").mkdir(exist_ok=True)
    out.to_parquet(PREDICTIONS_DIR / "live" / f"{day.isoformat()}.parquet", index=False)
    try:
        predict_scores(rows, out, day, model_source, engine)
    except Exception:  # the win predictions are already saved; scores never block them
        log.exception("projected scores failed on %s; win predictions are unaffected", day)
        (PREDICTIONS_DIR / "scores" / f"{day.isoformat()}.parquet").unlink(missing_ok=True)
    return out


def load_score_model(model_source: str = "mlflow", engine=None):
    """The score champion ScorePair and its provenance, from MLflow or pipeline_state."""
    if model_source == "db":
        from tipoff.state import pull_score_champion

        model, info = pull_score_champion(engine)
        info["trained_at"] = pd.Timestamp(info["trained_at"]).to_pydatetime()
        return model, info
    from tipoff.models.train_score import load_score_champion

    return load_score_champion()


def postseason_scores(pred: pd.DataFrame, season_types: np.ndarray) -> pd.DataFrame:
    """The champion's projections with the postseason adjustment on play-in and playoff rows
    (rows it can't adjust, with no adjustment config, come back blank and aren't published)."""
    from tipoff.models.postseason_score import load_adjustment

    post = season_types != "regular"
    if not post.any():
        return pred
    out = pred.copy()
    try:
        adjust = load_adjustment()
    except FileNotFoundError as e:
        log.warning("no postseason score adjustment (%s); skipping postseason scores", e)
        out.loc[post, :] = np.nan
        return out
    out.loc[post] = adjust.apply(pred.loc[post])[out.columns].to_numpy()
    return out


def predict_scores(rows: pd.DataFrame, games: pd.DataFrame, day: date,
                   model_source: str = "mlflow", engine=None) -> pd.DataFrame:  # fmt: skip
    """Projected scores for the day's rows (indexed by game_id), saved to
    data/predictions/scores/{day}.parquet. Empty if there is no score champion. Play-in and playoff
    rows get the postseason adjustment (``models/postseason_score.py``); without its config they
    are left out."""
    from mlflow.exceptions import MlflowException

    from tipoff.state import StateError

    path = PREDICTIONS_DIR / "scores" / f"{day.isoformat()}.parquet"
    try:
        pair, info = load_score_model(model_source, engine)
    except (StateError, MlflowException, FileNotFoundError) as e:
        log.warning("no score champion available (%s); skipping projected scores", e)
        path.unlink(missing_ok=True)  # never publish a stale file
        return pd.DataFrame()
    pred = postseason_scores(pair.predict(rows), games["season_type"].to_numpy())
    keys = games[["game_id", "season", "season_type", "game_date", "tipoff_utc",
                  "home_team_id", "away_team_id", "is_neutral", "features_hash",
                  "generated_at", "source"]]  # fmt: skip
    out = pd.concat([keys.reset_index(drop=True), pred.reset_index(drop=True)], axis=1)
    out = out[out["margin"].notna()].assign(
        model_version=info["model_version"],
        mlflow_run_id=info["run_id"],
        trained_at=info["trained_at"],
        train_window=f"2015-16..{info['trained_through']}",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(path, index=False)
    return out
