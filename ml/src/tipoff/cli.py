"""`tipoff` command-line interface. Every command is a stub until its roadmap phase."""

import logging
from collections import Counter
from datetime import UTC, date
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.exc import SQLAlchemyError

from tipoff import __version__
from tipoff.config import CURRENT_SEASON, TEST_SEASON, WARMUP_SEASON

app = typer.Typer(
    name="tipoff",
    help="Tip-Off ML pipeline: ingest, features, train, predict, publish.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"tipoff {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
) -> None:
    """Tip-Off ML pipeline."""


class Source(StrEnum):
    stats = "stats"
    cdn = "cdn"
    injury = "injury"
    pbp = "pbp"
    all = "all"


@app.command()
def ingest(
    seasons: Annotated[
        str, typer.Option(help="Season range, e.g. 2014-15:2026-27.")
    ] = f"{WARMUP_SEASON}:{CURRENT_SEASON}",
    source: Annotated[
        Source,
        typer.Option(
            help="stats = stats.nba.com (local only); cdn = cdn.nba.com; injury = the official "
            "injury report PDFs (morning and evening snapshots since 2019-20); pbp = cdn.nba.com "
            "play-by-play for staged finished games since 2019-20 (not part of all)."
        ),
    ] = Source.all,
    force: Annotated[bool, typer.Option(help="Re-fetch even if cached.")] = False,
    dry_run: Annotated[bool, typer.Option(help="Show what would be fetched.")] = False,
    stage: Annotated[bool, typer.Option(help="Stage and validate tables afterwards.")] = True,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """Fetch and cache raw NBA data, then stage and validate it. Idempotent.

    stats.nba.com blocks cloud IPs: only run `--source stats` on a local machine.
    """
    from tipoff.ingest import nba_cdn, nba_stats
    from tipoff.seasons import parse_season_range

    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        season_list = parse_season_range(seasons)
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="--seasons") from e

    if source in (Source.stats, Source.all):
        tasks = nba_stats.plan_tasks(season_list)
        results = nba_stats.ingest_stats(tasks, force=force, dry_run=dry_run)
        for r in results:
            if r.action != "skipped" or verbose:
                detail = f" ({r.reason})" if r.reason else ""
                typer.echo(f"{r.action:>9}  {r.task.key}  rows={r.rows}{detail}")
        counts = Counter(r.action for r in results)
        typer.echo("stats: " + ", ".join(f"{n} {a}" for a, n in sorted(counts.items())))

    if source in (Source.cdn, Source.all) and not dry_run:
        schedule = nba_cdn.ingest_schedule()
        board = nba_cdn.ingest_scoreboard()
        typer.echo(f"cdn: schedule {len(schedule)} games, scoreboard {len(board)} games")

    if stage and not dry_run and source in (Source.stats, Source.all):
        from tipoff.ingest.stage import stage_all

        for name, n in stage_all().items():
            typer.echo(f"staged: {name} rows={n}")

    if source in (Source.injury, Source.all) and not dry_run:
        from tipoff.config import STAGED_DIR
        from tipoff.ingest.injury_report import ingest_staged

        res = ingest_staged(STAGED_DIR, progress=verbose)
        typer.echo(f"injury: {res['snapshots']} snapshots staged ({res['with_report']} with a "
                   f"report, {res['rows']} rows)")  # fmt: skip

    if source is Source.pbp:
        import pandas as pd

        from tipoff.config import STAGED_DIR
        from tipoff.ingest.pbp import pbp_games, stage_pbp

        games = pbp_games(pd.read_parquet(STAGED_DIR / "games.parquet"))
        games = games[games["season"].isin(season_list)]
        if dry_run:
            typer.echo(f"pbp: {len(games)} games in range")
            return
        res = stage_pbp(games, progress=verbose)
        typer.echo("pbp: " + ", ".join(f"{n} {k}" for k, n in res.items()))
        from tipoff.ingest.pbp_floor import stage_floor

        typer.echo(f"floor: who's on it in {stage_floor(season_list)} new games")


@app.command()
def features(
    tune_elo: Annotated[
        bool, typer.Option(help="Re-tune Elo parameters on the training seasons first.")
    ] = False,
    fit_injury_probs: Annotated[
        bool,
        typer.Option(help="Re-measure each injury status's chance of playing (2019-20..2023-24)."),
    ] = False,
) -> None:
    """Build the leakage-safe feature tables: games (game_features.parquet) and players
    (player_features.parquet), in data/features/."""
    import json

    import pandas as pd

    from tipoff.config import ELO_PARAMS_PATH, STAGED_DIR
    from tipoff.features import elo
    from tipoff.features.build import build_and_save
    from tipoff.features.players import build_and_save_players
    from tipoff.features.timeline import prepare_games

    if tune_elo or not ELO_PARAMS_PATH.exists():
        games = prepare_games(pd.read_parquet(STAGED_DIR / "games.parquet"))
        params, loss = elo.tune(games)
        params.save(train_log_loss=round(loss, 5), tuned_on="2015-16..2023-24 regular season")
        typer.echo(f"elo: tuned {params} (train log loss {loss:.4f}) -> {ELO_PARAMS_PATH.name}")
    from tipoff.features.injury import PLAY_PROBS_PATH, fit_play_probs
    from tipoff.ingest.injury_report import load_staged

    if fit_injury_probs or not PLAY_PROBS_PATH.exists():
        inj = load_staged(STAGED_DIR, "am")
        if inj is None:
            raise typer.BadParameter(
                "no staged injury reports; run `tipoff ingest --source injury`"
            )
        fitted = fit_play_probs(inj, pd.read_parquet(STAGED_DIR / "player_games.parquet"))
        fitted["fit_on"] = "morning reports, 2019-20..2023-24"
        PLAY_PROBS_PATH.write_text(json.dumps(fitted, indent=2) + "\n")
        typer.echo(f"injury: chance of playing by status {fitted['play_probs']} "
                   f"-> {PLAY_PROBS_PATH.name}")  # fmt: skip
    df, digest = build_and_save()
    typer.echo(f"features: {len(df):,} games, hash {digest}")
    players, p_digest = build_and_save_players()
    typer.echo(
        f"features: {int(players['in_scope'].sum()):,} player-games in scope "
        f"({len(players):,} rows), hash {p_digest}"
    )


class ModelSet(StrEnum):
    baselines = "baselines"
    game = "game"
    champion = "champion"
    player = "player"
    player_champion = "player-champion"
    score = "score"
    score_champion = "score-champion"
    live = "live"
    live_champion = "live-champion"
    live_player = "live-player"
    live_player_champion = "live-player-champion"


@app.command()
def train(
    only: Annotated[ModelSet, typer.Option(help="Which models to train.")] = ModelSet.baselines,
    mlflow_log: Annotated[bool, typer.Option("--mlflow/--no-mlflow")] = True,
    trials: Annotated[
        int, typer.Option(help="Optuna trials for LightGBM (game: 100 by default; score: 50).")
    ] = 0,
) -> None:
    """Train on 2015-16..2023-24, evaluate on 2024-25, log runs to MLflow.

    `--only game` tunes LightGBM, picks calibration and the champion kind, and writes
    ml/config/game_model.json. It never touches the test season.

    `--only player` picks the player projection models on 2024-25 (ml/config/player_model.json);
    `--only player-champion` fits them on everything and registers tipoff-player@champion.

    `--only score` picks the projected-score models (margin and total) on rolling validation
    (ml/config/score_model.json, ml/reports/score_selection_validation.md);
    `--only score-champion` fits them on everything and registers tipoff-score@champion.

    `--only live` picks the live win-probability model on 2024-25 play-by-play
    (ml/config/live_model.json, ml/reports/live_selection_validation.md);
    `--only live-champion` fits it on 2019-20..2025-26 and registers tipoff-live@champion.

    `--only live-player` picks the live player-line model on 2024-25
    (ml/config/live_player_model.json, ml/reports/live_player_selection_validation.md);
    `--only live-player-champion` fits it on 2019-20..2025-26 and registers
    tipoff-live-player@champion.
    """
    from tipoff.evaluate.metrics import to_markdown

    if only is ModelSet.live_player:
        from tipoff.models.train_live_players import select as select_lp

        out = select_lp(log_to_mlflow=mlflow_log)
        typer.echo(f"live-player: champion {out['champion']}; valid MAE "
                   + ", ".join(f"{k} " + "/".join(f"{v[f'{s}_mae']:.3f}" for s in
                                                  ("pts", "reb", "ast"))
                               for k, v in out["valid"].items())
                   + f"; coverage {out['valid_coverage']}")  # fmt: skip
        typer.echo(f"report: {out['report']}")
        return
    if only is ModelSet.live_player_champion:
        from tipoff.models.train_live_players import train_live_player_champion

        info = train_live_player_champion()
        typer.echo(f"registered tipoff-live-player v{info['version']} @champion "
                   f"({info['model'].kind}, {info['train_window']})")  # fmt: skip
        return

    if only is ModelSet.live:
        from tipoff.models.train_live import select as select_live

        out = select_live(log_to_mlflow=mlflow_log)
        typer.echo(
            f"live: champion {out['champion']}; valid log loss "
            + ", ".join(f"{k} {v['log_loss']}" for k, v in out["valid"].items())
        )
        typer.echo(f"report: {out['report']}")
        return
    if only is ModelSet.live_champion:
        from tipoff.models.train_live import train_live_champion

        info = train_live_champion()
        typer.echo(f"registered tipoff-live v{info['version']} @champion "
                   f"({info['model'].kind}, {info['train_window']})")  # fmt: skip
        return

    if only is ModelSet.score_champion:
        from tipoff.models.train_score import train_score_champion

        info = train_score_champion()
        typer.echo(f"registered tipoff-score v{info['version']} @champion: "
                   f"{info['n_train']:,} games through {info['through']}")  # fmt: skip
        return
    if only is ModelSet.score:
        from tipoff.models.train_score import select as select_score

        out = select_score(n_trials=trials or 50, log_to_mlflow=mlflow_log)
        for target in ("margin", "total"):
            c = out["config"][target]
            typer.echo(f"{target}: {c['kind']}, sigma {c['sigma']}, RMSE {c['rolling_rmse']}")
        return

    if only is ModelSet.player:
        from tipoff.models.train_player import select_player

        out = select_player(log_to_mlflow=mlflow_log)
        typer.echo(f"player point projections: {out['config']['point']}")
        typer.echo(out["table"].round(4).to_string())
        return
    if only is ModelSet.player_champion:
        from tipoff.models.train_player import train_player_champion

        info = train_player_champion()
        typer.echo(
            f"registered tipoff-player v{info['version']} @champion: "
            f"{info['n_train']:,} player-games through {info['through']}"
        )
        return

    if only is ModelSet.champion:
        from tipoff.models.final import train_champion

        info = train_champion()
        typer.echo(
            f"registered tipoff-game v{info['version']} @champion: {info['kind']}, "
            f"{info['n_train']:,} games through {info['through']}"
        )
        return
    if only is ModelSet.baselines:
        from tipoff.models.train_baselines import run_baselines

        out = run_baselines(log_to_mlflow=mlflow_log)
    else:
        from tipoff.models.train_game import select

        out = select(n_trials=trials or 100, log_to_mlflow=mlflow_log)
        cfg = out["config"]
        typer.echo(f"champion kind: {cfg['kind']} ({cfg['calibration']} calibration)")
    typer.echo(to_markdown(out["table"]))


@app.command()
def evaluate(
    test: Annotated[bool, typer.Option("--test", help="Run the one-time 2025-26 test.")] = False,
    force_retest: Annotated[bool, typer.Option(help="Allow re-running the test.")] = False,
    backtest: Annotated[bool, typer.Option(help="Also run the 2025-26 walk-forward.")] = True,
    player: Annotated[
        bool, typer.Option("--player", help="Evaluate the player projections instead.")
    ] = False,
    score: Annotated[
        bool, typer.Option("--score", help="Evaluate the projected-score models instead.")
    ] = False,
    postseason: Annotated[
        bool, typer.Option("--postseason", help="The win model on past postseasons (Phase 19).")
    ] = False,
    live: Annotated[
        bool, typer.Option("--live", help="The live win-probability model (Phase 20).")
    ] = False,
    live_player: Annotated[
        bool, typer.Option("--live-player", help="The live player-line model (Phase 22).")
    ] = False,
) -> None:
    """Final evaluation on the test season (once) and the monthly walk-forward backtest."""
    from tipoff.evaluate.metrics import to_markdown
    from tipoff.models.final import TestAlreadyRunError, final_test, walk_forward

    if postseason and live_player:
        from tipoff.models import postseason_live_players as plive

        if test:
            try:
                res = plive.final_test(force=force_retest)
            except TestAlreadyRunError as e:
                raise typer.BadParameter(str(e), param_hint="--test") from e
        else:
            res = plive.validate(refresh=True)
        for name, m in res["overall" if test else "pooled"].items():
            typer.echo(f"{'live model' if name == 'm' else name}: "
                       + ", ".join(f"{k} {v:.3f}" for k, v in m.items()))  # fmt: skip
        if not test:
            typer.echo(f"show: {res['show']}, range scale: {res['range_scale']}")
        return

    if live_player:
        if not test:
            raise typer.BadParameter(
                "the live player model is validated by `tipoff train --only live-player`",
                param_hint="--live-player")  # fmt: skip
        from tipoff.models.train_live_players import final_test as lp_test

        try:
            res = lp_test(force=force_retest)
        except TestAlreadyRunError as e:
            raise typer.BadParameter(str(e), param_hint="--test") from e
        typer.echo(f"live player test {res['test_season']}: {res['n_player_games']:,} "
                   f"player-games; " + "; ".join(f"{k} " + "/".join(
                       f"{v[f'{s}_mae']:.3f}" for s in ("pts", "reb", "ast"))
                       for k, v in res["overall"].items()))  # fmt: skip
        return

    if live:
        if not test:
            raise typer.BadParameter("the live model is validated by `tipoff train --only live`",
                                     param_hint="--live")  # fmt: skip
        from tipoff.models.train_live import final_test as live_test

        try:
            res = live_test(force=force_retest)
        except TestAlreadyRunError as e:
            raise typer.BadParameter(str(e), param_hint="--test") from e
        typer.echo(
            f"live test {res['test_season']}: {res['n_games']} games; log loss "
            + ", ".join(f"{k} {v['log_loss']}" for k, v in res["overall"].items())
        )
        return

    if postseason and player:
        from tipoff.models import postseason_players as pplayers

        if test:
            try:
                res = pplayers.final_test(force=force_retest)
            except TestAlreadyRunError as e:
                raise typer.BadParameter(str(e), param_hint="--test") from e
            for name in ("champion", "blend"):
                typer.echo(f"{name}: " + ", ".join(f"{k} {v:.3f}" for k, v in res[name].items()))
            typer.echo(f"bootstrap 95%: {res['bootstrap_95']}")
            return
        res = pplayers.validate()
        for name in ("champion", "minutes", "blend", "last10_scaled"):
            typer.echo(f"{name}: " + ", ".join(f"{k} {v:.3f}" for k, v in res[name].items()))
        typer.echo(f"show: {res['choice']['show']}")
        return

    if postseason and score:
        from tipoff.models import postseason_score as pscore

        if test:
            try:
                res = pscore.final_test(force=force_retest)
            except TestAlreadyRunError as e:
                raise typer.BadParameter(str(e), param_hint="--test") from e
            for name in ("unadjusted", "adjusted"):
                typer.echo(f"{name}: " + ", ".join(f"{k} {v:.3f}" for k, v in res[name].items()))
            typer.echo(f"bootstrap 95%: {res['bootstrap_95']}")
            return
        res = pscore.validate()
        for name in ("all", "plain", "offset", "widened", "chosen"):
            typer.echo(f"{name}: " + ", ".join(f"{k} {v:.3f}" for k, v in res[name].items()))
        c = res["choice"]
        typer.echo(f"offset adopted: {c['offset_adopted']} ({c['total_offset']:+.2f}), "
                   f"postseason ranges: {c['postseason_ranges']}")  # fmt: skip
        return

    if postseason:
        from tipoff.models import postseason as post

        if test:
            try:
                out = post.final_test(force=force_retest)
            except TestAlreadyRunError as e:
                raise typer.BadParameter(str(e), param_hint="--test") from e
            typer.echo(f"postseason test:\n{to_markdown(out['table'])}")
            return
        res = post.validate()
        typer.echo(f"postseason walk-forward:\n{to_markdown(res['table'])}")
        typer.echo(f"by season:\n{res['by_season'].round(4).to_string()}")
        typer.echo(f"calibration:\n{res['calibration'].round(3).to_string()}")
        check = res["choice"]["platt_check"]
        adj = res["choice"]["adjustment"]
        typer.echo(f"postseason Platt on {check['seasons']}: {check['platt']:.4f} vs "
                   f"{check['plain']:.4f} -> adjustment: {adj}")  # fmt: skip
        return

    if score:
        from tipoff.models import train_score

        if not test:
            raise typer.BadParameter("the score models only have the one-time --test")
        try:
            res = train_score.final_test_score(force=force_retest)
        except train_score.TestAlreadyRunError as e:
            raise typer.BadParameter(str(e), param_hint="--test") from e
        for target in ("margin", "total"):
            m = res["metrics"][target]
            typer.echo(f"{target}: " + ", ".join(f"{k} {v['rmse']:.3f}" for k, v in m.items()))
        return

    if player:
        from tipoff.models import train_player

        if not test:
            raise typer.BadParameter("the player models only have the one-time --test")
        try:
            out = train_player.final_test_player(force=force_retest)
        except train_player.TestAlreadyRunError as e:
            raise typer.BadParameter(str(e), param_hint="--test") from e
        typer.echo("player test:\n" + out["table"].round(4).to_string())
        return

    if test:
        try:
            out = final_test(force=force_retest)
        except TestAlreadyRunError as e:
            raise typer.BadParameter(str(e), param_hint="--test") from e
        typer.echo("final test:\n" + to_markdown(out["table"]))
    if backtest:
        from tipoff.models.final import factor_importance

        wf = walk_forward()
        typer.echo("walk-forward:\n" + to_markdown(wf["table"]))
        fi = factor_importance()
        typer.echo("factor importance (mean |pp|):\n" + fi.round(4).to_string())


class DbTarget(StrEnum):
    dev = "dev"
    prod = "prod"


TargetOpt = Annotated[DbTarget, typer.Option("--target", help="Neon branch to write to.")]
DateOpt = Annotated[str, typer.Option("--date", help="ET schedule date (YYYY-MM-DD) or 'today'.")]


def _day(value: str) -> date:
    from tipoff.db import today_et

    return today_et() if value == "today" else date.fromisoformat(value)


@app.command()
def sync(target: TargetOpt = DbTarget.dev) -> None:
    """Upsert the current season's games from cdn.nba.com (safe in CI)."""
    from tipoff.db import get_engine
    from tipoff.publish.sync import sync_games

    n = sync_games(get_engine(target.value))
    typer.echo(f"sync: {n} games upserted ({target.value})")


class ModelSource(StrEnum):
    mlflow = "mlflow"
    db = "db"


class Snapshot(StrEnum):
    am = "am"
    pm = "pm"


def _injuries_for(day: date, snapshot: Snapshot):
    """The staged injury report snapshots plus ``day``'s; (None, False) if the report can't be
    had (predictions go out without it rather than not at all). The flag says whether ``day``'s
    snapshot was newly staged."""
    from tipoff.config import STAGED_DIR
    from tipoff.ingest.injury_report import day_snapshot

    try:
        inj, staged = day_snapshot(STAGED_DIR, day, snapshot.value)
    except Exception as e:
        typer.echo(f"injury: report unavailable ({type(e).__name__}: {e}); predicting without it",
                   err=True)  # fmt: skip
        return None, False
    if inj is None:
        typer.echo("injury: no staged reports; predicting without them", err=True)
        return None, staged
    import pandas as pd

    today = inj[inj["game_date"] == pd.Timestamp(day)]
    typer.echo(f"injury: {snapshot.value} report for {day}: {len(today)} rows"
               f"{' (newly staged)' if staged else ''}")  # fmt: skip
    return inj, staged


@app.command()
def predict(
    date_: DateOpt = "today",
    model_source: Annotated[
        ModelSource, typer.Option(help="mlflow = local registry; db = pipeline_state (cloud).")
    ] = ModelSource.mlflow,
    target: TargetOpt = DbTarget.dev,
    players: Annotated[
        bool, typer.Option("--players/--no-players", help="Also project player lines.")
    ] = True,
    snapshot: Annotated[
        Snapshot,
        typer.Option(help="Injury report as of 09:00 ET (am) or 17:45 ET (pm) on game day."),
    ] = Snapshot.am,
    injury: Annotated[
        bool, typer.Option("--injury/--no-injury", help="Use the official injury report.")
    ] = True,
) -> bool:
    """Predict a date's scheduled games with the champion, and project the players' lines
    with the player champion (writes data/predictions/live and data/predictions/players).
    Returns whether the day's injury report snapshot was newly staged."""
    from tipoff.db import get_engine
    from tipoff.predict.run import predict_date

    day = _day(date_)
    engine = get_engine(target.value) if model_source is ModelSource.db else None
    inj, staged = _injuries_for(day, snapshot) if injury else (None, False)
    preds = predict_date(day, model_source=model_source.value, engine=engine, injuries=inj,
                         snapshot=snapshot.value)  # fmt: skip
    if preds.empty:
        typer.echo(f"predict: no unplayed regular-season games on {day}")
        return staged
    for r in preds.itertuples(index=False):
        typer.echo(f"{r.game_id}  P(home) {r.home_win_prob:.3f}  (Elo {r.elo_home_win_prob:.3f})")
    _echo_scores(day)
    if players:
        _project_players(day, model_source, engine, inj)
    return staged


def _echo_scores(day: date) -> None:
    import pandas as pd

    from tipoff.config import PREDICTIONS_DIR

    path = PREDICTIONS_DIR / "scores" / f"{day.isoformat()}.parquet"
    if not path.exists():
        typer.echo("scores: no score champion available; skipping projected scores", err=True)
        return
    scores = pd.read_parquet(path)
    for r in scores.itertuples(index=False):
        typer.echo(f"{r.game_id}  {r.home_pts:.0f}-{r.away_pts:.0f}  margin {r.margin:+.1f} "
                   f"(Elo {r.elo_margin:+.1f})  total {r.total:.1f}")  # fmt: skip


def _project_players(day: date, model_source: ModelSource, engine, injuries=None) -> None:
    """Project player lines; a missing player champion is reported, not fatal (games come first)."""
    from mlflow.exceptions import MlflowException

    from tipoff.predict.players import project_date
    from tipoff.state import StateError

    try:
        proj = project_date(day, model_source=model_source.value, engine=engine,
                            injuries=injuries)  # fmt: skip
    except (StateError, MlflowException) as e:
        typer.echo(f"players: no player champion available ({e}); skipping projections", err=True)
        return
    if proj.empty:
        typer.echo(f"players: nobody to project on {day}")
        return
    typer.echo(f"players: {len(proj)} projections for {proj['game_id'].nunique()} games "
               f"({proj['model_version'].iloc[0]})")  # fmt: skip


@app.command()
def publish(date_: DateOpt = "today", target: TargetOpt = DbTarget.dev) -> None:
    """Publish a date's predictions (from `tipoff predict`) with the pregame-only guard."""
    _publish_day(_day(date_), target)


def _publish_day(day: date, target: DbTarget, only: set[str] | None = None) -> None:
    """Publish ``day``'s prediction files; with ``only``, just those games."""
    import pandas as pd

    from tipoff.config import PREDICTIONS_DIR
    from tipoff.db import get_engine
    from tipoff.publish.publish import publish as do_publish

    def read(path: Path) -> pd.DataFrame:
        df = pd.read_parquet(path)
        return df if only is None else df[df["game_id"].isin(only)]

    path = PREDICTIONS_DIR / "live" / f"{day.isoformat()}.parquet"
    if not path.exists():
        raise typer.BadParameter(f"{path.name} not found; run `tipoff predict --date {day}`.")
    engine = get_engine(target.value)
    res = do_publish(engine, read(path))
    typer.echo(f"publish: {res.written} predictions written to {target.value}; "
               f"skipped (already started): {res.skipped_started or 'none'}")  # fmt: skip
    score_path = PREDICTIONS_DIR / "scores" / f"{day.isoformat()}.parquet"
    if score_path.exists():
        from tipoff.publish.scores import publish_scores

        try:
            sres = publish_scores(engine, read(score_path))
        except SQLAlchemyError as e:
            typer.echo(f"publish: projected scores failed ({type(e).__name__}); "
                       "game predictions are unaffected", err=True)  # fmt: skip
        else:
            typer.echo(f"publish: {sres.written} projected scores; skipped (already started): "
                       f"{sres.skipped_started or 'none'}")  # fmt: skip
    player_path = PREDICTIONS_DIR / "players" / f"{day.isoformat()}.parquet"
    if player_path.exists():
        from tipoff.publish.players import publish_projections

        try:
            pres = publish_projections(engine, read(player_path))
        except SQLAlchemyError as e:
            typer.echo(f"publish: player projections failed ({type(e).__name__}); "
                       "game predictions are unaffected", err=True)  # fmt: skip
            return
        typer.echo(f"publish: {pres.written} player projections for {pres.games} games; "
                   f"skipped (already started): {pres.skipped_started or 'none'}")  # fmt: skip


class BackfillWhat(StrEnum):
    games = "games"
    postseason = "postseason"
    postseason_scores = "postseason-scores"
    postseason_players = "postseason-players"
    players = "players"
    odds = "odds"
    scores = "scores"
    live = "live"


def _require_fresh(what: BackfillWhat, seasons: str | None) -> None:
    """Stop a backfill that would publish numbers computed from out-of-date local files."""
    from tipoff.ingest import nba_cdn
    from tipoff.ingest.staleness import describe, stale_sources

    # Past seasons are complete. The odds are always this season's.
    default = TEST_SEASON if what is BackfillWhat.postseason_players else CURRENT_SEASON
    chosen = [s.strip() for s in (seasons or default).split(",")]
    if what is not BackfillWhat.odds and CURRENT_SEASON not in chosen:
        return
    try:
        schedule = nba_cdn.ingest_schedule()
    except Exception as e:
        typer.echo(f"backfill: couldn't check the local data against cdn.nba.com ({e}). Nothing "
                   "written; try again, or pass --allow-stale to skip the check.",
                   err=True)  # fmt: skip
        raise typer.Exit(1) from e
    stale = stale_sources(what.value, schedule)
    if stale:
        typer.echo(f"backfill: local data is out of date; nothing written.\n{describe(stale)}\n"
                   "(--allow-stale runs it anyway)", err=True)  # fmt: skip
        raise typer.Exit(1)


@app.command()
def backfill(
    seasons: Annotated[
        str | None,
        typer.Option(help="Comma-separated seasons (games: 2025-26,2026-27; players: current)."),
    ] = None,
    what: Annotated[BackfillWhat, typer.Option("--what")] = BackfillWhat.games,
    target: TargetOpt = DbTarget.dev,
    allow_stale: Annotated[
        bool, typer.Option("--allow-stale", help="Run even if local data misses finished games.")
    ] = False,
) -> None:
    """Weekly walk-forward predictions for past games, published with source='backfill'.

    Refuses to run if the local data it reads misses games that have finished this season."""
    from tipoff.db import get_engine

    if not allow_stale:
        _require_fresh(what, seasons)
    engine = get_engine(target.value)
    if what is BackfillWhat.live:
        import pandas as pd

        from tipoff.config import STAGED_DIR
        from tipoff.ingest.pbp import load_pbp
        from tipoff.ingest.pbp_floor import add_floor, stage_floor
        from tipoff.models.live import LIVE_TEST_SEASON, LIVE_TRAIN_SEASONS, LIVE_VALID_SEASON
        from tipoff.models.train_live import fit_through, load_live_champion
        from tipoff.predict.live import backfill_charts, pregame_picks, write_charts

        games = pd.read_parquet(STAGED_DIR / "games.parquet")
        results = dict(zip(games["game_id"], games["home_win"].astype(bool), strict=True))
        champion = load_live_champion()
        # No chart from a model that saw its game: the test season's from the fit before it.
        before_test = None
        total = 0
        for season in (seasons or f"{LIVE_TEST_SEASON},{CURRENT_SEASON}").split(","):
            if season == LIVE_TEST_SEASON:
                before_test = before_test or fit_through(
                    [*LIVE_TRAIN_SEASONS, LIVE_VALID_SEASON], champion.version + "-wf"
                )
                model = before_test
            elif season > LIVE_TEST_SEASON:
                model = champion
            else:
                raise typer.BadParameter(f"{season} is in the live model's training data",
                                         param_hint="--seasons")  # fmt: skip
            stage_floor([season])
            rows = add_floor(load_pbp([season]), [season])
            picks = pregame_picks(engine, rows["game_id"].unique().tolist())
            charts = backfill_charts(rows, picks, results, model)
            ids = list(charts)
            for i in range(0, len(ids), 200):
                total += write_charts(engine, {g: charts[g] for g in ids[i:i + 200]}, model,
                                      "backfill")  # fmt: skip
            typer.echo(
                f"backfill: {len(charts)} {season} charts ({model.version}); "
                f"{rows['game_id'].nunique() - len(charts)} without a published pick"
            )
        typer.echo(f"backfill: {total} win-probability charts written to {target.value}")
        return
    if what is BackfillWhat.odds:
        from tipoff.db import today_et
        from tipoff.publish.odds import load_inputs, publish_odds, season_days, simulate_day

        inputs = load_inputs()
        days = season_days(inputs, today_et())
        for day in days:
            publish_odds(engine, simulate_day(engine, day, inputs))
        typer.echo(f"backfill: season odds for {len(days)} days ({days[0]}..{days[-1]}) "
                   f"written to {target.value}")  # fmt: skip
        return
    if what is BackfillWhat.postseason_scores:
        from tipoff.models.train_score import load_score_champion
        from tipoff.predict.backfill import backfill_postseason_scores
        from tipoff.publish.scores import publish_scores

        version = load_score_champion()[1]["model_version"] + "-wf"
        chosen = (seasons or "2025-26,2026-27").split(",")
        scores = backfill_postseason_scores(chosen, version)
        if scores.empty:
            typer.echo(f"backfill: no finished postseason games in {', '.join(chosen)}")
            return
        sres = publish_scores(engine, scores)
        typer.echo(f"backfill: {sres.written} postseason projected scores ({version}) "
                   f"written to {target.value}")  # fmt: skip
        return
    if what is BackfillWhat.scores:
        from tipoff.models.train_score import load_score_champion
        from tipoff.predict.backfill import backfill_scores, save
        from tipoff.publish.scores import publish_scores

        version = load_score_champion()[1]["model_version"] + "-wf"
        scores = backfill_scores((seasons or "2025-26,2026-27").split(","), version)
        save(scores, "backfill_scores")
        sres = publish_scores(engine, scores)
        typer.echo(f"backfill: {sres.written} projected scores ({version}) "
                   f"written to {target.value}")  # fmt: skip
        return
    if what is BackfillWhat.postseason_players:
        from tipoff.models.train_player import load_player_champion
        from tipoff.predict.players import backfill_postseason_projections, save
        from tipoff.publish.players import publish_projections

        version = load_player_champion()[1]["model_version"] + "-post-wf"
        proj = backfill_postseason_projections((seasons or "2025-26").split(","), version)
        if proj.empty:
            typer.echo("backfill: no finished postseason games")
            return
        save(proj, "backfill_postseason")
        res = publish_projections(engine, proj)
        typer.echo(f"backfill: {res.written} postseason player lines for {res.games} games "
                   f"({version}) written to {target.value}")  # fmt: skip
        return
    if what is BackfillWhat.players:
        from tipoff.models.train_player import load_player_champion
        from tipoff.predict.players import backfill_projections, save
        from tipoff.publish.players import publish_projections

        champion, info = load_player_champion()
        version = info["model_version"] + "-wf"
        chosen = (seasons or CURRENT_SEASON).split(",")
        proj = backfill_projections(chosen, version, widen=champion.widen)
        save(proj, "backfill")
        res = publish_projections(engine, proj)
        typer.echo(f"backfill: {res.written} player projections for {res.games} games "
                   f"({version}) written to {target.value}")  # fmt: skip
        return
    from tipoff.predict.backfill import backfill_postseason, backfill_predictions, save
    from tipoff.predict.run import champion_info
    from tipoff.publish.publish import publish as do_publish

    version = champion_info()["model_version"] + "-wf"
    chosen = (seasons or "2025-26,2026-27").split(",")
    if what is BackfillWhat.postseason:
        preds = backfill_postseason(chosen, version)
        if preds.empty:
            typer.echo(f"backfill: no finished postseason games in {', '.join(chosen)}")
            return
        save(preds, "backfill_postseason")
        res = do_publish(engine, preds)
        typer.echo(f"backfill: {res.written} postseason predictions ({version}) "
                   f"written to {target.value}")  # fmt: skip
        return
    preds = backfill_predictions(chosen, version)
    save(preds, "backfill")
    res = do_publish(engine, preds)
    typer.echo(f"backfill: {res.written} predictions ({version}) written to {target.value}")


@app.command()
def simulate(
    date_: DateOpt = "today",
    sims: Annotated[int, typer.Option(help="Simulated seasons.")] = 10_000,
    target: TargetOpt = DbTarget.dev,
    backtest: Annotated[
        bool, typer.Option(help="Score the simulator on 2021-22..2024-25 and log to MLflow.")
    ] = False,
    test: Annotated[
        bool, typer.Option(help=f"The one-time look at {TEST_SEASON} (after --backtest).")
    ] = False,
    force_retest: Annotated[bool, typer.Option(help="Re-run --test (new major version).")] = False,
) -> None:
    """Season odds: simulate the rest of the season and write season_odds (safe in CI)."""
    if backtest or test:
        _simulate_eval(backtest, test, force_retest)
        return
    from dataclasses import replace

    from tipoff.db import get_engine
    from tipoff.publish.odds import DAILY, load_inputs, publish_odds, simulate_day

    day = _day(date_)
    engine = get_engine(target.value)
    out = simulate_day(engine, day, load_inputs(), replace(DAILY, n_sims=sims))
    n = publish_odds(engine, out)
    a = out.attrs
    top = out.sort_values("title_prob", ascending=False).iloc[0]
    typer.echo(f"simulate: {n} team rows for {day} ({a['method']}, {a['n_sims']:,} sims, "
               f"{a['remaining_games']} games left, {a['missing_games']} unscheduled, "
               f"{a['overrides']} from today's predictions; title favorite {int(top.team_id)} "
               f"{top.title_prob:.1%}) written to {target.value}")  # fmt: skip


def _simulate_eval(backtest: bool, test: bool, force_retest: bool) -> None:
    import mlflow
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.features.elo import EloParams
    from tipoff.models.train_baselines import setup_mlflow
    from tipoff.publish.odds import DAILY
    from tipoff.simulate import backtest as bt
    from tipoff.simulate import roster

    history = pd.read_parquet(STAGED_DIR / "games.parquet")
    players = pd.read_parquet(STAGED_DIR / "player_games.parquet")
    rosters = roster.Rosters(players, EloParams.load().carryover)
    chosen = "roster" if DAILY.roster else "hot"
    if backtest:
        fit_on = roster.FIT_SEASONS
        params, info = roster.fit(history[history["season"] <= fit_on[-1]],
                                  players[players["season"] <= fit_on[-1]])  # fmt: skip
        roster.save(params, info)
        preds = bt.run(history, rosters=rosters)
        res = bt.report(preds)
        chosen = res["chosen"]
        setup_mlflow()
        for name, row in res["pooled"].set_index("config").iterrows():
            with mlflow.start_run(run_name=f"season sim backtest: {name}"):
                mlflow.set_tags({"kind": "season-sim", "phase": "16"})
                mlflow.log_params({"config": name, "n_sims": bt.CONFIGS[name].n_sims,
                                   "seasons": ",".join(bt.BACKTEST_SEASONS),
                                   "chosen": name == chosen})  # fmt: skip
                mlflow.log_metrics({k: float(v) for k, v in row.items()})
        typer.echo(f"backtest: chosen {chosen}; report in ml/reports/season_sim_validation.md\n"
                   + res["pooled"].round(4).to_string(index=False))  # fmt: skip
    if backtest:
        table = bt.postseason_report(bt.run_postseason(history, rosters=rosters))
        setup_mlflow()
        with mlflow.start_run(run_name="season sim backtest: postseason"):
            mlflow.set_tags({"kind": "season-sim", "phase": "19"})
            mlflow.log_params({"n_sims": bt.POST_CONFIG.n_sims,
                               "seasons": ",".join(bt.BACKTEST_SEASONS)})  # fmt: skip
            for r in table.itertuples(index=False):
                stage = r.stage.replace(" ", "_").replace("-", "_")
                mlflow.log_metrics({f"{r.config}_{stage}_{e}_brier": float(getattr(r, e))
                                    for e in bt.POST_EVENTS})  # fmt: skip
            mlflow.log_artifact(str(bt.REPORTS_DIR / "season_sim_postseason.md"))
        typer.echo("postseason: report in ml/reports/season_sim_postseason.md\n"
                   + table.round(4).to_string(index=False))  # fmt: skip
    if test:
        pooled = bt.evaluate_test_season(history, chosen, force=force_retest,
                                         rosters=rosters)  # fmt: skip
        setup_mlflow()
        for name, row in pooled.set_index("config").iterrows():
            with mlflow.start_run(run_name=f"season sim test {TEST_SEASON}: {name}"):
                mlflow.set_tags({"kind": "test", "phase": "23"})
                mlflow.log_params({"config": name, "n_sims": bt.CONFIGS[name].n_sims,
                                   "seasons": TEST_SEASON, "chosen": name == chosen})  # fmt: skip
                mlflow.log_metrics({k: float(v) for k, v in row.items()})
        typer.echo(f"test {TEST_SEASON}:\n" + pooled.round(4).to_string(index=False))


@app.command()
def results(target: TargetOpt = DbTarget.dev) -> None:
    """Fill in projected players' real lines for games in the staged box scores."""
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.db import get_engine
    from tipoff.publish.players import record_results

    n = record_results(get_engine(target.value),
                       pd.read_parquet(STAGED_DIR / "player_games.parquet"),
                       pd.read_parquet(STAGED_DIR / "games.parquet"))  # fmt: skip
    typer.echo(f"results: {n} projected lines filled in ({target.value})")


@app.command()
def live(
    target: TargetOpt = DbTarget.dev,
    interval: Annotated[float, typer.Option(help="Seconds between updates.")] = 30.0,
    budget_minutes: Annotated[
        int, typer.Option(help="Stop after this long (GitHub caps a job at 6 hours).")
    ] = 340,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """The game-night job: live win probability for today's games until they're all final, and
    the projected players' live lines (Phase 22) when a live player champion is in pipeline_state.

    Reads cdn.nba.com's scoreboard and play-by-play only (safe in CI). Uses the live champions
    from pipeline_state (`tipoff state push --what live-champion` and `--what
    live-player-champion`). When time runs out with games still on, writes `handoff=true` to
    $GITHUB_OUTPUT so the workflow starts a fresh run.
    """
    import os
    from datetime import timedelta

    from tipoff.daily_game.store import settle as settle_game
    from tipoff.db import get_engine
    from tipoff.ingest.pbp_floor import ratings_now
    from tipoff.predict.live import run_live
    from tipoff.state import pull_live_champion, pull_live_player_champion, pull_player_games

    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")  # fmt: skip
    engine = get_engine(target.value)
    model, info = pull_live_champion(engine)
    pulled = pull_live_player_champion(engine)
    player_model = pulled[0] if pulled else None
    try:
        ratings = ratings_now(pull_player_games(engine))
    except Exception as e:  # the charts still run, with both fives counted as even
        typer.echo(f"live: no player ratings ({type(e).__name__}: {e})")
        ratings = None
    run = run_live(engine, model, interval=interval, budget=timedelta(minutes=budget_minutes),
                   player_model=player_model, ratings=ratings,
                   settle=lambda: settle_game(engine))  # fmt: skip
    # The last box score can take a few minutes to be marked final.
    _settle_game(engine, tries=1 if run.handoff else 10)
    typer.echo(f"live ({info.get('model_version')}): {run.loops} updates, {run.written} rows, "
               f"{len(run.finished)} games finished"
               + (f", {run.player_lines} player-line rows" if player_model else
                  ", no live player model")
               + (f", no pregame pick for {sorted(run.skipped)}" if run.skipped else "")
               + (", handing off" if run.handoff else ""))  # fmt: skip
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"handoff={'true' if run.handoff else 'false'}\n")


@app.command("late-news")
def late_news(
    target: TargetOpt = DbTarget.dev,
    cloud: Annotated[
        bool,
        typer.Option(help="GitHub Actions mode: staged history and champions from Postgres."),
    ] = False,
    interval_minutes: Annotated[
        float, typer.Option(help="Minutes between looks at the injury report.")
    ] = 5.0,
    budget_minutes: Annotated[
        int, typer.Option(help="Stop after this long (GitHub caps a job at 6 hours).")
    ] = 340,
) -> None:
    """Follow the injury report until today's last tip-off, and re-publish a game when its list
    changes: win chance, projected score and player lines (never a game that has started).

    Reads the report PDFs and cdn.nba.com only (safe in CI). When time runs out with games still
    to come, writes `handoff=true` to $GITHUB_OUTPUT so the workflow starts a fresh run.
    """
    import os
    from datetime import datetime, timedelta

    from tipoff.config import PREDICTIONS_DIR, STAGED_DIR
    from tipoff.db import get_engine, today_et
    from tipoff.ingest.injury_report import ReportStore
    from tipoff.predict import late_news as job
    from tipoff.predict.run import predict_date

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    day = today_et()
    engine = get_engine(target.value)
    source = ModelSource.db if cloud else ModelSource.mlflow
    store = ReportStore()

    def upcoming(now: datetime):
        return job.upcoming_picks(engine, day, now)

    def predict_games(injuries) -> dict[str, float]:
        # Clear the last run's files first, so a step that fails can't re-publish older numbers.
        for kind in ("live", "scores", "players"):
            (PREDICTIONS_DIR / kind / f"{day.isoformat()}.parquet").unlink(missing_ok=True)
        preds = predict_date(day, model_source=source.value, engine=engine, injuries=injuries,
                             snapshot="late")  # fmt: skip
        if preds.empty:
            return {}
        try:
            _project_players(day, source, engine, injuries)
        except Exception as e:  # the win chances still go out
            typer.echo(f"players: projections failed ({type(e).__name__}: {e})", err=True)
        return dict(zip(preds["game_id"], preds["home_win_prob"].astype(float), strict=True))

    marked = None

    def report(now: datetime):
        nonlocal marked
        rows, injuries = job.current_report(STAGED_DIR, day, now, store)
        # Only when the report changed, or once an hour, so quiet looks let the database sleep.
        this = (now.hour, frozenset(zip(rows["player_name"].astype(str), rows["status"].astype(str),
                                        strict=True)))  # fmt: skip
        if this != marked and _mark_ruled_out(engine, day, rows, now):
            marked = this
        return rows, injuries

    out = os.environ.get("GITHUB_OUTPUT")
    if upcoming(datetime.now(UTC)).empty:
        typer.echo(f"late news: no games left to update on {day}")
        run = job.WatchRun()
    else:
        if cloud:
            _cloud_update(engine, push=False)
        sync(target=target)
        run = job.watch(
            upcoming,
            report,
            predict_games,
            lambda games: _publish_day(day, target, only=games),
            budget=timedelta(minutes=budget_minutes),
            interval=timedelta(minutes=interval_minutes),
        )
        typer.echo(f"late news: {run.polls} looks, {run.updates} updates, "
                   f"{len(run.games)} games{', handing off' if run.handoff else ''}")  # fmt: skip
    if out:
        with open(out, "a") as f:
            f.write(f"handoff={'true' if run.handoff else 'false'}\n")


@app.command()
def monitor(
    target: TargetOpt = DbTarget.dev,
    pull: Annotated[
        bool, typer.Option("--pull/--no-pull", help="Pull the staged history from pipeline_state.")
    ] = False,
    validate: Annotated[
        bool,
        typer.Option(
            help="Instead: set and check the rules on 2017-18..2024-25 and write "
            "ml/config/monitor.json and ml/reports/monitor_validation.md."
        ),
    ] = False,
) -> None:
    """Phase 21: is a published model broken, or clearly worse than its baseline?

    A prediction check (the last 3 game days of predictions against the baseline) and a results
    check (the last 200 graded games) for the win chance, the projected score and the player
    projections. Writes `alert=true/false` and `body=<path>` (markdown for the GitHub issue) to
    $GITHUB_OUTPUT. Postgres and the staged history only."""
    import os

    from tipoff.config import CURRENT_SEASON, DATA_DIR
    from tipoff.publish.monitor import Settings, evaluate, read_frames, report

    if validate:
        from tipoff.models.monitor_history import check, save_settings, write_report

        res = check()
        write_report(res)
        save_settings(res)
        r = res["settings"].rule
        typer.echo(f"monitor: results check {r.window} games, z > {r.z}, {r.days} game days; "
                   "report: ml/reports/monitor_validation.md")  # fmt: skip
        return
    from tipoff.db import get_engine
    from tipoff.predict.backfill import _prev

    engine = get_engine(target.value)
    if pull:
        from tipoff.state import pull_staged

        meta = pull_staged(engine)
        typer.echo(f"state: pulled staged history through {meta.get('through')}")
    settings = Settings.load()
    frames = read_frames(engine, (_prev(CURRENT_SEASON), CURRENT_SEASON))
    statuses = evaluate(frames, settings)
    body = report(statuses, settings)
    alert = any(s.alert for s in statuses)
    typer.echo(body)
    flagged = [s.monitor for s in statuses if s.alert]
    typer.echo(f"monitor: {'ALERT: ' + ', '.join(flagged) if flagged else 'all clear'}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        path = DATA_DIR / "monitor" / "issue.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body + "\n")
        with open(out, "a") as f:
            f.write(f"alert={'true' if alert else 'false'}\nbody={path}\n")


@app.command()
def stats(
    target: TargetOpt = DbTarget.dev,
    rewrite: Annotated[
        bool, typer.Option(help="Rewrite every game in scope, not just new ones.")
    ] = False,
) -> None:
    """Write this season's and last season's box scores for the site's advanced stats."""
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.db import get_engine
    from tipoff.publish.stats import publish_stats

    res = publish_stats(get_engine(target.value),
                        pd.read_parquet(STAGED_DIR / "team_games.parquet"),
                        pd.read_parquet(STAGED_DIR / "player_games.parquet"),
                        only_new=not rewrite)  # fmt: skip
    typer.echo(
        f"stats: {res.games} games ({res.team_rows} team rows, {res.player_rows} player rows) "
        f"written to {target.value}; {res.skipped_unsynced} not synced yet"
    )


@app.command("freshness-check")
def freshness_check(
    date_: DateOpt = "today",
    target: TargetOpt = DbTarget.dev,
    upcoming_only: Annotated[bool, typer.Option(help="Ignore games already started.")] = False,
) -> None:
    """Exit 1 if any scheduled game on the date lacks a live pregame prediction, or the daily game's
    next set isn't out."""
    from tipoff.db import get_engine
    from tipoff.publish.freshness import missing_predictions

    day = _day(date_)
    missing = missing_predictions(get_engine(target.value), day, upcoming_only=upcoming_only)
    if missing:
        typer.echo(f"freshness: {len(missing)} game(s) on {day} have no prediction: {missing}")
        raise typer.Exit(1)
    scope = "all upcoming games" if upcoming_only else "all games"
    typer.echo(f"freshness: {scope} on {day} have predictions")
    due = _game_day(get_engine(target.value))
    if due is not None and _day("today") == day:
        typer.echo(f"freshness: the daily game has no questions for {due}")
        raise typer.Exit(1)


@app.command()
def daily(
    target: Annotated[DbTarget, typer.Option("--target")] = DbTarget.prod,
    if_needed: Annotated[
        bool, typer.Option(help="Do nothing if today's games already have predictions.")
    ] = False,
    cloud: Annotated[
        bool,
        typer.Option(
            help="GitHub Actions mode: cdn.nba.com box scores + state from Postgres. "
            "Never calls stats.nba.com."
        ),
    ] = False,
    refresh: Annotated[
        bool,
        typer.Option(
            help="Evening run: once the 17:45 ET injury report snapshot is due, re-predict and "
            "re-publish today's games that haven't started (once a day)."
        ),
    ] = False,
) -> None:
    """The daily job: new results -> stage -> sync -> predict and project today (ET) ->
    publish -> fill projected players' actual lines -> box scores for the advanced stats ->
    season odds."""
    from tipoff.db import get_engine, today_et
    from tipoff.publish.freshness import missing_predictions

    day = today_et()
    engine = get_engine(target.value)
    if refresh:
        _refresh(day, target, engine, cloud)
        return
    _settle_game(engine)
    source = ModelSource.db if cloud else ModelSource.mlflow
    if if_needed and not missing_predictions(engine, day, upcoming_only=True):
        if _game_day(engine) is None:
            typer.echo(f"daily: nothing left to publish for {day} on {target.value}")
            return
        # A day without games (or a set that failed earlier): only the daily game is due.
        if cloud:
            _cloud_update(engine)
        sync(target=target)
        _publish_game(engine, source)
        return
    if cloud:
        _cloud_update(engine)
    else:
        ingest(seasons=f"{CURRENT_SEASON}:{CURRENT_SEASON}", source=Source.all, force=False,
               dry_run=False, stage=True, verbose=False)  # fmt: skip
    sync(target=target)
    staged = predict(date_=day.isoformat(), model_source=source, target=target, players=True,
                     snapshot=Snapshot.am, injury=True)  # fmt: skip
    if cloud and staged:
        _push_injuries(engine)
    _publish_if_predicted(day, target)
    _publish_game(engine, source)
    # Player steps come after the game predictions are out, and never stop the job.
    try:
        results(target=target)
    except SQLAlchemyError as e:
        typer.echo(f"results: failed ({type(e).__name__}); game predictions are unaffected",
                   err=True)  # fmt: skip
    try:
        stats(target=target)
    except SQLAlchemyError as e:
        typer.echo(f"stats: failed ({type(e).__name__}); game predictions are unaffected",
                   err=True)  # fmt: skip
    try:
        simulate(date_=day.isoformat(), sims=10_000, target=target, backtest=False, test=False,
                 force_retest=False)  # fmt: skip
    except (SQLAlchemyError, OSError, KeyError, ValueError) as e:
        typer.echo(f"simulate: failed ({type(e).__name__}: {e}); game predictions are "
                   "unaffected", err=True)  # fmt: skip
    freshness_check(date_=day.isoformat(), target=target, upcoming_only=True)


def _push_injuries(engine) -> None:
    from tipoff.state import push_staged

    push_staged(engine)
    typer.echo("state: staged pushed (with the new injury report snapshot)")


def _refresh(day: date, target: DbTarget, engine, cloud: bool) -> None:
    """The evening re-publish with the 17:45 ET injury report (see ``daily --refresh``)."""
    from datetime import datetime

    from tipoff.config import STAGED_DIR
    from tipoff.ingest.injury_report import ET, SNAPSHOTS, SNAPSHOTS_FILE

    now_et = datetime.now(ET)
    if now_et.time() < SNAPSHOTS["pm"]:
        typer.echo(f"refresh: the evening snapshot is due at {SNAPSHOTS['pm']} ET; not yet")
        return
    if cloud:
        _cloud_update(engine)
    snaps_path = STAGED_DIR / SNAPSHOTS_FILE
    if snaps_path.exists():
        import pandas as pd

        snaps = pd.read_parquet(snaps_path)
        if ((snaps["game_date"] == pd.Timestamp(day)) & (snaps["snapshot"] == "pm")).any():
            typer.echo(f"refresh: {day} already refreshed")
            return
    sync(target=target)
    source = ModelSource.db if cloud else ModelSource.mlflow
    staged = predict(date_=day.isoformat(), model_source=source, target=target, players=True,
                     snapshot=Snapshot.pm, injury=True)  # fmt: skip
    if not staged:
        typer.echo("refresh: no evening injury report snapshot; nothing re-published")
        return
    _mark_from_staged(engine, day, Snapshot.pm)
    if cloud:
        _push_injuries(engine)
    _publish_if_predicted(day, target)


def _publish_if_predicted(day: date, target: DbTarget) -> bool:
    """Publish the day's predictions if `predict` wrote any. A day with no games to predict
    (none scheduled, or all started) writes no file: that's nothing to publish, not an error."""
    from tipoff.config import PREDICTIONS_DIR

    if not (PREDICTIONS_DIR / "live" / f"{day.isoformat()}.parquet").exists():
        typer.echo(f"publish: no predictions for {day}; nothing to publish")
        return False
    publish(date_=day.isoformat(), target=target)
    return True


def _cloud_update(engine, push: bool = True) -> None:
    """Pull staged history, add newly finished games from cdn box scores, push it back (unless
    ``push`` is off: the late-news job runs next to the daily job and must not overwrite it)."""
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.ingest import nba_cdn
    from tipoff.ingest.cdn_box import ingest_boxscores, missing_final_games
    from tipoff.ingest.stage import stage_incremental
    from tipoff.state import pull_staged, push_staged

    meta = pull_staged(engine)
    typer.echo(f"state: pulled staged history through {meta.get('through')}")
    schedule = nba_cdn.ingest_schedule()
    nba_cdn.ingest_scoreboard()
    todo = missing_final_games(schedule, pd.read_parquet(STAGED_DIR / "games.parquet"))
    if todo.empty:
        typer.echo("cdn box scores: no new finished games")
        return
    teams, players = ingest_boxscores(todo)
    counts = stage_incremental(teams, players)
    if push:
        push_staged(engine)
    typer.echo(f"cdn box scores: {len(todo)} new games staged {counts}"
               f"{'; state pushed' if push else ''}")  # fmt: skip


@app.command()
def retrain(
    target: Annotated[DbTarget, typer.Option("--target")] = DbTarget.prod,
    pull: Annotated[
        bool, typer.Option("--pull/--no-pull", help="Pull the staged history from pipeline_state.")
    ] = True,
    dry_run: Annotated[bool, typer.Option(help="Evaluate only; push nothing.")] = False,
    summary: Annotated[str | None, typer.Option(help="Write the markdown report here.")] = None,
    decision: Annotated[str | None, typer.Option(help="Write the decisions (JSON) here.")] = None,
) -> None:
    """Weekly retrain: refit both models, promote each only if no worse than what was published.

    Compares a weekly walk-forward of each champion's recipe over the last 4 complete weeks with
    the stored pregame predictions and projections for the same games (models/retrain.py). Uses
    only the staged history (cdn.nba.com in the cloud), never stats.nba.com.
    """
    import json
    from pathlib import Path

    from tipoff.db import get_engine
    from tipoff.models.retrain import run_retrain

    result = run_retrain(get_engine(target.value), pull=pull, dry_run=dry_run)
    typer.echo(result.summary)
    if summary:
        Path(summary).write_text(result.summary)
    if decision:
        out = {
            "game": {"promote": result.game.promote, "reason": result.game.reason},
            "player": None if result.player is None
            else {"promote": result.player.promote, "reason": result.player.reason},
            "score": None if result.score is None
            else {"promote": result.score.promote, "reason": result.score.reason},
            "pushed": result.pushed,
            "dry_run": dry_run,
        }  # fmt: skip
        Path(decision).write_text(json.dumps(out, indent=2))


state_app = typer.Typer(help="Pipeline state in Postgres for the cloud daily job.")
app.add_typer(state_app, name="state")


class StateWhat(StrEnum):
    staged = "staged"
    injuries = "injuries"
    champion = "champion"
    player_champion = "player-champion"
    score_champion = "score-champion"
    live_champion = "live-champion"
    live_player_champion = "live-player-champion"
    all = "all"


@state_app.command("push")
def state_push(
    what: Annotated[StateWhat, typer.Option("--what")] = StateWhat.all,
    target: TargetOpt = DbTarget.dev,
) -> None:
    """Upload local staged history and/or the MLflow champions to pipeline_state."""
    from tipoff.db import get_engine
    from tipoff.state import push_champion, push_staged

    engine = get_engine(target.value)
    if what in (StateWhat.staged, StateWhat.all):
        typer.echo(f"state: staged pushed ({push_staged(engine)[:12]}) to {target.value}")
    if what is StateWhat.injuries:
        from tipoff.state import push_injuries

        meta = push_injuries(engine)
        typer.echo(f"state: injury report tables added to {target.value}'s staged history "
                   f"(through {meta.get('through')})")  # fmt: skip
    if what in (StateWhat.champion, StateWhat.all):
        from tipoff.models.final import load_champion
        from tipoff.predict.run import champion_info

        info = champion_info()
        digest = push_champion(engine, load_champion(), info)
        typer.echo(f"state: champion {info['model_version']} pushed ({digest[:12]}) "
                   f"to {target.value}")  # fmt: skip
    if what in (StateWhat.player_champion, StateWhat.all):
        from tipoff.models.train_player import load_player_champion
        from tipoff.state import push_player_champion

        model, pinfo = load_player_champion()
        digest = push_player_champion(engine, model, pinfo)
        typer.echo(f"state: player champion {pinfo['model_version']} pushed ({digest[:12]}) "
                   f"to {target.value}")  # fmt: skip
    if what in (StateWhat.score_champion, StateWhat.all):
        from tipoff.models.train_score import load_score_champion
        from tipoff.state import push_score_champion

        model, sinfo = load_score_champion()
        digest = push_score_champion(engine, model, sinfo)
        typer.echo(f"state: score champion {sinfo['model_version']} pushed ({digest[:12]}) "
                   f"to {target.value}")  # fmt: skip
    if what in (StateWhat.live_champion, StateWhat.all):
        from tipoff.models.train_live import load_live_champion
        from tipoff.state import push_live_champion

        try:
            model = load_live_champion()
        except Exception as e:
            if what is StateWhat.live_champion:
                raise
            typer.echo(f"state: no live champion registered ({type(e).__name__}); skipped")
        else:
            info = {"model_version": model.version, "kind": model.kind,
                    "train_window": getattr(model, "train_window", None)}  # fmt: skip
            digest = push_live_champion(engine, model, info)
            typer.echo(f"state: live champion {model.version} pushed ({digest[:12]}) "
                       f"to {target.value}")  # fmt: skip
    if what in (StateWhat.live_player_champion, StateWhat.all):
        from tipoff.models.train_live_players import load_live_player_champion
        from tipoff.state import push_live_player_champion

        try:
            model = load_live_player_champion()
        except Exception as e:
            if what is StateWhat.live_player_champion:
                raise
            typer.echo(f"state: no live player champion registered ({type(e).__name__}); skipped")
        else:
            info = {"model_version": model.version, "kind": model.kind,
                    "train_window": getattr(model, "train_window", None)}  # fmt: skip
            digest = push_live_player_champion(engine, model, info)
            typer.echo(f"state: live player champion {model.version} pushed ({digest[:12]}) "
                       f"to {target.value}")  # fmt: skip


@state_app.command("pull")
def state_pull(target: TargetOpt = DbTarget.dev) -> None:
    """Download staged history from pipeline_state into data/staged."""
    from tipoff.db import get_engine
    from tipoff.state import pull_staged

    meta = pull_staged(get_engine(target.value))
    typer.echo(f"state: staged pulled ({meta})")


game_app = typer.Typer(help="The daily game: publish a day's questions, settle its results.")
app.add_typer(game_app, name="game")


def _game_day(engine) -> date | None:
    """The day a new question set is due for, or None (also where the tables don't exist yet)."""
    from datetime import datetime

    from tipoff.daily_game.store import next_day, ready
    from tipoff.db import today_et

    return next_day(engine, today_et(), datetime.now(UTC)) if ready(engine) else None


def _make_set(engine, source: ModelSource, day: date):
    """Build ``day``'s set: from the published predictions if it's today, else from predictions
    made for the game only. None if the day has no predictions."""
    from datetime import datetime

    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.daily_game.chances import load_simulator
    from tipoff.daily_game.store import _filed, build, future_inputs, published_inputs
    from tipoff.db import today_et

    injuries, _ = _injuries_for(day, Snapshot.am)
    if day == today_et():
        inputs = published_inputs(engine, day, datetime.now(UTC))
    else:
        inputs = future_inputs(day, source.value, engine, injuries)
    sim, fit_on = load_simulator()
    filed = set() if injuries is None else _filed(injuries, day)
    boxes = pd.read_parquet(STAGED_DIR / "player_games.parquet")
    return build(day, inputs, filed, boxes, sim, spread=fit_on)


def _publish_game(engine, source: ModelSource) -> None:
    """The next question set, if one is due. Never stops the job that calls it."""
    from tipoff.daily_game.store import publish as publish_set

    try:
        day = _game_day(engine)
        if day is None:
            return
        made = _make_set(engine, source, day)
        if made is None:
            typer.echo(f"game: no predictions to build {day}'s questions from", err=True)
            return
        publish_set(engine, made)
        typer.echo(f"game: {day}'s {len(made.questions)} questions published "
                   f"({len(made.options)} answers)")  # fmt: skip
        _mark_from_staged(engine, day, Snapshot.am)
    except Exception as e:
        logging.getLogger(__name__).exception("daily game")
        typer.echo(f"game: failed ({type(e).__name__}: {e}); predictions are unaffected", err=True)


def _mark_ruled_out(engine, day: date, rows, now) -> bool:
    """False if the database couldn't be reached."""
    from tipoff.daily_game.store import mark_ruled_out

    try:
        n = mark_ruled_out(engine, day, rows, now)
        if n:
            typer.echo(f"game: {n} answers newly ruled out or back on {day}")
        return True
    except SQLAlchemyError as e:
        typer.echo(f"game: couldn't mark ruled-out players ({type(e).__name__})", err=True)
        return False


def _mark_from_staged(engine, day: date, snapshot: Snapshot) -> None:
    from datetime import datetime

    import pandas as pd

    injuries, _ = _injuries_for(day, snapshot)
    if injuries is not None:
        rows = injuries[pd.to_datetime(injuries["game_date"]) == pd.Timestamp(day)]
        _mark_ruled_out(engine, day, rows, datetime.now(UTC))


def _settle_game(engine, tries: int = 1) -> None:
    """Settle what's over, waiting up to ``tries`` minutes for box scores not marked final yet."""
    import time

    from tipoff.daily_game.store import settle

    for i in range(tries):
        try:
            res = settle(engine)
        except Exception as e:
            typer.echo(f"game: settling failed ({type(e).__name__}: {e})", err=True)
            return
        if res.questions or res.sets or res.corrected:
            typer.echo(f"game: {res.questions} questions settled, {len(res.sets)} days complete, "
                       f"{res.corrected} answers corrected")  # fmt: skip
        if not res.waiting or i == tries - 1:
            return
        time.sleep(60)


@game_app.command("fit")
def game_fit() -> None:
    """How results spread around projections -> ml/config/daily_game_spread.json. Fit on 2024-25
    (predicted by a model that never saw it); 2025-26 isn't used."""
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.daily_game.chances import (
        SPREAD_PATH,
        Simulator,
        add_count_means,
        save_simulator,
    )
    from tipoff.daily_game.history import LAST_ALLOWED, load_season

    boxes = pd.read_parquet(STAGED_DIR / "player_games.parquet",
                            filters=[("season", "<=", LAST_ALLOWED)])  # fmt: skip
    rows = add_count_means(load_season(LAST_ALLOWED)["players"], boxes)
    save_simulator(Simulator.fit(rows[rows["role"] == "replay"]), LAST_ALLOWED)
    typer.echo(f"Wrote {SPREAD_PATH}")


@game_app.command("publish")
def game_publish(
    target: TargetOpt = DbTarget.dev,
    model_source: Annotated[
        ModelSource, typer.Option(help="mlflow = local registry; db = pipeline_state (cloud).")
    ] = ModelSource.mlflow,
) -> None:
    """Publish the next game day's seven questions, unless they're already out."""
    from tipoff.db import get_engine

    engine = get_engine(target.value)
    if _game_day(engine) is None:
        typer.echo("game: no question set is due")
        return
    _publish_game(engine, model_source)


@game_app.command("settle")
def game_settle(target: TargetOpt = DbTarget.dev) -> None:
    """Settle every question whose games are over, from final box scores (safe in CI)."""
    from tipoff.db import get_engine

    _settle_game(get_engine(target.value))


@app.command("game-replay")
def game_replay(
    refresh: Annotated[
        bool, typer.Option(help="Predict the seasons again instead of using the saved files.")
    ] = False,
) -> None:
    """Replay the daily game on 2021-22..2024-25 -> ml/reports/daily_game.md. Never 2025-26."""
    import pandas as pd

    from tipoff.config import STAGED_DIR
    from tipoff.daily_game import report
    from tipoff.daily_game.history import REPLAY_SEASONS, load_season, tipoffs
    from tipoff.daily_game.replay import load_options

    last = [("season", "<=", REPLAY_SEASONS[-1])]
    tips = tipoffs(REPLAY_SEASONS, pd.read_parquet(STAGED_DIR / "games.parquet", filters=last))
    if refresh:
        boxes = pd.read_parquet(STAGED_DIR / "player_games.parquet", filters=last)
        for season in REPLAY_SEASONS:
            load_season(season, refresh=True)
            load_options(season, boxes, tips, refresh=True)
            typer.echo(f"{season} predicted")
    report.write(tips)
    typer.echo(f"Wrote {report.PATH}")
