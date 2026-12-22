"""Live player lines in Postgres (Phase 22): the game-night loop writes the projected players'
lines next to the win probability, against the real migrations. Skipped without the local test
database."""

from datetime import timedelta

from sqlalchemy import text

from test_db import BOS, NOW, NYK, engine  # noqa: F401  (the fixture)
from test_db_live import Clock, Margin, _board, _published
from test_db_players import _proj
from tipoff.ingest.http import PermanentHTTPError
from tipoff.ingest.nba_cdn import SCOREBOARD_URL
from tipoff.predict.live import run_live
from tipoff.publish.players import publish_projections

GID = "0022600111"


class PlusOne:
    """A stand-in live player model: one more of everything than he has."""

    version = "live-player-test"

    def predict(self, rows):
        out = rows[["pts", "reb", "ast"]].astype(float) + 1.0
        for s in ("pts", "reb", "ast"):
            out[f"{s}_lo"] = rows[s].astype(float)
            out[f"{s}_hi"] = rows[s].astype(float) + 2.0
        return out


def _doc(n_made):
    """Player 1 (BOS) makes ``n_made`` twos; player 2 (NYK) grabs a rebound."""
    acts = [{"orderNumber": 1, "period": 1, "clock": "PT12M00.00S", "actionType": "period",
             "subType": "start", "personId": 0, "teamId": 0, "scoreHome": "0",
             "scoreAway": "0"},
            {"orderNumber": 2, "period": 1, "clock": "PT11M50.00S", "actionType": "rebound",
             "subType": "defensive", "personId": 2, "teamId": NYK, "scoreHome": "0",
             "scoreAway": "0"}]  # fmt: skip
    for i in range(n_made):
        acts.append({"orderNumber": 10 + i, "period": 1, "clock": f"PT{10 - i}M00.00S",
                     "actionType": "2pt", "shotResult": "Made", "personId": 1, "teamId": BOS,
                     "scoreHome": str(2 * (i + 1)), "scoreAway": "0"})  # fmt: skip
    return {"game": {"gameId": GID, "actions": acts}}


def _box(out):
    """Players 1 and 3 (BOS) and 2 (NYK), with ``out`` not dressed."""

    def p(i):
        return {"personId": i, "status": "INACTIVE" if i in out else "ACTIVE",
                "played": "0" if i in out else "1"}  # fmt: skip

    return {"game": {"gameStatus": 2, "homeTeam": {"players": [p(1), p(3)]},
                     "awayTeam": {"players": [p(2)]}}}  # fmt: skip


def test_game_night_loop_writes_player_lines(engine):  # noqa: F811
    tip = NOW - timedelta(minutes=30)
    # Projections are published before tip-off; then the game starts.
    publish_projections(engine, _proj(GID, NOW + timedelta(hours=3), [1, 2, 3]))
    _published(engine, [GID], prob=0.6)
    boards = iter([_board([(GID, 2, tip, 4, 0)]), _board([(GID, 3, tip, 6, 0)]),
                   _board([(GID, 3, tip, 6, 0)])])  # fmt: skip
    docs = [_doc(2), _doc(3)]

    boxes = [None, _box(out=[3])]  # not up on the first loop; read once after that

    def fetch(url):
        if url == SCOREBOARD_URL:
            return next(boards)
        if "boxscore" in url:
            box = boxes.pop(0)
            if box is None:
                raise PermanentHTTPError("403")
            return box
        return docs.pop(0)

    clock = Clock()
    run = run_live(engine, Margin(), fetch=fetch, clock=clock, sleep=clock.sleep,
                   player_model=PlusOne())  # fmt: skip
    assert run.player_lines == 2 and run.finished == {GID}
    with engine.connect() as conn:
        row = conn.execute(text("select * from live_player_lines")).mappings().one()
        sql = "select kind from model_versions where model_version = 'live-player-test'"
        kind = conn.execute(text(sql)).scalar_one()
    assert row["game_id"] == GID and row["is_final"] and kind == "live-player"
    by = {p["playerId"]: p for p in row["players"]}
    assert set(by) == {1, 2, 3}  # every projected player, appeared or not
    # Final: the projection is the line itself.
    assert by[1]["pts"] == 6 and by[1]["projPts"] == by[1]["projPtsHi"] == 6
    assert by[2]["reb"] == 1 and by[3]["pts"] == 0
    # The box score was missing at first, which never stops the lines; then it says 3 is out.
    assert not boxes and by[3]["out"] and not by[1]["out"]
