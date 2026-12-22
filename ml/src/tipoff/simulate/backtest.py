"""Backtest the season simulator on past seasons.

For each season in ``BACKTEST_SEASONS`` (82 games and the play-in, all validation seasons for the
game model: the test season 2025-26 is never used to choose anything here), the simulator runs as
of the 1st of each month from November to April, from the games played by then. Its chances are
scored against what happened:

- **playoffs:** played in the playoffs (top 6, or through the play-in);
- **top6:** in the playoffs without playing in the play-in;
- **conf_finals:** reached the conference finals (round 3 of the playoffs);
- **title:** won the last game of the Finals.

Next to two baselines: the same simulation with every team rated the same (``flat``: only the
standings so far and home court), and itself without in-season rating updates (``cold``). The
lowest pooled Brier score on the "playoffs" event chooses hot vs cold. ``roster`` (the chosen one
plus the expected-roster shift, Phase 23) replaces it only if it has a lower pooled Brier on
"playoffs" and on the average of the four events; its settings are fit on seasons before these.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from tipoff.config import REPORTS_DIR, TEST_SEASON
from tipoff.features.elo import EloParams
from tipoff.seasons import season_start_year
from tipoff.simulate.roster import Rosters
from tipoff.simulate.season import SimConfig, simulate_season

BACKTEST_SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25")
MONTHS = (11, 12, 1, 2, 3, 4)
EVENTS = {"playoffs": "playoff_prob", "top6": "top6_prob", "conf_finals": "conf_finals_prob",
          "title": "title_prob"}  # fmt: skip
CONFIGS = {
    "roster": SimConfig(n_sims=4000, hot=True, roster=True),
    "hot": SimConfig(n_sims=4000, hot=True),
    "cold": SimConfig(n_sims=4000, hot=False),
    "flat": SimConfig(n_sims=4000, flat=True),
}
EPS = 1e-3


def outcomes(history: pd.DataFrame, season: str) -> pd.DataFrame:
    """team_id -> 0/1 for every event, from the season's play-in and playoff games."""
    g = history[history["season"] == season]
    reg = g[g["season_type"] == "regular"]
    teams = sorted(set(reg["home_team_id"]) | set(reg["away_team_id"]))

    def in_games(df: pd.DataFrame) -> set[int]:
        return set(df["home_team_id"]) | set(df["away_team_id"])

    po = g[g["season_type"] == "playoffs"]
    playin = in_games(g[g["season_type"] == "playin"])
    playoffs = in_games(po)
    conf_finals = in_games(po[po["game_id"].str[7] == "3"])
    last = po.sort_values(["game_date", "game_id"]).iloc[-1]
    champ = last["home_team_id"] if last["home_pts"] > last["away_pts"] else last["away_team_id"]
    return pd.DataFrame({
        "team_id": teams,
        "playoffs": [t in playoffs for t in teams],
        "top6": [t in playoffs and t not in playin for t in teams],
        "conf_finals": [t in conf_finals for t in teams],
        "title": [t == champ for t in teams],
    }).astype({e: int for e in EVENTS})  # fmt: skip


def as_of_dates(season: str) -> list[date]:
    y = season_start_year(season)
    return [date(y if m >= 10 else y + 1, m, 1) for m in MONTHS]


def run(history: pd.DataFrame, seasons: tuple[str, ...] = BACKTEST_SEASONS,
        configs: dict[str, SimConfig] | None = None,
        params: EloParams | None = None, allow_test: bool = False,
        rosters: Rosters | None = None) -> pd.DataFrame:  # fmt: skip
    """One row per (config, season, as_of, team) with the chances and what happened."""
    if TEST_SEASON in seasons and not allow_test:
        raise ValueError(f"{TEST_SEASON} is the test season; the backtest never uses it")
    configs = configs or CONFIGS
    params = params or EloParams.load()
    rows = []
    for season in seasons:
        truth = outcomes(history, season).set_index("team_id")
        schedule = history[(history["season"] == season) & (history["season_type"] == "regular")]
        for as_of in as_of_dates(season):
            for name, cfg in configs.items():
                out = simulate_season(history, schedule, season, as_of, params, cfg,
                                      rosters=rosters)  # fmt: skip
                out = out.join(truth, on="team_id")
                rows.append(out.assign(config=name, season=season, as_of=as_of))
    return pd.concat(rows, ignore_index=True)


def score(preds: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Brier score and log loss per event, grouped by ``by``."""
    out = []
    for keys, g in preds.groupby(by):
        row = dict(zip(by, keys if isinstance(keys, tuple) else (keys,), strict=True))
        for event, col in EVENTS.items():
            p, y = g[col].clip(EPS, 1 - EPS).to_numpy(), g[event].to_numpy()
            row[f"{event}_brier"] = float(np.mean((p - y) ** 2))
            row[f"{event}_logloss"] = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
        out.append(row)
    return pd.DataFrame(out)


def choose(pooled: pd.DataFrame) -> str:
    """hot or cold, by the pooled Brier score on making the playoffs; then ``roster`` over hot if
    it's lower on that and on the average of the four events."""
    p = pooled.set_index("config")
    best = str(p.loc[["hot", "cold"], "playoffs_brier"].idxmin())
    if best == "hot" and "roster" in p.index:
        cols = [f"{e}_brier" for e in EVENTS]
        new, old = p.loc["roster", cols], p.loc["hot", cols]
        if new["playoffs_brier"] < old["playoffs_brier"] and new.mean() < old.mean():
            return "roster"
    return best


def report(preds: pd.DataFrame, path=REPORTS_DIR / "season_sim_validation.md") -> dict:
    pooled = score(preds, ["config"])
    months = preds.assign(month=pd.to_datetime(preds["as_of"]).dt.month)
    by_month = score(months, ["config", "month"])
    by_season = score(preds, ["config", "season"])
    chosen = choose(pooled)
    n = preds.groupby("config").size().iloc[0]

    def table(df: pd.DataFrame, keys: list[str]) -> str:
        cols = keys + [f"{e}_brier" for e in EVENTS]
        head = "| " + " | ".join(keys + [f"{e} (Brier)" for e in EVENTS]) + " |"
        sep = "|" + "---|" * len(cols)
        lines = [head, sep]
        for r in df[cols].itertuples(index=False):
            lines.append("| " + " | ".join(f"{v:.4f}" if isinstance(v, float) else str(v)
                                           for v in r) + " |")  # fmt: skip
        return "\n".join(lines)

    month_order = {m: i for i, m in enumerate(MONTHS)}
    by_month = by_month.sort_values(["month", "config"], key=lambda s: s.map(month_order)
                                    if s.name == "month" else s)  # fmt: skip
    cfg = CONFIGS[chosen]
    text = (
        "# Season simulator: backtest\n\n"
        f"Seasons {', '.join(BACKTEST_SEASONS)} (82 games with the play-in), simulated as of the "
        f"1st of each month from November to April ({n:,} team-dates per config, "
        f"{cfg.n_sims:,} simulations each). {TEST_SEASON} is the test season and isn't used. "
        "Lower is better. **flat** rates every team the same (standings so far plus home court); "
        "**cold** uses today's Elo ratings for every remaining game; **hot** also updates them "
        "after each simulated game; **roster** is hot plus a shift for the players each team is "
        "expected to have (`simulate/roster.py`, fit on 2015-16..2020-21).\n\n"
        f"Chosen for the daily job: **{chosen}**. Hot against cold by pooled Brier on making the "
        "playoffs; roster replaces hot only if it's lower on that and on the four events' "
        "average.\n\n"
        "## Pooled\n\n" + table(pooled, ["config"]) + "\n\n"
        "## By month\n\n" + table(by_month, ["month", "config"]) + "\n\n"
        "## By season\n\n" + table(by_season, ["season", "config"]) + "\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return {"chosen": chosen, "pooled": pooled, "by_month": by_month, "by_season": by_season}


def final_report_path():
    return REPORTS_DIR / f"season_sim_test_{TEST_SEASON}.md"


def evaluate_test_season(history: pd.DataFrame, chosen: str, force: bool = False,
                         rosters: Rosters | None = None) -> pd.DataFrame:  # fmt: skip
    """The one-time look at the test season, with the configuration already chosen. ``force`` is
    for a new version (rosters, Phase 23); the earlier one is scored again next to it."""
    path = final_report_path()
    if path.exists() and not force:
        raise RuntimeError(f"{path.name} exists: the test season is evaluated once")
    names = dict.fromkeys([chosen, "hot", "flat"])
    configs = {n: CONFIGS[n] for n in names}
    preds = run(history, (TEST_SEASON,), configs, allow_test=True, rosters=rosters)
    pooled = score(preds, ["config"])
    cols = ["config"] + [f"{e}_brier" for e in EVENTS]
    lines = ["| " + " | ".join(["config"] + [f"{e} (Brier)" for e in EVENTS]) + " |",
             "|" + "---|" * len(cols)]  # fmt: skip
    for r in pooled[cols].itertuples(index=False):
        lines.append("| " + " | ".join(f"{v:.4f}" if isinstance(v, float) else str(v)
                                       for v in r) + " |")  # fmt: skip
    path.write_text(
        f"# Season simulator: test season {TEST_SEASON}\n\n"
        f"Run after **{chosen}** was chosen on {', '.join(BACKTEST_SEASONS)}; nothing was changed "
        "after it. **hot** was tested first (Phase 16); **roster** (Phase 23) is a new version, so "
        "this is the season's second look. Same protocol as the backtest (the 1st of "
        "each month, November to April).\n\n" + "\n".join(lines) + "\n"
    )
    return pooled


# --- Postseason (Phase 19) ---------------------------------------------------------------------

POST_EVENTS = {"playoffs": "playoff_prob", "round2": "round2_prob",
               "conf_finals": "conf_finals_prob", "finals": "finals_prob",
               "title": "title_prob"}  # fmt: skip
POST_STAGES = ("play-in", "round 1", "round 2", "conference finals", "finals")
POST_CONFIG = SimConfig(n_sims=4000, hot=True, roster=True)


def postseason_outcomes(history: pd.DataFrame, season: str) -> pd.DataFrame:
    """team_id -> 0/1 for how far each team got."""
    base = outcomes(history, season).set_index("team_id")
    po = history[(history["season"] == season) & (history["season_type"] == "playoffs")]
    teams_in = {r: set(g["home_team_id"]) | set(g["away_team_id"])
                for r, g in po.groupby(po["game_id"].str[7])}  # fmt: skip
    base["round2"] = [int(t in teams_in.get("2", set())) for t in base.index]
    base["finals"] = [int(t in teams_in.get("4", set())) for t in base.index]
    return base.reset_index()


def postseason_stages(history: pd.DataFrame, season: str) -> dict[str, date]:
    """The first day of each postseason stage: the play-in, then each playoff round."""
    g = history[history["season"] == season]
    starts = {"play-in": g.loc[g["season_type"] == "playin", "game_date"].min()}
    po = g[g["season_type"] == "playoffs"]
    for r, name in zip("1234", POST_STAGES[1:], strict=True):
        starts[name] = po.loc[po["game_id"].str[7] == r, "game_date"].min()
    return {k: pd.Timestamp(v).date() for k, v in starts.items()}


def run_postseason(history: pd.DataFrame, seasons: tuple[str, ...] = BACKTEST_SEASONS,
                   params: EloParams | None = None, rosters: Rosters | None = None,
                   config: SimConfig = POST_CONFIG) -> pd.DataFrame:  # fmt: skip
    """At the start of each stage, the simulator that follows the real results so far
    (``follows``) next to the odds from before the play-in carried forward (``frozen``)."""
    if TEST_SEASON in seasons:
        raise ValueError(f"{TEST_SEASON} is the test season; the backtest never uses it")
    params = params or EloParams.load()
    rows: list[pd.DataFrame] = []
    for season in seasons:
        truth = postseason_outcomes(history, season).set_index("team_id")
        schedule = history[(history["season"] == season) & (history["season_type"] == "regular")]
        stages = postseason_stages(history, season)
        frozen = None
        for stage, day in stages.items():
            out = simulate_season(history, schedule, season, day, params, config,
                                  rosters=rosters)  # fmt: skip
            out = out.join(truth, on="team_id").assign(season=season, stage=stage, as_of=day)
            frozen = out if frozen is None else frozen
            rows.append(out.assign(config="follows"))
            rows.append(frozen.assign(config="frozen", stage=stage, as_of=day))
    out = pd.concat(rows, ignore_index=True)
    out.attrs["history"] = history
    return out


def postseason_report(preds: pd.DataFrame,
                      path=REPORTS_DIR / "season_sim_postseason.md") -> pd.DataFrame:  # fmt: skip
    """Brier score per stage and event; and whether teams already through (or out) show 1 (or
    0): the simulated bracket matches the real one."""
    out = []
    for (config, stage), g in preds.groupby(["config", "stage"], sort=False):
        row: dict = {"config": config, "stage": stage}
        for event, col in POST_EVENTS.items():
            p, y = g[col].to_numpy(), g[event].to_numpy()
            row[event] = float(np.mean((p - y) ** 2))
        out.append(row)
    table = pd.DataFrame(out)
    order = {s: i for i, s in enumerate(POST_STAGES)}
    table = table.sort_values(["stage", "config"], key=lambda s: s.map(order)
                              if s.name == "stage" else s)  # fmt: skip
    # Settled: once a series is over, its winner is through to the next round (chance 1) and its
    # loser is out (0) in every simulation; play-in losers are out of the playoffs.
    nxt = {"1": "round2", "2": "conf_finals", "3": "finals", "4": "title"}
    follows = preds[preds["config"] == "follows"]
    gaps: dict[str, float] = {}
    for (season, day), g in follows.groupby(["season", "as_of"]):
        g = g.set_index("team_id")
        hist = preds.attrs["history"]
        done = hist[(hist["season"] == season) & (pd.to_datetime(hist["game_date"])
                    < pd.Timestamp(day))]  # fmt: skip
        po = done[done["season_type"] == "playoffs"]
        for (rnd, _series), sg in po.groupby([po["game_id"].str[7], po["game_id"].str[:9]]):
            won = np.where(sg["home_pts"] > sg["away_pts"], sg["home_team_id"],
                           sg["away_team_id"])  # fmt: skip
            counts = pd.Series(won).value_counts()
            if counts.max() < 4:
                continue
            winner = counts.idxmax()
            loser = (set(sg["home_team_id"]) | set(sg["away_team_id"])) - {winner}
            col = POST_EVENTS[nxt[rnd]]
            gaps[nxt[rnd]] = max(gaps.get(nxt[rnd], 0.0), 1 - g.loc[winner, col],
                                 *(g.loc[t, col] for t in loser))  # fmt: skip
    checks = [f"| {e} | {gaps[e]:.4f} |" for e in ("round2", "conf_finals", "finals", "title")
              if e in gaps]  # fmt: skip
    head = "| Stage | Config | " + " | ".join(f"{e} (Brier)" for e in POST_EVENTS) + " |"
    lines = [head, "|" + "---|" * (2 + len(POST_EVENTS))]
    for r in table.itertuples(index=False):
        lines.append(f"| {r.stage} | {r.config} | "
                     + " | ".join(f"{getattr(r, e):.4f}" for e in POST_EVENTS) + " |")  # fmt: skip
    path.write_text(
        "# Season simulator: the postseason (Phase 19)\n\n"
        f"Seasons {', '.join(BACKTEST_SEASONS)}, simulated on the first day of the play-in and of "
        f"each playoff round ({POST_CONFIG.n_sims:,} simulations). **follows** keeps the real "
        "play-in results and series scores played so far and simulates the rest, with ratings "
        "updated through the real postseason games; **frozen** is the odds from before the "
        "play-in, carried forward. Lower is better.\n\n" + "\n".join(lines) + "\n\n"
        "## The bracket matches the real one\n\nFor every series already over on a stage's "
        "first day, the largest gap between its winner's chance of the next round and 1, and "
        "its loser's and 0 (0 = every simulation has the real bracket).\n\n"
        "| Next round | Largest gap |\n|---|---|\n" + "\n".join(checks) + "\n"
    )
    return table
