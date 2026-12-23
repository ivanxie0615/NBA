"""Phase 25: the live player lines' check on past postseasons, and their gate on game night."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from tipoff.models import postseason_live_players as plp
from tipoff.models.live_players import STATS
from tipoff.predict import live


def _graded(width: float, n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    out = {"game_id": [f"g{i}" for i in range(n)], "weight": 1.0}
    for s in STATS:
        final = rng.normal(20, 5, n).round()
        out |= {s: 0.0, f"final_{s}": final, f"m_{s}": 20.0, f"m_{s}_lo": 20.0 - width,
                f"m_{s}_hi": 20.0 + width}  # fmt: skip
    return pd.DataFrame(out)


def test_best_scale_brings_the_ranges_to_80_percent():
    p = _graded(width=4.0)  # about 1.28 sd would be needed: 6.4
    f = plp.best_scale(p, "pts")
    assert 1.3 < f < 1.8
    assert plp.score(plp.rescale(p, {"pts": f}))["pts_cover"] >= 0.8
    # Never below what he already has.
    low = plp.rescale(p.assign(pts=18.0), {"pts": 2.0})
    assert (low["m_pts_lo"] >= 18.0).all()


def test_only_seasons_already_played_train_a_postseason():
    assert plp.seasons_through("2020-21") == ["2019-20", "2020-21"]
    assert plp.seasons_through("2024-25")[-1] == "2024-25"


@pytest.mark.parametrize("show", [True, False])
def test_playoff_games_get_lines_only_when_shown(tmp_path, monkeypatch, show):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"show": show, "range_scale": {"pts": 1.1}}))
    monkeypatch.setattr(plp, "CONFIG_PATH", cfg)
    asked = []
    monkeypatch.setattr("tipoff.predict.live_players.published_projections",
                        lambda engine, ids: asked.extend(ids) or {})  # fmt: skip
    live._projections(None, pd.DataFrame({"game_id": ["0022600001", "0042600101", "0052600101"]}))
    assert asked == (["0022600001", "0042600101", "0052600101"] if show else ["0022600001"])
    assert plp.range_scale() == {"pts": 1.1}
