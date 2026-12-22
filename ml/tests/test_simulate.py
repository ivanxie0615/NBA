"""Season simulator: tiebreakers, the bracket, and simulate_season on a synthetic 30-team league."""

from __future__ import annotations

from datetime import date
from itertools import pairwise, permutations

import numpy as np
import pandas as pd
import pytest

from tipoff.features.elo import EloParams
from tipoff.simulate import bracket
from tipoff.simulate.backtest import choose
from tipoff.simulate.roster import RosterParams, Rosters
from tipoff.simulate.season import League, SimConfig, simulate_season
from tipoff.simulate.tiebreak import break_tie, rank

PARAMS = EloParams(k=15, home_adv=60, hfa_mode="fixed", carryover=0.6, mov=True)


# --- tiebreakers -------------------------------------------------------------------------------


def _h2h(n: int, wins: dict[tuple[int, int], int]) -> list[list[int]]:
    m = [[0] * n for _ in range(n)]
    for (a, b), w in wins.items():
        m[a][b] = w
    return m


def test_rank_orders_by_wins():
    wins = [10, 30, 20]
    assert rank([0, 1, 2], wins, _h2h(3, {}), [0, 0, 0], [False] * 3, [0.1, 0.2, 0.3]) == [1, 2, 0]


def test_two_way_tie_goes_to_head_to_head_first():
    h2h = _h2h(2, {(0, 1): 1, (1, 0): 3})
    # Team 0 is a division winner with more conference wins, but 1 won the season series.
    assert break_tie([0, 1], h2h, [40, 30], [True, False], [0.9, 0.1]) == [1, 0]


def test_two_way_tie_then_division_winner_then_conference():
    even = _h2h(2, {(0, 1): 2, (1, 0): 2})
    assert break_tie([0, 1], even, [30, 40], [True, False], [0.1, 0.9]) == [0, 1]
    assert break_tie([0, 1], even, [30, 40], [False, False], [0.9, 0.1]) == [1, 0]
    assert break_tie([0, 1], even, [30, 30], [False, False], [0.1, 0.9]) == [1, 0]  # coin flip


def test_three_way_tie_division_winner_first_then_restart():
    # 2 is the only division winner; 0 and 1 then restart as a two-way tie (1 won their series),
    # even though 0 has the best head-to-head record against the whole group.
    h2h = _h2h(3, {(0, 1): 1, (1, 0): 2, (0, 2): 4, (2, 0): 0, (1, 2): 0, (2, 1): 2})
    assert break_tie([0, 1, 2], h2h, [0, 0, 0], [False, False, True], [0.5, 0.4, 0.3]) == [2, 1, 0]


def test_three_way_tie_head_to_head_among_the_group():
    h2h = _h2h(3, {(0, 1): 2, (0, 2): 2, (1, 2): 2, (1, 0): 1, (2, 0): 1, (2, 1): 1})
    assert break_tie([2, 1, 0], h2h, [0, 0, 0], [False] * 3, [0.9, 0.5, 0.1]) == [0, 1, 2]


@pytest.mark.parametrize("order", list(permutations(range(4))))
def test_tiebreak_does_not_depend_on_input_order(order):
    h2h = _h2h(4, {(0, 1): 2, (1, 0): 1, (2, 3): 3, (3, 2): 0, (1, 2): 1, (2, 1): 1})
    args = (h2h, [10, 12, 12, 9], [False, True, False, False], [0.3, 0.1, 0.7, 0.5])
    assert break_tie(list(order), *args) == break_tie([0, 1, 2, 3], *args)


# --- bracket -----------------------------------------------------------------------------------


def test_series_favours_the_stronger_team_and_home_court():
    rng = np.random.default_rng(0)
    n = 20_000
    ratings = np.tile([1700.0, 1400.0, 1500.0, 1500.0], (n, 1))
    a, b, c, d = (np.full(n, i) for i in range(4))
    assert (bracket.series(a, b, ratings, 60.0, rng) == 0).mean() > 0.97
    even = (bracket.series(c, d, ratings, 60.0, rng) == 2).mean()
    assert 0.51 < even < 0.56  # home court in four of seven games is worth about 3 points


def test_postseason_shape():
    rng = np.random.default_rng(1)
    n, teams = 500, 30
    ratings = rng.normal(1500, 80, (n, teams))
    east = np.tile(np.arange(15), (n, 1))
    west = np.tile(np.arange(15, 30), (n, 1))
    wins = rng.integers(20, 60, (n, teams))
    post = bracket.postseason(east, west, wins, ratings, 50.0, rng.random((n, teams)), rng)
    assert (post.playoffs.sum(axis=1) == 16).all()
    assert (post.round2.sum(axis=1) == 8).all()
    assert (post.conf_finals.sum(axis=1) == 4).all()
    assert (post.finals.sum(axis=1) == 2).all()
    assert (post.champion.sum(axis=1) == 1).all()
    rounds = [post.playoffs, post.round2, post.conf_finals, post.finals, post.champion]
    for outer, inner in pairwise(rounds):
        assert not (inner & ~outer).any()
    # Seeds 1-6 always make it; 11-15 never do; one conference champion each side.
    assert post.playoffs[:, [0, 5, 15, 20]].all() and not post.playoffs[:, [10, 14, 25]].any()
    assert (post.finals[:, :15].sum(axis=1) == 1).all()


# --- simulate_season ---------------------------------------------------------------------------

SEASON = "2025-26"


def _league_games(seed: int = 3) -> pd.DataFrame:
    """Two seasons of a double round robin (58 games a team) between the 30 real teams."""
    rng = np.random.default_rng(seed)
    teams = League.load().team_ids
    strength = dict(zip(teams, rng.normal(0, 6, len(teams)), strict=True))
    rows, n = [], 0
    for s, (season, start) in enumerate({"2024-25": "2024-10-22", SEASON: "2025-10-21"}.items()):
        pairs = [(h, a) for h in teams for a in teams if h != a]
        days = rng.integers(0, 160, len(pairs))
        for (h, a), d in zip(pairs, days, strict=True):
            n += 1
            margin = strength[h] - strength[a] + 3 + rng.normal(0, 12)
            hp = 110 + round(margin / 2)
            ap = 110 - round(margin / 2)
            if hp == ap:
                hp += 1
            rows.append({"game_id": f"002{24 + s}{n:05d}", "season": season,
                         "season_type": "regular",
                         "game_date": pd.Timestamp(start) + pd.Timedelta(days=int(d)),
                         "home_team_id": h, "away_team_id": a, "home_pts": hp, "away_pts": ap,
                         "home_win": hp > ap, "is_neutral": False, "overtimes": 0})  # fmt: skip
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def league_games() -> pd.DataFrame:
    return _league_games()


SMALL = SimConfig(n_sims=400, season_games=58)


def _sim(games, as_of=date(2025, 12, 20), config=SMALL, **kw):
    schedule = games[games["season"] == SEASON]
    return simulate_season(games, schedule, SEASON, as_of, PARAMS, config, **kw)


def test_probabilities_add_up(league_games):
    out = _sim(league_games)
    assert len(out) == 30
    assert out["title_prob"].sum() == pytest.approx(1.0)
    assert out["finals_prob"].sum() == pytest.approx(2.0)
    assert out["playoff_prob"].sum() == pytest.approx(16.0)
    assert out["top6_prob"].sum() == pytest.approx(12.0)
    for _, conf in out.groupby("conference"):
        seeds = np.array(conf["seed_probs"].tolist())
        assert seeds.shape == (15, 15)
        np.testing.assert_allclose(seeds.sum(axis=0), 1.0)
        np.testing.assert_allclose(seeds.sum(axis=1), 1.0)
    np.testing.assert_allclose(out["wins_mean"] + out["losses_mean"], 58)
    assert (out["wins_mean"] >= out["wins_now"]).all()
    assert (out["playoff_prob"] >= out["round2_prob"]).all()
    assert (out["round2_prob"] >= out["conf_finals_prob"]).all()
    assert (out["conf_finals_prob"] >= out["finals_prob"]).all()
    assert (out["finals_prob"] >= out["title_prob"]).all()


def test_record_counts_only_games_before_as_of(league_games):
    as_of = date(2025, 12, 20)
    out = _sim(league_games, as_of=as_of)
    cur = league_games[(league_games["season"] == SEASON)
                       & (league_games["game_date"] < pd.Timestamp(as_of))]  # fmt: skip
    assert (out["wins_now"] + out["losses_now"]).sum() == 2 * len(cur)


def test_seeded_runs_are_identical(league_games):
    pd.testing.assert_frame_equal(_sim(league_games), _sim(league_games))


def test_future_results_are_never_used(league_games):
    """Change every result on or after as_of (and add a fake playoff game): nothing moves."""
    as_of = date(2025, 12, 20)
    future = league_games["game_date"] >= pd.Timestamp(as_of)
    flipped = league_games.copy()
    pts = ["home_pts", "away_pts"]
    flipped.loc[future, pts] = flipped.loc[future, pts[::-1]].to_numpy()
    flipped.loc[future, "home_win"] = ~flipped.loc[future, "home_win"]
    extra = flipped.iloc[[-1]].assign(game_id="0042500101", season_type="playoffs",
                                      game_date=pd.Timestamp("2026-04-20"))  # fmt: skip
    flipped = pd.concat([flipped, extra], ignore_index=True)
    pd.testing.assert_frame_equal(_sim(league_games, as_of), _sim(flipped, as_of))


def test_overrides_set_a_games_probability(league_games):
    cold = SimConfig(n_sims=400, season_games=58, hot=False)
    as_of = date(2025, 12, 20)
    game = league_games[(league_games["season"] == SEASON)
                        & (league_games["game_date"] >= pd.Timestamp(as_of))].iloc[0]  # fmt: skip
    sure = _sim(league_games, as_of, cold, overrides={game.game_id: 1.0}).set_index("team_id")
    never = _sim(league_games, as_of, cold, overrides={game.game_id: 0.0}).set_index("team_id")
    # Same random draws and fixed ratings: exactly one win moves from the away team to home.
    assert sure.loc[game.home_team_id, "wins_mean"] - never.loc[game.home_team_id, "wins_mean"] == 1
    assert never.loc[game.away_team_id, "wins_mean"] - sure.loc[game.away_team_id, "wins_mean"] == 1


def test_missing_games_and_placeholders(league_games):
    as_of = date(2025, 12, 20)
    schedule = league_games[league_games["season"] == SEASON]
    dropped = schedule[schedule["game_date"] >= pd.Timestamp(as_of)].iloc[:3]
    short = schedule[~schedule["game_id"].isin(dropped["game_id"])]
    placeholder = pd.DataFrame({"game_id": ["0022501999"],
                                "game_date": [pd.Timestamp("2026-01-05")],
                                "home_team_id": [None], "away_team_id": [None],
                                "is_neutral": [True]})  # fmt: skip
    short = pd.concat([short, placeholder], ignore_index=True)
    out = simulate_season(league_games, short, SEASON, as_of, PARAMS,
                          SimConfig(n_sims=200, season_games=58))  # fmt: skip
    assert out.attrs["missing_games"] == 6  # three games, two teams each
    np.testing.assert_allclose(out["wins_mean"] + out["losses_mean"], 58)


def test_stronger_teams_project_higher(league_games):
    out = _sim(league_games, config=SimConfig(n_sims=1000, season_games=58))
    assert out["rating"].corr(out["wins_mean"]) > 0.7
    assert out.loc[out["rating"].idxmax(), "title_prob"] > 1 / 30


# --- Phase 19: real postseason results ---------------------------------------------------------


def test_known_results_are_kept():
    rng = np.random.default_rng(2)
    n = 4000
    ratings = np.tile([1700.0, 1400.0, 1500.0, 1500.0], (n, 1))
    a, b, c, d = (np.full(n, i) for i in range(4))
    swept = bracket.Known(series={(0, 1): (0, 4)})  # the weaker team already won four
    assert (bracket.series(a, b, ratings, 60.0, rng, swept) == 1).all()
    down = bracket.Known(series={(2, 3): (0, 3)})  # team 2 is down 0-3 on even ratings
    assert (bracket.series(c, d, ratings, 60.0, rng, down) == 2).mean() < 0.1
    # Either team may hold home court: the pair is found in either order.
    assert (bracket.series(b, a, ratings, 60.0, rng, swept) == 1).all()
    played = bracket.Known(games={(0, 1): 1})
    winner, loser = bracket.single_game(a, b, ratings, 60.0, rng, played)
    assert (winner == 1).all() and (loser == 0).all()


def test_real_seeds_from_game_ids():
    idx = {100 + i: i for i in range(8)}
    games = pd.DataFrame({
        "game_id": ["0042500101", "0042500133", "0052500101", "0052500111", "0042500111"],
        "home_team_id": [100, 103, 106, 108, 101],  # 4v5 game 3: the 5 seed is at home
        "away_team_id": [107, 104, 107, 109, 106],
    })  # fmt: skip
    seeds = bracket.real_seeds(games, idx | {108: 8, 109: 9})
    # Round 1 gives 1-6 only (its 7 and 8 come out of the play-in); the play-in gives 7-10.
    assert seeds == {0: 1, 4: 4, 3: 5, 6: 7, 7: 8, 8: 9, 9: 10, 1: 2}
    order = np.tile(np.arange(15), (3, 1))
    fixed = bracket.fix_seeds(order, {4: 4, 3: 5})
    assert (fixed[:, 3] == 4).all() and (fixed[:, 4] == 3).all()
    assert (np.sort(fixed, axis=1) == np.arange(15)).all()


def test_season_odds_follow_a_finished_series(league_games):
    done = _sim(league_games, as_of=date(2026, 6, 1))
    east = done[done["conference"] == "East"]
    by_seed = {int(np.argmax(p)) + 1: t for t, p in zip(east["team_id"], east["seed_probs"],
                                                         strict=True)}  # fmt: skip
    four, five = by_seed[4], by_seed[5]
    # The 5 seed sweeps the 4 seed (series 3 of round 1), then the odds are run again.
    games = [{"game_id": f"00425001{3}{g}", "season": SEASON, "season_type": "playoffs",
              "game_date": pd.Timestamp("2026-04-20") + pd.Timedelta(days=2 * g),
              "home_team_id": four if g in (1, 2) else five,
              "away_team_id": five if g in (1, 2) else four,
              "home_pts": 100 if g in (1, 2) else 110, "away_pts": 110 if g in (1, 2) else 100,
              "home_win": g not in (1, 2), "is_neutral": False, "overtimes": 0}
             for g in range(1, 5)]  # fmt: skip
    history = pd.concat([league_games, pd.DataFrame(games)], ignore_index=True)
    out = _sim(history, as_of=date(2026, 6, 1)).set_index("team_id")
    assert out.loc[five, "round2_prob"] == 1.0 and out.loc[four, "round2_prob"] == 0.0
    assert out.loc[four, "playoff_prob"] == 1.0


# --- Phase 23: the expected roster -------------------------------------------------------------

PLAY = [[0.9] * 6, [0.5] * 6, [0.4] * 6, [0.3] * 6, [0.2] * 6, [0.0] * 6]
ROSTER = RosterParams(points=5.0, half_life=60.0, play=PLAY)


def _players(games: pd.DataFrame, star_team: int, star_until: pd.Timestamp) -> pd.DataFrame:
    """Eight average players a side; ``star_team`` also has a star who last plays before
    ``star_until``."""
    rows = []
    for g in games.itertuples():
        for t in (g.home_team_id, g.away_team_id):
            for i in range(8):
                rows.append((g, t, t * 10 + i, 27, 10))
            if t == star_team and g.game_date < star_until:
                rows.append((g, t, 1, 36, 40))
    zero = dict.fromkeys(["fgm", "fga", "fta", "ftm", "oreb", "dreb", "stl", "ast", "blk", "pf",
                          "tov"], 0)  # fmt: skip
    return pd.DataFrame([{"game_id": g.game_id, "season": g.season, "season_type": "regular",
                          "game_date": g.game_date, "team_id": t, "player_id": p, "minutes": m,
                          **zero, "pts": pts} for g, t, p, m, pts in rows])  # fmt: skip


def test_a_star_who_is_out_lowers_his_teams_rest_of_season(league_games):
    as_of, team = date(2025, 12, 20), League.load().team_ids[0]
    cfg = SimConfig(n_sims=400, season_games=58, roster=True)

    def run(until):
        r = Rosters(_players(league_games, team, pd.Timestamp(until)), PARAMS.carryover)
        gap = r.gaps(SEASON, as_of, ROSTER.half_life, ROSTER.play)[team]
        out = _sim(league_games, as_of, cfg, rosters=r, roster_params=ROSTER)
        return gap, out.set_index("team_id").loc[team, "wins_mean"], out

    healthy, wins_healthy, _ = run("2026-06-01")
    gone, wins_gone, out = run("2025-11-05")
    assert (gone < healthy - 5).all() and wins_gone < wins_healthy - 1
    assert out.attrs["method"] == "elo-hot-roster-v2"


def test_rosters_never_see_the_future(league_games):
    as_of, team = date(2025, 12, 20), League.load().team_ids[0]
    pg = _players(league_games, team, pd.Timestamp("2026-06-01"))
    cut = pg[pg["game_date"] < pd.Timestamp(as_of)]
    full, early = (Rosters(x, PARAMS.carryover).gaps(SEASON, as_of, 60.0, PLAY) for x in (pg, cut))
    assert full.keys() == early.keys()
    for t in full:
        np.testing.assert_allclose(full[t], early[t])


def test_a_traded_player_moves_with_his_first_game(league_games):
    a, b = League.load().team_ids[:2]
    pg = _players(league_games, a, pd.Timestamp("2026-06-01"))
    moved = (pg["player_id"] == 1) & (pg["game_date"] >= pd.Timestamp("2025-12-01"))
    pg = pg[~moved]
    first = pg[(pg["team_id"] == b) & (pg["game_date"] >= pd.Timestamp("2025-12-01"))]
    star = first.sort_values("game_date").iloc[[0]].assign(player_id=1, minutes=36, pts=40)
    r = Rosters(pd.concat([pg, star]), PARAMS.carryover).roster(SEASON, date(2025, 12, 20))
    assert r.loc[r["player_id"] == 1, "team_id"].tolist() == [b]


def test_without_rosters_the_odds_run_on_elo(league_games):
    out = _sim(league_games, config=SimConfig(n_sims=400, season_games=58, roster=True))
    assert out.attrs["method"] == "elo-hot-v1"
    assert out["wins_mean"].tolist() == _sim(league_games)["wins_mean"].tolist()


def test_roster_is_chosen_only_when_it_beats_hot_on_both_counts():
    def pooled(playoffs, title):
        base = {"top6_brier": 0.1, "conf_finals_brier": 0.1}
        return pd.DataFrame([
            {"config": "hot", "playoffs_brier": 0.11, "title_brier": 0.03, **base},
            {"config": "cold", "playoffs_brier": 0.12, "title_brier": 0.03, **base},
            {"config": "roster", "playoffs_brier": playoffs, "title_brier": title, **base},
        ])  # fmt: skip

    assert choose(pooled(0.10, 0.03)) == "roster"
    assert choose(pooled(0.10, 0.05)) == "hot"  # better on the playoffs, worse overall
    assert choose(pooled(0.115, 0.01)) == "hot"
