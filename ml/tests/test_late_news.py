"""The late-news job (predict/late_news.py): follow the injury report until tip-off."""

import inspect
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from tipoff.features.injury import listed_players
from tipoff.predict import late_news
from tipoff.predict.late_news import game_lists, watch

START = datetime(2026, 12, 23, 23, 0, tzinfo=UTC)
EARLY, LATE = "0022600430", "0022600431"


def _rows(game: str, *players: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame([{"game_id": game, "team_id": 1610612738, "player_name": p, "status": s}
                         for p, s in players],
                        columns=["game_id", "team_id", "player_name", "status"])  # fmt: skip


class Night:
    """Two games, a report that changes at given times, and a record of what was published."""

    def __init__(self, tips: dict[str, timedelta], reports: list[tuple[timedelta, pd.DataFrame]]):
        self.t = START
        self.tips = {g: START + d for g, d in tips.items()}
        self.reports = [(START + d, r) for d, r in reports]
        self.stored = dict.fromkeys(tips, 0.6)
        self.model = {}
        self.predictions = 0
        self.published: list[tuple[datetime, set[str]]] = []

    def clock(self):
        return self.t

    def sleep(self, seconds):
        self.t += timedelta(seconds=seconds)

    def upcoming(self, now):
        rows = [(g, t, self.stored[g]) for g, t in self.tips.items() if t > now]
        df = pd.DataFrame(rows, columns=["game_id", "tipoff_utc", "home_win_prob"])
        return df.assign(tipoff_utc=pd.to_datetime(df["tipoff_utc"], utc=True))

    def report(self, now):
        rows = [r for t, r in self.reports if t <= now][-1]
        return rows, rows

    def predict(self, injuries):
        """A player out costs his team 10 points of win chance."""
        self.predictions += 1
        self.model = {g: 0.6 - 0.1 * ((injuries["game_id"] == g)
                                      & (injuries["status"] == "Out")).sum()
                      for g in self.tips}  # fmt: skip
        return self.model

    def publish(self, games):
        assert all(self.tips[g] > self.t for g in games), "published after tip-off"
        self.published.append((self.t, set(games)))
        self.stored |= {g: self.model[g] for g in games}

    def run(self, **kwargs):
        return watch(self.upcoming, self.report, self.predict, self.publish, clock=self.clock,
                     sleep=self.sleep, **kwargs)  # fmt: skip


def test_a_late_scratch_updates_only_its_game_and_the_run_ends_at_the_last_tip():
    before = pd.concat([_rows(EARLY, ("A", "Questionable")), _rows(LATE, ("B", "Probable"))])
    after = pd.concat([_rows(EARLY, ("A", "Questionable")), _rows(LATE, ("B", "Out"))])
    night = Night({EARLY: timedelta(hours=1), LATE: timedelta(hours=1, minutes=30)},
                  [(timedelta(0), before), (timedelta(minutes=40), after)])  # fmt: skip
    run = night.run()
    assert [g for _, g in night.published] == [{EARLY, LATE}, {LATE}]
    assert night.published[1][0] == START + timedelta(minutes=40)
    assert night.stored[LATE] == pytest.approx(0.5) and night.stored[EARLY] == 0.6
    assert night.predictions == 2  # nothing is rebuilt while the lists hold still
    assert not run.handoff and run.updates == 2 and night.t >= night.tips[LATE]


def test_a_change_to_another_day_or_an_unlisted_game_changes_nothing():
    listed = _rows(EARLY, ("A", "Out"))
    other = pd.concat([listed, _rows("0022600499", ("Z", "Out"))])
    night = Night({EARLY: timedelta(hours=1), LATE: timedelta(hours=1)},
                  [(timedelta(0), listed), (timedelta(minutes=20), other)])  # fmt: skip
    night.run()
    assert [g for _, g in night.published] == [{EARLY}]  # LATE isn't on the report: left alone


def test_an_older_update_written_over_ours_is_put_back():
    rows = _rows(EARLY, ("A", "Out"))
    night = Night({EARLY: timedelta(minutes=30)}, [(timedelta(0), rows)])
    real_sleep = night.sleep

    def sleep(seconds):
        real_sleep(seconds)
        if len(night.published) == 1:
            night.stored[EARLY] = 0.6  # the evening refresh, with its 17:45 report

    night.sleep = sleep
    night.run()
    assert len(night.published) == 2 and night.stored[EARLY] == pytest.approx(0.5)
    assert night.predictions == 1


def test_waits_for_games_hours_away_and_leaves_ones_past_its_time_limit():
    rows = _rows(LATE, ("B", "Out"))
    near = Night({LATE: timedelta(hours=4)}, [(timedelta(0), rows)])
    assert near.run().updates == 1
    assert near.published[0][0] == START + timedelta(hours=2)
    far = Night({LATE: timedelta(hours=9)}, [(timedelta(0), rows)])
    run = far.run()
    assert run.polls == 0 and not run.handoff and far.t == START


def test_hands_off_when_time_runs_out_before_a_due_game():
    night = Night({LATE: timedelta(hours=2)}, [(timedelta(0), _rows(LATE, ("B", "Out")))])
    assert night.run(budget=timedelta(hours=1)).handoff


def test_a_failed_poll_is_tried_again():
    night = Night({EARLY: timedelta(minutes=30)}, [(timedelta(0), _rows(EARLY, ("A", "Out")))])
    real, calls = night.predict, []

    def flaky(injuries):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("no luck")
        return real(injuries)

    night.predict = flaky
    night.run()
    assert len(calls) == 2 and night.stored[EARLY] == pytest.approx(0.5)


def test_unfiled_teams_count_as_a_line_and_unmatched_games_are_dropped():
    rows = pd.concat([
        pd.DataFrame([{"game_id": EARLY, "team_id": 1, "player_name": None,
                       "status": "Not Submitted"}]),
        pd.DataFrame([{"game_id": None, "team_id": 2, "player_name": "X", "status": "Out"}]),
    ])  # fmt: skip
    assert game_lists(rows) == {EARLY: frozenset({("team 1", "Not Submitted")})}


def test_a_rows_own_chance_of_playing_wins_over_the_status_table():
    inj = pd.DataFrame({
        "game_date": pd.Timestamp("2026-12-23"), "team_id": 1, "player_id": [1, 2],
        "status": ["Available", "Available"], "play_prob": [0.95, None],
    })  # fmt: skip
    assert listed_players(inj, {"Available": 0.74})["p"].tolist() == [0.95, 0.74]


def test_the_current_report_carries_the_late_odds_for_today_only(monkeypatch, tmp_path):
    day = pd.Timestamp("2026-12-23")
    row = {"game_id": EARLY, "team_id": 1, "player_id": 7, "player_name": "A"}
    today = pd.DataFrame([{**row, "game_date": day, "status": "Available"}])
    hist = pd.DataFrame([{**row, "game_date": day - pd.Timedelta(days=2), "status": "Out"},
                         {**row, "game_date": day, "status": "Questionable"}])  # fmt: skip
    pd.DataFrame(columns=["player_id", "player_name", "team_id", "game_date"]).to_parquet(
        tmp_path / "player_games.parquet"
    )
    seen = {}

    def snapshot(store, d, which, games, player_games, *, now, cutoff):
        seen["cutoff"] = cutoff
        return today

    monkeypatch.setattr(late_news, "snapshot", snapshot)
    monkeypatch.setattr(late_news, "known_games", lambda staged: None)
    monkeypatch.setattr(late_news, "load_staged", lambda staged, which: hist)
    rows, injuries = late_news.current_report(tmp_path, day.date(), START, store=None)
    assert seen["cutoff"] == datetime(2026, 12, 23, 18, 0)  # 23:00 UTC as ET wall clock
    assert rows["play_prob"].iloc[0] > 0.9
    # Today's 17:45 rows give way to the current ones; earlier days keep the usual odds.
    assert injuries["status"].tolist() == ["Out", "Available"]
    assert injuries["play_prob"].isna().tolist() == [True, False]


def test_never_touches_stats_nba():
    src = inspect.getsource(late_news)
    assert "nba_stats" not in src and "stats.nba.com" not in src.replace("never stats.nba.com", "")


def test_quiet_looks_leave_the_database_alone_so_it_can_sleep():
    night = Night({EARLY: timedelta(hours=2)},
                  [(timedelta(0), _rows(EARLY, ("X", "Questionable"))),
                   (timedelta(minutes=47), _rows(EARLY, ("X", "Out")))])  # fmt: skip
    reads: list[timedelta] = []
    inner = night.upcoming

    def upcoming(now):
        reads.append(now - START)
        return inner(now)

    night.upcoming = upcoming
    run = night.run()
    assert run.polls >= 23 and run.updates == 2
    # The start, every 30 minutes, and before predicting with the new report: not 20 times.
    early = [r for r in reads if r < timedelta(minutes=100)]
    assert len(early) <= 5 and timedelta(minutes=50) in reads
    # Close to tip-off the game-night job is on, and every look checks the picks again.
    assert sum(r >= timedelta(minutes=100) for r in reads) >= 4
