"""Phase 25: who's on the floor from the plays so far, and its place in the live win probability."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from test_live import _league
from test_live_players import AWAY, AWAY_FIVE, HOME, HOME_FIVE, _game
from tipoff.features.lineup import LEAGUE_GS_PER_MIN
from tipoff.ingest.pbp_floor import add_floor, floor_at_plays, ratings_before, ratings_now
from tipoff.models import live

RATINGS = dict.fromkeys([*HOME_FIVE, *AWAY_FIVE], 0.4) | {15: 0.7, 16: 0.2}


def _floor(doc) -> pd.Series:
    return floor_at_plays(doc, HOME, AWAY, RATINGS).set_index("order")["floor"]


def test_floor_follows_substitutions_across_periods():
    d = _game()
    f = _floor(d.doc())
    acts = {a["orderNumber"]: a for a in d.actions}
    sub_in = next(n for n, a in acts.items() if a.get("subType") == "in")
    assert f[10] == 0.0  # nine starters seen: not known yet
    assert f[11] == pytest.approx(0.3)  # all ten: the star 15 is on
    assert f[sub_in - 1] == pytest.approx(0.3)  # he's out, nobody is in yet: the last known value
    assert f[sub_in] == pytest.approx(-0.2)
    assert f.iloc[-1] == pytest.approx(-0.2)  # the next quarters start with the same five


def test_changes_between_periods_and_a_late_entry():
    d = _game(through_period=1)
    d.add(2, "PT12M00.00S", "substitution", 16, HOME, subType="out")
    d.add(2, "PT12M00.00S", "substitution", 15, HOME, subType="in")
    # A play of 16's entered after he left doesn't put him back on.
    d.add(2, "PT12M00.00S", "foul", 16, HOME, subType="personal", foulPersonalTotal=1)
    assert _floor(d.doc()).iloc[-1] == pytest.approx(0.3)


def test_floor_uses_only_the_plays_so_far():
    """No leakage: cutting the document at any play gives the same value there as the full game."""
    d = _game()
    full = _floor(d.doc())
    for n in range(1, len(d.actions) + 1):
        cut = {"game": {"gameId": "x", "actions": d.actions[:n]}}
        assert _floor(cut).iloc[-1] == pytest.approx(full.iloc[n - 1])


def _box(pts):
    n = len(pts)
    zero = dict.fromkeys(["fgm", "fga", "fta", "ftm", "oreb", "dreb", "stl", "ast", "blk", "pf",
                          "tov"], 0)  # fmt: skip
    return pd.DataFrame({"game_id": [f"g{i}" for i in range(n)], "player_id": 1, "team_id": HOME,
                         "game_date": pd.date_range("2024-11-01", periods=n), "minutes": 30.0,
                         "pts": pts, **zero})  # fmt: skip


def test_ratings_use_earlier_games_only():
    before = ratings_before(_box([10, 30, 20]))
    assert before[("g0", 1)] == LEAGUE_GS_PER_MIN
    changed = ratings_before(_box([10, 30, 60]))  # g2's own box score can't move its rating
    pd.testing.assert_series_equal(before, changed)
    assert ratings_now(_box([10, 30]))[1] == pytest.approx(before[("g2", 1)])


def test_a_stronger_five_raises_the_chance_and_a_missing_floor_is_even():
    rows, priors, games = _league(300)
    # The home side is better on the floor in the games it goes on to win.
    won = rows["game_id"].map(games.set_index("game_id")["home_win"]).to_numpy()
    rows["floor"] = np.where(won, 0.2, -0.2) + np.random.default_rng(1).normal(0, 0.3, len(rows))
    train = live.training_rows(rows, priors, games)
    model = live.LiveModel("logistic_floor").fit(train)
    state = train[train["seconds_left"] == 1440].head(5)
    up, even = model.predict(state.assign(floor=0.4)), model.predict(state.assign(floor=0.0))
    assert (up > even).all()
    np.testing.assert_allclose(model.predict(state.drop(columns="floor")), even)


def test_add_floor_without_staged_files_counts_as_even(tmp_path):
    rows = pd.DataFrame({"game_id": ["a"], "order": [10]})
    assert add_floor(rows, ["2024-25"], tmp_path)["floor"].tolist() == [0.0]
    pd.DataFrame({"game_id": ["a"], "order": [10], "floor": [0.3]}).to_parquet(
        tmp_path / "2024-25.parquet")  # fmt: skip
    assert add_floor(rows, ["2024-25"], tmp_path)["floor"].tolist() == [0.3]


def test_game_night_rates_players_from_the_stored_history(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from tipoff import state
    from tipoff.ingest.pbp import parse_pbp
    from tipoff.predict.live import _with_floor

    for name in state.STAGED_FILES:
        _box([10, 30]).to_parquet(tmp_path / name)
    archive = state.pack_staged(tmp_path)
    monkeypatch.setattr(state, "pull", lambda engine, key: (archive, {}))
    assert set(ratings_now(state.pull_player_games(None))) == {1}

    game = SimpleNamespace(home_team_id=HOME, away_team_id=AWAY, game_id="0022600001")
    doc = _game().doc()
    rows = parse_pbp(doc, HOME, AWAY)
    out = _with_floor(rows, doc, game, RATINGS)
    assert len(out) == len(rows) and out["floor"].iloc[-1] == pytest.approx(-0.2)
    # Lineups that can't be read never stop the chart.
    pd.testing.assert_frame_equal(_with_floor(rows, {"game": {}}, game, RATINGS), rows)
