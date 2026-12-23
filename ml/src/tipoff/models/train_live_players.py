"""Pick, test and register the live player-line model (Phase 22).

- ``select``: fit each candidate's point models on 2019-20..2023-24, grade the projected final on
  the 2024-25 minute grid next to the two baselines (the pregame projection alone; so far plus the
  pregame per-minute rate), then fit the winner's ranges and check their coverage. Writes
  ``ml/config/live_player_model.json`` and ``ml/reports/live_player_selection_validation.md``,
  logs to MLflow.
- ``final_test``: the one-time 2025-26 test (the recipe fit on 2019-20..2024-25). Picks nothing.
- ``train_live_player_champion``: fit on 2019-20..2025-26, register
  ``tipoff-live-player@champion``.

The ranges' correction (a scale on their width) always comes from the last season of a fit held
out: the recipe fit on the earlier seasons, scored on that one. Training rows are every other
minute of play (every minute for grading); each player-game weighs the same.
"""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import mlflow
import mlflow.pyfunc
import numpy as np
import pandas as pd

from tipoff.config import ML_DIR, REPORTS_DIR, STAGED_DIR
from tipoff.ingest.pbp_players import load_player_lines
from tipoff.models.final import TestAlreadyRunError
from tipoff.models.live_players import (
    STATS,
    TEST_SEASON,
    TRAIN_SEASONS,
    VALID_SEASON,
    LivePlayerModel,
    baseline_final,
    by_minute,
    game_margins,
    grade,
    load_pregame,
    training_rows,
)
from tipoff.models.train_baselines import setup_mlflow

EXPERIMENT = "tipoff-live-player"
REGISTERED_MODEL = "tipoff-live-player"
CONFIG_PATH = ML_DIR / "config" / "live_player_model.json"
REPORT_PATH = REPORTS_DIR / "live_player_selection_validation.md"
MARKER_PATH = REPORTS_DIR / f"test_live_player_{TEST_SEASON}.json"
TRAIN_STEP = 2  # minutes between training rows
CANDIDATES: dict[str, dict] = {
    "ridge": {"kind": "ridge", "params": {"alpha": 1.0}},
    "lgbm-31": {"kind": "lgbm", "params": {"num_leaves": 31}},
    "lgbm-63": {"kind": "lgbm", "params": {"num_leaves": 63}},
}
BASELINES = {"pregame": "Pregame projection alone", "rate": "So far + pregame rate"}
LABELS = {"ridge": "Ridge", "lgbm-31": "LightGBM (31 leaves)", "lgbm-63": "LightGBM (63 leaves)",
          **BASELINES}  # fmt: skip


def season_rows(seasons: list[str] | tuple[str, ...], step: int = 1) -> pd.DataFrame:
    lines = load_player_lines(list(seasons))
    if step > 1:
        lines = lines[(lines["elapsed"] / 60) % step == 0]
    games = pd.read_parquet(STAGED_DIR / "games.parquet")[["game_id", "home_team_id", "season"]]
    state = game_margins(lines, list(seasons))
    return training_rows(lines, load_pregame(), state, games).reset_index(drop=True)


def fit_recipe(cfg: dict[str, Any], seasons: list[str] | tuple[str, ...],
               held: LivePlayerModel | None = None) -> LivePlayerModel:  # fmt: skip
    """The recipe on ``seasons``: point and quantile models on all of them, the ranges' correction
    from a fit on all but the last, scored on the last. ``held``: that fit, when it's already
    there (a walk-forward's model for the season before)."""
    seasons = list(seasons)
    if held is None:
        held = LivePlayerModel(cfg["kind"], dict(cfg["params"]))
        held.fit(season_rows(seasons[:-1], TRAIN_STEP))
    scale = held.calibrate(season_rows(seasons[-1:], TRAIN_STEP))
    model = LivePlayerModel(cfg["kind"], dict(cfg["params"]))
    model.fit(season_rows(seasons, TRAIN_STEP))
    model.scale = scale
    return model


def _finals(rows: pd.DataFrame, model: LivePlayerModel | None, kind: str | None = None):
    if model is None:
        return {s: baseline_final(rows, kind, s) for s in STATS}, None
    p = model.predict(rows)
    finals = {s: p[s].to_numpy() for s in STATS}
    ranges = ({s: (p[f"{s}_lo"].to_numpy(), p[f"{s}_hi"].to_numpy()) for s in STATS}
              if f"{STATS[0]}_lo" in p else None)  # fmt: skip
    return finals, ranges


def _table(rows: pd.DataFrame, scored: dict[str, dict], keys: list[str], bold: str) -> str:
    out = ["| Model | Points | Rebounds | Assists |", "|---|---:|---:|---:|"]
    for k in keys:
        name = f"**{LABELS[k]}**" if k == bold else LABELS[k]
        out.append(f"| {name} | " + " | ".join(f"{scored[k][f'{s}_mae']:.3f}" for s in STATS)
                   + " |")  # fmt: skip
    return "\n".join(out)


def _minute_table(rows: pd.DataFrame, finals: dict[str, dict], keys: list[str]) -> str:
    tabs = {k: by_minute(rows, finals[k]) for k in keys}
    first = tabs[keys[0]]
    out = ["| Minutes | " + " | ".join(LABELS[k] for k in keys) + " |",
           "|---|" + "---:|" * len(keys)]  # fmt: skip
    for i, band in enumerate(first["minutes"]):
        out.append(f"| {band} | " + " | ".join(
            f"{tabs[k]['pts'].iloc[i]:.2f} / {tabs[k]['reb'].iloc[i]:.2f} / "
            f"{tabs[k]['ast'].iloc[i]:.2f}" for k in keys) + " |")  # fmt: skip
    return "\n".join(out)


def _coverage_table(cover: dict[str, float]) -> str:
    return ("| | Points | Rebounds | Assists |\n|---|---:|---:|---:|\n| Share of 80% ranges "
            "holding the final line | " + " | ".join(f"{cover[f'{s}_cover']:.1%}" for s in STATS)
            + " |")  # fmt: skip


def select(log_to_mlflow: bool = True) -> dict[str, Any]:
    train = season_rows(TRAIN_SEASONS, TRAIN_STEP)
    valid = season_rows([VALID_SEASON])
    finals, scored = {}, {}
    for k in BASELINES:
        finals[k], _ = _finals(valid, None, k)
        scored[k] = grade(valid, finals[k])
    for name, c in CANDIDATES.items():
        m = LivePlayerModel(c["kind"], dict(c["params"])).fit(train, ranges=False)
        finals[name], _ = _finals(valid, m)
        scored[name] = grade(valid, finals[name])
    # Points weigh most: the stat with the largest errors. Pick on the sum of each stat's error
    # relative to the better baseline, so all three count.
    best_base = {s: min(scored[k][f"{s}_mae"] for k in BASELINES) for s in STATS}
    rel = {k: float(np.mean([scored[k][f"{s}_mae"] / best_base[s] for s in STATS]))
           for k in CANDIDATES}  # fmt: skip
    champion = min(CANDIDATES, key=rel.get)
    cfg = {"champion": champion, **CANDIDATES[champion]}
    model = fit_recipe(cfg, TRAIN_SEASONS)
    f_c, r_c = _finals(valid, model)
    cover = grade(valid, f_c, r_c)
    cfg = {
        **cfg, "selected_on": VALID_SEASON, "trained_on": list(TRAIN_SEASONS),
        "valid": {k: {m: round(v, 4) for m, v in scored[k].items()} for k in scored},
        "valid_relative": {k: round(v, 4) for k, v in rel.items()},
        "valid_coverage": {s: round(cover[f"{s}_cover"], 4) for s in STATS},
        "range_scale": {s: round(v, 4) for s, v in model.scale.items()},
        "n_train_player_games": int(train.groupby(["game_id", "player_id"]).ngroups),
        "n_valid_player_games": int(valid.groupby(["game_id", "player_id"]).ngroups),
        "n_valid_games": int(valid["game_id"].nunique()),
    }  # fmt: skip
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")

    keys = [*BASELINES, *CANDIDATES]
    REPORT_PATH.write_text(
        f"# Live player lines: model selection on {VALID_SEASON}\n\n"
        f"Fit on {TRAIN_SEASONS[0]}..{TRAIN_SEASONS[-1]} ({cfg['n_train_player_games']:,} "
        f"projected player-games, every other minute of play); graded on each {VALID_SEASON} "
        f"projected player's projected final line at every minute of play "
        f"({cfg['n_valid_player_games']:,} player-games in {cfg['n_valid_games']:,} games), each "
        f"player-game weighing the same. The pregame projection is out of time for every game: "
        f"the player recipe fit on earlier seasons only.\n\n"
        "## Projected final line (mean absolute error)\n\n"
        + _table(valid, scored, keys, champion)
        + "\n\nPicked on the mean of each stat's error relative to the better baseline: "
        + ", ".join(f"{LABELS[k]} {v:.3f}" for k, v in rel.items())
        + ".\n\n## By minute of the game (points / rebounds / assists)\n\n"
        + _minute_table(valid, finals, keys)
        + f"\n\n## Ranges: {LABELS[champion]}\n\n"
        f"Quantile models (10% and 90%) of what's left, each range's width scaled to the "
        f"narrowest that holds 80% on {TRAIN_SEASONS[-1]} held out (fit on {TRAIN_SEASONS[0]}.."
        f"{TRAIN_SEASONS[-2]}): "
        + ", ".join(f"{s} x{v:.2f}" for s, v in model.scale.items())
        + ". Graded at every minute on the ranges rounded as the site shows them; a final line "
        "on the edge of its range counts as inside.\n\n" + _coverage_table(cover) + "\n"
    )
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name="phase22: live player model selection"):
            mlflow.set_tags({"kind": "selection", "phase": "22", "champion": champion})
            mlflow.log_params({"train": f"{TRAIN_SEASONS[0]}..{TRAIN_SEASONS[-1]}",
                               "valid": VALID_SEASON, "train_step": TRAIN_STEP,
                               "n_train_player_games": cfg["n_train_player_games"]})  # fmt: skip
            for k, m in scored.items():
                mlflow.log_metrics({f"{k}_{n}": v for n, v in m.items()})
            mlflow.log_metrics({f"champion_{n}": v for n, v in cover.items() if "cover" in n})
            mlflow.log_artifact(str(CONFIG_PATH))
            mlflow.log_artifact(str(REPORT_PATH))
    return {**cfg, "report": str(REPORT_PATH)}


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError("Run `tipoff train --only live-player` first.")
    return json.loads(CONFIG_PATH.read_text())


def final_test(force: bool = False, log_to_mlflow: bool = True) -> dict[str, Any]:
    """The one-time 2025-26 test: the chosen recipe fit on 2019-20..2024-25."""
    if MARKER_PATH.exists() and not force:
        raise TestAlreadyRunError(
            f"The {TEST_SEASON} live player test already ran ({MARKER_PATH.name}). "
            "Pass --force-retest only for a new major version."
        )
    cfg = load_config()
    model = fit_recipe(cfg, [*TRAIN_SEASONS, VALID_SEASON])
    test = season_rows([TEST_SEASON])
    finals, scored = {}, {}
    for k in BASELINES:
        finals[k], _ = _finals(test, None, k)
        scored[k] = grade(test, finals[k])
    finals["champion"], ranges = _finals(test, model)
    scored["champion"] = grade(test, finals["champion"], ranges)
    LABELS["champion"] = LABELS[cfg["champion"]]
    keys = [*BASELINES, "champion"]
    (REPORTS_DIR / f"test_live_player_{TEST_SEASON}.md").write_text(
        f"# Live player lines: test on {TEST_SEASON}\n\n"
        f"Run once, after selection ({LABELS[cfg['champion']]}, picked on {VALID_SEASON}). Fit on "
        f"{TRAIN_SEASONS[0]}..{VALID_SEASON} (ranges corrected on {VALID_SEASON} held out); "
        f"graded on every {TEST_SEASON} projected player's projected final at each minute "
        f"({int(test.groupby(['game_id', 'player_id']).ngroups):,} player-games).\n\n"
        "## Projected final line (mean absolute error)\n\n"
        + _table(test, scored, keys, "champion")
        + "\n\n## By minute of the game (points / rebounds / assists)\n\n"
        + _minute_table(test, finals, keys)
        + "\n\n## Ranges\n\n"
        + _coverage_table(scored["champion"])
        + "\n"
    )
    result = {
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"), "test_season": TEST_SEASON,
        "champion": cfg["champion"], "n_games": int(test["game_id"].nunique()),
        "n_player_games": int(test.groupby(["game_id", "player_id"]).ngroups),
        "overall": {k: {m: round(v, 4) for m, v in scored[k].items()} for k in scored},
    }  # fmt: skip
    MARKER_PATH.write_text(json.dumps(result, indent=2) + "\n")
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name=f"phase22: live player test {TEST_SEASON}"):
            mlflow.set_tags({"kind": "test", "phase": "22", "champion": cfg["champion"]})
            for k, m in scored.items():
                mlflow.log_metrics({f"test_{k}_{n}": v for n, v in m.items()})
            mlflow.log_artifact(str(MARKER_PATH))
    return result


class TipoffLivePlayerModel(mlflow.pyfunc.PythonModel):
    """MLflow wrapper: ``predict`` returns the projected final lines and ranges."""

    def load_context(self, context) -> None:
        self.model: LivePlayerModel = joblib.load(context.artifacts["live_player_model"])

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        return self.model.predict(model_input)


def train_live_player_champion(version: str = "live-player-v1") -> dict[str, Any]:
    """Fit on 2019-20..2025-26 and register it as tipoff-live-player@champion."""
    seasons = [*TRAIN_SEASONS, VALID_SEASON, TEST_SEASON]
    model = fit_recipe(load_config(), seasons)
    model.version = version
    model.trained_at = datetime.now(UTC)
    model.train_window = f"{seasons[0]}..{seasons[-1]}"
    setup_mlflow(EXPERIMENT)
    client = mlflow.MlflowClient()
    with mlflow.start_run(run_name=f"champion: {version} through {seasons[-1]}") as run:
        mlflow.set_tags({"kind": "champion", "phase": "22", "model_kind": model.kind})
        mlflow.log_params({"model_kind": model.kind, "train_window": model.train_window,
                           "version": version, **model.params,
                           **{f"range_scale_{s}": v for s, v in model.scale.items()}})  # fmt: skip
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live_player_model.joblib"
            joblib.dump(model, path)
            mlflow.pyfunc.log_model(name="model", python_model=TipoffLivePlayerModel(),
                                    artifacts={"live_player_model": str(path)})  # fmt: skip
        mlflow.log_artifact(str(CONFIG_PATH))
    mv = mlflow.register_model(f"runs:/{run.info.run_id}/model", REGISTERED_MODEL)
    client.set_model_version_tag(REGISTERED_MODEL, mv.version, "live_player_version", version)
    client.set_registered_model_alias(REGISTERED_MODEL, "champion", mv.version)
    model.mlflow_run_id = run.info.run_id
    return {"version": mv.version, "run_id": run.info.run_id, "model": model,
            "train_window": model.train_window}  # fmt: skip


def load_live_player_champion() -> LivePlayerModel:
    setup_mlflow(EXPERIMENT)
    pyfunc = mlflow.pyfunc.load_model(f"models:/{REGISTERED_MODEL}@champion")
    return pyfunc.unwrap_python_model().model
