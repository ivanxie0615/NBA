"""Live win probability in Postgres (predict/live.py): the chart, the game-night loop and the
backfill rule, against the real migrations. Skipped without the local test database."""

from datetime import timedelta

import numpy as np
import pandas as pd
from sqlalchemy import text

from test_db import BOS, NOW, NYK, _pred, engine  # noqa: F401  (the fixture)
from tipoff.ingest.nba_cdn import SCOREBOARD_URL
from tipoff.predict.live import chart, run_live, write_charts
from tipoff.publish.publish import publish


class Margin:
    """A stand-in live model: the chance follows the margin."""

    version = "live-test"

    def predict(self, state):
        m = (state["home_score"] - state["away_score"]).to_numpy(dtype=float)
        return 1 / (1 + np.exp(-0.2 * m))


def _rows(scores, elapsed=None, period=None):
    n = len(scores)
    elapsed = elapsed if elapsed is not None else np.linspace(0, 2880, n)
    return pd.DataFrame({
        "game_id": "0022600101", "order": np.arange(n) * 10,
        "period": period if period is not None else np.minimum(elapsed // 720 + 1, 4),
        "clock": 0.0, "seconds_left": 2880 - np.asarray(elapsed), "elapsed": elapsed,
        "home_score": [s[0] for s in scores], "away_score": [s[1] for s in scores],
        "possession": 0, "action_type": "2pt",
    })  # fmt: skip


def test_chart_starts_at_the_pick_and_ends_at_the_result():
    rows = _rows([(0, 0), (2, 0), (2, 0), (2, 3), (100, 98)])
    c = chart(rows, 0.62, Margin(), home_won=True)
    assert c["points"][0] == [0.0, 0.62, 0, 0]
    assert c["points"][-1][1:] == [1.0, 100, 98]
    assert c["is_final"] and c["home_win_prob"] == 1.0 and c["pregame_prob"] == 0.62
    scores = [p[2:] for p in c["points"]]
    assert scores[0] == [0, 0] and scores[-1] == [100, 98] and [2, 3] in scores
    live = chart(rows.iloc[:4], 0.62, Margin())
    assert not live["is_final"] and live["home_win_prob"] < 0.5  # down 2-3


def test_chart_thins_quiet_stretches():
    # 200 plays in the first quarter, one per 3 seconds, the score never moving.
    rows = _rows([(0, 0)] * 200, elapsed=np.arange(200) * 3.0 + 3, period=np.ones(200))
    c = chart(rows, 0.5, Margin())
    gaps = np.diff([p[0] for p in c["points"]])
    assert len(c["points"]) < 40 and gaps[:-1].min() >= 20


def _board(games):
    return {"scoreboard": {"gameDate": str(NOW.date()), "games": [
        {"gameId": gid, "gameStatus": status, "gameStatusText": "", "period": 2,
         "gameTimeUTC": tip.isoformat().replace("+00:00", "Z"),
         "homeTeam": {"teamId": BOS, "score": h}, "awayTeam": {"teamId": NYK, "score": a}}
        for gid, status, tip, h, a in games]}}  # fmt: skip


def _pbp(gid, scores):
    acts = [{"orderNumber": (i + 1) * 10, "period": 1, "clock": f"PT{11 - i}M00.00S",
             "scoreHome": str(h), "scoreAway": str(a), "possession": BOS, "actionType": "2pt"}
            for i, (h, a) in enumerate(scores)]  # fmt: skip
    return {"game": {"gameId": gid, "actions": acts}}


def _published(engine, ids, prob=0.6):  # noqa: F811
    """Picks published before tip-off, then the games tip off."""
    later = NOW + timedelta(hours=3)
    publish(engine, pd.DataFrame([_pred(g, later, prob=prob) for g in ids]))
    with engine.begin() as conn:
        conn.execute(
            text(
                "update games set tipoff_utc = now() - interval '30 minutes' "
                "where game_id = any(:ids)"
            ),
            {"ids": ids},
        )


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


def test_game_night_loop_writes_live_then_final_and_exits(engine):  # noqa: F811
    tip = NOW - timedelta(minutes=30)
    _published(engine, ["0022600101", "0022600102"], prob=0.6)
    with engine.begin() as conn:  # no pick for game 102: it's skipped
        conn.execute(text("delete from game_predictions where game_id = '0022600102'"))
    boards = iter(
        [
            _board([("0022600101", 2, tip, 4, 2), ("0022600102", 2, tip, 0, 0)]),
            _board([("0022600101", 3, tip, 110, 104), ("0022600102", 3, tip, 90, 99)]),
            _board([("0022600101", 3, tip, 110, 104), ("0022600102", 3, tip, 90, 99)]),
        ]
    )
    docs = {"0022600101": [_pbp("0022600101", [(2, 0), (4, 2)]),
                           _pbp("0022600101", [(2, 0), (4, 2), (110, 104)])]}  # fmt: skip
    seen = []

    def fetch(url):
        seen.append(url)
        if url == SCOREBOARD_URL:
            return next(boards)
        gid = url.rsplit("_", 1)[1][:10]
        return docs[gid].pop(0)

    clock = Clock()
    run = run_live(engine, Margin(), fetch=fetch, clock=clock, sleep=clock.sleep)
    assert run.loops == 2 and run.finished == {"0022600101"} and "0022600102" in run.skipped
    assert not run.handoff
    assert "stats.nba.com" not in " ".join(seen)
    with engine.connect() as conn:
        row = conn.execute(text("select * from win_probability")).mappings().one()
        status = conn.execute(text("select status, home_score from games "
                                   "where game_id = '0022600101'")).one()  # fmt: skip
    assert row["game_id"] == "0022600101" and row["is_final"] and row["home_win_prob"] == 1.0
    assert row["points"][0] == [0.0, 0.6, 0, 0] and row["source"] == "live"
    assert tuple(status) == ("final", 110)


def test_loop_hands_off_when_time_runs_out(engine):  # noqa: F811
    tip = NOW - timedelta(minutes=30)
    _published(engine, ["0022600103"])

    def fetch(url):
        if url == SCOREBOARD_URL:
            return _board([("0022600103", 2, tip, 4, 2)])
        return _pbp("0022600103", [(2, 0), (4, 2)])

    clock = Clock()
    run = run_live(engine, Margin(), fetch=fetch, clock=clock, sleep=clock.sleep,
                   budget=timedelta(minutes=5))  # fmt: skip
    assert run.handoff and run.loops >= 9


def test_loop_waits_for_a_later_tip_or_leaves_it_to_a_later_run(engine):  # noqa: F811
    later = NOW + timedelta(hours=2)

    def fetch(url):
        return _board([("0022600104", 1, later, None, None)])

    clock = Clock()
    run = run_live(engine, Margin(), fetch=fetch, clock=clock, sleep=clock.sleep,
                   budget=timedelta(hours=1))  # fmt: skip
    assert run.loops == 1 and not run.handoff  # tip is after the budget: exit at once
    assert clock() == NOW


def test_backfill_never_replaces_a_live_row(engine):  # noqa: F811
    _published(engine, ["0022600105"])
    rows = _rows([(0, 0), (100, 98)])
    write_charts(engine, {"0022600105": chart(rows, 0.6, Margin(), True)}, Margin(), "live")
    write_charts(engine, {"0022600105": chart(rows, 0.3, Margin(), True)}, Margin(), "backfill")
    with engine.connect() as conn:
        src, pre = conn.execute(text("select source, pregame_prob from win_probability")).one()
    assert (src, pre) == ("live", 0.6)


def test_the_daily_game_settles_when_a_game_ends_not_on_every_update(engine):  # noqa: F811
    tip = NOW - timedelta(minutes=30)
    _published(engine, ["0022600101", "0022600102"])
    on, over = ("0022600102", 2, tip, 0, 0), ("0022600101", 3, tip, 9, 8)
    boards = iter([_board([("0022600101", 2, tip, 4, 2), on])] + [_board([over, on])] * 9)
    clock, calls = Clock(), []

    def fetch(url):
        if url == SCOREBOARD_URL:
            return next(boards)
        return _pbp(url.rsplit("_", 1)[1][:10], [(2, 0), (9, 8)])

    run = run_live(engine, Margin(), fetch=fetch, clock=clock, sleep=clock.sleep,
                   budget=timedelta(seconds=300),
                   settle=lambda: calls.append((clock() - NOW).total_seconds()))  # fmt: skip
    assert run.loops == 10
    assert calls == [30, 180]  # once at the end of the game, then 6 updates into the run
