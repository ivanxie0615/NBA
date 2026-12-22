"""Model monitoring (Phase 21): has a published model broken, or gone clearly worse than its
baseline? Two checks per monitor, both stateless (each run recomputes from what's published):

**Prediction check** (same day, no results needed): over the last ``days`` game days of published
predictions, how closely the model agrees with its baseline (correlation), how far it sits from
it on average (shift) and how spread out it is. An alert when any of them is outside the bounds
seen on 2017-18..2024-25 (``ml/config/monitor.json``). Catches pipeline breaks: a flat model,
predictions on the wrong games, a big shift.

**Results check** (slow drift): every graded game gets the model's error minus its baseline's
(positive = the model did worse); over the last ``window`` games up to a game day, a one-sided
test z = mean / (sd / sqrt(n)); an alert when z is above ``z`` on ``days`` game days in a row.

Monitors: the win chance (log loss against Elo; agreement on the log-odds scale), the projected
margin and total (squared error against the Elo margin and the league scoring level), and the
player projections' points, rebounds and assists (absolute error against each player's last-10
average, averaged per game so the players in one game count once).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from tipoff.config import CONFIG_DIR

MONITOR_CONFIG_PATH = CONFIG_DIR / "monitor.json"
MONITORS = ("win", "margin", "total", "pts", "reb", "ast")
LABELS = {
    "win": "Win chance vs Elo",
    "margin": "Projected margin vs Elo margin",
    "total": "Projected total vs league scoring level",
    "pts": "Player points vs last-10 average",
    "reb": "Player rebounds vs last-10 average",
    "ast": "Player assists vs last-10 average",
}
ERRORS = {
    "win": "log loss",
    "margin": "squared error",
    "total": "squared error",
    "pts": "absolute error",
    "reb": "absolute error",
    "ast": "absolute error",
}
# The model's and the baseline's columns, per monitor (frames as `tipoff monitor` reads them).
PAIRS = {
    "win": ("home_win_prob", "elo_home_win_prob"),
    "margin": ("margin", "elo_margin"),
    "total": ("total", "level_total"),
    "pts": ("pts", "pts_l10"),
    "reb": ("reb", "reb_l10"),
    "ast": ("ast", "ast_l10"),
}
PLAYER_MONITORS = ("pts", "reb", "ast")


@dataclass(frozen=True)
class Rule:
    """The results check."""

    window: int = 200  # graded games in each window
    z: float = 3.09  # one-sided 99.9%
    days: int = 3  # game days in a row

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Bounds:
    """The prediction check's limits for one monitor (None = not checked)."""

    corr_min: float | None
    shift_lo: float
    shift_hi: float
    spread_min: float


@dataclass
class Settings:
    rule: Rule = field(default_factory=Rule)
    days: int = 3  # game days of predictions in the prediction check
    min_games: int = 8  # fewer predictions than this: not checked
    bounds: dict[str, Bounds] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path = MONITOR_CONFIG_PATH) -> Settings:
        cfg = json.loads(path.read_text())
        p = cfg["predictions"]
        return cls(Rule(**cfg["results"]), p["days"], p["min_games"],
                   {m: Bounds(**b) for m, b in p["bounds"].items()})  # fmt: skip

    def to_dict(self) -> dict:
        return {"results": self.rule.to_dict(),
                "predictions": {"days": self.days, "min_games": self.min_games,
                                "bounds": {m: asdict(b)
                                           for m, b in self.bounds.items()}}}  # fmt: skip


# --- results check -------------------------------------------------------------------------


def _log_loss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    p = np.clip(p.astype(float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def win_gaps(df: pd.DataFrame) -> pd.DataFrame:
    """Graded rows with columns game_id, game_date, home_win_prob, elo_home_win_prob, home_win."""
    df = df.dropna(subset=["home_win"])
    y = df["home_win"].to_numpy(dtype=float)
    gap = _log_loss(df["home_win_prob"].to_numpy(), y) - _log_loss(
        df["elo_home_win_prob"].to_numpy(), y
    )
    return _frame(df, gap)


def score_gaps(df: pd.DataFrame, target: str) -> pd.DataFrame:
    """``target`` "margin" (columns margin, elo_margin, margin_actual) or "total" (total,
    level_total, total_actual)."""
    base = PAIRS[target][1]
    df = df.dropna(subset=[f"{target}_actual", base])
    y = df[f"{target}_actual"].to_numpy(dtype=float)
    gap = (df[target].to_numpy(dtype=float) - y) ** 2 - (df[base].to_numpy(dtype=float) - y) ** 2
    return _frame(df, gap)


def player_gaps(df: pd.DataFrame, stat: str) -> pd.DataFrame:
    """One row per projected player-game (columns game_id, game_date, ``stat`` (projected),
    ``{stat}_l10`` (the baseline), ``actual_{stat}``), averaged to one row per game."""
    d = df.dropna(subset=[stat, f"{stat}_l10", f"actual_{stat}"])
    a = d[f"actual_{stat}"].to_numpy(dtype=float)
    gap = np.abs(d[stat].to_numpy(dtype=float) - a) - np.abs(d[f"{stat}_l10"].to_numpy(float) - a)
    per = pd.DataFrame({"game_id": d["game_id"].to_numpy(), "game_date": d["game_date"].to_numpy(),
                        "gap": gap})  # fmt: skip
    return per.groupby(["game_id", "game_date"], as_index=False)["gap"].mean().pipe(_sorted)


def gaps_for(monitor: str, df: pd.DataFrame) -> pd.DataFrame:
    if monitor == "win":
        return win_gaps(df)
    if monitor in ("margin", "total"):
        return score_gaps(df, monitor)
    return player_gaps(df, monitor)


def _frame(df: pd.DataFrame, gap: np.ndarray) -> pd.DataFrame:
    out = pd.DataFrame({"game_id": df["game_id"].to_numpy(),
                        "game_date": df["game_date"].to_numpy(),
                        "gap": gap})  # fmt: skip
    return _sorted(out.dropna(subset=["gap"]))


def _sorted(df: pd.DataFrame) -> pd.DataFrame:
    df = df.assign(game_date=pd.to_datetime(df["game_date"]))
    return df.sort_values(["game_date", "game_id"]).reset_index(drop=True)


def daily_z(gaps: pd.DataFrame, rule: Rule, last_days: int | None = None) -> pd.DataFrame:
    """For each game day with a full window: n, mean gap, z. ``last_days`` keeps only the most
    recent game days (a run needs only enough to count the streak)."""
    if gaps.empty:
        return pd.DataFrame(columns=["game_date", "n", "gap", "z"])
    g = gaps["gap"].to_numpy(dtype=float)
    c1 = np.concatenate([[0.0], np.cumsum(g)])
    c2 = np.concatenate([[0.0], np.cumsum(g * g)])
    ends = gaps.groupby("game_date").size().cumsum()  # windows end on each day's last game
    if last_days is not None:
        ends = ends.iloc[-last_days:]
    n = rule.window
    rows = []
    for day, end in ends.items():
        start = end - n
        if start < 0:
            continue
        mean = (c1[end] - c1[start]) / n
        var = max((c2[end] - c2[start] - n * mean * mean) / (n - 1), 0.0)
        z = mean / np.sqrt(var / n) if var > 0 else 0.0
        rows.append((day, n, mean, z))
    return pd.DataFrame(rows, columns=["game_date", "n", "gap", "z"])


def runs_above(z: pd.DataFrame, rule: Rule) -> list[list]:
    """Stretches of consecutive game days with z above the threshold."""
    out, run = [], []
    for day, val in zip(z["game_date"], z["z"], strict=True):
        if val > rule.z:
            run.append(day)
        elif run:
            out.append(run)
            run = []
    if run:
        out.append(run)
    return out


def alert_episodes(gaps: pd.DataFrame, rule: Rule) -> list[dict]:
    """Over a whole history: each stretch where the results check would have fired."""
    return [{"fired": pd.Timestamp(r[rule.days - 1]).date().isoformat(),
             "until": pd.Timestamp(r[-1]).date().isoformat(), "days": len(r)}
            for r in runs_above(daily_z(gaps, rule), rule) if len(r) >= rule.days]  # fmt: skip


@dataclass
class ResultsStatus:
    games: int  # graded games available
    enough: bool  # at least one full window
    gap: float | None  # the latest window's mean gap (positive = model worse)
    z: float | None
    streak: int  # game days in a row above the threshold, ending on the latest
    alert: bool
    as_of: str | None  # the latest graded game day


def results_status(gaps: pd.DataFrame, rule: Rule) -> ResultsStatus:
    z = daily_z(gaps, rule, last_days=rule.days + 30)
    if z.empty:
        return ResultsStatus(len(gaps), False, None, None, 0, False, None)
    streak = 0
    for v in z["z"].to_numpy()[::-1]:
        if v <= rule.z:
            break
        streak += 1
    last = z.iloc[-1]
    as_of = pd.Timestamp(last["game_date"]).date().isoformat()
    return ResultsStatus(len(gaps), True, float(last["gap"]), float(last["z"]), streak,
                         streak >= rule.days, as_of)  # fmt: skip


# --- prediction check ----------------------------------------------------------------------


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p.astype(float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def pairs(monitor: str, df: pd.DataFrame) -> pd.DataFrame:
    """game_date, a (the model), b (the baseline): win chances on the log-odds scale."""
    a_col, b_col = PAIRS[monitor]
    d = df.dropna(subset=[a_col, b_col])
    a, b = d[a_col].to_numpy(dtype=float), d[b_col].to_numpy(dtype=float)
    if monitor == "win":
        a, b = _logit(a), _logit(b)
    out = pd.DataFrame({"game_date": pd.to_datetime(d["game_date"]).to_numpy(), "a": a, "b": b})
    return out.sort_values("game_date").reset_index(drop=True)


def prediction_stats(p: pd.DataFrame, days: int, min_games: int) -> pd.DataFrame:
    """For each game day: over it and the ``days`` - 1 game days before it, n, the correlation of
    model and baseline, the mean shift (model - baseline) and the model's spread (sd)."""
    cols = ["game_date", "n", "corr", "shift", "spread"]
    if p.empty:
        return pd.DataFrame(columns=cols)
    day_list = np.array(sorted(p["game_date"].unique()))
    rows = []
    for i in range(days - 1, len(day_list)):
        w = p[(p["game_date"] >= day_list[i - days + 1]) & (p["game_date"] <= day_list[i])]
        if len(w) < min_games:
            continue
        sa, sb = w["a"].std(), w["b"].std()
        corr = float(np.corrcoef(w["a"], w["b"])[0, 1]) if sa > 0 and sb > 0 else float("nan")
        rows.append((day_list[i], len(w), corr, float((w["a"] - w["b"]).mean()), float(sa)))
    return pd.DataFrame(rows, columns=cols)


def bounds_from(stats: pd.DataFrame, use_corr: bool = True) -> Bounds:
    """Limits just outside everything in ``stats`` (a history): correlation 0.05 below its
    lowest, the shift 10% of its range beyond either end, the spread at 80% of its lowest."""
    lo, hi = float(stats["shift"].min()), float(stats["shift"].max())
    pad = 0.1 * (hi - lo)
    return Bounds(float(stats["corr"].min()) - 0.05 if use_corr else None,
                  lo - pad, hi + pad, 0.8 * float(stats["spread"].min()))  # fmt: skip


def outside(row, b: Bounds) -> list[str]:
    """Which limits a day's prediction stats break."""
    out = []
    if b.corr_min is not None and not (row["corr"] >= b.corr_min):  # NaN counts as broken
        out.append(f"agreement {row['corr']:.2f} < {b.corr_min:.2f}")
    if row["shift"] < b.shift_lo or row["shift"] > b.shift_hi:
        out.append(f"shift {row['shift']:+.2f} outside {b.shift_lo:+.2f}..{b.shift_hi:+.2f}")
    if row["spread"] < b.spread_min:
        out.append(f"spread {row['spread']:.2f} < {b.spread_min:.2f}")
    return out


@dataclass
class PredictionStatus:
    checked: bool  # enough predictions on the last game days
    n: int
    corr: float | None
    shift: float | None
    spread: float | None
    problems: list[str]
    alert: bool
    as_of: str | None


def prediction_status(p: pd.DataFrame, b: Bounds | None, days: int,
                      min_games: int) -> PredictionStatus:  # fmt: skip
    stats = prediction_stats(p, days, min_games)
    if stats.empty or b is None:
        return PredictionStatus(False, 0, None, None, None, [], False, None)
    last = stats.iloc[-1]
    problems = outside(last, b)
    corr = None if pd.isna(last["corr"]) else float(last["corr"])
    return PredictionStatus(True, int(last["n"]), corr, float(last["shift"]), float(last["spread"]),
                            problems, bool(problems),
                            pd.Timestamp(last["game_date"]).date().isoformat())  # fmt: skip


# --- both checks ---------------------------------------------------------------------------


@dataclass
class Status:
    monitor: str
    predictions: PredictionStatus
    results: ResultsStatus

    @property
    def alert(self) -> bool:
        return self.predictions.alert or self.results.alert


def evaluate(frames: dict[str, pd.DataFrame], settings: Settings) -> list[Status]:
    """``frames``: per monitor, the published predictions with their baseline and (where graded)
    the result, as `tipoff monitor` reads them. A monitor without a frame is skipped."""
    out = []
    for m in MONITORS:
        if m not in frames:
            continue
        df = frames[m]
        out.append(Status(
            m,
            prediction_status(pairs(m, df), settings.bounds.get(m), settings.days,
                              settings.min_games),
            results_status(gaps_for(m, df), settings.rule),
        ))  # fmt: skip
    return out


def _f(v: float | None, fmt: str) -> str:
    return "-" if v is None else format(v, fmt)


def report(statuses: list[Status], settings: Settings) -> str:
    """Markdown for the GitHub issue and the job log."""
    rule = settings.rule
    lines = [
        "| Model | Prediction check | Results check |",
        "|---|---|---|",
    ]
    for s in statuses:
        p, r = s.predictions, s.results
        if not p.checked:
            pcell = "not enough predictions"
        elif p.problems:
            pcell = "**" + "; ".join(p.problems) + f"** ({p.n} predictions through {p.as_of})"
        else:
            b = settings.bounds.get(s.monitor)
            agree = f"agreement {_f(p.corr, '.2f')}, " if b and b.corr_min is not None else ""
            pcell = f"OK ({agree}shift {p.shift:+.2f}, {p.n} predictions)"
        if not r.enough:
            rcell = f"not enough graded games ({r.games} of {rule.window})"
        else:
            worse = "worse" if (r.gap or 0) > 0 else "better"
            text = (f"{worse} than the baseline by {abs(r.gap):.3f} {ERRORS[s.monitor]} a game, "
                    f"z {r.z:+.2f}, through {r.as_of}")  # fmt: skip
            rcell = (f"**{text}; {r.streak} game days above {rule.z}**" if r.alert
                     else f"OK ({text})")  # fmt: skip
        lines.append(f"| {LABELS[s.monitor]} | {pcell} | {rcell} |")
    lines += [
        "",
        f"Prediction check: the last {settings.days} game days of published predictions against "
        "the baseline, alerting outside anything seen on 2017-18..2024-25. Results check: over "
        f"the last {rule.window} graded games, the model's error minus the baseline's; alert when "
        f"z > {rule.z} on {rule.days} game days in a row. See `ml/reports/monitor_validation.md`.",
    ]
    return "\n".join(lines)


# --- reading what's published --------------------------------------------------------------


def read_frames(engine, seasons: tuple[str, ...], staged_dir: Path | None = None,
                players: bool = True) -> dict[str, pd.DataFrame]:  # fmt: skip
    """The published predictions for ``seasons`` (the current one and the one before, so a
    window can reach back) with their baselines and, for finished games, the results. Player
    rows get their last-10 averages from the staged box scores (games before each projection
    only), so they cover games already in the staged history."""
    from sqlalchemy import text

    params = {"seasons": list(seasons)}
    with engine.connect() as conn:
        win = pd.read_sql(text("""
            select p.game_id, g.game_date, g.season, p.home_win_prob, p.elo_home_win_prob,
                   case when g.status = 'final' then (g.home_score > g.away_score)::int end
                     as home_win
            from current_game_predictions p join games g using (game_id)
            where g.season = any(:seasons) and p.elo_home_win_prob is not null
        """), conn, params=params)  # fmt: skip
        score = pd.read_sql(text("""
            select s.game_id, g.game_date, g.season, s.margin, s.elo_margin, s.total,
                   s.level_total,
                   case when g.status = 'final' then g.home_score - g.away_score end
                     as margin_actual,
                   case when g.status = 'final' then g.home_score + g.away_score end
                     as total_actual
            from current_score_predictions s join games g using (game_id)
            where g.season = any(:seasons)
        """), conn, params=params)  # fmt: skip
        proj = pd.read_sql(text("""
            select c.game_id, g.game_date, g.season, c.player_id, c.pts, c.reb, c.ast,
                   c.actual_minutes, c.actual_pts, c.actual_reb, c.actual_ast
            from current_player_projections c join games g using (game_id)
            where g.season = any(:seasons) and g.season_type = 'regular'
        """), conn, params=params) if players else pd.DataFrame()  # fmt: skip
    frames = {"win": win, "margin": score, "total": score}
    if players and not proj.empty:
        base = player_baselines(staged_dir)
        proj = proj.merge(base, on=["game_id", "player_id"], how="inner")
        # a projected player who didn't play has no line to grade
        for s in PLAYER_MONITORS:
            proj.loc[~(proj["actual_minutes"] > 0), f"actual_{s}"] = np.nan
        frames |= {m: proj for m in PLAYER_MONITORS}
    return frames


def player_baselines(staged_dir: Path | None = None) -> pd.DataFrame:
    """Each staged player-game's last-10 averages going into it (the player features' own)."""
    from tipoff.config import STAGED_DIR
    from tipoff.features.build import build_tables
    from tipoff.features.elo import EloParams
    from tipoff.features.players import build_player_features

    d = staged_dir or STAGED_DIR
    staged = {n: pd.read_parquet(d / f"{n}.parquet")
              for n in ("games", "team_games", "player_games")}  # fmt: skip
    tables = build_tables(staged["games"], staged["team_games"], staged["player_games"],
                          elo_params=EloParams.load())  # fmt: skip
    feats = build_player_features(tables, staged["team_games"], staged["player_games"])
    return feats[["game_id", "player_id", *(f"{s}_l10" for s in PLAYER_MONITORS)]]
