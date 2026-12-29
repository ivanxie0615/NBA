"""Write projected scores to Postgres (``score_predictions``), with the same integrity rules as the
win predictions (publish/publish.py):

- Live rows are only written before tip-off: started games are skipped here, and the upsert carries
  ``WHERE games.tipoff_utc > now()`` so a started game's stored score can never be replaced.
- Backfilled rows (``source='backfill'``, model version ``score-vN-wf``) never replace live rows.

The games rows themselves come from ``publish.publish`` (run first) or the schedule sync.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pandas as pd
from sqlalchemy import Engine, exists, func, select

from tipoff.db import table, tables, upsert
from tipoff.publish.publish import _game_stub, _model_version_row

log = logging.getLogger(__name__)

VALUE_COLUMNS = ["margin", "total", "home_pts", "away_pts", "margin_lo", "margin_hi",
                 "total_lo", "total_hi", "elo_margin", "level_total"]  # fmt: skip


@dataclass
class ScorePublishResult:
    written: int = 0
    skipped_started: list[str] = field(default_factory=list)


def _num(v) -> float | None:
    return None if v is None or pd.isna(v) else float(v)


def publish_scores(engine: Engine, scores: pd.DataFrame,
                   now: datetime | None = None) -> ScorePublishResult:  # fmt: skip
    result = ScorePublishResult()
    if scores.empty:
        return result
    now = now or datetime.now(UTC)
    t = tables(engine)
    sp = table(engine, "score_predictions")
    source = scores["source"].iloc[0]
    assert set(scores["source"]) == {source} and source in {"live", "backfill"}

    upsert(engine, t["model_versions"], [_model_version_row(scores, kind="score")],
           ["model_version"], update=["trained_at", "train_window", "mlflow_run_id"])  # fmt: skip
    # Games rows normally exist already; a stub keeps the foreign key safe if they don't.
    upsert(engine, t["games"], [_game_stub(r) for r in scores.itertuples(index=False)], ["game_id"])

    games = t["games"]
    if source == "live":
        with engine.connect() as conn:
            stored = dict(conn.execute(
                select(games.c.game_id, games.c.tipoff_utc)
                .where(games.c.game_id.in_(scores["game_id"].tolist()))
            ).all())  # fmt: skip
        keep = []
        for r in scores.itertuples(index=False):
            tip = stored.get(r.game_id) or (None if pd.isna(r.tipoff_utc) else r.tipoff_utc)
            if tip is None or pd.Timestamp(tip) <= pd.Timestamp(now):
                result.skipped_started.append(r.game_id)
            else:
                keep.append(r)
        if result.skipped_started:
            log.warning("not publishing scores for started games: %s", result.skipped_started)
        scores = pd.DataFrame(keep, columns=scores.columns)
    else:
        assert (pd.to_datetime(scores["data_cutoff"]) < pd.to_datetime(scores["game_date"])).all()

    rows = [
        {
            "game_id": r["game_id"],
            "model_version": r["model_version"],
            "generated_at": pd.Timestamp(r["generated_at"]).to_pydatetime(),
            **{c: _num(r.get(c)) for c in VALUE_COLUMNS},
            "features_hash": r["features_hash"],
            "is_pregame": True,
            "source": source,
        }
        for r in scores.to_dict(orient="records")
    ]

    def still_pregame(stmt):
        if source == "backfill":
            return sp.c.source == "backfill"  # never touch a live row
        return exists().where((games.c.game_id == stmt.excluded.game_id)
                              & (games.c.tipoff_utc > func.now()))  # fmt: skip

    update = ["generated_at", *VALUE_COLUMNS, "features_hash", "is_pregame", "source"]
    result.written = upsert(engine, sp, rows, ["game_id", "model_version"], update=update,
                            where=still_pregame)  # fmt: skip
    return result
