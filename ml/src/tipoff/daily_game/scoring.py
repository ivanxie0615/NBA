"""Tiers, points and places. Pure functions: the replay and the nightly settlement share them."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

TIERS = ("Common", "Uncommon", "Rare", "Legendary")
PLACES = {"most": (1.0, 0.5, 0.5, 0.25, 0.25), "fewest": (1.0, 0.5), "winner": (1.0,)}


@dataclass(frozen=True)
class TierSet:
    """``cuts``: the lowest chance that is still Common, Uncommon and Rare. ``points``: a full
    score per tier, in ``TIERS`` order."""

    cuts: tuple[float, float, float] = (0.35, 0.15, 0.05)
    points: tuple[int, int, int, int] = (25, 50, 75, 100)

    def tier(self, chance: float | np.ndarray) -> np.ndarray:
        """Index into ``TIERS``. A chance exactly on a cut belongs to the more common tier."""
        c = np.asarray(chance, dtype=float)
        return (c < self.cuts[0]).astype(int) + (c < self.cuts[1]) + (c < self.cuts[2])

    def full(self, chance: float | np.ndarray) -> np.ndarray:
        return np.asarray(self.points)[self.tier(chance)]


@dataclass(frozen=True)
class Rules:
    most: TierSet = TierSet()
    fewest: TierSet = TierSet()
    winner: TierSet = TierSet()

    def of(self, kind: str) -> TierSet:
        return getattr(self, kind)

    def to_dict(self) -> dict:
        return asdict(self)


# In force on the site (the user's choice after the replay, 2026-12-28): the starting scores, with
# winners Common from 45% instead of 35% (ml/reports/daily_game.md).
LIVE_RULES = Rules(winner=TierSet(cuts=(0.45, 0.15, 0.05)))


def share(kind: str, place: int | None) -> float:
    """Share of the full score for a place (1 = first). None: no place."""
    shares = PLACES[kind]
    return shares[place - 1] if place is not None and 1 <= place <= len(shares) else 0.0


def round_points(x: float) -> int:
    """Half up (12.5 -> 13), so a score never depends on Python's round-half-to-even."""
    return math.floor(x + 0.5)


def places(values: dict, kind: str) -> dict:
    """Each player's place from the final box score, among the question's players who played.

    ``values``: player -> his stat, or None if he didn't play (left out: a void). Ties share the
    better place and the next place skips (1, 1, 3). In a "most" question a player needs at least
    1 of the stat to place."""
    played = {k: v for k, v in values.items() if v is not None}
    out = {}
    for k, v in played.items():
        if kind == "most":
            out[k] = 1 + sum(o > v for o in played.values()) if v >= 1 else None
        else:
            out[k] = 1 + sum(o < v for o in played.values())
    return out


def points(kind: str, full: int, place: int | None) -> int:
    return round_points(full * share(kind, place))
