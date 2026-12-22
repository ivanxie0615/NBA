"""Phase 19: postseason rows in the feature table, kept out of training by default, with the same
leakage rules; the series-over rule for "if necessary" games."""

import json

import numpy as np
import pandas as pd
import pytest

from synthetic import make_league
from test_no_leakage import _perturb
from tipoff.features.build import build_features
from tipoff.features.columns import FEATURE_COLUMNS, SCORE_FEATURE_COLUMNS
from tipoff.features.elo import EloParams
from tipoff.features.schemas import GameFeatures
from tipoff.ingest.nba_cdn import _series_game_number
from tipoff.models.data import load_features
from tipoff.predict.run import drop_decided_series

PARAMS = EloParams(k=15, home_adv=0, hfa_mode="rolling", carryover=0.6, mov=True)
INPUTS = [*FEATURE_COLUMNS, *SCORE_FEATURE_COLUMNS]


def with_postseason(league: dict[str, pd.DataFrame], playoff_days: int = 6):
    """Each season's last ``playoff_days`` dates become playoffs (004 ids), the date before them
    the play-in (005)."""
    out = {k: v.copy() for k, v in league.items()}
    mapping: dict[str, tuple[str, str]] = {}
    for _, grp in out["games"].groupby("season"):
        days = sorted(grp["game_date"].unique())
        po, pi = set(days[-playoff_days:]), days[-playoff_days - 1]
        for r in grp.itertuples():
            if r.game_date in po:
                mapping[r.game_id] = ("004" + r.game_id[3:], "playoffs")
            elif r.game_date == pi:
                mapping[r.game_id] = ("005" + r.game_id[3:], "playin")
    for df in out.values():
        hit = df["game_id"].isin(mapping)
        df.loc[hit, "season_type"] = df.loc[hit, "game_id"].map(lambda g: mapping[g][1])
        df.loc[hit, "game_id"] = df.loc[hit, "game_id"].map(lambda g: mapping[g][0])
    return out


def _build(league, postseason=True, upcoming=None):
    return build_features(league["games"], league["team_games"], league["player_games"],
                          upcoming=upcoming, elo_params=PARAMS,
                          postseason=postseason).set_index("game_id")  # fmt: skip


@pytest.fixture(scope="module")
def league():
    return with_postseason(make_league(seed=11))


@pytest.fixture(scope="module")
def full(league):
    return _build(league)


def test_postseason_rows_are_complete_and_leave_regular_rows_alone(league, full):
    post = full[full["season_type"] != "regular"]
    assert set(post["season_type"]) == {"playin", "playoffs"}
    assert post.index.str[:3].isin(["004", "005"]).all()
    GameFeatures.validate(full.reset_index(), lazy=True)
    assert full["season_progress"].le(1.0).all()
    regular_only = _build(league, postseason=False)
    assert (regular_only["season_type"] == "regular").all()
    pd.testing.assert_frame_equal(full[full["season_type"] == "regular"], regular_only)


def test_postseason_rows_use_only_earlier_games(league, full):
    """Perturb one playoff date's results: that date's rows don't move, later ones do."""
    post_days = sorted(full.loc[full["season_type"] == "playoffs", "game_date"].unique())
    day = post_days[len(post_days) // 2]
    out = _perturb(league, day)
    perturbed = _build(out)
    same_day = full.index[full["game_date"] == day]
    later = full.index[full["game_date"] > day]
    pd.testing.assert_frame_equal(perturbed.loc[same_day, INPUTS], full.loc[same_day, INPUTS])
    assert not np.allclose(perturbed.loc[later, INPUTS], full.loc[later, INPUTS])


def test_truncated_postseason_day_matches_the_full_build(league, full):
    """Game day: everything after D gone, D's games upcoming. D's rows equal the full build."""
    post_days = sorted(full.loc[full["season_type"] == "playoffs", "game_date"].unique())
    day = post_days[-2]
    g = league["games"]
    past = {k: v[v["game_date"] < day] for k, v in league.items()}
    upcoming = g[g["game_date"] == day][["game_id", "season", "season_type", "game_date",
                                         "home_team_id", "away_team_id", "is_neutral"]]  # fmt: skip
    trunc = _build(past, upcoming=upcoming)
    ids = upcoming["game_id"]
    pd.testing.assert_frame_equal(trunc.loc[ids, INPUTS], full.loc[ids, INPUTS])


def test_load_features_keeps_training_on_the_regular_season(tmp_path, full):
    full.reset_index().to_parquet(tmp_path / "game_features.parquet", index=False)
    (tmp_path / "game_features.meta.json").write_text(json.dumps({"features_hash": "x"}))
    default, _ = load_features(tmp_path)
    everything, _ = load_features(tmp_path, postseason=True)
    assert (default["season_type"] == "regular").all()
    assert len(everything) == len(full) > len(default)


def test_a_finished_series_drops_its_if_necessary_games():
    bos, nyk, mia, chi = 1, 2, 3, 4
    hist = pd.DataFrame([
        # BOS 4-1 over NYK: over. MIA 3-3 CHI: game 7 still on.
        *[dict(game_id=f"00425000{i}", season="2025-26", home_team_id=bos, away_team_id=nyk,
               home_win=i != 2) for i in range(1, 6)],
        *[dict(game_id=f"00425001{i}", season="2025-26", home_team_id=mia, away_team_id=chi,
               home_win=i % 2 == 0) for i in range(6)],
        # Last postseason's BOS-NYK series doesn't count.
        *[dict(game_id=f"00424000{i}", season="2024-25", home_team_id=nyk, away_team_id=bos,
               home_win=True) for i in range(4)],
    ])  # fmt: skip
    sched = pd.DataFrame([
        dict(game_id="0042500006", season="2025-26", home_team_id=nyk, away_team_id=bos),
        dict(game_id="0042500017", season="2025-26", home_team_id=mia, away_team_id=chi),
        dict(game_id="0052500001", season="2025-26", home_team_id=bos, away_team_id=nyk),
        dict(game_id="0022500001", season="2025-26", home_team_id=bos, away_team_id=nyk),
    ])  # fmt: skip
    kept = drop_decided_series(sched, hist)
    assert list(kept["game_id"]) == ["0042500017", "0052500001", "0022500001"]
    assert drop_decided_series(sched.iloc[:0], hist).empty


def test_series_game_number():
    assert _series_game_number("Game 3") == 3
    assert _series_game_number(7) == 7
    assert _series_game_number("") is None
    assert _series_game_number(None) is None


def test_backfilled_postseason_picks_use_only_earlier_information():
    from tipoff.models.final import load_config
    from tipoff.predict.backfill import backfill_postseason

    cfg = load_config()
    league = with_postseason(make_league(seed=11, seasons={
        "2014-15": "2014-10-28", "2015-16": "2015-10-27", "2016-17": "2016-10-25"}))  # fmt: skip
    full = _build(league)
    season = "2016-17"
    scores = league["games"].rename(columns={"home_pts": "home_score", "away_pts": "away_score"})
    scores = scores[["game_id", "home_score", "away_score"]]

    def run(lg):
        df = _build(lg).reset_index()
        return backfill_postseason([season], "game-v0-wf", df=df, cfg=cfg, features_hash="x",
                                   staged_scores=scores).set_index("game_id")  # fmt: skip

    preds = run(league)
    post = full[(full["season"] == season) & (full["season_type"] != "regular")]
    assert set(preds.index) == set(post.index)
    assert (preds["data_cutoff"] < preds["game_date"]).all()
    assert preds["home_win_prob"].between(0, 1).all() and (preds["status"] == "final").all()
    # Changing the season's last playoff date can't move any earlier pick.
    last = post["game_date"].max()
    moved = run(_perturb(league, last))
    earlier = preds.index[preds["game_date"] < last]
    assert len(earlier)
    pd.testing.assert_series_equal(moved.loc[earlier, "home_win_prob"],
                                   preds.loc[earlier, "home_win_prob"])  # fmt: skip


def test_postseason_score_adjustment():
    from tipoff.models.postseason_score import PostseasonScoreAdjust
    from tipoff.models.score import Z80

    pred = pd.DataFrame({"margin": [4.0, -2.0], "total": [230.0, 220.0], "home_pts": [117.0, 109.0],
                         "away_pts": [113.0, 111.0], "margin_lo": [-10.0, -16.0],
                         "margin_hi": [18.0, 12.0], "total_lo": [206.0, 196.0],
                         "total_hi": [254.0, 244.0]})  # fmt: skip
    adj = PostseasonScoreAdjust(total_offset=-8.0, margin_sigma=15.0).apply(pred)
    assert list(adj["total"]) == [222.0, 212.0]
    assert list(adj["home_pts"]) == [113.0, 105.0] and list(adj["away_pts"]) == [109.0, 107.0]
    assert np.allclose(adj["margin_hi"] - adj["margin"], Z80 * 15.0)
    assert list(adj["total_lo"]) == [198.0, 188.0]  # champion's range, moved with the total
    assert adj["margin_win_prob"].iloc[0] > 0.5 > adj["margin_win_prob"].iloc[1]


def test_only_postseason_rows_get_the_score_adjustment(monkeypatch):
    from tipoff.models import postseason_score
    from tipoff.predict.run import postseason_scores

    pred = pd.DataFrame({"margin": [3.0, 3.0], "total": [225.0, 225.0], "home_pts": [114.0, 114.0],
                         "away_pts": [111.0, 111.0], "margin_lo": [-14.0, -14.0],
                         "margin_hi": [20.0, 20.0], "total_lo": [201.0, 201.0],
                         "total_hi": [249.0, 249.0]})  # fmt: skip
    types = np.array(["regular", "playoffs"])
    adjust = postseason_score.PostseasonScoreAdjust(total_offset=-9.0)
    monkeypatch.setattr(postseason_score, "load_adjustment", lambda: adjust)
    out = postseason_scores(pred, types)
    assert list(out["total"]) == [225.0, 216.0]

    def missing():
        raise FileNotFoundError("no config")

    monkeypatch.setattr(postseason_score, "load_adjustment", missing)
    out = postseason_scores(pred, types)
    assert out["total"].iloc[0] == 225.0 and out.iloc[1].isna().all()
    assert postseason_scores(pred, np.array(["regular", "regular"])).equals(pred)


def test_backfilled_postseason_scores_use_only_earlier_information():
    from tipoff.predict.backfill import backfill_postseason_scores

    league = with_postseason(make_league(seed=11, seasons={
        "2014-15": "2014-10-28", "2015-16": "2015-10-27", "2016-17": "2016-10-25"}))  # fmt: skip

    def run(lg):
        df = _build(lg).reset_index()
        return backfill_postseason_scores(["2016-17"], "score-v0-wf", df=df,
                                          features_hash="x").set_index("game_id")  # fmt: skip

    full = _build(league)
    post = full[(full["season"] == "2016-17") & (full["season_type"] != "regular")]
    preds = run(league)
    assert set(preds.index) == set(post.index)
    assert (preds["data_cutoff"] < preds["game_date"]).all()
    assert np.allclose(preds["home_pts"] - preds["away_pts"], preds["margin"])
    last = post["game_date"].max()
    moved = run(_perturb(league, last))
    earlier = preds.index[preds["game_date"] < last]
    pd.testing.assert_frame_equal(moved.loc[earlier, ["margin", "total"]],
                                  preds.loc[earlier, ["margin", "total"]])  # fmt: skip


def _player_rows(lg, season_types):
    from tipoff.features.build import build_tables
    from tipoff.features.players import build_player_features

    t = build_tables(lg["games"], lg["team_games"], lg["player_games"], elo_params=PARAMS)
    df = build_player_features(t, lg["team_games"], lg["player_games"], season_types=season_types)
    return df.set_index(["game_id", "player_id"])


def test_postseason_player_rows_use_only_earlier_games(league):
    from test_player_features import _perturb_players
    from tipoff.features.players import FEATURE_COLUMNS as PLAYER_COLUMNS

    types = ("regular", "playin", "playoffs")
    rows = _player_rows(league, types)
    post = rows[rows.index.get_level_values("game_id").str[:3].isin(["004", "005"])]
    assert len(post) and post["season"].notna().all()
    # The default table is still regular season only.
    regular = _player_rows(league, ("regular",))
    assert not regular.index.get_level_values("game_id").str[:3].isin(["004", "005"]).any()
    # A playoff day's own box scores never reach its rows (or earlier ones).
    day = sorted(post["game_date"].unique())[2]
    moved = _player_rows(_perturb_players(league, day), types)
    keep = rows.index[rows["game_date"] <= day]
    pd.testing.assert_frame_equal(moved.loc[keep, PLAYER_COLUMNS], rows.loc[keep, PLAYER_COLUMNS])


def test_postseason_player_adjustment():
    from tipoff.models.postseason_players import PostseasonPlayerAdjust

    pred = pd.DataFrame({"minutes": [30.0, 10.0], "pts": [15.0, 4.0], "pts_lo": [8.0, 0.0],
                         "pts_hi": [22.0, 9.0], "reb": [6.0, 2.0], "reb_lo": [3.0, 0.0],
                         "reb_hi": [9.0, 4.0], "ast": [3.0, 1.0], "ast_lo": [1.0, 0.0],
                         "ast_hi": [5.0, 3.0]})  # fmt: skip
    adj = PostseasonPlayerAdjust(minutes_a=1.0, minutes_b=0.1, widen={"pts": 1.0}).apply(pred)
    assert np.allclose(adj["minutes"], [34.0, 12.0])
    assert np.allclose(adj["pts"], [15.0 * 34 / 30, 4.0 * 12 / 10])
    assert np.allclose(adj["pts_hi"], [22.0 * 34 / 30 + 1, 9.0 * 12 / 10 + 1])
    assert (adj["pts_lo"] >= 0).all() and (adj["reb_lo"] <= adj["reb"]).all()


def _blend_rows(n=600, seed=3):
    rng = np.random.default_rng(seed)
    r = pd.DataFrame({c: rng.uniform(5, 40, n) for c in ("min_l3", "min_l5", "min_l10", "min_ewm")})
    r["start_rate_l3"] = rng.uniform(0, 1, n)
    champ = pd.DataFrame({"minutes": r["min_l10"] + rng.normal(0, 2, n)})
    r["minutes"] = (r["min_l5"] + rng.normal(0, 3, n)).clip(1, 48)
    for s, k in (("pts", 0.5), ("reb", 0.2), ("ast", 0.12)):
        r[f"{s}_l10"] = r["min_l10"] * k
        champ[s] = champ["minutes"] * k + rng.normal(0, 0.5, n)
        champ[f"{s}_lo"], champ[f"{s}_hi"] = champ[s] * 0.5, champ[s] * 1.5
        r[s] = (0.7 * champ[s] + 0.3 * r[f"{s}_l10"] + rng.normal(0, 1, n)).clip(0)
    return r, champ


def test_postseason_blend_learns_the_mix_and_keeps_ranges_in_order():
    from tipoff.models.postseason_players import PostseasonBlend

    rows, champ = _blend_rows()
    blend = PostseasonBlend.fit(pd.concat([rows, champ.add_prefix("champ_")], axis=1))
    out = blend.apply(rows, champ)
    assert (out["minutes"] <= 48).all()
    for s in ("pts", "reb", "ast"):
        assert (out[f"{s}_lo"] <= out[s]).all() and (out[s] <= out[f"{s}_hi"]).all()
        assert (out[f"{s}_lo"] >= 0).all()
        inside = ((rows[s] >= out[f"{s}_lo"]) & (rows[s] <= out[f"{s}_hi"])).mean()
        assert 0.75 < inside < 0.85
    err = (out["pts"] - rows["pts"]).abs().mean()
    assert err < (rows["pts_l10"] - rows["pts"]).abs().mean()
    # the config round-trips as plain numbers
    again = PostseasonBlend(json.loads(json.dumps(blend.fits))).apply(rows, champ)
    pd.testing.assert_frame_equal(out, again)


def test_a_season_is_projected_from_earlier_postseasons_only():
    from tipoff.models.postseason_players import _one_season

    frames = []
    for i, s in enumerate(("2016-17", "2017-18", "2018-19", "2019-20")):
        rows, champ = _blend_rows(seed=i)
        frames.append(pd.concat([rows, champ.add_prefix("champ_")], axis=1).assign(season=s))
    raw = pd.concat(frames, ignore_index=True)
    changed = raw.copy()
    late = changed["season"] >= "2018-19"
    changed.loc[late, ["minutes", "pts", "reb", "ast"]] += 20
    a, b = (_one_season(x, "2018-19")["blend"] for x in (raw, changed))
    pred = ["minutes", "pts", "pts_lo", "pts_hi", "reb", "ast"]
    pd.testing.assert_frame_equal(a[pred], b[pred])


def test_no_postseason_lines_until_the_blend_is_adopted(tmp_path, monkeypatch):
    from tipoff.models import postseason_players as pp

    monkeypatch.setattr(pp, "CONFIG_PATH", tmp_path / "c.json")
    assert pp.load_blend() is None
    (tmp_path / "c.json").write_text(json.dumps({"show": False, "fits": {}}))
    assert pp.load_blend() is None
    (tmp_path / "c.json").write_text(json.dumps({"show": True, "fits": {}}))
    assert pp.load_blend() is not None
