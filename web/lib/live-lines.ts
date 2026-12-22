/**
 * Live player lines (Phase 22): while a game is on, each projected player's line so far and his
 * projected final line with its 80% range, rewritten by the game-night job about every 30 seconds.
 * The site only reads these rows; nothing is computed here but labels.
 */

import { type PlayerLine, type Stat, STATS } from "./players";

/** One player as stored in `live_player_lines.players`. */
export interface LivePlayerRow {
  playerId: number;
  teamId: number;
  minutes: number;
  pf: number;
  onFloor: boolean;
  /** Not dressed tonight (a late scratch), from the box score. Missing on rows from before it. */
  out?: boolean;
  pts: number;
  reb: number;
  ast: number;
  projPts: number;
  projPtsLo: number;
  projPtsHi: number;
  projReb: number;
  projRebLo: number;
  projRebHi: number;
  projAst: number;
  projAstLo: number;
  projAstHi: number;
}

export interface LivePlayerLines {
  gameId: string;
  period: number;
  clock: number;
  isFinal: boolean;
  updatedAt: string;
  players: LivePlayerRow[];
}

/** A player's live numbers, shaped for the table. */
export interface LiveLine {
  minutes: number;
  pf: number;
  onFloor: boolean;
  out: boolean;
  now: Record<Stat, number>;
  proj: Record<Stat, number>;
  range: Record<Stat, [number, number]>;
}

export const FOUL_OUT = 6;

const KEY: Record<Stat, "Pts" | "Reb" | "Ast"> = { pts: "Pts", reb: "Reb", ast: "Ast" };

export function liveLine(r: LivePlayerRow): LiveLine {
  const now = {} as Record<Stat, number>;
  const proj = {} as Record<Stat, number>;
  const range = {} as Record<Stat, [number, number]>;
  for (const s of STATS) {
    const k = KEY[s];
    now[s] = r[s];
    proj[s] = r[`proj${k}`];
    range[s] = [r[`proj${k}Lo`], r[`proj${k}Hi`]];
  }
  return { minutes: r.minutes, pf: r.pf, onFloor: r.onFloor, out: r.out ?? false, now, proj, range };
}

/** Live numbers by player id, for the projected players on the page (others are ignored). */
export function liveByPlayer(data: LivePlayerLines | null, lines: PlayerLine[]): Map<number, LiveLine> {
  const out = new Map<number, LiveLine>();
  if (!data) return out;
  const wanted = new Set(lines.map((l) => l.playerId));
  for (const r of data.players) if (wanted.has(r.playerId)) out.set(r.playerId, liveLine(r));
  return out;
}

/** "Fouled out", "5 fouls" (one from fouling out) or null. */
export function foulNote(pf: number): string | null {
  if (pf >= FOUL_OUT) return "Fouled out";
  if (pf === FOUL_OUT - 1) return "5 fouls";
  return null;
}
