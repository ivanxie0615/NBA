"""Phase 22: player lines from play-by-play, the live player model's inputs and the game-night
rows."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tipoff.ingest.pbp_players import final_lines, game_lines, lines_at, parse_events
from tipoff.models.live_players import STATS, baseline_final, grade, model_inputs
from tipoff.predict.live_players import inactive_players, lines

HOME, AWAY = 1610612747, 1610612738
HOME_FIVE = [11, 12, 13, 14, 15]
AWAY_FIVE = [21, 22, 23, 24, 25]


class _Doc:
    """A play-by-play document built one action at a time."""

    def __init__(self) -> None:
        self.actions: list[dict] = []
        self.home = self.away = 0

    def add(self, period: int, clock: str, kind: str, pid: int = 0, team: int = 0, **kw) -> None:
        a = {"orderNumber": len(self.actions) + 1, "period": period, "clock": clock,
             "actionType": kind, "personId": pid, "teamId": team, **kw}  # fmt: skip
        if kind in ("2pt", "3pt", "freethrow") and kw.get("shotResult") == "Made":
            pts = {"2pt": 2, "3pt": 3, "freethrow": 1}[kind]
            if team == HOME:
                self.home += pts
            else:
                self.away += pts
        a["scoreHome"], a["scoreAway"] = str(self.home), str(self.away)
        self.actions.append(a)

    def doc(self) -> dict:
        return {"game": {"gameId": "0022600001", "actions": list(self.actions)}}


def _game(through_period: int = 4) -> _Doc:
    d = _Doc()
    d.add(1, "PT12M00.00S", "period", subType="start")
    # Every starter acts in the first minute, so the parser can tell who started.
    for i, p in enumerate(HOME_FIVE):
        d.add(1, f"PT11M{50 - i:02d}.00S", "rebound", p, HOME, subType="defensive")
    for i, p in enumerate(AWAY_FIVE):
        d.add(1, f"PT11M{40 - i:02d}.00S", "rebound", p, AWAY, subType="defensive")
    d.add(1, "PT10M00.00S", "3pt", 11, HOME, shotResult="Made", assistPersonId=12)
    d.add(1, "PT09M00.00S", "foul", 21, AWAY, subType="personal", foulPersonalTotal=1)
    d.add(1, "PT09M00.00S", "freethrow", 11, HOME, shotResult="Made", subType="1 of 1")
    # Player 15 sits at 6:00 of the first; 16 comes in.
    d.add(1, "PT06M00.00S", "substitution", 15, HOME, subType="out")
    d.add(1, "PT06M00.00S", "substitution", 16, HOME, subType="in")
    d.add(1, "PT05M00.00S", "2pt", 16, HOME, shotResult="Made")
    d.add(1, "PT00M00.00S", "period", subType="end")
    for period in range(2, through_period + 1):
        d.add(period, "PT12M00.00S", "period", subType="start")
        d.add(period, "PT00M00.00S", "period", subType="end")
    return d


def test_lines_count_stats_and_minutes():
    ev = parse_events(_game().doc())
    fin = final_lines(ev).set_index("player_id")
    assert fin.loc[11, "pts"] == 4 and fin.loc[12, "ast"] == 1 and fin.loc[16, "pts"] == 2
    assert fin.loc[21, "pf"] == 1 and fin.loc[13, "reb"] == 1
    # 15 played the first 6 minutes; 16 the rest of the game; the other starters all 48.
    assert np.isclose(fin.loc[15, "minutes"], 6.0)
    assert np.isclose(fin.loc[16, "minutes"], 42.0)
    assert np.isclose(fin.loc[11, "minutes"], 48.0)
    assert np.isclose(fin.loc[21, "minutes"], 48.0)


def test_a_line_uses_only_what_happened_by_then():
    """No leakage: a player's line at a moment counts only the actions up to it."""
    ev = parse_events(_game().doc())
    at = lines_at(ev, np.array([60.0, 150.0, 7 * 60 + 1.0])).set_index(["player_id", "elapsed"])
    assert at.loc[(11, 60.0), "pts"] == 0  # his three comes 2 minutes in
    assert at.loc[(11, 150.0), "pts"] == 3
    assert at.loc[(11, 7 * 60 + 1.0), "pts"] == 4
    assert at.loc[(16, 150.0), "minutes"] == 0 and not at.loc[(16, 150.0), "on_floor"]
    assert at.loc[(15, 150.0), "on_floor"]
    # Cutting the document at a moment gives the same line as the full game read at it.
    cut = _game()
    cut.actions = [a for a in cut.actions if a["period"] == 1 and a["clock"] >= "PT09M00.00S"]
    early = final_lines(parse_events(cut.doc())).set_index("player_id")
    assert early.loc[11, "pts"] == at.loc[(11, 7 * 60 + 1.0), "pts"]


def test_combined_substitution_from_2019_20():
    """Some 2019-20 games record a substitution as one "out" action naming the incoming player."""
    d = _game()
    i = next(i for i, a in enumerate(d.actions) if a["actionType"] == "substitution")
    out = {**d.actions[i], "subsInPersonId": 16}
    d.actions = [*d.actions[:i], out, *d.actions[i + 2 :]]
    fin = final_lines(parse_events(d.doc())).set_index("player_id")
    assert np.isclose(fin.loc[16, "minutes"], 42.0) and np.isclose(fin.loc[15, "minutes"], 6.0)


def test_game_lines_check_against_the_box_score():
    doc = _game().doc()
    fin = final_lines(parse_events(doc))
    box = fin.rename(columns={})[["player_id", "pts", "reb", "ast", "minutes"]].copy()
    box["minutes"] = box["minutes"].round()
    grid, why = game_lines(doc, box)
    assert why == "ok" and grid["elapsed"].max() < 48 * 60
    assert grid.groupby("player_id")["final_pts"].agg(lambda x: x.min() == x.max()).all()
    bad = box.copy()
    bad.loc[bad["player_id"] == 11, "pts"] = 10
    assert game_lines(doc, bad) == (None, "stats")


def _rows(**over) -> pd.DataFrame:
    base = {"player_id": 11, "team_id": HOME, "elapsed": 1440.0, "seconds_left": 1440.0,
            "overtime": 0.0, "margin": 4.0, "minutes": 16.0, "pf": 2.0, "on_floor": True,
            "pts": 10.0, "reb": 3.0, "ast": 2.0, "proj_minutes": 32.0, "proj_pts": 20.0,
            "proj_reb": 6.0, "proj_ast": 4.0, "final_pts": 22.0, "final_reb": 6.0,
            "final_ast": 3.0, "weight": 1.0}  # fmt: skip
    return pd.DataFrame([{**base, **over}])


def test_baselines():
    r = _rows()
    # Pregame alone: 20; so far + rate: 10 + (20/32) * 16 = 20.
    assert baseline_final(r, "pregame", "pts")[0] == 20
    assert np.isclose(baseline_final(r, "rate", "pts")[0], 20.0)
    # Already past his projection: the pregame baseline never goes below what he has.
    assert baseline_final(_rows(pts=25.0), "pregame", "pts")[0] == 25
    x = model_inputs(_rows(minutes=40.0))
    assert x["proj_minutes_left"].iloc[0] == 0  # played past his projected minutes
    g = grade(r, {"pts": np.array([20.0]), "reb": np.array([6.0]), "ast": np.array([4.0])})
    assert g["pts_mae"] == 2 and g["reb_mae"] == 0 and g["ast_mae"] == 1


class _Model:
    version = "live-player-test"

    def predict(self, rows: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=rows.index)
        for s in STATS:
            out[s] = rows[s] + 1.0
            out[f"{s}_lo"] = rows[s]
            out[f"{s}_hi"] = rows[s] + 3.0
        return out


def test_game_night_rows():
    proj = pd.DataFrame({"player_id": [11, 16, 99], "team_id": [HOME, HOME, AWAY],
                         "proj_minutes": [34.0, 20.0, 25.0], "proj_pts": [22.0, 8.0, 10.0],
                         "proj_reb": [5.0, 3.0, 4.0], "proj_ast": [6.0, 1.0, 2.0]})  # fmt: skip
    d = _game(through_period=1)
    d.actions = [a for a in d.actions if a.get("subType") != "end"]
    out = lines(d.doc(), proj, HOME, _Model())
    by = {p["playerId"]: p for p in out["players"]}
    assert out["period"] == 1 and not out["is_final"]
    assert by[11]["pts"] == 4 and by[11]["projPts"] == 5.0 and by[11]["projPtsHi"] == 7.0
    assert by[16]["onFloor"] and by[16]["pts"] == 2
    # A projected player who hasn't appeared yet still gets a row, at zero.
    assert by[99]["minutes"] == 0 and by[99]["pts"] == 0 and not by[99]["onFloor"]
    done = lines(_game().doc(), proj, HOME, _Model(), final=True)
    by = {p["playerId"]: p for p in done["players"]}
    assert done["is_final"] and by[11]["projPts"] == by[11]["pts"] == 4


def test_a_late_scratch_is_out():
    proj = pd.DataFrame({"player_id": [11, 98, 99], "team_id": [HOME, HOME, AWAY],
                         "proj_minutes": [34.0, 20.0, 25.0], "proj_pts": [22.0, 8.0, 10.0],
                         "proj_reb": [5.0, 3.0, 4.0], "proj_ast": [6.0, 1.0, 2.0]})  # fmt: skip
    box = {"game": {"gameStatus": 2, "homeTeam": {"players": [
        {"personId": 11, "status": "ACTIVE", "played": "1"},
        {"personId": 98, "status": "ACTIVE", "played": "0"}]},
        "awayTeam": {"players": [
            {"personId": 99, "status": "INACTIVE", "played": "0"}]}}}  # fmt: skip
    assert inactive_players(box) == {99}
    assert inactive_players({"game": {**box["game"], "gameStatus": 1}}) is None
    d = _game(through_period=1)
    d.actions = [a for a in d.actions if a.get("subType") != "end"]
    by = {
        p["playerId"]: p for p in lines(d.doc(), proj, HOME, _Model(), False, {99, 11})["players"]
    }
    assert by[99]["out"] and by[99]["projPts"] == by[99]["projPtsHi"] == 0
    # Dressed but not in yet: still projected. In the game: never out, whatever the list says.
    assert not by[98]["out"] and by[98]["projPts"] == 1.0
    assert not by[11]["out"] and by[11]["projPts"] == 5.0
