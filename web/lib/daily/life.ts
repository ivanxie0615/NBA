/**
 * When the daily game can have news, for the server's cache and for how often an open page asks.
 * An open page mustn't keep the database awake all day (see lib/db/freshness.ts).
 */
import { type Life, life, until } from "@/lib/db/freshness";

import type { DailyDay } from "./queries";
import { type PublicSet, questionState, type StoredSet } from "./rules";
import type { SavedDay } from "./storage";

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
/** Long after the last game should have ended, something is stuck: stop asking every minute. */
const NIGHT = 8 * HOUR * 1000;

/** Seconds until something can happen before a lock: injury news comes thick in the last hour. */
const beforeLock = (lock: number, now: number) => until(lock, now, lock - now < HOUR * 1000 ? 3 * MINUTE : 15 * MINUTE);

export function setSeconds(set: StoredSet, now: number): number {
  if (set.final) return 7 * DAY;
  if (set.settled) return HOUR / 2;
  let seconds = HOUR / 2;
  for (const q of set.questions) {
    if (q.settled) continue;
    const state = questionState(set, q, now);
    const tips = set.games.filter((g) => q.gameIds.includes(g.id) && g.tipoff).map((g) => Date.parse(g.tipoff!));
    const lock = Math.min(...tips);
    if (state === "open") seconds = Math.min(seconds, beforeLock(lock, now));
    else if (state === "locked") seconds = Math.min(seconds, now - lock > NIGHT ? 15 * MINUTE : MINUTE);
  }
  return seconds;
}

export const daySeconds = (day: DailyDay): number => (day.state === "soon" ? 10 * MINUTE : HOUR);

/** The browser test sets this, so it needn't wait for minutes. */
const MOST = Number(process.env.DAILY_CACHE_MOST_SECONDS) || Infinity;
export const dailyLife = (seconds: number): Life => life(Math.min(seconds, MOST));

/** Milliseconds until an open page should ask again. */
export function pollMs(set: PublicSet | null, saved: SavedDay | null, now: number): number {
  if (!set) return 15 * MINUTE * 1000;
  if (set.settled) return HOUR * 1000;
  const open = set.questions.filter((q) => q.state === "open" && q.lockAt && Date.parse(q.lockAt) > now);
  const waiting = !!saved?.picks.some((p) => {
    const r = saved.results.find((x) => x.q === p.q && x.answer === p.answer);
    return !open.some((q) => q.q === p.q) && r?.state !== "scored" && r?.state !== "void";
  });
  if (waiting) return MINUTE * 1000;
  if (!open.length) return 15 * MINUTE * 1000;
  return beforeLock(Math.min(...open.map((q) => Date.parse(q.lockAt!))), now) * 1000;
}
