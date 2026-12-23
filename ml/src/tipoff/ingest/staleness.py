"""Is the local data a backfill reads up to date? ``tipoff backfill`` asks before it writes.

A backfill replaces published rows with ones computed from local files, so files that miss last
week's games would quietly put old numbers over good ones. The check compares each table a
backfill reads with the finished games on a fresh cdn.nba.com schedule.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from tipoff.config import CURRENT_SEASON, FEATURES_DIR, STAGED_DIR
from tipoff.ingest.cdn_box import missing_final_games


@dataclass(frozen=True)
class Source:
    label: str
    fix: str  # the command that brings it up to date
    load: Callable[[], pd.DataFrame]  # game_id and game_date of the games it holds
    regular_only: bool = False
    # Play-by-play is missing for a few games on cdn.nba.com for good: only its newest games count.
    tail_only: bool = False


def _table(path) -> pd.DataFrame:
    cols = ["game_id", "game_date"]
    return pd.read_parquet(path, columns=cols) if path.exists() else pd.DataFrame(columns=cols)


def _pbp() -> pd.DataFrame:
    from tipoff.ingest.pbp import load_pbp

    ids = load_pbp([CURRENT_SEASON])["game_id"].unique()
    games = _table(STAGED_DIR / "games.parquet")
    return games[games["game_id"].isin(ids)]


GAMES = Source("games", "tipoff ingest", lambda: _table(STAGED_DIR / "games.parquet"))
PLAYER_GAMES = Source("player box scores", "tipoff ingest",
                      lambda: _table(STAGED_DIR / "player_games.parquet"))  # fmt: skip
GAME_FEATURES = Source("game features", "tipoff features",
                       lambda: _table(FEATURES_DIR / "game_features.parquet"))  # fmt: skip
PLAYER_FEATURES = Source("player features", "tipoff features",
                         lambda: _table(FEATURES_DIR / "player_features.parquet"),
                         regular_only=True)  # fmt: skip
PBP = Source("play-by-play", "tipoff ingest --source pbp", _pbp, tail_only=True)

# What each `tipoff backfill --what` reads, in the order to bring them up to date.
READS: dict[str, tuple[Source, ...]] = {
    "games": (GAMES, GAME_FEATURES),
    "scores": (GAMES, GAME_FEATURES),
    "postseason": (GAMES, GAME_FEATURES),
    "postseason-scores": (GAMES, GAME_FEATURES),
    "players": (GAMES, PLAYER_GAMES, PLAYER_FEATURES),
    "postseason-players": (GAMES, PLAYER_GAMES, PLAYER_FEATURES),
    "odds": (GAMES, PLAYER_GAMES),
    "live": (GAMES, PBP),
}


def stale_sources(what: str, schedule: pd.DataFrame) -> list[tuple[Source, pd.DataFrame]]:
    """The tables ``what`` reads that miss finished games, with the games they miss."""
    out = []
    for source in READS[what]:
        have = source.load()
        missing = missing_final_games(schedule, have)
        if source.regular_only:
            missing = missing[missing["game_id"].str.startswith("002")]
        if source.tail_only and not have.empty:
            newest = pd.to_datetime(have["game_date"]).max()
            missing = missing[pd.to_datetime(missing["game_date"]) >= newest]
        if not missing.empty:
            out.append((source, missing))
    return out


def describe(stale: list[tuple[Source, pd.DataFrame]]) -> str:
    lines = [
        f"  {s.label}: missing {len(m)} finished games since "
        f"{pd.to_datetime(m['game_date']).min().date()}"
        for s, m in stale
    ]
    # In READS order: features and play-by-play are built from the staged games.
    fixes = list(dict.fromkeys(s.fix for s, _ in stale))
    return "\n".join([*lines, "Run first: " + ", then ".join(f"`{f}`" for f in fixes)])
