"""Who is on the floor at each play, as a live game knows it, and how strong the two fives are
(Phase 25, an input of the live win probability).

The play-by-play never lists the starters. The player-line parser (``pbp_players``) works them out
from the whole period, which is right for minutes played but uses plays that haven't happened yet.
``floor_at_plays`` uses only the plays so far: a starter is known once he acts or is subbed out
(all ten usually within the first four to six minutes), and from then on substitutions carry the
fives, between periods too (the feed records those changes against the five who ended the last
one). A player who acts without having been on takes the place of one not seen yet this period.
The same code runs on a finished game and on game night, so the input means the same in training
and live.

**Floor strength:** the sum of the five's lineup ratings (``features/lineup.py``: recent Game Score
per minute, from earlier games only), home minus away; 0 until both fives are known, and the last
known value in the middle of a substitution.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import pandas as pd

from tipoff.config import STAGED_DIR
from tipoff.features.lineup import LEAGUE_GS_PER_MIN, player_ratings
from tipoff.ingest.pbp import PBP_RAW_DIR
from tipoff.ingest.pbp_players import ON_FLOOR, _split_subs

FLOOR_DIR = STAGED_DIR / "pbp_floor"
COLUMNS = ["game_id", "order", "floor"]


class _Side:
    """One team's five: ``on`` maps a player to whether he's been seen on the floor this period."""

    def __init__(self) -> None:
        self.on: dict[int, bool] = {}

    def new_period(self) -> None:
        self.on = dict.fromkeys(self.on, False)

    def _make_room(self) -> None:
        while len(self.on) >= 5:
            unseen = [p for p, seen in self.on.items() if not seen]
            if not unseen:
                return
            del self.on[unseen[0]]

    def seen(self, pid: int) -> None:
        """He's on the floor, whether or not a substitution said so."""
        if pid not in self.on:
            self._make_room()
        self.on[pid] = True

    def sub(self, pid: int, way: str) -> None:
        if way == "in":
            self.on[pid] = True
        else:
            self.seen(pid)
            del self.on[pid]


def floor_at_plays(doc: dict[str, Any], home_team_id: int, away_team_id: int,
                   ratings: Mapping[int, float]) -> pd.DataFrame:  # fmt: skip
    """``order`` and ``floor`` after each play, from the plays up to it."""
    acts = _split_subs(sorted(doc["game"]["actions"], key=lambda a: a["orderNumber"]))
    sides = {int(home_team_id): _Side(), int(away_team_id): _Side()}
    home, away = sides[int(home_team_id)], sides[int(away_team_id)]
    period, floor = 0, 0.0
    out: dict[int, float] = {}
    left: set[int] = set()  # subbed out this period
    for a in acts:
        if int(a["period"]) != period:
            period, left = int(a["period"]), set()
            home.new_period()
            away.new_period()
        pid, side = int(a.get("personId") or 0), sides.get(int(a.get("teamId") or 0))
        if pid and side is not None:
            kind, sub = a.get("actionType"), a.get("subType")
            if kind == "substitution" and sub in ("in", "out"):
                side.sub(pid, sub)
                (left.add if sub == "out" else left.discard)(pid)
            # A play can be entered just after its player was subbed out: he isn't back on.
            elif pid not in left and (kind in ON_FLOOR or (kind == "foul" and sub != "technical")):
                side.seen(pid)
        if len(home.on) == 5 and len(away.on) == 5:
            floor = sum(ratings.get(p, LEAGUE_GS_PER_MIN) for p in home.on) - sum(
                ratings.get(p, LEAGUE_GS_PER_MIN) for p in away.on
            )
        out[int(a["orderNumber"])] = floor
    return pd.DataFrame({"order": list(out), "floor": list(out.values())},
                        columns=["order", "floor"])  # fmt: skip


# --- ratings -------------------------------------------------------------------------------


def _appearances(player_games: pd.DataFrame) -> pd.DataFrame:
    pg = player_games[player_games["minutes"] > 0]
    pg = pg.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
    return pg.assign(rating=player_ratings(pg)["rating"].to_numpy())


def ratings_now(player_games: pd.DataFrame) -> dict[int, float]:
    """Each player's rating after his latest game (for a game that hasn't been staged yet)."""
    last = _appearances(player_games).groupby("player_id").tail(1)
    return dict(zip(last["player_id"].astype(int), last["rating"], strict=True))


def ratings_before(player_games: pd.DataFrame) -> pd.Series:
    """(game_id, player_id) -> his rating before that game."""
    pg = _appearances(player_games)
    before = pg.groupby("player_id")["rating"].shift(1).fillna(LEAGUE_GS_PER_MIN)
    return before.set_axis(pd.MultiIndex.from_frame(pg[["game_id", "player_id"]]))


# --- staging -------------------------------------------------------------------------------


def _games(jobs: list[tuple[str, int, int, dict[int, float]]]) -> pd.DataFrame:
    out = []
    for path, home, away, ratings in jobs:
        doc = json.loads(gzip.decompress(Path(path).read_bytes()))
        df = floor_at_plays(doc, home, away, ratings)
        out.append(df.assign(game_id=doc["game"]["gameId"])[COLUMNS])
    return pd.concat(out, ignore_index=True)


def stage_floor(seasons: list[str], out_dir: Path | None = None, workers: int = 4) -> int:
    """Floor strength for every staged play-by-play game that doesn't have it yet, from the cached
    documents (never fetches), one parquet per season. Returns the number of games added."""
    from tipoff.ingest.pbp import load_pbp

    out_dir = out_dir or FLOOR_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    games = pd.read_parquet(STAGED_DIR / "games.parquet").set_index("game_id")
    home, away = games["home_team_id"], games["away_team_id"]
    before = None
    added = 0
    for season in seasons:
        path = out_dir / f"{season}.parquet"
        have = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=COLUMNS)
        staged = load_pbp([season])["game_id"].unique()
        todo = sorted(set(staged) - set(have["game_id"]))
        if not todo:
            continue
        if before is None:
            before = ratings_before(pd.read_parquet(STAGED_DIR / "player_games.parquet"))
        now = before[before.index.get_level_values(0).isin(todo)]
        by_game = {g: dict(zip(s.index.get_level_values(1).astype(int), s, strict=True))
                   for g, s in now.groupby(level=0)}  # fmt: skip
        raw = PBP_RAW_DIR / season
        jobs = [
            (str(raw / f"{g}.json.gz"), int(home[g]), int(away[g]), by_game.get(g, {}))
            for g in todo
        ]
        chunks = [jobs[i : i + 50] for i in range(0, len(jobs), 50)]
        if len(chunks) > 2 and workers > 1:
            with ProcessPoolExecutor(workers) as ex:
                new = list(ex.map(_games, chunks))
        else:
            new = [_games(c) for c in chunks]
        frames = [have, *new] if len(have) else new
        pd.concat(frames, ignore_index=True).to_parquet(path, index=False)
        added += len(todo)
    return added


def add_floor(pbp: pd.DataFrame, seasons: list[str], root: Path | None = None) -> pd.DataFrame:
    """Staged play-by-play states with their ``floor`` (0 where it isn't known)."""
    root = root or FLOOR_DIR
    paths = [root / f"{s}.parquet" for s in seasons]
    frames = [pd.read_parquet(p) for p in paths if p.exists()]
    if not frames:
        return pbp.assign(floor=0.0)
    out = pbp.merge(pd.concat(frames, ignore_index=True), on=["game_id", "order"], how="left")
    return out.assign(floor=out["floor"].fillna(0.0))
