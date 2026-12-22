"""Run the season simulator for a date and write ``season_odds`` (schema: web/lib/db/schema.ts).

Inputs are what the cloud job already has: the staged history, this season's cdn.nba.com
schedule, and the published predictions in Postgres (today's model probabilities replace Elo for
today's games). Never touches stats.nba.com. A re-run for the same date replaces its rows.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

import pandas as pd
from sqlalchemy import Engine, MetaData, Table, text

from tipoff.config import CURRENT_SEASON, RAW_CDN_DIR, STAGED_DIR
from tipoff.db import upsert
from tipoff.features.elo import EloParams
from tipoff.simulate.roster import Rosters
from tipoff.simulate.season import SimConfig, simulate_season

log = logging.getLogger(__name__)

# What the site's odds run: Elo, hot, shifted by each team's expected roster (Phase 23).
DAILY = SimConfig(roster=True)

# Schedule id prefixes the odds use (the NBA Cup final, 006, counts for nothing).
PREFIX_TO_TYPE = {"002": "regular", "005": "playin", "004": "playoffs"}

TODAY_SQL = text("""
    select p.game_id, p.home_win_prob
    from current_game_predictions p
    join games g on g.game_id = p.game_id
    where g.game_date = :day and g.season_type = 'regular'
""")
ODDS_COLUMNS = ["wins_now", "losses_now", "wins_mean", "losses_mean", "wins_p10", "wins_p90",
                "seed_probs", "top6_prob", "playin_prob", "playoff_prob", "round2_prob",
                "conf_finals_prob", "finals_prob", "title_prob", "rating"]  # fmt: skip


@dataclass
class Inputs:
    history: pd.DataFrame  # played games, staged format
    schedule: pd.DataFrame  # this season's schedule (cdn): regular season, play-in, playoffs
    rosters: Rosters | None = None  # from the staged box scores; None runs on Elo alone


def load_inputs(season: str = CURRENT_SEASON) -> Inputs:
    """Staged history, plus finished games on the schedule whose box scores aren't staged yet.
    The simulator plays only the regular-season part of the schedule; finished play-in and
    playoff games are real results it keeps."""
    history = pd.read_parquet(STAGED_DIR / "games.parquet")
    schedule = pd.read_parquet(RAW_CDN_DIR / "schedule" / f"{season}.parquet")
    schedule = schedule[schedule["game_id"].str[:3].isin(PREFIX_TO_TYPE)]
    return Inputs(add_schedule_finals(history, schedule, season), schedule, _rosters())


def _rosters() -> Rosters | None:
    try:
        players = pd.read_parquet(STAGED_DIR / "player_games.parquet")
        return Rosters(players, EloParams.load().carryover)
    except Exception:  # the odds still run, on Elo alone
        log.exception("reading rosters for the season odds")
        return None


def add_schedule_finals(history: pd.DataFrame, schedule: pd.DataFrame, season: str) -> pd.DataFrame:
    done = schedule[(schedule["status"] == "final") & ~schedule["game_id"].isin(history["game_id"])]
    done = done.dropna(subset=["home_score", "away_score", "home_team_id", "away_team_id"])
    if done.empty:
        return history
    extra = pd.DataFrame({
        "game_id": done["game_id"], "season": season,
        "season_type": done["game_id"].str[:3].map(PREFIX_TO_TYPE),
        "game_date": pd.to_datetime(done["game_date"]),
        "home_team_id": done["home_team_id"].astype(int),
        "away_team_id": done["away_team_id"].astype(int),
        "home_pts": done["home_score"].astype(int), "away_pts": done["away_score"].astype(int),
        "home_win": done["home_score"] > done["away_score"],
        "is_neutral": done["is_neutral"].astype(bool), "overtimes": 0,
    })  # fmt: skip
    return pd.concat([history, extra], ignore_index=True)


def published_probs(engine: Engine, day: date) -> dict[str, float]:
    """The model's pregame probability for ``day``'s games (live beats backfill)."""
    with engine.connect() as conn:
        return {r.game_id: float(r.home_win_prob) for r in conn.execute(TODAY_SQL, {"day": day})}


def odds_rows(out: pd.DataFrame) -> list[dict]:
    a = out.attrs
    return [
        {"season": a["season"], "as_of": a["as_of"], "team_id": int(r["team_id"]),
         **{c: r[c] for c in ODDS_COLUMNS}, "n_sims": a["n_sims"], "method": a["method"]}
        for r in out.to_dict(orient="records")
    ]  # fmt: skip


def publish_odds(engine: Engine, out: pd.DataFrame) -> int:
    # Reflected here, not in tipoff.db.tables(): the rest of the daily job keeps working on a
    # database that hasn't been migrated yet, and only this step fails (and is caught).
    table = Table("season_odds", MetaData(), autoload_with=engine)
    rows = odds_rows(out)
    update = [c for c in rows[0] if c not in ("season", "as_of", "team_id")] if rows else []
    return upsert(engine, table, rows, ["season", "as_of", "team_id"], update)


def simulate_day(engine: Engine | None, day: date, inputs: Inputs, config: SimConfig | None = None,
                 season: str = CURRENT_SEASON) -> pd.DataFrame:  # fmt: skip
    overrides = published_probs(engine, day) if engine is not None else {}
    out = simulate_season(inputs.history, inputs.schedule, season, day,
                          config=config or DAILY, overrides=overrides,
                          rosters=inputs.rosters)  # fmt: skip
    out.attrs["overrides"] = len(overrides)
    return out


def season_days(inputs: Inputs, through: date) -> list[date]:
    """Every date from the season's first game to ``through``."""
    first = pd.to_datetime(inputs.schedule["game_date"]).min().date()
    return [d.date() for d in pd.date_range(first, through)]
