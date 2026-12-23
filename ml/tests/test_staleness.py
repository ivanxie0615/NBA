"""`tipoff backfill` refuses to publish from local data that misses finished games."""

import pandas as pd
import pytest
from typer.testing import CliRunner

from tipoff import db
from tipoff.cli import BackfillWhat, app
from tipoff.config import CURRENT_SEASON
from tipoff.ingest import nba_cdn, staleness

runner = CliRunner()
DAYS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-03"]
IDS = ["0022600001", "0022600002", "0022600003", "0022600004"]


def _games(n: int) -> pd.DataFrame:
    return pd.DataFrame({"game_id": IDS[:n], "game_date": pd.to_datetime(DAYS[:n])})


def _schedule() -> pd.DataFrame:
    extra = pd.DataFrame({
        # Tonight's game, and the NBA Cup final, which is never staged.
        "game_id": ["0022600005", "0062600001"], "game_date": pd.to_datetime(["2026-12-04"] * 2),
        "status": ["scheduled", "final"],
    })  # fmt: skip
    return pd.concat([_games(4).assign(status="final"), extra], ignore_index=True)


def _source(n: int, **kw) -> staleness.Source:
    return staleness.Source("games", "tipoff ingest", lambda: _games(n), **kw)


def _reads(monkeypatch, *sources):
    monkeypatch.setattr(staleness, "READS", {w.value: sources for w in BackfillWhat})


def test_complete_data_is_fresh(monkeypatch):
    _reads(monkeypatch, _source(4))
    assert staleness.stale_sources("odds", _schedule()) == []


def test_missing_finished_games_are_named_with_the_fix(monkeypatch):
    _reads(monkeypatch, _source(1), staleness.Source("play-by-play", "x", lambda: _games(0)))
    stale = staleness.stale_sources("odds", _schedule())
    assert [len(m) for _, m in stale] == [3, 4]
    text = staleness.describe(stale)
    assert "games: missing 3 finished games since 2026-12-02" in text
    assert "`tipoff ingest`, then `x`" in text


def test_tail_only_forgives_old_holes_but_not_a_half_read_night(monkeypatch):
    def source(rows):
        return staleness.Source("pbp", "x", lambda: _games(4).iloc[rows], tail_only=True)

    _reads(monkeypatch, source([0, 2, 3]))  # an old hole
    assert staleness.stale_sources("live", _schedule()) == []
    _reads(monkeypatch, source([0, 1, 2]))  # one of the newest night's two games
    assert [m["game_id"].tolist() for _, m in staleness.stale_sources("live", _schedule())] == [
        ["0022600004"]
    ]


def test_every_backfill_is_covered():
    assert set(staleness.READS) == {w.value for w in BackfillWhat}


@pytest.fixture
def no_db(monkeypatch):
    def reached(target):
        raise RuntimeError("reached the database")

    monkeypatch.setattr(db, "get_engine", reached)


@pytest.mark.parametrize("what", [w.value for w in BackfillWhat])
def test_stale_backfill_stops_before_the_database(monkeypatch, no_db, what):
    monkeypatch.setattr(nba_cdn, "ingest_schedule", _schedule)
    _reads(monkeypatch, _source(2))
    args = ["backfill", "--what", what, "--seasons", CURRENT_SEASON]
    result = runner.invoke(app, args)
    assert result.exit_code == 1 and "out of date; nothing written" in result.output
    assert not isinstance(result.exception, RuntimeError)
    # Fresh data, or the flag, lets it through.
    assert str(runner.invoke(app, [*args, "--allow-stale"]).exception) == "reached the database"
    _reads(monkeypatch, _source(4))
    assert str(runner.invoke(app, args).exception) == "reached the database"


def test_backfill_stops_if_the_schedule_cannot_be_read(monkeypatch, no_db):
    def down():
        raise OSError("no network")

    monkeypatch.setattr(nba_cdn, "ingest_schedule", down)
    result = runner.invoke(app, ["backfill", "--what", "odds"])
    assert result.exit_code == 1 and "no network" in result.output


def test_past_seasons_need_no_check(monkeypatch, no_db):
    monkeypatch.setattr(nba_cdn, "ingest_schedule", lambda: pytest.fail("fetched the schedule"))
    for args in (["--what", "postseason-players"], ["--seasons", "2025-26"]):
        result = runner.invoke(app, ["backfill", *args])
        assert str(result.exception) == "reached the database"
