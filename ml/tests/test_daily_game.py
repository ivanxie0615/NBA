"""The daily game: tiers, places, voids, question sets, simulated chances and the replay's guard."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tipoff.daily_game.chances import CountModel, Shapes, Simulator, add_count_means, place_draws
from tipoff.daily_game.history import Staged, check_seasons, decayed_rates, load_season
from tipoff.daily_game.questions import MAX_EARLY, _early, pick_day
from tipoff.daily_game.replay import evaluate, price
from tipoff.daily_game.scoring import Rules, TierSet, places, points, round_points


def test_tier_boundaries():
    t = TierSet()
    assert list(t.tier([0.9, 0.35, 0.349, 0.15, 0.149, 0.05, 0.049, 0])) == [0, 0, 1, 1, 2, 2, 3, 3]
    assert list(t.full([0.5, 0.2, 0.1, 0.01])) == [25, 50, 75, 100]


def test_points_round_half_up():
    assert [round_points(x) for x in (12.5, 37.5, 6.25, 18.75)] == [13, 38, 6, 19]
    assert [points("most", 75, p) for p in (1, 2, 3, 4, 5, 6, None)] == [75, 38, 38, 19, 19, 0, 0]
    assert [points("fewest", 50, p) for p in (1, 2, 3)] == [50, 25, 0]
    assert [points("winner", 25, p) for p in (1, None)] == [25, 0]


def test_places_ties_share_the_better_place_and_skip():
    assert places({"a": 5, "b": 5, "c": 3, "d": 3, "e": 1}, "most") == {
        "a": 1, "b": 1, "c": 3, "d": 3, "e": 5}  # fmt: skip
    assert places({"a": 9, "b": 4, "c": 4}, "fewest") == {"a": 3, "b": 1, "c": 1}


def test_places_voids_and_zeros():
    # Sat out: no entry at all. Zero of the stat: played, but no place in a "most" question.
    assert places({"a": None, "b": 2, "c": 0}, "most") == {"b": 1, "c": None}
    assert places({"a": None, "b": 0, "c": 7}, "fewest") == {"b": 1, "c": 2}
    assert places({"a": 0, "b": 0}, "most") == {"a": None, "b": None}


def _day(n_games: int, tips: list[str] | None = None):
    ids = [f"g{i:02d}" for i in range(n_games)]
    t = pd.to_datetime(tips, utc=True) if tips else [pd.Timestamp("2024-01-05T00:00Z")] * n_games
    games = pd.DataFrame({"game_id": ids, "tipoff_utc": t})
    rows = [(g, 10 * i + side, 1000 * i + 100 * side + k, 36.0 - 3 * k, "Clear")
            for i, g in enumerate(ids) for side in (0, 1) for k in range(8)]  # fmt: skip
    cols = ["game_id", "team_id", "player_id", "proj_minutes", "availability"]
    return games, pd.DataFrame(rows, columns=cols)


@pytest.mark.parametrize("n", [1, 2, 3, 8, 15])
def test_seven_questions_any_number_of_games(n):
    games, players = _day(n)
    for d in pd.date_range("2024-01-01", periods=40):
        qs = pick_day(d.date(), games, players)
        kinds = [q.kind for q in qs]
        assert len(qs) == 7 and kinds.count("winner") == min(2, n) and kinds.count("fewest") == 1
        winners = [q.game_ids[0] for q in qs if q.kind == "winner"]
        assert len(set(winners)) == len(winners)
        stats = [q.stat for q in qs if q.kind == "most"]
        assert len(set(stats)) == len(stats) and stats[0] == "pts"
        assert all(1 <= len(q.game_ids) <= 3 for q in qs)
        five = next(q for q in qs if q.kind == "fewest").player_ids
        assert len(set(five)) == 5


def test_same_day_same_questions_other_day_different():
    games, players = _day(8)
    a, b = (pick_day(date(2024, 1, 5), games.sample(frac=1), players) for _ in range(2))
    assert a == b
    assert a != pick_day(date(2024, 1, 6), games, players)
    assert pick_day(date(2024, 1, 5), games.head(0), players) == []


def test_injured_players_stay_off_the_shortlist():
    games, players = _day(5)
    hurt = players["player_id"] % 100 == 0
    players.loc[hurt, "availability"] = "Questionable"
    for d in pd.date_range("2024-01-01", periods=30):
        five = pick_day(d.date(), games, players)[-1].player_ids
        assert not set(five) & set(players.loc[hurt, "player_id"])


def test_one_early_game_cannot_lock_most_questions():
    tips = ["2024-01-05T18:00Z", *["2024-01-06T00:30Z"] * 4, "2024-01-06T03:00Z"]
    games, players = _day(6, tips)
    assert _early(games) == {"g00"}
    for d in pd.date_range("2024-01-01", periods=60):
        qs = pick_day(d.date(), games, players)
        early = [q for q in qs if q.lock == pd.Timestamp(tips[0])]
        assert len(early) <= MAX_EARLY
        assert all(q.game_ids == ("g00",) for q in early)
        assert all(q.lock == games.set_index("game_id").loc[list(q.game_ids), "tipoff_utc"].min()
                   for q in qs)  # fmt: skip


def test_place_draws_matches_scoring_places():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 6, (200, 7)).astype(float)
    on = rng.random(y.shape) < 0.8
    for kind in ("most", "fewest"):
        rank = place_draws(y, on, kind)
        for s in range(200):
            real = places({j: y[s, j] if on[s, j] else None for j in range(7)}, kind)
            for j, p in real.items():
                if p is not None:
                    assert rank[s, j] == p


def _simulator():
    r = np.linspace(-1.5, 1.8, 400)
    shapes = Shapes({s: np.array([]) for s in ("pts", "reb", "ast")},
                    {s: [r] for s in ("pts", "reb", "ast")})  # fmt: skip
    return Simulator(shapes, CountModel({"blk": 5.0}), {"Clear": 1.0, "Questionable": 0.5}, 20_000)


def test_chance_is_given_he_plays_and_counts_rivals_sitting_out():
    rows = pd.DataFrame({"proj_pts": [25.0, 25.0], "proj_pts_lo": [17.0, 17.0],
                         "proj_pts_hi": [34.0, 34.0],
                         "availability": ["Questionable", "Clear"]})  # fmt: skip
    p = _simulator().question("most", "pts", rows, np.random.default_rng(0))
    # Equal players: the questionable one isn't made rarer by his own injury; his rival gains.
    assert p["p1"].iloc[0] == pytest.approx(0.51, abs=0.03)
    assert p["p1"].iloc[1] == pytest.approx(0.76, abs=0.03)
    assert list(p["plays"]) == [0.5, 1.0]


def test_count_means_ignore_the_day_itself_and_later():
    days = pd.date_range("2024-01-01", periods=12)
    pg = pd.DataFrame({"player_id": 1, "game_date": days, "minutes": 30, "blk": 2, "stl": 1,
                       "fg3m": 3})  # fmt: skip
    other = pg.assign(player_id=2, blk=0)
    pg = pd.concat([pg, other], ignore_index=True)
    rows = pd.DataFrame({"player_id": [1], "game_date": [days[8]], "proj_minutes": [30.0]})
    a = add_count_means(rows, pg)
    changed = pg.copy()
    changed.loc[changed["game_date"] >= days[8], ["blk", "stl", "fg3m"]] = 40
    pd.testing.assert_frame_equal(a, add_count_means(rows, changed))
    r = decayed_rates(pg, rows, 25, 50)
    assert 1 / 30 < r["blk_rate"].iloc[0] < 2 / 30  # between the league's rate and his own


def test_replay_cannot_reach_the_test_season(tmp_path):
    for bad in ("2025-26", "2026-27"):
        with pytest.raises(ValueError, match="held out"):
            check_seasons((bad,))
        with pytest.raises(ValueError, match="held out"):
            load_season(bad)
        with pytest.raises(ValueError, match="held out"):
            Staged.load(bad, tmp_path)


def test_void_pick_scores_nothing_and_leaves_the_maximum():
    o = pd.DataFrame({"game_date": pd.Timestamp("2024-01-01"), "q": [0, 0, 1, 1],
                      "kind": ["most", "most", "winner", "winner"], "p1": [0.4, 0.04, 0.6, 0.4],
                      "p23": 0.1, "p45": 0.1, "plays": 1.0, "played": [False, True, True, True],
                      "place": [np.nan, 2.0, 1.0, np.nan]})  # fmt: skip
    p = price(o, Rules())
    assert list(p["score"]) == [0, 50, 25, 0]
    assert list(p["max"]) == [0, 100, 25, 25]
    e = evaluate(p, ("favorite", "longest shot"))
    assert e.loc["favorite", "points"] == 25 and e.loc["favorite", "max"] == 25
    assert e.loc["longest shot", "points"] == 50 and e.loc["longest shot", "max"] == 125
