"""The player projections on postseasons (play-in and playoffs), Phases 19 and 23.

The player champion (``models/players.py``) trains on regular-season appearances, and playoff
rotations are different: starters play more, the bench less, and scoring drops. Phase 19 tried it
as is and with a minutes correction; both lost to a plain last-10 average on points and assists,
so the lines stayed off. Phase 23 adds the **blend**: for each target, a linear median regression
on the champion's projection, the last-10 average and recent minutes, fit on earlier postseasons
only (``PostseasonBlend``). The 80% ranges are the 10% and 90% regressions on the same inputs plus
the champion's own range.

Walk-forward: for season S, the champion recipe fit on every regular-season player-game through S
(its range correction learned on S's regular season by the fit through the season before, as the
champion's is), then S's play-in and playoff appearances projected. Postseason rows are built by
the same feature code with postseason appearances added to every player's series
(``build_player_features(season_types=...)``), so a playoff row's last-10 includes the earlier
playoff games. The saved player table is unchanged.

**Shown on the site** only if the blend beats, on the mean absolute error of every target pooled
over the walk-forward seasons (the third postseason on), both the last-10 average and the same
average rescaled on earlier postseasons (``last10_scaled``: so the gain isn't only from aiming at
the median).

``validate`` writes ``ml/config/postseason_players.json`` (the blend, fit on all nine postseasons)
and ``ml/reports/postseason_players_validation.md``. ``final_test`` is the one-time 2025-26
postseason test.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import mlflow
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.linear_model import QuantileRegressor

from tipoff.config import CONFIG_DIR, DATA_DIR, REPORTS_DIR, STAGED_DIR, TEST_SEASON
from tipoff.features.players import BASELINE, TARGETS
from tipoff.models.final import TestAlreadyRunError
from tipoff.models.players import (
    ALPHAS,
    COVERAGE,
    STATS,
    PlayerModel,
    load_config,
    load_player_features,
    player_split,
)
from tipoff.models.postseason import MIN_PRIOR_SEASONS, VALID_SEASONS
from tipoff.models.train_baselines import setup_mlflow
from tipoff.models.train_game import _prev
from tipoff.models.train_player import EXPERIMENT, _fit_through
from tipoff.seasons import POSTSEASON_TYPES

CONFIG_PATH = CONFIG_DIR / "postseason_players.json"
REPORT_PATH = REPORTS_DIR / "postseason_players_validation.md"
MARKER_PATH = REPORTS_DIR / f"test_postseason_player_{TEST_SEASON}.json"
CACHE_PATH = DATA_DIR / "postseason" / "player_projections.parquet"
POST_PREFIXES = ("004", "005")
POST_TYPES = ("regular", *POSTSEASON_TYPES)
MAX_RATIO = 1.5  # a minutes correction never scales a projection by more than this


def postseason_rows(staged_dir=STAGED_DIR) -> pd.DataFrame:
    """In-scope play-in and playoff appearances, with features over a series that includes
    earlier postseason games."""
    from tipoff.features.build import build_tables
    from tipoff.features.elo import EloParams
    from tipoff.features.players import build_player_features
    from tipoff.ingest.injury_report import load_staged

    staged = {n: pd.read_parquet(staged_dir / f"{n}.parquet")
              for n in ("games", "team_games", "player_games")}  # fmt: skip
    tables = build_tables(staged["games"], staged["team_games"], staged["player_games"],
                          elo_params=EloParams.load(),
                          injuries=load_staged(staged_dir, "am"))  # fmt: skip
    df = build_player_features(tables, staged["team_games"], staged["player_games"],
                               season_types=POST_TYPES)  # fmt: skip
    post = df[df["game_id"].str[:3].isin(POST_PREFIXES) & df["played"] & df["in_scope"]].copy()
    post["season_progress"] = post["season_progress"].clip(upper=1.0)
    post["season_type"] = np.where(post["game_id"].str[:3] == "005", "playin", "playoffs")
    return post


@dataclass
class PostseasonPlayerAdjust:
    """Minutes correction ``a + b * projected`` (0, 0 = none) and extra range per stat."""

    minutes_a: float = 0.0
    minutes_b: float = 0.0
    widen: dict[str, float] = field(default_factory=dict)

    def apply(self, pred: pd.DataFrame) -> pd.DataFrame:
        out = pred.copy()
        mins = out["minutes"].to_numpy(float)
        adj = np.clip(mins + self.minutes_a + self.minutes_b * mins, 0, 48)
        ratio = np.clip(np.divide(adj, mins, out=np.ones_like(mins), where=mins > 0),
                        0, MAX_RATIO)  # fmt: skip
        out["minutes"] = adj
        for stat in STATS:
            point = out[stat].to_numpy(float) * ratio
            w = self.widen.get(stat, 0.0)
            lo = np.clip(out[f"{stat}_lo"].to_numpy(float) * ratio - w, 0, None)
            hi = out[f"{stat}_hi"].to_numpy(float) * ratio + w
            out[stat] = point
            out[f"{stat}_lo"] = np.minimum(lo, point)
            out[f"{stat}_hi"] = np.maximum(hi, point)
        return out


def season_models(regular: pd.DataFrame, cfg: dict[str, Any], seasons) -> dict[str, PlayerModel]:
    """The champion recipe fit through each season, its range correction learned on that
    season's regular season by the fit through the season before."""
    models: dict[str, PlayerModel] = {}
    before = _fit_through(regular, _prev(seasons[0]), cfg)
    for s in seasons:
        cal = player_split(regular, "calibration", (s,))
        widen = before.calibrate(cal.X, cal.y)
        model = _fit_through(regular, s, cfg)
        model.widen = widen
        models[s] = before = model
    return models


def walk_forward(preds: pd.DataFrame, minutes: bool, ranges: tuple[str, ...]) -> pd.DataFrame:
    out = []
    for s in VALID_SEASONS:
        now = preds[preds["season"] == s]
        prior = preds[preds["season"] < s]
        if prior["season"].nunique() >= MIN_PRIOR_SEASONS:
            now = estimate(prior, minutes, ranges).apply(now)
        out.append(now)
    return pd.concat(out)


def estimate(prior: pd.DataFrame, minutes: bool, ranges: tuple[str, ...]) -> PostseasonPlayerAdjust:
    a = b = 0.0
    if minutes:
        x = prior["minutes"].to_numpy(float)
        b, a = np.polyfit(x, prior["y_minutes"].to_numpy(float) - x, 1)
    adj = PostseasonPlayerAdjust(float(a), float(b))
    moved = adj.apply(prior)
    for stat in ranges:
        y = moved[f"y_{stat}"].to_numpy(float)
        scores = np.maximum(moved[f"{stat}_lo"].to_numpy() - y, y - moved[f"{stat}_hi"].to_numpy())
        q = min(1.0, np.ceil((len(scores) + 1) * COVERAGE) / len(scores))
        adj.widen[stat] = float(np.quantile(scores, q, method="higher"))
    return adj


def summary(p: pd.DataFrame) -> dict[str, float]:
    m: dict[str, float] = {"rows": float(len(p))}
    for t in TARGETS:
        y = p[f"y_{t}"].to_numpy(float)
        m[f"{t}_mae"] = float(np.mean(np.abs(p[t].to_numpy() - y)))
        m[f"{t}_bias"] = float(np.mean(p[t].to_numpy() - y))
        m[f"{t}_baseline_mae"] = float(np.mean(np.abs(p[f"base_{t}"].to_numpy() - y)))
    for stat in STATS:
        y = p[f"y_{stat}"].to_numpy(float)
        m[f"{stat}_coverage"] = float(np.mean((y >= p[f"{stat}_lo"]) & (y <= p[f"{stat}_hi"])))
    return m


def _md(name: str, s: dict[str, float]) -> str:
    cells = " | ".join(f"{s[f'{t}_mae']:.2f} ({s[f'{t}_bias']:+.2f})" for t in TARGETS)
    cov = " | ".join(f"{s[f'{st}_coverage']:.1%}" for st in STATS)
    return f"| {name} | {cells} | {cov} |"


HEADER = ("| Projection | Minutes MAE (bias) | Points | Rebounds | Assists | Points in 80% "
          "| Rebounds in 80% | Assists in 80% |\n|---|---|---|---|---|---|---|---|")  # fmt: skip


def raw_projections(seasons: tuple[str, ...], regular: pd.DataFrame, cfg: dict[str, Any],
                    features_hash: str, cache: bool = True) -> pd.DataFrame:  # fmt: skip
    """Every postseason appearance of ``seasons`` with its features and the champion recipe's
    projection (``champ_*``). Cached: the fits take minutes."""
    key = json.dumps({"seasons": seasons, "features": features_hash, "cfg": cfg}, sort_keys=True)
    if cache and CACHE_PATH.exists():
        df = pd.read_parquet(CACHE_PATH)
        if df.attrs.get("key") == key:
            return df
    post = postseason_rows()
    models = season_models(regular, cfg, seasons)
    frames = []
    for s in seasons:
        rows = post[post["season"] == s]
        frames.append(pd.concat([rows, models[s].predict(rows).add_prefix("champ_")], axis=1))
    out = pd.concat(frames).reset_index(drop=True)
    if cache:
        out.attrs["key"] = key
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(CACHE_PATH, index=False)
    return out


RECENT = ["min_l3", "min_l5"]


def _inputs(target: str, bound: bool = False) -> list[str]:
    cols = [BASELINE[target], f"champ_{target}", *RECENT]
    if target == "minutes":
        return [*cols, "min_ewm", "start_rate_l3"]
    cols += ["champ_minutes", "min_l10"]
    return [*cols, f"champ_{target}_lo", f"champ_{target}_hi"] if bound else cols


def _quantile_fit(X: pd.DataFrame, y: pd.Series, q: float) -> dict[str, Any]:
    """A linear quantile regression, as plain numbers."""
    m = QuantileRegressor(quantile=q, alpha=0, solver="highs").fit(X, y)
    return {"intercept": float(m.intercept_),
            "coef": {c: float(b) for c, b in zip(X.columns, m.coef_, strict=True)}}  # fmt: skip


def _linear(fit: dict[str, Any], rows: pd.DataFrame) -> np.ndarray:
    out = np.full(len(rows), fit["intercept"])
    for c, b in fit["coef"].items():
        out += b * rows[c].to_numpy(float)
    return np.clip(out, 0, None)


@dataclass
class PostseasonBlend:
    """Per target, linear regressions on the champion's projection and recent averages."""

    fits: dict[str, dict[str, Any]]  # "pts", "pts_lo", "pts_hi", ...

    @classmethod
    def fit(cls, rows: pd.DataFrame) -> PostseasonBlend:
        jobs = {t: (_inputs(t), t, 0.5) for t in TARGETS}
        for st in STATS:
            for end, q in zip(("lo", "hi"), ALPHAS, strict=True):
                jobs[f"{st}_{end}"] = (_inputs(st, bound=True), st, q)
        return cls({k: _quantile_fit(rows[cols], rows[t], q) for k, (cols, t, q) in jobs.items()})

    def apply(self, rows: pd.DataFrame, champion: pd.DataFrame | None = None) -> pd.DataFrame:
        """The projections and ranges for ``rows`` (player features). ``champion``: its
        ``predict`` output for the same rows, unless ``rows`` already has ``champ_*``."""
        if champion is not None:
            rows = pd.concat([rows, champion.add_prefix("champ_")], axis=1)
        out = pd.DataFrame({k: _linear(f, rows) for k, f in self.fits.items()}, index=rows.index)
        out["minutes"] = out["minutes"].clip(upper=48)
        for st in STATS:  # the range always contains the projection
            out[f"{st}_lo"] = np.minimum(out[f"{st}_lo"], out[st])
            out[f"{st}_hi"] = np.maximum(out[f"{st}_hi"], out[st])
        return out


def with_truth(pred: pd.DataFrame, rows: pd.DataFrame) -> pd.DataFrame:
    out = pred.assign(season=rows["season"])
    for t in TARGETS:
        out[f"y_{t}"] = rows[t].to_numpy(float)
        out[f"base_{t}"] = rows[BASELINE[t]].to_numpy(float)
    return out


def _one_season(raw: pd.DataFrame, season: str) -> dict[str, pd.DataFrame]:
    """A season's projections from what earlier postseasons taught."""
    prior, now = raw[raw["season"] < season], raw[raw["season"] == season]
    scaled = pd.DataFrame(index=now.index)
    for t in TARGETS:
        cols = [BASELINE[t]]
        scaled[t] = _linear(_quantile_fit(prior[cols], prior[t], 0.5), now)
    return {"blend": with_truth(PostseasonBlend.fit(prior).apply(now), now),
            "last10_scaled": with_truth(scaled, now)}  # fmt: skip


def _maes(p: pd.DataFrame) -> dict[str, float]:
    return {t: float(np.mean(np.abs(p[t] - p[f"y_{t}"]))) for t in TARGETS}


def validate(log_to_mlflow: bool = True) -> dict[str, Any]:
    cfg = load_config()
    regular, feat_meta = load_player_features()
    raw = raw_projections(VALID_SEASONS, regular, cfg, feat_meta["features_hash"])
    champ = raw[[c for c in raw if c.startswith("champ_")]].rename(columns=lambda c: c[6:])
    preds = with_truth(champ, raw)
    seasons = VALID_SEASONS[MIN_PRIOR_SEASONS:]
    applies = lambda p: p[p["season"].isin(seasons)]  # noqa: E731

    plain = applies(preds)
    corrected = applies(walk_forward(preds, minutes=True, ranges=()))
    done = Parallel(n_jobs=4)(delayed(_one_season)(raw, s) for s in seasons)
    blend = pd.concat([d["blend"] for d in done])
    scaled = pd.concat([d["last10_scaled"] for d in done])

    s_plain, s_corr, s_blend = summary(plain), summary(corrected), summary(blend)
    m_blend, m_scaled = _maes(blend), _maes(scaled)
    m_last10 = {t: s_blend[f"{t}_baseline_mae"] for t in TARGETS}
    show = all(m_blend[t] < min(m_last10[t], m_scaled[t]) for t in TARGETS)
    # The players the site shows: each team's top 8 by projected minutes.
    game_team = raw.loc[blend.index, ["game_id", "team_id"]]
    rank = blend["minutes"].groupby([game_team["game_id"], game_team["team_id"]]).rank(
        method="first", ascending=False)  # fmt: skip
    s_shown = summary(blend[rank <= 8])
    final = PostseasonBlend.fit(raw)

    span = f"{seasons[0]}..{seasons[-1]}"
    choice = {
        "show": show,
        "selected_on": f"walk-forward {VALID_SEASONS[0]}..{VALID_SEASONS[-1]} postseasons",
        "rows": len(raw),
        "fits": final.fits,
        "checks": {"seasons": span, "champion": s_plain, "minutes_correction": s_corr,
                   "blend": s_blend, "blend_top8": s_shown, "last10": m_last10,
                   "last10_scaled": m_scaled},
        "features_hash": feat_meta["features_hash"],
    }  # fmt: skip
    CONFIG_PATH.write_text(json.dumps(choice, indent=2) + "\n")

    def base_row(name: str, m: dict[str, float]) -> str:
        return f"| {name} | " + " | ".join(f"{m[t]:.2f}" for t in TARGETS) + " | | | |"

    per = "\n".join(_md(s, summary(blend[blend["season"] == s])) + "\n"
                    + base_row(f"{s}, last 10", {t: summary(blend[blend["season"] == s])[
                        f"{t}_baseline_mae"] for t in TARGETS}) for s in seasons)  # fmt: skip
    REPORT_PATH.write_text(
        f"# Player projections on the postseason (Phases 19 and 23)\n\n"
        f"The player champion's recipe fit on every regular-season player-game through each "
        f"season, then that season's in-scope play-in and playoff appearances projected: "
        f"{len(raw):,} rows, {VALID_SEASONS[0]}..{VALID_SEASONS[-1]}. MAE, with the mean "
        f"error (projected minus real) in brackets, on {span}; anything learned from "
        f"postseasons comes from earlier ones only.\n\n{HEADER}\n"
        f"{_md('Champion as is', s_plain)}\n{_md('+ minutes correction (Phase 19)', s_corr)}\n"
        f"{_md('**Blend (Phase 23)**', s_blend)}\n"
        f"{base_row('Last 10 games', m_last10)}\n"
        f"{base_row('Last 10 games, rescaled', m_scaled)}\n\n"
        f"The blend is a linear median regression per target on the champion's projection, the "
        f"last-10 average and recent minutes; its ranges are the 10% and 90% regressions. "
        f"Rule: shown on the site only if it beats both last-10 rows on every target "
        f"(**{'yes' if show else 'no'}**). Aiming at the median lowers the average miss and "
        f"leaves the projections slightly under the mean, which big games pull up.\n\n"
        f"## Each team's top 8 by projected minutes (what the site shows)\n\n{HEADER}\n"
        f"{_md('Blend', s_shown)}\n"
        f"{base_row('Last 10 games', {t: s_shown[f'{t}_baseline_mae'] for t in TARGETS})}\n\n"
        f"## By postseason\n\n{HEADER}\n{per}\n"
    )
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name="phase23: postseason player blend walk-forward"):
            mlflow.set_tags({"kind": "backtest", "phase": "23"})
            mlflow.log_params({"show": show, "features_hash": feat_meta["features_hash"]})
            for name, s in (("champion", s_plain), ("minutes", s_corr), ("blend", s_blend)):
                mlflow.log_metrics({f"post_{name}_{k}": v for k, v in s.items()})
            mlflow.log_metrics({f"post_last10_scaled_{t}_mae": v for t, v in m_scaled.items()})
            mlflow.log_artifact(str(REPORT_PATH))
            mlflow.log_artifact(str(CONFIG_PATH))
    return {"choice": choice, "champion": s_plain, "minutes": s_corr, "blend": s_blend,
            "last10_scaled": m_scaled}  # fmt: skip


def load_blend() -> PostseasonBlend | None:
    """The adopted blend, or None when postseason lines stay off."""
    if not CONFIG_PATH.exists():
        return None
    c = json.loads(CONFIG_PATH.read_text())
    return PostseasonBlend(c["fits"]) if c.get("show") else None


def season_blend(season: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A finished postseason's rows and blended projections, by the champion recipe fit on every
    regular-season player-game through ``season`` (the test and the backfill)."""
    blend = load_blend()
    if blend is None:
        raise RuntimeError("postseason player lines are off: `tipoff evaluate --postseason "
                           "--player` first")  # fmt: skip
    regular, meta = load_player_features()
    rows = raw_projections((season,), regular, load_config(), meta["features_hash"], cache=False)
    return rows, blend.apply(rows)


def final_test(force: bool = False, log_to_mlflow: bool = True) -> dict[str, Any]:
    """The one-time 2025-26 postseason test of the blend, as adopted."""
    if MARKER_PATH.exists() and not force:
        raise TestAlreadyRunError(
            f"The {TEST_SEASON} postseason player test already ran ({MARKER_PATH.name}). "
            "Pass --force-retest only for a new major version."
        )
    rows, pred = season_blend(TEST_SEASON)
    p = with_truth(pred, rows)
    s = summary(p)
    champ = rows[[c for c in rows if c.startswith("champ_")]].rename(columns=lambda c: c[6:])
    s_champ = summary(with_truth(champ, rows))
    # Paired bootstrap over games, since a game's players move together.
    rng = np.random.default_rng(26)
    games = rows["game_id"].to_numpy()
    gaps = {}
    for t in TARGETS:
        d = (p[t] - p[f"y_{t}"]).abs() - (p[f"base_{t}"] - p[f"y_{t}"]).abs()
        g = d.groupby(games).agg(["sum", "size"]).to_numpy()
        pick = rng.integers(0, len(g), (10_000, len(g)))
        lo, hi = np.percentile(g[pick, 0].sum(axis=1) / g[pick, 1].sum(axis=1), [2.5, 97.5])
        gaps[t] = [round(float(lo), 3), round(float(hi), 3)]
    n = int(rows["game_id"].nunique())
    base = " | ".join(f"{s[f'{t}_baseline_mae']:.2f}" for t in TARGETS)
    (REPORTS_DIR / f"test_postseason_player_{TEST_SEASON}.md").write_text(
        f"# Player lines, postseason test: {TEST_SEASON}\n\n"
        f"Run once. The player champion's recipe fit on every regular-season player-game through "
        f"{TEST_SEASON}, blended as fit on the {VALID_SEASONS[0]}..{VALID_SEASONS[-1]} "
        f"postseasons, on every in-scope play-in and playoff appearance ({len(rows):,} "
        f"player-games, {n} games).\n\n{HEADER}\n{_md('Champion as is', s_champ)}\n"
        f"{_md('**Blend**', s)}\n| Last 10 games | {base} | | | |\n\n"
        "Paired bootstrap over games (95%) of the MAE gap, blend minus last 10: "
        + "; ".join(f"{t} {lo:+.2f}..{hi:+.2f}" for t, (lo, hi) in gaps.items()) + ".\n"
    )  # fmt: skip
    result = {
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"), "test_season": TEST_SEASON,
        "n_games": n, "n_player_games": len(rows), "blend": s, "champion": s_champ,
        "bootstrap_95": gaps,
    }  # fmt: skip
    MARKER_PATH.write_text(json.dumps(result, indent=2) + "\n")
    if log_to_mlflow:
        setup_mlflow(EXPERIMENT)
        with mlflow.start_run(run_name=f"phase23: postseason player test {TEST_SEASON}"):
            mlflow.set_tags({"kind": "test", "phase": "23"})
            mlflow.log_metrics({f"posttest_{k}": v for k, v in s.items()})
            mlflow.log_artifact(str(MARKER_PATH))
    return result
