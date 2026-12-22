import { type CSSProperties } from "react";

import type { PlayerAdvanced } from "@/lib/advanced-stats";
import { foulNote, type LiveLine } from "@/lib/live-lines";
import {
  didNotPlay,
  inRange,
  type PlayerLine,
  rangeText,
  round,
  STAT_LABEL,
  STATS,
} from "@/lib/players";

import "./players.css";

const pct = (v: number | null) => (v === null ? "—" : `${(v * 100).toFixed(1)}%`);

/** "Questionable" and the like, from the official injury report when he was projected. */
function Status({ line }: { line: PlayerLine }) {
  if (!line.status || line.status === "Available") return null;
  return (
    <span className="player-status" title={`${line.status} on the official injury report`}>
      {line.status}
    </span>
  );
}

function Mark({ line, stat }: { line: PlayerLine; stat: (typeof STATS)[number] }) {
  const hit = inRange(line, stat);
  if (hit === null) return null;
  return (
    <span className="player-table__real" data-hit={hit}>
      {line.actual?.[stat]}
      <span className="sr-only">{hit ? ", inside the range" : ", outside the range"}</span>
      <span aria-hidden>{hit ? " ✓" : " ✗"}</span>
    </span>
  );
}

/** Live: on the floor now, and foul trouble. */
function LiveStatus({ live }: { live: LiveLine }) {
  if (live.out) {
    return (
      <span className="player-status" title="Not dressed for this game">
        Out
      </span>
    );
  }
  const fouls = foulNote(live.pf);
  return (
    <>
      {live.onFloor && (
        <span className="player-live__on" title="On the floor">
          <span aria-hidden>●</span>
          <span className="sr-only">On the floor</span>
        </span>
      )}
      {fouls && (
        <span className="player-status" data-fouls={live.pf}>
          {fouls}
        </span>
      )}
    </>
  );
}

/**
 * The game page's table for one team: every projected player, and the real line once final. With
 * `live` (the game is on), each cell shows the number so far and, under it, the projected final
 * with its 80% range.
 */
export function PlayerTable({
  lines,
  teamName,
  color,
  advanced,
  live,
}: {
  lines: PlayerLine[];
  teamName: string;
  color: string;
  /** Season shooting and usage by player id: adds TS% and USG% columns. */
  advanced?: Record<number, PlayerAdvanced>;
  /** Live numbers by player id while the game is on (Phase 22). */
  live?: Map<number, LiveLine>;
}) {
  const showAdv = Boolean(!live && advanced && lines.some((l) => advanced[l.playerId]));
  const final = lines.some((l) => l.actual !== null);
  if (live) return <LiveTable lines={lines} teamName={teamName} color={color} live={live} />;
  return (
    <div className="player-table" style={{ "--team": color } as CSSProperties}>
      <table>
        <caption>{teamName}</caption>
        <thead>
          <tr>
            <th scope="col">Player</th>
            <th scope="col">Min</th>
            {STATS.map((s) => (
              <th key={s} scope="col">
                {STAT_LABEL[s]}
              </th>
            ))}
            {showAdv && (
              <>
                <th scope="col" title="True shooting this season">
                  TS%
                </th>
                <th scope="col" title="Usage rate this season">
                  USG%
                </th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => (
            <tr key={line.playerId} data-dnp={didNotPlay(line) || undefined}>
              <th scope="row">
                <span>{line.name}</span>
                <Status line={line} />
              </th>
              <td className="tabular">
                <b className="player-table__min">{round(line.minutes)}</b>
                {final && line.actual && (
                  <>
                    {/* An empty range row, so the real minutes line up with the real stats. */}
                    <span className="player-table__range" aria-hidden>
                      &nbsp;
                    </span>
                    <span className="player-table__real">
                      {Math.round(line.actual.minutes)}
                      <span className="sr-only"> minutes played</span>
                    </span>
                  </>
                )}
              </td>
              {STATS.map((s) => (
                <td key={s} className="tabular">
                  <b>{round(line.proj[s])}</b>
                  <span className="player-table__range">{rangeText(line.range[s])}</span>
                  <Mark line={line} stat={s} />
                </td>
              ))}
              {showAdv && (
                <>
                  <td className="tabular player-table__adv">{pct(advanced?.[line.playerId]?.ts ?? null)}</td>
                  <td className="tabular player-table__adv">{pct(advanced?.[line.playerId]?.usage ?? null)}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LiveTable({
  lines,
  teamName,
  color,
  live,
}: {
  lines: PlayerLine[];
  teamName: string;
  color: string;
  live: Map<number, LiveLine>;
}) {
  return (
    <div className="player-table player-table--live" style={{ "--team": color } as CSSProperties}>
      <table>
        <caption>{teamName}</caption>
        <thead>
          <tr>
            <th scope="col">Player</th>
            <th scope="col">Min</th>
            {STATS.map((s) => (
              <th key={s} scope="col">
                {STAT_LABEL[s]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => {
            const l = live.get(line.playerId);
            if (l?.out) {
              return (
                <tr key={line.playerId} data-dnp>
                  <th scope="row">
                    <span>{line.name}</span>
                    <LiveStatus live={l} />
                  </th>
                  {["min", ...STATS].map((s) => (
                    <td key={s} className="tabular">
                      <span aria-hidden>—</span>
                      <span className="sr-only">not playing</span>
                    </td>
                  ))}
                </tr>
              );
            }
            return (
              <tr key={line.playerId} data-off={(l && !l.onFloor) || undefined}>
                <th scope="row">
                  <span>{line.name}</span>
                  {l && <LiveStatus live={l} />}
                </th>
                <td className="tabular">
                  <b className="player-table__min">{l ? Math.floor(l.minutes) : 0}</b>
                  <span className="player-table__range">
                    <span className="sr-only">projected before the game: </span>of {round(line.minutes)}
                  </span>
                </td>
                {STATS.map((s) => (
                  <td key={s} className="tabular">
                    <b>{l ? l.now[s] : 0}</b>
                    <span className="sr-only"> so far</span>
                    <span className="player-table__live-proj">
                      <span className="sr-only">, projected final </span>
                      <span aria-hidden>→ </span>
                      {round(l ? l.proj[s] : line.proj[s])}
                    </span>
                    <span className="player-table__range">
                      <span className="sr-only">, 80% range </span>
                      {rangeText(l ? l.range[s] : line.range[s])}
                    </span>
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
