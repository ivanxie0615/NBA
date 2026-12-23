"""The live player lines on play-in and playoff games (Phase 25).

The live player model (``models/live_players.py``) trains on regular-season games only. Playoff
starters play longer and the bench less, so it's checked here before the site shows it:

- **Starting point:** the postseason player lines the site publishes (``PostseasonBlend``), each
  postseason's from what earlier ones taught.
- **Walk-forward:** for each postseason 2020-21..2024-25, the live recipe fit on every regular
  season from 2019-20 through that one (all played before it), graded at every minute of play.
- **Rule, fixed before the first run:** shown only if the projected final beats both baselines (the
  pregame line alone; so far plus the pregame rate) on points, rebounds and assists, pooled. The
  ranges' width is rescaled on earlier postseasons for a stat only if that brings its coverage
  closer to 80% (from the second postseason on).

``validate`` writes ``ml/config/postseason_live_players.json`` and
``ml/reports/postseason_live_players_validation.md``. ``final_test`` is the one-time 2025-26
postseason test.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import mlflow
import numpy as np
import pandas as pd

from tipoff.config import CONFIG_DIR, REPORTS_DIR, STAGED_DIR
from tipoff.ingest.pbp_players import load_player_lines
from tipoff.models.final import TestAlreadyRunError
from tipoff.models.live_players import (
    COVERAGE,
    LIVE_PLAYERS_DIR,
    STATS,
    TEST_SEASON,
    TRAIN_SEASONS,
    VALID_SEASON,
    baseline_final,
    game_margins,
    grade,
    training_rows,
)
from tipoff.models.train_baselines import setup_mlflow
from tipoff.models.train_live_players import EXPERIMENT, _coverage_table, fit_recipe, load_config

CONFIG_PATH = CONFIG_DIR / "postseason_live_players.json"
REPORT_PATH = REPORTS_DIR / "postseason_live_players_validation.md"
MARKER_PATH = REPORTS_DIR / f"test_postseason_live_player_{TEST_SEASON}.json"
CACHE_PATH = LIVE_PLAYERS_DIR / "postseason_validation.parquet"
SEASONS = ("2020-21", "2021-22", "2022-23", "2023-24", "2024-25")
BASELINES = {"pregame": "Pregame line alone", "rate": "So far + pregame rate"}
KEEP = ["game_id", "player_id", "team_id", "season", "elapsed", "overtime", "weight", *STATS,
        *(f"final_{s}" for s in STATS)]  # fmt: skip


def shown() -> bool:
    """Whether the live lines are on for play-in and playoff games."""
    return CONFIG_PATH.exists() and bool(json.loads(CONFIG_PATH.read_text())["show"])


def range_scale() -> dict[str, float]:
    """What to multiply the model's own range scales by on a postseason game."""
    return json.loads(CONFIG_PATH.read_text())["range_scale"] if CONFIG_PATH.exists() else {}


def postseason_grid(season: str, feats: pd.DataFrame, pred: pd.DataFrame) -> pd.DataFrame:
    """A postseason's minute grid for each team's top 8, from its published-style lines."""
    from tipoff.predict.players import top_players

    top = top_players(feats, pred)
    cols = [f"proj_{c}" for c in ("minutes", *STATS)]
    pregame = top[["game_id", "player_id", "team_id", *cols]].assign(season=season)
    lines = load_player_lines([season], postseason=True)
    games = pd.read_parquet(STAGED_DIR / "games.parquet")[["game_id", "home_team_id", "season"]]
    return training_rows(lines, pregame, game_margins(lines, [season]), games)


def seasons_through(last: str) -> list[str]:
    return [s for s in (*TRAIN_SEASONS, VALID_SEASON, TEST_SEASON) if s <= last]


def project(rows: pd.DataFrame, model) -> pd.DataFrame:
    """The graded columns with the model's finals (``m_*``) and both baselines'."""
    out = pd.concat([rows[KEEP], model.predict(rows).add_prefix("m_")], axis=1)
    for kind in BASELINES:
        for s in STATS:
            out[f"{kind}_{s}"] = baseline_final(rows, kind, s)
    return out


def rescale(p: pd.DataFrame, scale: dict[str, float]) -> pd.DataFrame:
    """The ranges' width around the projection times ``scale`` (never below the line so far)."""
    out = p.copy()
    for s, f in scale.items():
        mid = out[f"m_{s}"]
        out[f"m_{s}_lo"] = np.maximum(mid - f * (mid - out[f"m_{s}_lo"]), out[s])
        out[f"m_{s}_hi"] = mid + f * (out[f"m_{s}_hi"] - mid)
    return out


def best_scale(p: pd.DataFrame, stat: str) -> float:
    """The narrowest extra scale whose ranges hold ``COVERAGE`` of the finals."""
    for f in np.round(np.arange(0.5, 2.01, 0.02), 2):
        if score(rescale(p, {stat: float(f)}))[f"{stat}_cover"] >= COVERAGE:
            return float(f)
    return 2.0


def score(p: pd.DataFrame, kind: str = "m") -> dict[str, float]:
    ranges = {s: (p[f"m_{s}_lo"].to_numpy(), p[f"m_{s}_hi"].to_numpy()) for s in STATS}
    return grade(p, {s: p[f"{kind}_{s}"].to_numpy(float) for s in STATS},
                 ranges if kind == "m" else None)  # fmt: skip


def walk_forward(refresh: bool = False, progress=print) -> pd.DataFrame:
    if CACHE_PATH.exists() and not refresh:
        return pd.read_parquet(CACHE_PATH)
    from tipoff.models.players import load_config as player_config
    from tipoff.models.players import load_player_features
    from tipoff.models.postseason_players import VALID_SEASONS, _one_season, raw_projections

    regular, meta = load_player_features()
    raw = raw_projections(VALID_SEASONS, regular, player_config(), meta["features_hash"])
    del regular
    out, model = [], None
    for season in SEASONS:
        blend = _one_season(raw, season)["blend"]
        rows = postseason_grid(season, raw.loc[blend.index], blend)
        model = fit_recipe(load_config(), seasons_through(season), held=model)
        out.append(project(rows, model))
        progress(f"{season}: {rows['game_id'].nunique()} games")
    done = pd.concat(out, ignore_index=True)
    done.to_parquet(CACHE_PATH, index=False)
    return done


def _row(name: str, s: dict[str, float]) -> str:
    return f"| {name} | " + " | ".join(f"{s[f'{st}_mae']:.3f}" for st in STATS) + " |"


HEAD = ("| Projected final (mean absolute error) | Points | Rebounds | Assists |\n"
        "|---|---:|---:|---:|")  # fmt: skip


def validate(log_to_mlflow: bool = True, refresh: bool = False) -> dict[str, Any]:
    p = walk_forward(refresh)
    pooled = {"m": score(p), **{k: score(p, k) for k in BASELINES}}
    show = all(pooled["m"][f"{s}_mae"] < min(pooled[k][f"{s}_mae"] for k in BASELINES)
               for s in STATS)  # fmt: skip
    later = p[p["season"] > SEASONS[0]]
    moved = pd.concat([rescale(now, {s: best_scale(p[p["season"] < season], s) for s in STATS})
                       for season, now in later.groupby("season")])  # fmt: skip
    before, after = score(later), score(moved)
    miss = lambda sc, s: abs(sc[f"{s}_cover"] - COVERAGE)  # noqa: E731
    adopt = {s: miss(after, s) < miss(before, s) for s in STATS}
    scale = {s: best_scale(p, s) if adopt[s] else 1.0 for s in STATS}
    n_games, n_pg = p["game_id"].nunique(), p.groupby(["game_id", "player_id"]).ngroups
    cfg = {"show": show, "range_scale": scale, "selected_on": f"{SEASONS[0]}..{SEASONS[-1]}",
           "n_games": int(n_games), "n_player_games": int(n_pg),
           "pooled": {k: {m: round(v, 4) for m, v in d.items()} for k, d in pooled.items()},
           "coverage_later": {"as_is": {s: round(before[f"{s}_cover"], 4) for s in STATS},
                              "rescaled": {s: round(after[f"{s}_cover"], 4) for s in STATS}},
           }  # fmt: skip
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")
    per = "\n".join(
        _row(f"{season}: live model", score(g))
        + "\n"
        + "\n".join(_row(f"{season}: {v.lower()}", score(g, k)) for k, v in BASELINES.items())
        for season, g in p.groupby("season")
    )
    quarter = np.minimum(p["elapsed"] // 720, 4)
    by_q = "\n".join(
        f"| {'overtime' if q == 4 else f'quarter {int(q) + 1}'} | "
        + " | ".join(f"{score(g, k)['pts_mae']:.2f}" for k in ("m", *BASELINES))
        + " |"
        for q, g in p.groupby(quarter)
    )
    REPORT_PATH.write_text(
        "# Live player lines on the postseason (Phase 25)\n\n"
        f"Play-in and playoff games of {SEASONS[0]}..{SEASONS[-1]}: {n_games} games, {n_pg:,} "
        "projected player-games (each team's top 8), graded at every minute of play, each "
        "player-game weighing the same. The live recipe is fit on every regular season from "
        "2019-20 through each one, and starts from the postseason lines the site publishes, "
        "learned on earlier postseasons only.\n\n"
        f"{HEAD}\n{_row('**Live model**', pooled['m'])}\n"
        + "\n".join(_row(v, pooled[k]) for k, v in BASELINES.items())
        + f"\n\nRule, fixed before the run: shown only if the live model beats both baselines on "
        f"every stat. **{'Shown' if show else 'Not shown'}.**\n\n"
        f"## By quarter (points)\n\n| | Live model | {' | '.join(BASELINES.values())} |\n"
        f"|---|---:|---:|---:|\n{by_q}\n\n## By postseason\n\n{HEAD}\n{per}\n\n"
        f"## Ranges\n\nAs the model gives them ({SEASONS[1]}..{SEASONS[-1]}):\n\n"
        f"{_coverage_table(before)}\n\nWidth rescaled on earlier postseasons:\n\n"
        f"{_coverage_table(after)}\n\nExtra scale used: "
        + ", ".join(f"{s} x{v:.2f}" for s, v in scale.items())
        + ".\n"
    )
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name="phase25: live player lines on postseasons"):
            mlflow.set_tags({"kind": "validation", "phase": "25"})
            mlflow.log_params({"seasons": f"{SEASONS[0]}..{SEASONS[-1]}", "show": show})
            for k, d in pooled.items():
                mlflow.log_metrics({f"{k}_{m}": v for m, v in d.items()})
            mlflow.log_artifact(str(REPORT_PATH))
    return cfg


def final_test(force: bool = False, log_to_mlflow: bool = True) -> dict[str, Any]:
    """The one-time 2025-26 postseason test: the recipe fit on 2019-20..2025-26 regular seasons."""
    from tipoff.models.postseason_players import season_blend

    if MARKER_PATH.exists() and not force:
        raise TestAlreadyRunError(
            f"The {TEST_SEASON} postseason live player test already ran ({MARKER_PATH.name}). "
            "Pass --force-retest only for a new major version."
        )
    if not shown():
        raise RuntimeError("Not adopted on the validation postseasons: nothing to test.")
    feats, pred = season_blend(TEST_SEASON)
    rows = postseason_grid(TEST_SEASON, feats, pred)
    p = rescale(project(rows, fit_recipe(load_config(), seasons_through(TEST_SEASON))),
                range_scale())  # fmt: skip
    scored = {"m": score(p), **{k: score(p, k) for k in BASELINES}}
    n_games, n_pg = p["game_id"].nunique(), p.groupby(["game_id", "player_id"]).ngroups
    (REPORTS_DIR / f"test_postseason_live_player_{TEST_SEASON}.md").write_text(
        f"# Live player lines: the {TEST_SEASON} postseason test\n\nRun once, after the choice on "
        f"{SEASONS[0]}..{SEASONS[-1]}. {n_games} games, {n_pg:,} player-games.\n\n{HEAD}\n"
        f"{_row('**Live model**', scored['m'])}\n"
        + "\n".join(_row(v, scored[k]) for k, v in BASELINES.items())
        + f"\n\n{_coverage_table(scored['m'])}\n"
    )
    result = {"ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
              "test_season": TEST_SEASON, "n_games": int(n_games), "n_player_games": int(n_pg),
              "overall": {k: {m: round(v, 4) for m, v in d.items()}
                          for k, d in scored.items()}}  # fmt: skip
    MARKER_PATH.write_text(json.dumps(result, indent=2) + "\n")
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name=f"phase25: postseason live player test {TEST_SEASON}"):
            mlflow.set_tags({"kind": "test", "phase": "25"})
            for k, d in scored.items():
                mlflow.log_metrics({f"test_{k}_{m}": v for m, v in d.items()})
            mlflow.log_artifact(str(MARKER_PATH))
    return result
