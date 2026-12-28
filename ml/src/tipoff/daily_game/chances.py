"""From projections to every answer's chance of each place, by simulating the day's box scores.

- **Points, rebounds, assists:** the stored projection and 80% range set the centre and the spread;
  the shape comes from how the season before really landed around its projections, measured in
  range widths (``Shapes``).
- **Blocks, steals, threes:** a negative binomial around recent per-minute rate x projected minutes
  (``CountModel``).
- **Sitting out:** every player has a chance of playing from his line on the injury report,
  measured on the season before. Each answer's chances assume *he* plays (if he doesn't, the pick
  is void); everyone else may sit.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from tipoff.config import CONFIG_DIR
from tipoff.daily_game.history import EXTRA, decayed_rates
from tipoff.models.players import STATS

ALL_STATS = (*STATS, *EXTRA)
BINS = 8
SPREAD_PATH = CONFIG_DIR / "daily_game_spread.json"
GRID = 301  # quantiles kept per pool in the saved file
MIN_WIDTH = 1.0  # a range side is never treated as narrower than this
HALFLIFE = 25.0  # games; chosen in ml/reports/daily_game.md with PRIOR_MIN
PRIOR_MIN = 50.0  # minutes at the league's rate


@dataclass
class Shapes:
    """Past results around their projections: (result - projection) / that side of the range, by
    size of projection."""

    edges: dict[str, np.ndarray]
    pools: dict[str, list[np.ndarray]]

    @classmethod
    def fit(cls, past: pd.DataFrame, seed: int = 0) -> Shapes:
        rng = np.random.default_rng(seed)
        edges, pools = {}, {}
        p = past[past["played"].astype(bool)]
        for s in STATS:
            mid = p[f"proj_{s}"].to_numpy(float)
            e = np.quantile(mid, np.linspace(0, 1, BINS + 1)[1:-1])
            # Whole-number results spread over their unit, undone by rounding when sampling.
            y = p[s].to_numpy(float) + rng.uniform(-0.5, 0.5, len(p))
            d = y - mid
            lo, hi = _sides(p, s)
            r = np.where(d >= 0, d / hi, d / lo)
            b = np.searchsorted(e, mid, side="right")
            edges[s], pools[s] = e, [np.sort(r[b == i]) for i in range(BINS)]
        return cls(edges, pools)

    def sample(self, stat: str, rows: pd.DataFrame, n: int, rng) -> np.ndarray:
        mid = rows[f"proj_{stat}"].to_numpy(float)
        lo, hi = _sides(rows, stat)
        b = np.searchsorted(self.edges[stat], mid, side="right")
        out = np.empty((n, len(rows)))
        for j in range(len(rows)):
            pool = self.pools[stat][b[j]]
            r = pool[rng.integers(0, len(pool), n)]
            out[:, j] = mid[j] + np.where(r >= 0, r * hi[j], r * lo[j])
        return np.clip(np.rint(out), 0, None)


def _sides(rows: pd.DataFrame, s: str) -> tuple[np.ndarray, np.ndarray]:
    mid = rows[f"proj_{s}"].to_numpy(float)
    return (np.clip(mid - rows[f"proj_{s}_lo"].to_numpy(float), MIN_WIDTH, None),
            np.clip(rows[f"proj_{s}_hi"].to_numpy(float) - mid, MIN_WIDTH, None))  # fmt: skip


@dataclass
class CountModel:
    """Negative binomial: variance = mean + mean^2 / size, one size per stat."""

    size: dict[str, float]

    @classmethod
    def fit(cls, past: pd.DataFrame, suffix: str = "_mean") -> CountModel:
        from scipy.optimize import minimize_scalar

        p = past[past["played"].astype(bool)]
        size = {}
        for s in EXTRA:
            y, m = p[s].to_numpy(float), p[f"{s}{suffix}"].to_numpy(float)
            res = minimize_scalar(lambda k, y=y, m=m: -nb_loglik(y, m, np.exp(k)).mean(),
                                  bounds=(-1, 6), method="bounded")  # fmt: skip
            size[s] = float(np.exp(res.x))
        return cls(size)

    def sample(self, stat: str, rows: pd.DataFrame, n: int, rng,
               suffix: str = "_mean") -> np.ndarray:  # fmt: skip
        m, k = np.clip(rows[f"{stat}{suffix}"].to_numpy(float), 1e-3, None), self.size[stat]
        return rng.poisson(rng.gamma(k, m / k, (n, len(rows)))).astype(float)


def nb_loglik(y: np.ndarray, mean: np.ndarray, size: float) -> np.ndarray:
    from scipy.stats import nbinom

    m = np.clip(mean, 1e-3, None)
    return nbinom.logpmf(y, size, size / (size + m))


def add_count_means(players: pd.DataFrame, player_games: pd.DataFrame, halflife: float = HALFLIFE,
                    prior_min: float = PRIOR_MIN) -> pd.DataFrame:  # fmt: skip
    """``{stat}_mean`` = shrunk per-minute rate x projected minutes, and ``{stat}_base``, the
    last-10 average (the baseline). Uses games on strictly earlier dates only."""
    r = decayed_rates(player_games, players, halflife, prior_min)
    out = players.copy()
    for s in EXTRA:
        out[f"{s}_mean"] = r[f"{s}_rate"] * players["proj_minutes"]
        out[f"{s}_base"] = r[f"{s}_l10"].fillna(0.0) + 0.05
    return out


def play_rates(past: pd.DataFrame) -> dict[str, float]:
    """Share of eligible players who played, by injury-report line."""
    g = past.groupby("availability")["played"].agg(["mean", "size"])
    overall = float(past["played"].mean())
    return {k: float((r["mean"] * r["size"] + 20 * overall) / (r["size"] + 20))
            for k, r in g.iterrows()}  # fmt: skip


@dataclass
class Simulator:
    shapes: Shapes
    counts: CountModel
    plays: dict[str, float]
    n: int = 5000
    count_suffix: str = "_mean"

    @classmethod
    def fit(cls, past: pd.DataFrame, n: int = 5000, count_suffix: str = "_mean") -> Simulator:
        """``past``: the season before, with projections from a model that never saw it."""
        return cls(Shapes.fit(past), CountModel.fit(past, count_suffix), play_rates(past), n,
                   count_suffix)  # fmt: skip

    def play_chance(self, rows: pd.DataFrame) -> np.ndarray:
        clear = self.plays.get("Clear", 1.0)
        return np.array([self.plays.get(a, clear) for a in rows["availability"]])

    def question(self, kind: str, stat: str, rows: pd.DataFrame, rng) -> pd.DataFrame:
        """Per player, given that he plays: ``p1`` (first, ties included), ``p23`` and ``p45``
        (2nd-3rd, 4th-5th; for "fewest", ``p23`` is 2nd only), and ``plays``."""
        if stat in STATS:
            y = self.shapes.sample(stat, rows, self.n, rng)
        else:
            y = self.counts.sample(stat, rows, self.n, rng, self.count_suffix)
        chance = self.play_chance(rows)
        on = rng.random(y.shape) < chance
        rank = place_draws(y, on, kind)
        ok = y >= 1 if kind == "most" else np.ones_like(on)
        second = (rank >= 2) & (rank <= (3 if kind == "most" else 2))
        fourth = (rank >= 4) & (rank <= 5) & (kind == "most")
        return pd.DataFrame({
            "p1": ((rank == 1) & ok).mean(0), "p23": (second & ok).mean(0),
            "p45": (fourth & ok).mean(0), "plays": chance,
        }, index=rows.index)  # fmt: skip


def save_simulator(sim: Simulator, fit_on: str, path: Path = SPREAD_PATH) -> None:
    """The spread of results as a small JSON file (each pool as ``GRID`` quantiles)."""
    q = np.linspace(0, 1, GRID)
    out = {
        "fit_on": fit_on,
        "edges": {s: [round(float(v), 4) for v in e] for s, e in sim.shapes.edges.items()},
        "pools": {s: [[round(float(v), 3) for v in np.quantile(p, q)] for p in ps]
                  for s, ps in sim.shapes.pools.items()},
        "size": {s: round(v, 4) for s, v in sim.counts.size.items()},
        "plays": {k: round(v, 4) for k, v in sorted(sim.plays.items())},
    }  # fmt: skip
    path.write_text(json.dumps(out, separators=(",", ":")) + "\n")


def load_simulator(path: Path = SPREAD_PATH, n: int = 20_000) -> tuple[Simulator, str]:
    d = json.loads(path.read_text())
    shapes = Shapes({s: np.array(e) for s, e in d["edges"].items()},
                    {s: [np.array(p) for p in ps] for s, ps in d["pools"].items()})  # fmt: skip
    return Simulator(shapes, CountModel(d["size"]), d["plays"], n), d["fit_on"]


def place_draws(y: np.ndarray, on: np.ndarray, kind: str) -> np.ndarray:
    """Every player's place in every simulated night, as if he played; ``on`` says who else did."""
    sign = 1 if kind == "most" else -1
    v = np.where(on, sign * y, -np.inf)
    mine = sign * y
    # Rivals ahead of him. He is never ahead of himself: his own entry equals ``mine`` or is out.
    return 1 + (v[:, None, :] > mine[:, :, None]).sum(2)
