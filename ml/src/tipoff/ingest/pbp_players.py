"""Phase 22: each player's line at any moment of a game, from cdn.nba.com play-by-play.

Points, rebounds and assists are counted from the actions (made shots and free throws, rebounds
credited to a player, ``assistPersonId`` on assisted makes); personal fouls from the feed's running
``foulPersonalTotal``. Minutes come from who is on the floor: substitutions move players on and
off, and each period's starters (the feed doesn't list them) are the players who act in the period
before being subbed in, or are subbed out before being subbed in; if a team still has fewer than
five, the players it ended the previous period with fill the gap. (Some 2019-20 games record a
substitution as one action naming both players; it's split into the usual pair.) One parser for
training and for the game-night job, so a line means the same thing in both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from tipoff.ingest.pbp import clock_seconds, elapsed, period_length

SHOT_POINTS = {"2pt": 2, "3pt": 3, "freethrow": 1}
# Actions that put a player on the floor (bench technicals and team actions don't).
ON_FLOOR = {"2pt", "3pt", "freethrow", "rebound", "turnover", "steal", "block", "jumpball",
            "violation"}  # fmt: skip
STATS = ("pts", "reb", "ast", "pf")


@dataclass
class Events:
    """A game's player events and on-floor stints, in seconds since tip-off."""

    stats: pd.DataFrame  # elapsed, team_id, player_id, pts, reb, ast, pf (pf: running total)
    stints: pd.DataFrame  # team_id, player_id, start, end
    end: float  # elapsed seconds at the last action


def _period_start(period: int) -> float:
    return elapsed(period, period_length(period))


def _split_subs(acts: list[dict]) -> list[dict]:
    """Some 2019-20 games record a substitution as one "out" action naming the incoming player
    (``subsInPersonId``); split it into the out and in pair every later season uses."""
    out = []
    for a in acts:
        out.append(a)
        if a.get("actionType") == "substitution" and a.get("subType") == "out":
            pid_in = int(a.get("subsInPersonId") or 0)
            if pid_in:
                out.append({**a, "subType": "in", "personId": pid_in, "subsInPersonId": None})
    return out


def parse_events(doc: dict[str, Any]) -> Events:
    acts = _split_subs(sorted(doc["game"]["actions"], key=lambda a: a["orderNumber"]))
    stat_rows: list[tuple] = []
    by_period: dict[int, list[dict]] = {}
    end = 0.0
    for a in acts:
        period = int(a["period"])
        t = elapsed(period, clock_seconds(a.get("clock")))
        end = max(end, t)
        a = {**a, "_t": t}
        by_period.setdefault(period, []).append(a)
        kind = a.get("actionType")
        pid, team = int(a.get("personId") or 0), int(a.get("teamId") or 0)
        if not pid or not team:
            continue
        if kind in SHOT_POINTS and a.get("shotResult") == "Made":
            stat_rows.append((t, team, pid, SHOT_POINTS[kind], 0, 0, np.nan))
            ast = int(a.get("assistPersonId") or 0)
            if ast:
                stat_rows.append((t, team, ast, 0, 0, 1, np.nan))
        elif kind == "rebound":
            stat_rows.append((t, team, pid, 0, 1, 0, np.nan))
        elif kind == "foul" and a.get("foulPersonalTotal") is not None:
            stat_rows.append((t, team, pid, 0, 0, 0, float(a["foulPersonalTotal"])))
    stats = pd.DataFrame(stat_rows, columns=["elapsed", "team_id", "player_id", *STATS])
    return Events(stats, _stints(by_period), end)


def _stints(by_period: dict[int, list[dict]]) -> pd.DataFrame:
    rows = []
    prev_end: dict[int, set[int]] = {}
    for period in sorted(by_period):
        acts = by_period[period]
        start, stop = _period_start(period), _period_start(period) + period_length(period)
        seen_in: dict[int, set[int]] = {}
        starters: dict[int, set[int]] = {}
        order: dict[int, list[int]] = {}  # first appearance order, for trimming extras
        for a in acts:
            pid, team = int(a.get("personId") or 0), int(a.get("teamId") or 0)
            if not pid or not team:
                continue
            kind, sub = a.get("actionType"), a.get("subType")
            ins = seen_in.setdefault(team, set())
            st = starters.setdefault(team, set())
            if kind == "substitution":
                if sub == "in":
                    ins.add(pid)
                elif sub == "out" and pid not in ins:
                    st.add(pid)
            elif (kind in ON_FLOOR or (kind == "foul" and sub != "technical")) and pid not in ins:
                st.add(pid)
            if pid in st and pid not in order.setdefault(team, []):
                order[team].append(pid)
        for team in set(starters) | set(prev_end):
            st = starters.setdefault(team, set())
            if len(st) < 5:
                ins = seen_in.get(team, set())
                st |= set(list(prev_end.get(team, set()) - st - ins)[: 5 - len(st)])
            if len(st) > 5:
                st = set(order.get(team, [])[:5])
            starters[team] = st
        on: dict[tuple[int, int], float] = {(team, p): start for team, ps in starters.items()
                                            for p in ps}  # fmt: skip
        for a in acts:
            if a.get("actionType") != "substitution":
                continue
            pid, team = int(a.get("personId") or 0), int(a.get("teamId") or 0)
            if not pid or not team:
                continue
            key = (team, pid)
            if a.get("subType") == "out" and key in on:
                rows.append((team, pid, on.pop(key), a["_t"]))
            elif a.get("subType") == "in" and key not in on:
                on[key] = a["_t"]
        prev_end = {}
        for (team, pid), t0 in on.items():
            rows.append((team, pid, t0, stop))
            prev_end.setdefault(team, set()).add(pid)
    return pd.DataFrame(rows, columns=["team_id", "player_id", "start", "end"])


def lines_at(ev: Events, times: np.ndarray) -> pd.DataFrame:
    """Every player's line at each time (seconds since tip-off): pts, reb, ast so far, personal
    fouls, minutes played, and whether he's on the floor. One row per player per time, for every
    player who has appeared by the end of the game."""
    times = np.asarray(times, dtype=float)
    players = pd.concat([ev.stats[["team_id", "player_id"]], ev.stints[["team_id", "player_id"]]])
    players = players.drop_duplicates("player_id").sort_values(["team_id", "player_id"])
    out = []
    for team, pid in players.itertuples(index=False):
        s = ev.stats[ev.stats["player_id"] == pid].sort_values("elapsed")
        idx = np.searchsorted(s["elapsed"].to_numpy(), times, side="right")
        cols = {}
        for c in ("pts", "reb", "ast"):
            cum = np.concatenate([[0.0], s[c].cumsum().to_numpy(dtype=float)])
            cols[c] = cum[idx]
        pf = np.concatenate([[0.0], s["pf"].ffill().fillna(0.0).cummax().to_numpy(dtype=float)])
        cols["pf"] = pf[idx]
        st = ev.stints[ev.stints["player_id"] == pid]
        a, b = st["start"].to_numpy()[:, None], st["end"].to_numpy()[:, None]
        played = np.clip(np.minimum(b, times[None, :]) - a, 0, None).sum(axis=0)
        on = ((a <= times[None, :]) & (times[None, :] < b)).any(axis=0)
        out.append(pd.DataFrame({"player_id": pid, "team_id": team, "elapsed": times,
                                 **cols, "minutes": played / 60.0, "on_floor": on}))  # fmt: skip
    if not out:
        return pd.DataFrame(columns=["player_id", "team_id", "elapsed", "pts", "reb", "ast",
                                     "pf", "minutes", "on_floor"])  # fmt: skip
    return pd.concat(out, ignore_index=True)


def final_lines(ev: Events) -> pd.DataFrame:
    """Each player's line at the end of the game."""
    return lines_at(ev, np.array([ev.end + 1.0]))


# --- staging -------------------------------------------------------------------------------


def _lines_dir():
    from tipoff.config import STAGED_DIR

    return STAGED_DIR / "pbp_players"


def minute_grid(end: float) -> np.ndarray:
    """Each whole minute of play from tip-off up to (not including) the end of the game."""
    return np.arange(0.0, end, 60.0)


def game_lines(doc: dict[str, Any], box: pd.DataFrame) -> tuple[pd.DataFrame | None, str]:
    """A finished game's lines on the minute grid with each player's final line (the box score's,
    the official record), or None and why: a player's play-by-play points, rebounds or assists
    end more than 1 away from the box score (a truncated or broken feed; a difference of 1 is
    usually a stat correction made after the game, which the feed doesn't carry), or minutes are
    off by more than 1 for more than one player."""
    ev = parse_events(doc)
    fin = final_lines(ev).set_index("player_id")
    b = box[box["minutes"] > 0].set_index("player_id")
    f = fin.reindex(b.index)
    if f["pts"].isna().any():
        return None, "missing"
    if ((f[["pts", "reb", "ast"]] - b[["pts", "reb", "ast"]]).abs() > 1).any(axis=None):
        return None, "stats"
    if ((f["minutes"] - b["minutes"]).abs() > 1).sum() > 1:
        return None, "minutes"
    grid = lines_at(ev, minute_grid(ev.end))
    grid = grid[grid["player_id"].isin(b.index)]
    for c in ("pts", "reb", "ast", "minutes"):
        grid[f"final_{c}"] = grid["player_id"].map(b[c]).astype(float)
    grid["final_pf"] = grid["player_id"].map(fin["pf"])
    grid["game_end"] = ev.end
    return grid, "ok"


POSTSEASON = "_postseason"  # file name suffix: play-in and playoff games are staged apart


def stage_player_lines(seasons: list[str], out_dir=None, progress=None,
                       postseason: bool = False) -> dict[str, int]:  # fmt: skip
    """Regular-season games' minute-grid player lines from the cached play-by-play (never fetches),
    one parquet per season; with ``postseason``, the play-in and playoff games instead, in files of
    their own (the live player model trains on the regular season only). Returns counts: ok,
    missing (no cached document), stats, minutes."""
    import gzip
    import json

    from tipoff.config import STAGED_DIR
    from tipoff.ingest.pbp import PBP_RAW_DIR

    out_dir = out_dir or _lines_dir()
    games = pd.read_parquet(STAGED_DIR / "games.parquet")
    pg = pd.read_parquet(STAGED_DIR / "player_games.parquet")
    counts = {"ok": 0, "no_pbp": 0, "missing": 0, "stats": 0, "minutes": 0}
    prefixes = ("004", "005") if postseason else ("002",)
    suffix = POSTSEASON if postseason else ""
    for season in seasons:
        ids = games[(games["season"] == season) & games["game_id"].str[:3].isin(prefixes)]
        frames = []
        box_by = dict(tuple(pg[pg["game_id"].isin(ids["game_id"])].groupby("game_id")))
        for i, gid in enumerate(sorted(ids["game_id"])):
            path = PBP_RAW_DIR / season / f"{gid}.json.gz"
            if not path.exists() or gid not in box_by:
                counts["no_pbp"] += 1
                continue
            lines, why = game_lines(json.loads(gzip.decompress(path.read_bytes())), box_by[gid])
            counts[why] += 1
            if lines is not None:
                frames.append(lines.assign(game_id=gid))
            if progress and (i + 1) % 200 == 0:
                progress(f"player lines {season}: {i + 1}/{len(ids)}")
        if frames:
            out_dir.mkdir(parents=True, exist_ok=True)
            pd.concat(frames, ignore_index=True).to_parquet(out_dir / f"{season}{suffix}.parquet",
                                                            index=False)  # fmt: skip
    return counts


def load_player_lines(seasons: list[str], root=None, postseason: bool = False) -> pd.DataFrame:
    root = root or _lines_dir()
    paths = [root / f"{s}{POSTSEASON if postseason else ''}.parquet" for s in seasons]
    return pd.concat([pd.read_parquet(p) for p in paths if p.exists()], ignore_index=True)
