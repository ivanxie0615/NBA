"""The daily game in Postgres: publish a day's set once, mark players ruled out, settle results.

- **Publish** (``build`` + ``publish``): the next day that has games. Written in one transaction and
  never again: a second run finds the set and does nothing.
- **Ruled out** (``mark_ruled_out``): answers listed Out before their question locks.
- **Settle** (``settle``): from final cdn.nba.com box scores, question by question as games end.
  The next morning each settled set is checked once more for corrections, then it's final.

The tables may not exist yet where this code runs first (prod before its migration): every entry
point checks ``ready`` and does nothing without them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Engine, inspect, text

from tipoff.daily_game.chances import ALL_STATS, Simulator, add_count_means
from tipoff.daily_game.questions import N_QUESTIONS, Question, day_seed, pick_day
from tipoff.daily_game.scoring import LIVE_RULES, Rules, places, points
from tipoff.ingest.http import PermanentHTTPError, TransientHTTPError, get_cdn_json
from tipoff.teams import load_teams

log = logging.getLogger(__name__)

TABLES = ("daily_sets", "daily_questions", "daily_options")
GAME_TYPES = ("regular", "playin", "playoffs")  # the NBA Cup final has no predictions
MARGIN = timedelta(minutes=10)  # a game about to start is left out of a set published late
RECHECK_FROM = 9  # ET hour from which a settled set gets its one correction check


def ready(engine: Engine) -> bool:
    return set(TABLES) <= set(inspect(engine).get_table_names())


# --- which day ---------------------------------------------------------------------------------


def next_day(engine: Engine, today: date, now: datetime) -> date | None:
    """The day the next set is for: today or later, with a game that hasn't started. None when its
    set is already out, or nothing is scheduled."""
    sql = text("""
        select g.game_date, exists (select 1 from daily_sets s where s.game_day = g.game_date)
        from games g
        where g.game_date >= :today and g.season_type = any(:types)
        group by g.game_date
        having bool_or(g.status = 'scheduled' and g.tipoff_utc > :soon)
            or exists (select 1 from daily_sets s where s.game_day = g.game_date)
        order by g.game_date limit 1
    """)
    with engine.connect() as conn:
        row = conn.execute(sql, {"today": today, "types": list(GAME_TYPES),
                                 "soon": now + MARGIN}).first()  # fmt: skip
    return None if row is None or row[1] else row[0]


# --- inputs ------------------------------------------------------------------------------------


@dataclass
class Inputs:
    """One day's games and eligible players, as published (today) or predicted for the game only."""

    games: pd.DataFrame  # game_id, season, tipoff_utc, home_team_id, away_team_id, home_win_prob
    players: pd.DataFrame  # game_id, team_id, player_id, player_name, proj_*, availability
    models: dict[str, str]


def published_inputs(engine: Engine, day: date, now: datetime) -> Inputs:
    """The day's published live win chances and projections."""
    q_games = text("""
        select g.game_id, g.season, g.tipoff_utc, g.home_team_id, g.away_team_id, p.home_win_prob,
               p.model_version
        from games g join current_game_predictions p using (game_id)
        where g.game_date = :day and g.status = 'scheduled' and p.source = 'live'
          and g.tipoff_utc > :soon
    """)
    q_players = text("""
        select p.game_id, p.team_id, p.player_id, p.player_name, p.injury_status, p.model_version,
               p.proj_minutes, p.pts as proj_pts, p.reb as proj_reb, p.ast as proj_ast,
               p.pts_lo as proj_pts_lo, p.pts_hi as proj_pts_hi, p.reb_lo as proj_reb_lo,
               p.reb_hi as proj_reb_hi, p.ast_lo as proj_ast_lo, p.ast_hi as proj_ast_hi
        from current_player_projections p join games g using (game_id)
        where g.game_date = :day and p.source = 'live'
    """)
    with engine.connect() as conn:
        games = pd.read_sql(q_games, conn, params={"day": day, "soon": now + MARGIN})
        players = pd.read_sql(q_players, conn, params={"day": day})
    return _inputs(games, players)


def future_inputs(day: date, model_source: str, engine: Engine | None,
                  injuries: pd.DataFrame | None) -> Inputs:  # fmt: skip
    """Predictions for a later game day, for the question set only: nothing is saved or
    published, so they can't be graded."""
    from tipoff.predict.players import project_date
    from tipoff.predict.run import predict_date

    games = predict_date(day, model_source, engine, injuries, save=False)
    players = project_date(day, model_source, engine, injuries, save=False)
    if games.empty or players.empty:
        return Inputs(pd.DataFrame(), pd.DataFrame(), {})
    return _inputs(games, players)


def _inputs(games: pd.DataFrame, players: pd.DataFrame) -> Inputs:
    games = games.assign(tipoff_utc=pd.to_datetime(games["tipoff_utc"], utc=True))
    # No tip-off time yet means no lock time: those games wait for a later day's set.
    games = games[games["tipoff_utc"].notna()]
    # A game needs both teams' lines.
    sides = players.groupby("game_id")["team_id"].nunique()
    games = games[games["game_id"].map(sides).fillna(0) == 2].reset_index(drop=True)
    players = players[players["game_id"].isin(games["game_id"])].reset_index(drop=True)
    models = {"game": ", ".join(sorted(games["model_version"].unique())) if len(games) else "",
              "player": ", ".join(sorted(players["model_version"].unique()))
              if len(players) else ""}  # fmt: skip
    return Inputs(games, players, models)


def availability(players: pd.DataFrame, filed: set[int]) -> pd.Series:
    """The injury-report line behind a player's chance of playing: his status, "Clear" (his team
    filed and he isn't on it) or "No report"."""
    status = players["injury_status"]
    rest = np.where(players["team_id"].isin(filed), "Clear", "No report")
    return status.where(status.notna(), rest)


# --- build and publish -------------------------------------------------------------------------


@dataclass
class DaySet:
    day: date
    season: str
    questions: list[Question]
    options: list[dict[str, Any]]
    rules: Rules
    models: dict[str, str]


def build(day: date, inputs: Inputs, filed: set[int], player_games: pd.DataFrame, sim: Simulator,
          rules: Rules = LIVE_RULES, spread: str = "") -> DaySet | None:  # fmt: skip
    """The day's seven questions with every answer's chance, tier and full score. ``player_games``:
    staged box scores (only games before ``day`` are used)."""
    if inputs.games.empty:
        return None
    pl = inputs.players.assign(availability=availability(inputs.players, filed),
                               game_date=pd.Timestamp(day))  # fmt: skip
    pl = add_count_means(pl, player_games[player_games["game_date"] < pd.Timestamp(day)])
    games = inputs.games.set_index("game_id")
    names = {t["team_id"]: t["name"] for t in load_teams()}
    questions = pick_day(day, inputs.games, pl)
    if len(questions) != N_QUESTIONS:
        raise ValueError(f"{day}: {len(questions)} questions, expected {N_QUESTIONS}")
    rng = np.random.default_rng(day_seed(day))
    options = []
    for i, q in enumerate(questions):
        tiers = rules.of(q.kind)
        if q.kind == "winner":
            g = games.loc[q.game_ids[0]]
            home = float(g["home_win_prob"])
            rows = [(q.game_ids[0], int(g["home_team_id"]), home),
                    (q.game_ids[0], int(g["away_team_id"]), 1 - home)]  # fmt: skip
            answers = [(gid, team, team, names[team], p) for gid, team, p in rows]
        else:
            who = pl[pl["player_id"].isin(q.player_ids) & pl["game_id"].isin(q.game_ids)]
            chance = sim.question(q.kind, q.stat, who, rng)["p1"]
            answers = [
                (r.game_id, int(r.team_id), int(r.player_id), r.player_name, float(p))
                for r, p in zip(who.itertuples(index=False), chance, strict=True)
            ]
        for gid, team, answer, name, p in answers:
            options.append({"q": i, "answer_id": answer, "game_id": gid, "team_id": team,
                            "name": name, "chance": p, "tier": int(tiers.tier(p)),
                            "full_points": int(tiers.full(p))})  # fmt: skip
    season = str(inputs.games["season"].iloc[0])
    return DaySet(day, season, questions, options, rules, {**inputs.models, "spread": spread})


def publish(engine: Engine, s: DaySet) -> bool:
    """Write the set, unless the day already has one (then nothing changes). False if it did."""
    import json

    with engine.begin() as conn:
        new = conn.execute(
            text("insert into daily_sets (game_day, season, rules, models) values "
                 "(:d, :s, cast(:r as jsonb), cast(:m as jsonb)) "
                 "on conflict (game_day) do nothing returning game_day"),
            {"d": s.day, "s": s.season, "r": json.dumps(s.rules.to_dict()),
             "m": json.dumps(s.models)},
        ).first()  # fmt: skip
        if new is None:
            return False
        conn.execute(
            text("insert into daily_questions (game_day, q, kind, stat, game_ids, lock_at) "
                 "values (:d, :q, :kind, :stat, :ids, :lock)"),
            [{"d": s.day, "q": i, "kind": q.kind, "stat": q.stat, "ids": list(q.game_ids),
              "lock": pd.Timestamp(q.lock).to_pydatetime()} for i, q in enumerate(s.questions)],
        )  # fmt: skip
        conn.execute(
            text("insert into daily_options (game_day, q, answer_id, game_id, team_id, name, "
                 "chance, tier, full_points) values (:d, :q, :answer_id, :game_id, :team_id, "
                 ":name, :chance, :tier, :full_points)"),
            [{"d": s.day, **o} for o in s.options],
        )  # fmt: skip
    return True


# --- ruled out ---------------------------------------------------------------------------------

# A question's lock now: the tip-off of its earliest game that's still on. A postponed game (or one
# moved to another day) no longer counts. web/lib/daily/rules.ts has the same rule.
LOCKS = """
    select q.game_day, q.q,
           min(g.tipoff_utc) filter (where g.status <> 'postponed'
                                     and g.game_date = q.game_day) as lock_at
    from daily_questions q join games g on g.game_id = any(q.game_ids)
    where q.game_day = :day group by q.game_day, q.q
"""


def mark_ruled_out(engine: Engine, day: date, report: pd.DataFrame | None, now: datetime) -> int:
    """Mark the day's answers listed Out on ``report`` (the day's rows), for questions that haven't
    locked; clear the mark if he's off it again. Returns how many changed."""
    if report is None or report.empty or not ready(engine):
        return 0
    r = report[report["player_id"].notna()]
    out = sorted({int(p) for p in r.loc[r["status"] == "Out", "player_id"]})
    # Only teams on this report can clear a mark: a missing team says nothing.
    filed = sorted(_filed(report, day))
    sql = text(f"""
        with locks as ({LOCKS})
        update daily_options o
        set ruled_out_at = case when o.answer_id = any(:out) then cast(:now as timestamptz) end
        from daily_questions q, locks l
        where o.game_day = :day and q.game_day = o.game_day and q.q = o.q and q.kind <> 'winner'
          and l.game_day = o.game_day and l.q = o.q and l.lock_at > :now
          and (o.answer_id = any(:out) or o.team_id = any(:filed))
          and (o.ruled_out_at is null) = (o.answer_id = any(:out))
    """)
    with engine.begin() as conn:
        return conn.execute(sql, {"day": day, "now": now, "out": out, "filed": filed}).rowcount


def _filed(report: pd.DataFrame, day: date) -> set[int]:
    from tipoff.features.injury import filed_teams

    r = report.assign(game_date=pd.to_datetime(report["game_date"]))
    f = filed_teams(r[r["game_date"] == pd.Timestamp(day)])
    return {int(t) for t in f["team_id"]}


# --- settle ------------------------------------------------------------------------------------


@dataclass
class Box:
    """A final box score: the winner, and the line of every player who got in."""

    winner: int
    lines: dict[int, dict[str, int]]


def fetch_box(game_id: str, fetch: Callable[[str], dict] = get_cdn_json) -> Box | None:
    """The game's box score, or None until it's marked final."""
    from tipoff.ingest.cdn_box import BOX_URL, parse_boxscore

    doc = fetch(BOX_URL.format(game_id=game_id))
    if int(doc["game"].get("gameStatus") or 0) != 3:
        return None
    teams, players = parse_boxscore(doc, "2000-01-01", "", False)
    won = teams.loc[teams["WL"] == "W", "TEAM_ID"]
    cols = {s: s.upper() for s in ALL_STATS}
    lines = {int(r["PLAYER_ID"]): {s: int(r[c]) for s, c in cols.items()}
             for r in players.to_dict("records")}  # fmt: skip
    return Box(int(won.iloc[0]), lines)


@dataclass
class SettleResult:
    questions: int = 0
    sets: list[date] = field(default_factory=list)  # every question settled in this run
    corrected: int = 0  # answers whose result changed on the next morning's check
    waiting: int = 0  # questions whose games are over but whose box score isn't final yet


def results_for(kind: str, stat: str | None, options: list[dict], off: set[str],
                boxes: dict[str, Box]) -> list[dict]:  # fmt: skip
    """Each answer's result. ``off``: games that aren't being played on the day."""
    values: dict[int, int | None] = {}
    for o in options:
        a, gid = o["answer_id"], o["game_id"]
        if gid in off:
            values[a] = None
        elif kind == "winner":
            values[a] = int(boxes[gid].winner == a)
        else:
            line = boxes[gid].lines.get(a)
            values[a] = None if line is None else line[stat]
    if kind == "winner":
        place = {a: 1 if v else None for a, v in values.items() if v is not None}
    else:
        place = places(values, kind)
    return [{"answer_id": o["answer_id"],
             "result": "void" if values[o["answer_id"]] is None else "scored",
             "value": values[o["answer_id"]], "place": place.get(o["answer_id"]),
             "points": None if values[o["answer_id"]] is None
             else points(kind, o["full_points"], place[o["answer_id"]])}
            for o in options]  # fmt: skip


def settle(engine: Engine, now: datetime | None = None,
           box: Callable[[str], Box | None] = fetch_box) -> SettleResult:  # fmt: skip
    """Settle every question whose games are over (safe to run as often as needed), then give sets
    settled on an earlier day their one check for corrections."""
    from tipoff.db import ET

    now = now or datetime.now(UTC)
    res = SettleResult()
    if not ready(engine):
        return res
    boxes: dict[str, Box | None] = {}

    def get(gid: str) -> Box | None:
        if gid not in boxes:
            try:
                boxes[gid] = box(gid)
            except (TransientHTTPError, PermanentHTTPError) as e:  # not up yet, or a bad moment
                log.warning("box score %s: %s", gid, e)
                boxes[gid] = None
        return boxes[gid]

    today = now.astimezone(ET).date()
    with engine.connect() as conn:
        open_sets = conn.execute(
            text("select game_day, settled_at from daily_sets where final_at is null "
                 "and game_day <= :t order by game_day"), {"t": today}).all()  # fmt: skip
    for day, settled_at in open_sets:
        recheck = settled_at is not None
        if recheck and not (day < today and now.astimezone(ET).hour >= RECHECK_FROM):
            continue
        done = _settle_day(engine, day, now, get, recheck, res)
        if done and not recheck:
            res.sets.append(day)
    return res


def _settle_day(engine: Engine, day: date, now: datetime, get, recheck: bool,
                res: SettleResult) -> bool:  # fmt: skip
    q_sql = text("select q, kind, stat, game_ids, settled_at from daily_questions "
                 "where game_day = :d order by q")  # fmt: skip
    g_sql = text("select game_id, status, game_date from games where game_id = any(:ids)")
    o_sql = text("select q, answer_id, game_id, full_points, result, value, place, points "
                 "from daily_options where game_day = :d")  # fmt: skip
    with engine.connect() as conn:
        qs = conn.execute(q_sql, {"d": day}).mappings().all()
        ids = sorted({g for q in qs for g in q["game_ids"]})
        games = {r[0]: (r[1], r[2]) for r in conn.execute(g_sql, {"ids": ids})}
        options = pd.DataFrame(conn.execute(o_sql, {"d": day}).mappings().all())
    off = {g for g, (status, on) in games.items() if status == "postponed" or on != day}
    complete = True
    updates: list[dict] = []
    settled: list[int] = []
    for q in qs:
        if q["settled_at"] is not None and not recheck:
            continue
        on = [g for g in q["game_ids"] if g not in off]
        if any(games[g][0] != "final" for g in on):
            complete = False
            continue
        got = {g: get(g) for g in on}
        if any(b is None for b in got.values()):
            res.waiting += 1
            complete = False
            continue
        rows = options[options["q"] == q["q"]].astype(object)
        rows = rows.where(rows.notna(), None).to_dict("records")
        before = {r["answer_id"]: r for r in rows}
        for r in results_for(q["kind"], q["stat"], rows, off, got):
            old = before[r["answer_id"]]
            if any(old[k] != r[k] for k in ("result", "value", "place", "points")):
                updates.append({"d": day, "q": q["q"], **r})
        settled.append(q["q"])
    with engine.begin() as conn:
        if updates:
            conn.execute(text("update daily_options set result = :result, value = :value, "
                              "place = :place, points = :points where game_day = :d and q = :q "
                              "and answer_id = :answer_id"), updates)  # fmt: skip
        if recheck:
            res.corrected += len(updates)
            if complete:
                conn.execute(text("update daily_sets set final_at = :n where game_day = :d"),
                             {"n": now, "d": day})  # fmt: skip
            return complete
        if settled:
            conn.execute(text("update daily_questions set settled_at = :n where game_day = :d "
                              "and q = any(:qs)"), {"n": now, "d": day, "qs": settled})  # fmt: skip
        if complete:
            conn.execute(text("update daily_sets set settled_at = :n where game_day = :d"),
                         {"n": now, "d": day})  # fmt: skip
    res.questions += len(settled)
    return complete
