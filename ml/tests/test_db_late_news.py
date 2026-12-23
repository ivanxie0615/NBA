"""The late-news job's view of today's games (predict/late_news.py), against the real migrations.
Skipped without the local test database."""

from datetime import timedelta

import pandas as pd
from sqlalchemy import text

from test_db import NOW, _pred, engine  # noqa: F401  (the fixture)
from tipoff.predict.late_news import upcoming_picks
from tipoff.publish.publish import publish


def test_only_todays_unstarted_games_with_a_live_pick(engine):  # noqa: F811
    tip = NOW + timedelta(hours=1)
    ids = [f"002260010{i}" for i in range(5)]
    publish(engine, pd.DataFrame([_pred(g, tip, prob=0.61) for g in ids]))
    with engine.begin() as conn:
        run = lambda sql: conn.execute(text(sql))  # noqa: E731
        run("update games set tipoff_utc = now() - interval '5 minutes' "
            "where game_id = '0022600101'")  # fmt: skip
        run("update games set status = 'postponed' where game_id = '0022600102'")
        run("delete from game_predictions where game_id = '0022600103'")
        run("update games set game_date = game_date + 1 where game_id = '0022600104'")
    got = upcoming_picks(engine, tip.date(), NOW)
    assert got["game_id"].tolist() == ["0022600100"]
    assert abs(got["home_win_prob"].iloc[0] - 0.61) < 1e-6
    assert got["tipoff_utc"].iloc[0] == pd.Timestamp(tip)
