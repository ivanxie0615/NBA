"""The daily game in Postgres (daily_game/store.py), against the real migrations. Same local test
database as tests/test_db.py; skipped without one."""

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import text

from test_db import engine  # noqa: F401  (the fixture)
from tipoff.daily_game.chances import load_simulator
from tipoff.daily_game.store import (
    RECHECK_FROM,
    Box,
    _inputs,
    build,
    fetch_box,
    mark_ruled_out,
    next_day,
    publish,
    published_inputs,
    ready,
    results_for,
    settle,
)
from tipoff.teams import load_teams

TEAMS = [t["team_id"] for t in load_teams()]
ABBR = {t["team_id"]: t["abbr"] for t in load_teams()}
DAY = date(2026, 12, 29)
TIP = datetime(2026, 12, 30, 0, 30, tzinfo=UTC)  # 7:30 PM ET on DAY
MORNING = datetime(2026, 12, 29, 14, 5, tzinfo=UTC)
NEXT_MORNING = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)
STATS = ("pts", "reb", "ast", "blk", "stl", "fg3m")


def _add_games(eng, day=DAY, n=3, tip=TIP, first=0, status="scheduled"):
    rows = [{"g": f"00226009{first + i:02d}", "d": day, "t": tip + timedelta(minutes=30 * i),
             "h": TEAMS[2 * i], "a": TEAMS[2 * i + 1], "s": status} for i in range(n)]  # fmt: skip
    with eng.begin() as c:
        c.execute(text(
            "insert into games (game_id, season, game_date, tipoff_utc, home_team_id, "
            "away_team_id, status) values (:g, '2026-27', :d, :t, :h, :a, :s)"), rows)  # fmt: skip
    return pd.DataFrame({
        "game_id": [r["g"] for r in rows], "season": "2026-27",
        "tipoff_utc": [r["t"] for r in rows],
        "home_team_id": [r["h"] for r in rows], "away_team_id": [r["a"] for r in rows],
        "home_win_prob": [0.7, 0.5, 0.85][:n], "model_version": "game-v4",
    })  # fmt: skip


def _players(games):
    rows = []
    for g in games.itertuples():
        for team in (g.home_team_id, g.away_team_id):
            for k in range(8):
                pid = (team % 1000) * 100 + k
                rows.append({"game_id": g.game_id, "team_id": team, "player_id": pid,
                             "player_name": f"P{pid}", "injury_status": None,
                             "model_version": "player-v2", "proj_minutes": 36.0 - 3 * k,
                             **{f"proj_{s}{e}": v * (1 - k / 10) * m for s, v in
                                (("pts", 26.0), ("reb", 9.0), ("ast", 7.0))
                                for e, m in (("", 1), ("_lo", 0.6), ("_hi", 1.4))}})  # fmt: skip
    return pd.DataFrame(rows)


def _boxes_before(players):
    days = pd.date_range("2026-12-01", periods=6)
    rows = [{"player_id": p, "game_date": d, "minutes": 30, "blk": p % 3, "stl": p % 2,
             "fg3m": p % 4} for p in players["player_id"] for d in days]  # fmt: skip
    return pd.DataFrame(rows)


def _set(games, day=DAY):
    players = _players(games)
    sim, _ = load_simulator(n=500)
    return build(day, _inputs(games, players), set(games["home_team_id"]), _boxes_before(players),
                 sim)  # fmt: skip


def _box(games, sat=(), bump=None):
    """Final box scores: home teams win; every player's stats are his id mod 7, plus 1."""
    by_id = games.set_index("game_id")

    def box(gid):
        g = by_id.loc[gid]
        lines = {}
        for team in (g["home_team_id"], g["away_team_id"]):
            for k in range(8):
                pid = (int(team) % 1000) * 100 + k
                if pid not in sat:
                    lines[pid] = {s: pid % 7 + 1 for s in STATS}
        if bump:
            for pid, v in bump.items():
                if pid in lines:
                    lines[pid] = dict.fromkeys(STATS, v)
        return Box(int(g["home_team_id"]), lines)

    return box


def _q(eng, sql, **p):
    with eng.connect() as c:
        return c.execute(text(sql), p).mappings().all()


def _exec(eng, sql, **p):
    with eng.begin() as c:
        c.execute(text(sql), p)


@pytest.fixture
def day_set(engine):  # noqa: F811
    games = _add_games(engine)
    s = _set(games)
    assert publish(engine, s)
    return engine, games, s


def test_publishes_once_and_never_changes(day_set):
    eng, games, s = day_set
    before = _q(eng, "select * from daily_options order by q, answer_id")
    assert len(before) == len(s.options)
    assert len(_q(eng, "select 1 from daily_questions")) == 7
    again = _set(games.assign(home_win_prob=0.2))
    assert publish(eng, again) is False
    assert _q(eng, "select * from daily_options order by q, answer_id") == before
    # Nothing reaches the graded predictions.
    assert _q(eng, "select 1 from game_predictions") == []


def test_tiers_follow_the_live_rules(day_set):
    eng, _, _ = day_set
    rows = _q(eng, "select kind, chance, tier, full_points from daily_options o "
              "join daily_questions q using (game_day, q)")  # fmt: skip
    for r in rows:
        cuts = (0.45, 0.15, 0.05) if r["kind"] == "winner" else (0.35, 0.15, 0.05)
        tier = sum(r["chance"] < c - 1e-6 for c in cuts)
        assert r["tier"] == tier and r["full_points"] == (25, 50, 75, 100)[tier]


def test_next_day_skips_days_without_games_and_started_days(engine):  # noqa: F811
    _add_games(engine, DAY + timedelta(days=2), 1, TIP + timedelta(days=2))
    assert next_day(engine, DAY, MORNING) == DAY + timedelta(days=2)
    _add_games(engine, DAY, 2, TIP, first=10)
    assert next_day(engine, DAY, MORNING) == DAY
    # Too late for today: every game has started.
    assert next_day(engine, DAY, TIP + timedelta(hours=2)) == DAY + timedelta(days=2)
    # Once today's set is out, nothing is due until tomorrow.
    _exec(engine, "insert into daily_sets (game_day, season, rules, models) "
          "values (:d, 's', '{}', '{}')", d=DAY)  # fmt: skip
    assert next_day(engine, DAY, TIP + timedelta(hours=2)) is None
    assert next_day(engine, DAY + timedelta(days=1), MORNING) == DAY + timedelta(days=2)


def test_only_live_predictions_and_unstarted_games_are_used(engine):  # noqa: F811
    games = _add_games(engine)
    _exec(engine, "insert into model_versions values ('m', 'game', now(), null, null, null)")
    for i, g in enumerate(games["game_id"]):
        _exec(engine, "insert into game_predictions values (:g, 'm', now(), 0.6, '[]', 'h', true, "
              ":s, 0.5)", g=g, s="backfill" if i == 2 else "live")  # fmt: skip
        for p in _players(games[games["game_id"] == g]).itertuples():
            _exec(engine, "insert into player_projections (game_id, player_id, team_id, "
                  "player_name, model_version, proj_minutes, pts, reb, ast, pts_lo, pts_hi, "
                  "reb_lo, reb_hi, ast_lo, ast_hi) values (:g, :p, :t, 'x', 'm', 30, 20, 5, 5, "
                  "12, 28, 2, 9, 2, 9)", g=g, p=p.player_id, t=p.team_id)  # fmt: skip
    got = published_inputs(engine, DAY, MORNING)
    assert list(got.games["game_id"]) == list(games["game_id"][:2])
    assert set(got.players["game_id"]) == set(games["game_id"][:2])
    late = published_inputs(engine, DAY, TIP + timedelta(minutes=5))  # game 1 has tipped off
    assert list(late.games["game_id"]) == [games["game_id"][1]]


def _report(games, status):
    rows = [{"game_date": pd.Timestamp(DAY),
             "matchup": f"{ABBR[g.away_team_id]}@{ABBR[g.home_team_id]}",
             "game_id": g.game_id, "team_id": g.home_team_id,
             "player_id": (g.home_team_id % 1000) * 100, "status": status}
            for g in games.itertuples()]  # fmt: skip
    return pd.DataFrame(rows)


def test_ruled_out_before_the_lock_only(day_set):
    eng, games, _ = day_set
    n_out = mark_ruled_out(eng, DAY, _report(games, "Out"), MORNING)
    stars = [(t % 1000) * 100 for t in games["home_team_id"]]
    marked = _q(eng, "select answer_id from daily_options where ruled_out_at is not null")
    assert n_out == len(marked) > 0 and {r["answer_id"] for r in marked} <= set(stars)
    assert mark_ruled_out(eng, DAY, _report(games, "Out"), MORNING) == 0  # nothing new
    # Back on: the mark goes. Questionable isn't ruled out.
    assert mark_ruled_out(eng, DAY, _report(games, "Questionable"), MORNING) == n_out
    # After every lock nothing is marked: a late scratch is a void, not a re-pick.
    assert mark_ruled_out(eng, DAY, _report(games, "Out"), TIP + timedelta(hours=3)) == 0


def test_settles_question_by_question_then_checks_once_more(day_set):
    eng, games, s = day_set
    late = TIP + timedelta(hours=4)
    assert settle(eng, late, _box(games)).questions == 0  # nothing is over
    first = games["game_id"][0]
    _exec(eng, "update games set status = 'final' where game_id = :g", g=first)
    res = settle(eng, late, _box(games))
    alone = [i for i, q in enumerate(s.questions) if q.game_ids == (first,)]
    got = _q(eng, "select q from daily_questions where settled_at is not null order by q")
    assert [r["q"] for r in got] == alone and res.questions == len(alone) and res.sets == []

    _exec(eng, "update games set status = 'final'")
    res = settle(eng, late, _box(games))
    assert res.sets == [DAY]
    assert _q(eng, "select 1 from daily_options where result is null") == []
    winners = _q(eng, "select answer_id, place, points, full_points from daily_options o join "
                 "daily_questions q using (game_day, q) where kind = 'winner'")  # fmt: skip
    for w in winners:
        home = w["answer_id"] in set(games["home_team_id"])
        assert w["points"] == (w["full_points"] if home else 0)
        assert w["place"] == (1 if home else None)

    # The same night nothing more happens; the next morning a corrected stat counts, once.
    assert settle(eng, late, _box(games)).corrected == 0
    pid = next(o["answer_id"] for o in s.options if s.questions[o["q"]].kind == "most")
    res = settle(eng, NEXT_MORNING, _box(games, bump={pid: 60}))
    assert res.corrected > 0
    assert _q(eng, "select final_at from daily_sets")[0]["final_at"] is not None
    assert settle(eng, NEXT_MORNING, _box(games)).corrected == 0  # final


def test_players_who_sat_and_postponed_games_are_void(day_set):
    eng, games, s = day_set
    gone = games["game_id"][0]
    _exec(eng, "update games set status = 'final'")
    _exec(eng, "update games set status = 'postponed' where game_id = :g", g=gone)
    pid = next(o["answer_id"] for o in s.options
               if o["game_id"] != gone and s.questions[o["q"]].kind != "winner")  # fmt: skip
    res = settle(eng, NEXT_MORNING, _box(games, sat={pid}))
    assert res.sets == [DAY]
    void = _q(eng, "select game_id, answer_id, points, place, value from daily_options "
              "where result = 'void'")  # fmt: skip
    assert void and all(v["game_id"] == gone or v["answer_id"] == pid for v in void)
    assert all(v["points"] is None and v["place"] is None and v["value"] is None for v in void)
    left = _q(eng, "select 1 from daily_options where game_id = :g and result = 'scored'", g=gone)
    assert left == []


def test_a_game_moved_to_another_day_counts_as_postponed(day_set):
    eng, games, _ = day_set
    moved = games["game_id"][1]
    _exec(eng, "update games set status = 'final'")
    _exec(eng, "update games set status = 'scheduled', game_date = '2027-02-01' where game_id = :g",
          g=moved)  # fmt: skip
    assert settle(eng, NEXT_MORNING, _box(games)).sets == [DAY]
    res = _q(eng, "select distinct result from daily_options where game_id = :g", g=moved)
    assert {r["result"] for r in res} <= {"void"}


def test_a_day_with_every_game_postponed_is_all_void(day_set):
    eng, _, _ = day_set
    _exec(eng, "update games set status = 'postponed'")

    def no_box(gid):
        raise AssertionError("a postponed game has no box score to ask for")

    assert settle(eng, TIP, no_box).sets == [DAY]
    assert {r["result"] for r in _q(eng, "select result from daily_options")} == {"void"}


def test_nights_run_on_eastern_time(day_set):
    eng, games, _ = day_set
    _exec(eng, "update games set status = 'final'")
    # 1:30 AM ET, already the next day in both zones: last night's set still settles, not final.
    assert settle(eng, datetime(2026, 12, 30, 6, 30, tzinfo=UTC), _box(games)).sets == [DAY]
    before = datetime(2026, 12, 30, RECHECK_FROM + 5, 0, tzinfo=UTC) - timedelta(minutes=1)
    settle(eng, before, _box(games))
    assert _q(eng, "select final_at from daily_sets")[0]["final_at"] is None
    settle(eng, before + timedelta(minutes=1), _box(games))
    assert _q(eng, "select final_at from daily_sets")[0]["final_at"] is not None


def test_nothing_scheduled_means_no_set(engine):  # noqa: F811
    assert next_day(engine, DAY, MORNING) is None
    # 9 PM ET on DAY is already tomorrow in UTC: a 10:30 PM ET game still belongs to DAY.
    _add_games(engine, DAY, 1, datetime(2026, 12, 30, 3, 30, tzinfo=UTC))
    assert next_day(engine, DAY, datetime(2026, 12, 30, 2, 0, tzinfo=UTC)) == DAY


def test_ties_in_the_results():
    def rows(kind, values):
        opts = [{"answer_id": i, "game_id": "g", "full_points": 75} for i in values]
        lines = {i: {"pts": v} for i, v in values.items() if v is not None}
        got = results_for(kind, "pts", opts, set(), {"g": Box(1, lines)})
        return [(r["result"], r["place"], r["points"]) for r in got]

    # Two share 1st, so nobody is 2nd; the three tied for 4th all get a quarter; void isn't placed.
    assert rows("most", {1: 30, 2: 30, 3: 25, 4: 20, 5: 20, 6: 20, 7: 12, 8: None}) == [
        ("scored", 1, 75), ("scored", 1, 75), ("scored", 3, 38), ("scored", 4, 19),
        ("scored", 4, 19), ("scored", 4, 19), ("scored", 7, 0), ("void", None, None),
    ]  # fmt: skip
    assert rows("fewest", {1: 8, 2: 11, 3: 11, 4: 20, 5: None}) == [
        ("scored", 1, 75), ("scored", 2, 38), ("scored", 2, 38), ("scored", 4, 0),
        ("void", None, None),
    ]  # fmt: skip


def test_waits_for_a_box_score_that_is_not_final(day_set):
    eng, games, _ = day_set
    _exec(eng, "update games set status = 'final'")
    res = settle(eng, TIP + timedelta(hours=4), lambda gid: None)
    assert res.waiting == 7 and res.questions == 0
    assert settle(eng, TIP + timedelta(hours=4), _box(games)).sets == [DAY]


def test_does_nothing_before_the_migration(engine):  # noqa: F811
    for t in ("daily_options", "daily_questions", "daily_sets"):
        _exec(engine, f"drop table {t}")
    assert not ready(engine)
    assert settle(engine, MORNING).questions == 0
    assert mark_ruled_out(engine, DAY, pd.DataFrame({"player_id": [1]}), MORNING) == 0


def test_box_score_is_used_only_once_final(fixtures):
    import json

    doc = json.loads((fixtures / "cdn_boxscore.json").read_text())
    doc["game"]["gameStatus"] = 2
    assert fetch_box("x", lambda url: doc) is None
    doc["game"]["gameStatus"] = 3
    box = fetch_box("x", lambda url: doc)
    assert box.winner in TEAMS and box.lines
    assert set(next(iter(box.lines.values()))) == set(STATS)
