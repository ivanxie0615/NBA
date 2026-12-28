"""Which seven questions a game day gets. The same day and games always give the same set.

Default: 2 winners; most points, rebounds, assists and blocks; fewest points from a shortlist of 5.
On some days steals or threes take the place of rebounds, assists or blocks. A one-game day has 1
winner and both blocks and steals or threes.

Locks: a question locks at the tip-off of its earliest game. Games that start well before most of
the day ("early") go into at most ``MAX_EARLY`` questions, and a question never mixes early games
with later ones.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

N_QUESTIONS = 7
SHORTLIST = 5
MAX_EARLY = 2
EARLY_BY = pd.Timedelta(hours=2)
REGULAR_MIN = 28.0  # projected minutes of a shortlist player
ROTATE = 0.4  # chance that steals or threes replace one of rebounds, assists, blocks


@dataclass(frozen=True)
class Question:
    kind: str  # winner | most | fewest
    stat: str | None
    game_ids: tuple[str, ...]
    player_ids: tuple[int, ...] = ()
    lock: pd.Timestamp | None = None


def day_seed(day: date) -> int:
    return int(pd.Timestamp(day).strftime("%Y%m%d"))


def _early(games: pd.DataFrame) -> set[str]:
    t = games["tipoff_utc"]
    if t.isna().any() or len(games) < 3:
        return set()
    # The day's middle tip-off: at least half the games start then or later.
    middle = t.sort_values().iloc[len(t) // 2]
    return set(games.loc[t < middle - EARLY_BY, "game_id"])


class _Games:
    """Hands out games, least used first, so a day's questions spread over its games."""

    def __init__(self, ids: list[str], early: set[str], rng) -> None:
        self.used = dict.fromkeys(ids, 0)
        self.early, self.rng, self.early_questions = early, rng, 0

    def take(self, n: int, avoid: frozenset[str] = frozenset()) -> tuple[str, ...]:
        pool = [g for g in self.used if g not in avoid]
        order = sorted(pool, key=lambda g: (self.used[g], self.rng.random()))
        if self.early_questions >= MAX_EARLY:
            order = [g for g in order if g not in self.early] or order
        early = order[0] in self.early
        chosen = [g for g in order if (g in self.early) == early][:n]
        self.early_questions += early
        for g in chosen:
            self.used[g] += 1
        return tuple(sorted(chosen))


def stats_for(n_games: int, rng) -> list[str]:
    extra = str(rng.choice(["stl", "fg3m"]))
    stats = ["pts", "reb", "ast", "blk"]
    if n_games == 1:
        return [*stats, extra]
    if rng.random() < ROTATE:
        stats[1 + int(rng.integers(0, 3))] = extra
    return stats


def shortlist(players: pd.DataFrame, rng) -> tuple[int, ...]:
    """Five regulars who aren't on the injury report, at most two from one team while others are
    available."""
    p = players.sort_values("proj_minutes", ascending=False)
    pool = p[(p["proj_minutes"] >= REGULAR_MIN) & p["availability"].isin(["Clear", "No report"])]
    if len(pool) < SHORTLIST:
        rest = p[~p["player_id"].isin(pool["player_id"])]
        pool = pd.concat([pool, rest.head(SHORTLIST - len(pool))])
    pool = pool.iloc[rng.permutation(len(pool))]
    nth = pool.groupby(["game_id", "team_id"]).cumcount()
    pool = pool.iloc[np.argsort(np.where(nth < 2, 0, nth), kind="stable")]
    return tuple(int(i) for i in pool["player_id"].head(SHORTLIST))


def pick_day(day: date, games: pd.DataFrame, players: pd.DataFrame) -> list[Question]:
    """``games``: game_id, tipoff_utc (NaT if unknown). ``players``: the eligible players
    (game_id, team_id, player_id, proj_minutes, availability)."""
    rng = np.random.default_rng(day_seed(day))
    n = len(games)
    if n == 0:
        return []
    games = games.sort_values("game_id")
    tip = games.set_index("game_id")["tipoff_utc"]
    bag = _Games(list(games["game_id"]), _early(games), rng)

    def lock(ids: tuple[str, ...]):
        t = tip.loc[list(ids)].min()
        return None if pd.isna(t) else t

    out: list[Question] = []
    chosen: frozenset[str] = frozenset()
    for _ in range(min(2, n)):
        ids = bag.take(1, chosen)
        chosen |= set(ids)
        out.append(Question("winner", None, ids, (), lock(ids)))
    for stat in stats_for(n, rng):
        ids = bag.take(int(rng.integers(1, 4)))
        who = players[players["game_id"].isin(ids)]
        out.append(Question("most", stat, ids, tuple(int(i) for i in who["player_id"]), lock(ids)))
    ids = bag.take(3)
    five = shortlist(players[players["game_id"].isin(ids)], rng)
    of_five = set(players.loc[players["player_id"].isin(five) & players["game_id"].isin(ids),
                              "game_id"])  # fmt: skip
    used = tuple(sorted(of_five))
    out.append(Question("fewest", "pts", used, five, lock(used)))
    return out
