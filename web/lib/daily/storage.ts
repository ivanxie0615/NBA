/**
 * The visitor's picks, history and streak, kept in their browser (no accounts, nothing sent). When
 * storage is blocked, full or cleared, the game goes on from memory for this visit and
 * `persistent` turns false, so the page can say the picks won't be there next time.
 */
import type { DayResults, Kind, PickResult, Stat, Tier } from "./rules";

export const STORAGE_KEY = "daily-game";
const VERSION = 1;
const KEEP_DAYS = 400;

export interface SavedPick {
  q: number;
  kind: Kind;
  stat: Stat | null;
  answer: number;
  name: string;
  teamId: number;
  tier: Tier;
  full: number;
  /** When it locked (ms). The first pick of two open tabs wins. */
  at: number;
}

export interface SavedDay {
  day: string;
  prevDay: string | null;
  picks: SavedPick[];
  /** Every question that could still be answered was. */
  finished: boolean;
  results: PickResult[];
  settled: boolean;
  final: boolean;
}

interface Saved {
  version: number;
  days: Record<string, SavedDay>;
}

type StorageLike = Pick<Storage, "getItem" | "setItem">;

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const isInt = (v: unknown): v is number => Number.isInteger(v);
const RESULT_STATES = ["open", "repick", "waiting", "scored", "void"];

function validPick(p: SavedPick): boolean {
  return (
    !!p && isInt(p.q) && p.q >= 0 && p.q < 7 && isInt(p.answer) && typeof p.name === "string" && isInt(p.teamId) &&
    ["winner", "most", "fewest"].includes(p.kind) && isInt(p.tier) && p.tier >= 0 && p.tier <= 3 && isInt(p.full) &&
    typeof p.at === "number"
  );
}

/** Whatever is stored, as valid days: damaged or foreign entries are dropped, not trusted. */
export function parseSaved(raw: string | null): Record<string, SavedDay> {
  if (!raw) return {};
  let saved: Saved;
  try {
    saved = JSON.parse(raw) as Saved;
  } catch {
    return {};
  }
  if (!saved || saved.version !== VERSION || typeof saved.days !== "object" || !saved.days) return {};
  const days: Record<string, SavedDay> = {};
  for (const [key, d] of Object.entries(saved.days)) {
    if (!DAY.test(key) || !d || d.day !== key || !Array.isArray(d.picks)) continue;
    const picks = d.picks.filter(validPick);
    days[key] = {
      day: key,
      prevDay: typeof d.prevDay === "string" && DAY.test(d.prevDay) ? d.prevDay : null,
      picks: picks.filter((p, i) => picks.findIndex((x) => x.q === p.q) === i),
      finished: d.finished === true,
      results: Array.isArray(d.results) ? d.results.filter((r) => r && isInt(r.q) && RESULT_STATES.includes(r.state)) : [],
      settled: d.settled === true,
      final: d.final === true,
    };
  }
  return days;
}

/** Two copies of a day (two tabs): the earlier pick per question, the newer results. */
function mergeDay(a: SavedDay | undefined, b: SavedDay): SavedDay {
  if (!a) return b;
  const picks = [...b.picks];
  for (const p of a.picks) {
    const i = picks.findIndex((x) => x.q === p.q);
    if (i < 0) picks.push(p);
    else if (p.at < picks[i].at) picks[i] = p;
  }
  const newer = Number(a.final) * 2 + Number(a.settled) > Number(b.final) * 2 + Number(b.settled) ? a : b;
  return {
    ...b,
    picks: picks.sort((x, y) => x.q - y.q),
    finished: a.finished || b.finished,
    results: newer.results,
    settled: newer.settled,
    final: newer.final,
  };
}

/** localStorage, or null where even touching it throws (blocked cookies, some private modes). */
export function browserStorage(): StorageLike | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export class DailyStore {
  private days: Record<string, SavedDay> = {};
  persistent: boolean;

  constructor(private readonly storage: StorageLike | null = browserStorage()) {
    this.persistent = storage !== null;
    this.days = this.read() ?? {};
  }

  private read(): Record<string, SavedDay> | null {
    if (!this.storage) return null;
    try {
      return parseSaved(this.storage.getItem(STORAGE_KEY));
    } catch {
      this.persistent = false;
      return null;
    }
  }

  /** Pick up what another tab saved. Cleared storage doesn't lose this visit's picks. */
  refresh(): void {
    for (const [key, d] of Object.entries(this.read() ?? {})) this.days[key] = mergeDay(d, this.days[key] ?? d);
  }

  private write(day: SavedDay): void {
    this.days[day.day] = mergeDay(this.read()?.[day.day], day);
    if (!this.storage) return;
    const kept = Object.fromEntries(
      Object.entries({ ...this.read(), ...this.days }).sort(([a], [b]) => (a < b ? 1 : -1)).slice(0, KEEP_DAYS),
    );
    try {
      this.storage.setItem(STORAGE_KEY, JSON.stringify({ version: VERSION, days: kept } satisfies Saved));
      this.persistent = true;
    } catch {
      this.persistent = false; // full, or blocked: this visit goes on from memory
    }
  }

  day(day: string): SavedDay | null {
    return this.days[day] ?? null;
  }

  /** Newest first. */
  history(): SavedDay[] {
    return Object.values(this.days).sort((a, b) => (a.day < b.day ? 1 : -1));
  }

  /**
   * Save a locked pick and return the day. A question that already has one keeps it, unless
   * `repick` (his player was ruled out before the lock).
   */
  savePick(day: string, prevDay: string | null, pick: SavedPick, repick = false): SavedDay {
    const old = this.days[day] ?? { day, prevDay, picks: [], finished: false, results: [], settled: false, final: false };
    const before = old.picks.find((p) => p.q === pick.q);
    if (before && !repick) return old;
    // The earlier pick wins between tabs, so a replacement is dated just before the one it replaces.
    const saved = before ? { ...pick, at: before.at - 1 } : pick;
    const picks = [...old.picks.filter((p) => p.q !== pick.q), saved].sort((a, b) => a.q - b.q);
    this.write({ ...old, picks, results: old.results.filter((r) => r.q !== pick.q) });
    return this.days[day];
  }

  /** Mark the day finished; false if it already was (here or in another tab). */
  finish(day: string): boolean {
    this.refresh();
    const d = this.days[day];
    if (!d || d.finished) return false;
    this.write({ ...d, finished: true });
    return true;
  }

  saveResults(r: DayResults): void {
    const d = this.days[r.day];
    if (d && !d.final) this.write({ ...d, results: r.picks, settled: r.settled, final: r.final });
  }

  /** Days whose results may still change, so the page knows what to ask for. */
  unsettled(): SavedDay[] {
    return this.history().filter((d) => d.picks.length > 0 && !d.final);
  }

  /**
   * Finished game days in a row, up to the set being played (`day`, after `prevDay`). Today not
   * being finished yet doesn't break it; days without games never count against it.
   */
  streak(day: string, prevDay: string | null): number {
    let at: string | null = this.days[day]?.finished ? day : prevDay;
    let n = 0;
    while (at && this.days[at]?.finished) {
      n += 1;
      at = this.days[at].prevDay;
    }
    return n;
  }
}

export interface DayScore {
  points: number;
  /** The full value of the picks that count: void picks are left out. */
  max: number;
  settled: number;
  waiting: number;
  voids: number;
}

export function scoreOf(d: SavedDay): DayScore {
  const s: DayScore = { points: 0, max: 0, settled: 0, waiting: 0, voids: 0 };
  for (const p of d.picks) {
    const r = d.results.find((x) => x.q === p.q && x.answer === p.answer);
    if (r?.state === "void") {
      s.voids += 1;
      continue;
    }
    s.max += p.full;
    if (r?.state === "scored") {
      s.points += r.points ?? 0;
      s.settled += 1;
    } else s.waiting += 1;
  }
  return s;
}
