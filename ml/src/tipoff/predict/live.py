"""The game-night job and the chart backfill for live win probability (Phase 20).

``run_live`` loops while any of today's games is on or about to start: today's scoreboard (status
and score onto ``games``), then each live game's play-by-play, its chances from the live champion,
and one ``win_probability`` row per game. Finished games get their final row (the last point is
the result) and drop out. Its only data source is cdn.nba.com's live JSON.

Every chart starts at tip-off from the **published pregame pick** (``current_game_predictions``);
a game without one is skipped. The website only reads these rows.

Since live-v2 (Phase 25) the chance also knows who's on the floor (``ingest/pbp_floor.py``), from
the same play-by-play and each player's rating before today (``ratings``, from the staged box
scores). Without ratings both fives count as even and the chart goes on.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import Engine, select, text, update

from tipoff.db import table, tables, upsert
from tipoff.ingest.cdn_box import BOX_URL
from tipoff.ingest.http import PermanentHTTPError, TransientHTTPError, get_cdn_json
from tipoff.ingest.nba_cdn import SCOREBOARD_URL, parse_scoreboard
from tipoff.ingest.pbp import PBP_URL, parse_pbp
from tipoff.ingest.pbp_floor import floor_at_plays
from tipoff.models.postseason_live_players import range_scale, shown
from tipoff.predict.live_players import inactive_players, write_lines
from tipoff.predict.live_players import lines as live_lines

log = logging.getLogger(__name__)

THIN_SECONDS = 20.0  # at most one point per 20 seconds of play unless the score or chance jumps
THIN_JUMP = 0.02


def chart(rows: pd.DataFrame, prior: float, model, home_won: bool | None = None) -> dict:
    """The ``win_probability`` values for a game from its play-by-play states (``parse_pbp``).

    Points are [elapsed seconds, home chance, home score, away score]: tip-off at the pregame pick,
    then a point whenever the score or period changes, the chance moves 2 points or 20 seconds of
    play pass. When ``home_won`` is given the game is over and the last point is the result."""
    rows = rows[(rows["elapsed"] > 0) | (rows["home_score"] + rows["away_score"] > 0)]
    probs = model.predict(rows.assign(prior=prior)) if len(rows) else np.array([])
    points = [[0.0, round(float(prior), 4), 0, 0]]
    last_t, last_p, last_s = 0.0, float(prior), (0, 0, 1)
    for r, p in zip(rows.itertuples(index=False), probs, strict=True):
        s = (int(r.home_score), int(r.away_score), int(r.period))
        if s != last_s or r.elapsed - last_t >= THIN_SECONDS or abs(p - last_p) >= THIN_JUMP:
            points.append([round(float(r.elapsed), 1), round(float(p), 4), s[0], s[1]])
            last_t, last_p, last_s = float(r.elapsed), float(p), s
    if len(rows):
        end = rows.iloc[-1]
        p_end = float(probs[-1]) if home_won is None else float(home_won)
        tail = [round(float(end.elapsed), 1), round(p_end, 4), int(end.home_score),
                int(end.away_score)]  # fmt: skip
        if points[-1][0] == tail[0] and len(points) > 1:
            points[-1] = tail
        else:
            points.append(tail)
        latest = {"period": int(end.period), "clock": float(end.clock),
                  "home_score": int(end.home_score), "away_score": int(end.away_score)}  # fmt: skip
    else:
        latest = {"period": 1, "clock": 720.0, "home_score": 0, "away_score": 0}
    return {**latest, "home_win_prob": points[-1][1], "pregame_prob": round(float(prior), 4),
            "is_final": home_won is not None, "points": points}  # fmt: skip


def _model_version_row(model, now: datetime) -> dict:
    return {"model_version": model.version, "kind": "live", "trained_at": getattr(
        model, "trained_at", now), "train_window": getattr(model, "train_window", None),
        "metrics": None, "mlflow_run_id": getattr(model, "mlflow_run_id", None)}  # fmt: skip


def write_charts(engine: Engine, charts: dict[str, dict], model, source: str,
                 now: datetime | None = None) -> int:  # fmt: skip
    """Upsert one row per game. Backfill never replaces a row written live."""
    if not charts:
        return 0
    assert source in {"live", "backfill"}
    now = now or datetime.now(UTC)
    t = tables(engine)
    wp = table(engine, "win_probability")
    upsert(engine, t["model_versions"], [_model_version_row(model, now)], ["model_version"],
           update=["trained_at", "train_window", "mlflow_run_id"])  # fmt: skip
    rows = [{"game_id": gid, "model_version": model.version, "updated_at": now,
             "source": source, **c} for gid, c in charts.items()]  # fmt: skip
    cols = ["model_version", "updated_at", "period", "clock", "home_score", "away_score",
            "home_win_prob", "pregame_prob", "is_final", "points", "source"]  # fmt: skip
    where = (lambda stmt: wp.c.source == "backfill") if source == "backfill" else None
    return upsert(engine, wp, rows, ["game_id"], update=cols, where=where)


def pregame_picks(engine: Engine, game_ids: list[str]) -> dict[str, float]:
    """The published pregame home-win chance per game (live wins over backfill)."""
    if not game_ids:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "select game_id, home_win_prob from current_game_predictions "
                "where game_id = any(:ids)"
            ),
            {"ids": list(game_ids)},
        ).all()
    return {gid: float(p) for gid, p in rows}


def _update_games(engine: Engine, board: pd.DataFrame) -> None:
    """Status and score from the scoreboard onto ``games`` (rows the schedule sync created)."""
    games = tables(engine)["games"]
    with engine.begin() as conn:
        for r in board.itertuples(index=False):
            vals = {"status": r.status, "updated_at": datetime.now(UTC)}
            if r.status in ("live", "final"):
                vals |= {
                    "home_score": None if pd.isna(r.home_score) else int(r.home_score),
                    "away_score": None if pd.isna(r.away_score) else int(r.away_score),
                }
            conn.execute(update(games).where(games.c.game_id == r.game_id).values(**vals))


SETTLE_EVERY = 6  # updates, so about 3 minutes


@dataclass
class LiveRun:
    """What a game-night run did; ``handoff`` means games were still on when time ran out."""

    loops: int = 0
    written: int = 0
    finished: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)
    handoff: bool = False
    player_lines: int = 0  # live_player_lines rows written (Phase 22)


def _final_written(engine: Engine, game_ids: list[str]) -> set[str]:
    if not game_ids:
        return set()
    wp = table(engine, "win_probability")
    with engine.connect() as conn:
        rows = conn.execute(select(wp.c.game_id).where(wp.c.game_id.in_(game_ids))
                            .where(wp.c.is_final)).all()  # fmt: skip
    return {r[0] for r in rows}


def run_live(engine: Engine, model, *, interval: float = 30.0, budget: timedelta = timedelta(
        minutes=340), lookahead: timedelta = timedelta(minutes=20),
        fetch: Callable[[str], dict] = get_cdn_json, clock: Callable[[], datetime] = lambda:
        datetime.now(UTC), sleep: Callable[[float], None] = time.sleep,
        player_model=None, ratings: Mapping[int, float] | None = None,
        settle: Callable[[], object] | None = None) -> LiveRun:  # fmt: skip
    """Loop until today's games are all final (or none is due before the budget runs out).
    With ``player_model``, games with published player projections also get their players' live
    lines (Phase 22; the play-in and playoffs since Phase 25) from the same play-by-play document;
    a failure there never stops the win probability. ``ratings``: each player's lineup rating
    before today, for who's on the floor. ``settle``: called when a game ends, and
    every ``SETTLE_EVERY`` updates after that (the daily game's results); a failure there never
    stops the charts."""
    run = LiveRun()
    start = clock()
    deadline = start + budget
    seen: dict[str, int] = {}  # game -> last play written
    inactive: dict[str, set[int]] = {}  # game -> players not dressed, read once after tip-off
    # What was published before tip-off can't change once a game is on: read it once per game.
    picks: dict[str, float] = {}
    projections: dict[str, pd.DataFrame] = {}
    done: set[str] = set()  # games whose final chart is stored
    settled: set[str] = set()  # the finished games when ``settle`` last ran
    while True:
        try:
            board = parse_scoreboard(fetch(SCOREBOARD_URL))
        except TransientHTTPError as e:  # a bad moment: wait and try again
            log.warning("scoreboard: %s", e)
            if clock() + timedelta(seconds=interval) >= deadline:
                run.handoff = True
                return run
            sleep(interval)
            continue
        board = board[board["game_id"].str[:3].isin(("002", "004", "005"))]
        if not board.empty:
            _update_games(engine, board)
        ended = set(board.loc[board["status"] == "final", "game_id"])
        # When another game ends, and every few minutes for a box score that wasn't final yet.
        if settle is not None and ended and (ended != settled or run.loops % SETTLE_EVERY == 0):
            try:
                settle()
                settled = ended
            except Exception:
                log.exception("settling the daily game")
        done |= _final_written(engine, sorted(ended - done))
        todo = board[(board["status"] == "live")
                     | ((board["status"] == "final") & ~board["game_id"].isin(done))]  # fmt: skip
        picks |= pregame_picks(engine, [g for g in todo["game_id"] if g not in picks])
        if player_model is not None:
            projections |= _projections(engine, todo[~todo["game_id"].isin(projections)])
        charts, player_lines = {}, {}
        for g in todo.itertuples(index=False):
            if g.game_id not in picks:
                run.skipped.add(g.game_id)
                continue
            try:
                doc = fetch(PBP_URL.format(game_id=g.game_id))
            except (PermanentHTTPError, TransientHTTPError):  # not up yet, or a bad moment
                continue
            rows = parse_pbp(doc, int(g.home_team_id), int(g.away_team_id))
            final = g.status == "final"
            if not final and len(rows) and seen.get(g.game_id) == int(rows["order"].iloc[-1]):
                continue  # nothing new
            if ratings:
                rows = _with_floor(rows, doc, g, ratings)
            home_won = None
            if final:
                home_won = int(g.home_score) > int(g.away_score)
                run.finished.add(g.game_id)
            charts[g.game_id] = chart(rows, picks[g.game_id], model, home_won)
            if g.game_id in projections:
                if g.game_id not in inactive:
                    scratched = _inactive(fetch, g.game_id)
                    if scratched is not None:
                        inactive[g.game_id] = scratched
                try:
                    player_lines[g.game_id] = live_lines(
                        doc,
                        projections[g.game_id],
                        int(g.home_team_id),
                        player_model,
                        final,
                        inactive.get(g.game_id),
                        None if g.game_id.startswith("002") else range_scale(),
                    )
                except Exception:
                    log.exception("player lines for %s", g.game_id)
            if len(rows):
                seen[g.game_id] = int(rows["order"].iloc[-1])
        run.written += write_charts(engine, charts, model, "live", clock())
        if player_lines:
            try:
                run.player_lines += write_lines(engine, player_lines, player_model, clock())
            except Exception:
                log.exception("writing player lines")
        run.loops += 1

        now = clock()
        live = board[board["status"] == "live"]
        upcoming = board[(board["status"] == "scheduled") & board["tipoff_utc"].notna()]
        soon = upcoming[upcoming["tipoff_utc"] <= now + lookahead]
        if live.empty and soon.empty:
            if upcoming.empty:
                return run  # all of today's games are over
            wait = (upcoming["tipoff_utc"].min() - lookahead - now).total_seconds()
            if now + timedelta(seconds=wait) >= deadline:
                return run  # a later scheduled run starts it
            sleep(max(wait, interval))
            continue
        if now + timedelta(seconds=interval) >= deadline:
            run.handoff = True
            return run
        sleep(interval)


def _with_floor(rows: pd.DataFrame, doc: dict, game, ratings: Mapping[int, float]) -> pd.DataFrame:
    """The states with ``floor``; as they are (even fives) if the lineups can't be read."""
    try:
        floor = floor_at_plays(doc, int(game.home_team_id), int(game.away_team_id), ratings)
        return rows.merge(floor, on="order", how="left").fillna({"floor": 0.0})
    except Exception:
        log.exception("who's on the floor in %s", game.game_id)
        return rows


def _inactive(fetch: Callable[[str], dict], game_id: str) -> set[int] | None:
    """Who isn't dressed, from the game's box score. None (try again with the next update) when it
    isn't up yet or can't be read: the lines are written either way."""
    try:
        return inactive_players(fetch(BOX_URL.format(game_id=game_id)))
    except (PermanentHTTPError, TransientHTTPError):
        return None
    except Exception:
        log.exception("inactive players for %s", game_id)
        return None


def _projections(engine: Engine, todo: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Published player projections for today's games still to be written (play-in and playoff
    games only if the lines passed their check on past postseasons)."""
    from tipoff.predict.live_players import published_projections

    prefixes = ("002", "004", "005") if shown() else ("002",)
    ids = todo.loc[todo["game_id"].str[:3].isin(prefixes), "game_id"].tolist()
    try:
        return published_projections(engine, ids)
    except Exception:
        log.exception("reading player projections")
        return {}


def backfill_charts(pbp_rows: pd.DataFrame, picks: dict[str, float], results: dict[str, bool],
                    model) -> dict[str, dict]:  # fmt: skip
    """Charts for finished games from staged play-by-play (``ingest/pbp.load_pbp``, with who's on
    the floor from ``ingest/pbp_floor.add_floor``)."""
    out = {}
    for gid, rows in pbp_rows.sort_values(["game_id", "order"]).groupby("game_id", sort=False):
        if gid in picks and gid in results:
            out[gid] = chart(rows, picks[gid], model, results[gid])
    return out
