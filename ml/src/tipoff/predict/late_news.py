"""Late injury news: follow the official injury report until tip-off and update the picks.

The daily job uses the reports of 09:00 ET and 17:45 ET. Teams keep updating theirs until tip-off
(every "Questionable" is settled at some point), so ``watch`` polls the report while any of today's
games is near its tip-off, and when a game's list changes, predicts again and re-publishes that
game: win chance, projected score, player lines.

Rules:
- Only games that haven't tipped off, and only ones that already have a live pick (the daily job
  owns the first publish). The publish guards check the tip-off again in the database.
- A game the current report doesn't list is left alone: no list isn't the same as nobody hurt.
- A status counts for what it's worth this close to tip-off (``injury_late_play_probs.json``):
  "Available" means cleared to play, where at 09:00 it covers many fringe players.
- Nothing is staged or pushed: the 09:00 and 17:45 snapshots stay the history that training reads.
- If something else overwrote a pick with older news (the evening refresh running late), the next
  poll puts this job's back.

Source: the report PDFs only (``ingest/injury_report.py``), never stats.nba.com.
"""

from __future__ import annotations

import logging
import time as _time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from tipoff.features.injury import LATE_PLAY_PROBS_PATH, load_play_probs
from tipoff.ingest.injury_report import ET, ReportStore, known_games, load_staged, snapshot

log = logging.getLogger(__name__)

INTERVAL = timedelta(minutes=5)
LOOKAHEAD = timedelta(hours=2)
# The database sleeps after 5 idle minutes, and on Neon's free plan its awake hours are limited.
# So while the report doesn't change, the games are read again only this often ...
READ_EVERY = timedelta(minutes=30)
# ... or at every look this close to a tip-off, when the game-night job keeps it awake anyway.
READ_NEAR = timedelta(minutes=20)

# game_id -> its (player, status) lines on a report
Lists = dict[str, frozenset[tuple[str, str]]]


@dataclass
class WatchRun:
    """What a run did; ``handoff`` means games were still to come when time ran out."""

    polls: int = 0
    updates: int = 0
    games: set[str] = field(default_factory=set)
    handoff: bool = False


def current_report(
    staged_dir: Path, day: date, now: datetime, store: ReportStore
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(``day``'s rows on the report current at ``now``, those rows after the staged evening
    history). The first is empty when no report lists ``day``'s games."""
    cols = ["player_id", "player_name", "team_id", "game_date"]
    player_games = pd.read_parquet(staged_dir / "player_games.parquet", columns=cols)
    cutoff = now.astimezone(ET).replace(tzinfo=None)
    rows = snapshot(store, day, "pm", known_games(staged_dir), player_games, now=now,
                    cutoff=cutoff)  # fmt: skip
    rows = rows.assign(play_prob=rows["status"].map(load_play_probs(LATE_PLAY_PROBS_PATH)))
    hist = load_staged(staged_dir, "pm")
    if hist is None or hist.empty:
        return rows, rows
    hist = hist[pd.to_datetime(hist["game_date"]) != pd.Timestamp(day)]
    return rows, pd.concat([hist, rows], ignore_index=True) if len(rows) else hist


def game_lists(rows: pd.DataFrame) -> Lists:
    """Each listed game's players and statuses (a team that hasn't filed counts as a line)."""
    rows = rows[rows["game_id"].notna()]
    out: Lists = {}
    for game_id, g in rows.groupby("game_id"):
        who = g["player_name"].where(g["player_name"].notna(), "team " + g["team_id"].astype(str))
        out[str(game_id)] = frozenset(zip(who.astype(str), g["status"].astype(str), strict=True))
    return out


def upcoming_picks(engine: Engine, day: date, now: datetime) -> pd.DataFrame:
    """``day``'s games that haven't tipped off and have a live pick: game_id, tipoff_utc,
    home_win_prob."""
    q = text(
        "select g.game_id, g.tipoff_utc, p.home_win_prob from games g "
        "join current_game_predictions p using (game_id) "
        "where g.game_date = :day and g.status = 'scheduled' and p.source = 'live' "
        "and g.tipoff_utc > :now order by g.tipoff_utc"
    )
    with engine.connect() as conn:
        rows = conn.execute(q, {"day": day, "now": now}).all()
    df = pd.DataFrame(rows, columns=["game_id", "tipoff_utc", "home_win_prob"])
    return df.assign(tipoff_utc=pd.to_datetime(df["tipoff_utc"], utc=True))


def _news(before: frozenset | None, now: frozenset) -> str:
    """What changed on a game's list, for the log."""
    if before is None:
        return "first look"
    off = {who for who, _ in before} - {who for who, _ in now}
    lines = [f"{who} {status}" for who, status in sorted(now - before)]
    return "; ".join(lines + [f"{who} off the list" for who in sorted(off)]) or "put back"


def watch(
    upcoming: Callable[[datetime], pd.DataFrame],
    report: Callable[[datetime], tuple[pd.DataFrame, pd.DataFrame]],
    predict: Callable[[pd.DataFrame], dict[str, float]],
    publish: Callable[[set[str]], None],
    *,
    budget: timedelta = timedelta(minutes=340),
    interval: timedelta = INTERVAL,
    lookahead: timedelta = LOOKAHEAD,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = _time.sleep,
) -> WatchRun:
    """Loop until today's last game has tipped off (or none is due before the budget runs out).

    ``upcoming(now)`` is ``upcoming_picks``; ``report(now)`` is ``current_report``;
    ``predict(injuries)`` predicts the day and returns each game's home win chance; ``publish``
    writes the given games from the latest prediction. A failed poll is logged and tried again.
    ``upcoming`` is the only database read on a quiet poll, so it's made sparingly (``READ_EVERY``,
    ``READ_NEAR``), and always before predicting again."""
    run = WatchRun()
    deadline = clock() + budget
    used: Lists = {}  # the lists behind the latest published update
    mine: dict[str, float] = {}  # this job's latest chance for each game it published
    known: pd.DataFrame | None = None  # the games as last read, and when that was
    read_at = clock()

    def read(now: datetime, again: bool = False) -> pd.DataFrame:
        nonlocal known, read_at
        if known is not None and not again and now - read_at < READ_EVERY:
            left = known[known["tipoff_utc"] > now]
            if len(left) and left["tipoff_utc"].min() > now + READ_NEAR:
                return left
        known, read_at = upcoming(now), now
        return known

    while True:
        now = clock()
        try:
            games = read(now)
        except SQLAlchemyError:  # a bad moment for the database
            log.exception("late news: couldn't read today's games; trying again")
            if clock() + interval >= deadline:
                run.handoff = True
                return run
            sleep(interval.total_seconds())
            continue
        if games.empty:
            return run
        due = games[games["tipoff_utc"] <= now + lookahead]
        if due.empty:
            wait = (games["tipoff_utc"].min() - lookahead - now).total_seconds()
            if now + timedelta(seconds=wait) >= deadline:
                return run  # a later scheduled run takes it
            sleep(max(wait, 1.0))
            continue
        try:
            rows, injuries = report(now)
            lists = {g: v for g, v in game_lists(rows).items() if g in set(due["game_id"])}
            changed = {g for g, v in lists.items() if used.get(g) != v}
            if changed and read_at != now:
                games = read(now, again=True)
                due = games[games["tipoff_utc"] <= now + lookahead]
                changed &= set(due["game_id"])
            stored = dict(zip(due["game_id"], due["home_win_prob"], strict=True))
            undone = {g for g, p in stored.items() if g in mine and abs(p - mine[g]) > 1e-6}
            probs = predict(injuries) if changed else mine
            todo = {g for g in changed | undone if g in probs}
            if todo:
                publish(todo)
                for g in sorted(todo):
                    news = _news(used.get(g), lists.get(g, frozenset()))
                    log.warning("%s: P(home) %.3f -> %.3f (%s)", g, stored[g], probs[g], news)
                mine |= {g: probs[g] for g in todo}
                known = known.assign(home_win_prob=known["game_id"].map(mine)
                                     .fillna(known["home_win_prob"]))  # fmt: skip
                run.updates += 1
                run.games |= todo
            used |= {g: lists[g] for g in changed}
        except Exception:
            log.exception("late news: this poll failed; trying again")
        run.polls += 1
        if clock() + interval >= deadline:
            run.handoff = True
            return run
        sleep(interval.total_seconds())
