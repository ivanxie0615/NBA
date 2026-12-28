/**
 * The daily game's rules on the server: when a question locks, what the page may know, and how a
 * pick is revealed and settled. Pure functions over one day's stored set (`StoredSet`), which holds
 * every answer's tier. Only `publicSet`, `reveal` and `results` decide what leaves the server:
 * nothing about an unpicked answer's tier or chance does.
 *
 * The pipeline (ml/src/tipoff/daily_game) writes the set and its results; this only reads them.
 */

export const TIERS = ["Common", "Uncommon", "Rare", "Legendary"] as const;
export type Tier = 0 | 1 | 2 | 3;
export type Kind = "winner" | "most" | "fewest";
export type Stat = "pts" | "reb" | "ast" | "blk" | "stl" | "fg3m";

export interface StoredGame {
  id: string;
  /** The day it's on now: a game moved off the set's day counts as postponed. */
  day: string;
  tipoff: string | null; // ISO, UTC
  status: "scheduled" | "live" | "final" | "postponed";
  homeTeamId: number;
  awayTeamId: number;
}

export interface StoredAnswer {
  id: number; // player id, or team id for "winner"
  name: string;
  teamId: number;
  gameId: string;
  tier: Tier;
  full: number;
  ruledOut: boolean;
  result: "scored" | "void" | null;
  value: number | null;
  place: number | null;
  points: number | null;
}

export interface StoredQuestion {
  q: number;
  kind: Kind;
  stat: Stat | null;
  gameIds: string[];
  settled: boolean;
  answers: StoredAnswer[];
}

export interface StoredSet {
  day: string;
  /** The game day before this one, for the streak. */
  prevDay: string | null;
  /** Every question has a result. */
  settled: boolean;
  /** Results can't change any more (the next morning's check is done). */
  final: boolean;
  games: StoredGame[];
  questions: StoredQuestion[];
}

/** open: can be picked. locked: its first game has started. off: none of its games is being played. */
export type QuestionState = "open" | "locked" | "off";

export interface PublicAnswer {
  id: number;
  name: string;
  teamId: number;
  gameId: string;
  /** Ruled out, or his game is off: he can't be picked. */
  out: boolean;
}

export interface PublicQuestion {
  q: number;
  kind: Kind;
  stat: Stat | null;
  state: QuestionState;
  lockAt: string | null;
  gameIds: string[];
  answers: PublicAnswer[];
}

/** A game with its teams' nicknames filled in, for sentences. */
export interface PublicGameNames {
  id: string;
  home: string;
  away: string;
}

export interface PublicSet {
  day: string;
  prevDay: string | null;
  settled: boolean;
  games: StoredGame[];
  questions: PublicQuestion[];
}

const isOff = (g: StoredGame | undefined, day: string) => !g || g.status === "postponed" || g.day !== day;

function gamesOn(set: StoredSet, question: StoredQuestion): StoredGame[] {
  const byId = new Map(set.games.map((g) => [g.id, g]));
  return question.gameIds.map((id) => byId.get(id)).filter((g): g is StoredGame => !isOff(g, set.day));
}

/** The tip-off of the question's earliest game that's still on (the pipeline has the same rule). */
export function lockAt(set: StoredSet, question: StoredQuestion): string | null {
  const tips = gamesOn(set, question)
    .map((g) => g.tipoff)
    .filter((t): t is string => t !== null)
    .sort((a, b) => Date.parse(a) - Date.parse(b));
  return tips[0] ?? null;
}

export function questionState(set: StoredSet, question: StoredQuestion, now: number): QuestionState {
  const on = gamesOn(set, question);
  if (!on.length) return "off";
  const lock = lockAt(set, question);
  // A game that's under way locks it whatever the clock says; so does a game with no time.
  if (!lock || Date.parse(lock) <= now || on.some((g) => g.status !== "scheduled")) return "locked";
  return "open";
}

function isOut(set: StoredSet, a: StoredAnswer): boolean {
  return a.ruledOut || isOff(set.games.find((g) => g.id === a.gameId), set.day);
}

/** What the page gets. Answers are in name order, so the order says nothing about their chances. */
export function publicSet(set: StoredSet, now: number): PublicSet {
  return {
    day: set.day,
    prevDay: set.prevDay,
    settled: set.settled,
    games: set.games,
    questions: set.questions.map((question) => ({
      q: question.q,
      kind: question.kind,
      stat: question.stat,
      state: questionState(set, question, now),
      lockAt: lockAt(set, question),
      gameIds: question.gameIds,
      answers: question.answers
        .map((a) => ({ id: a.id, name: a.name, teamId: a.teamId, gameId: a.gameId, out: isOut(set, a) }))
        .sort((a, b) => a.name.localeCompare(b.name, "en") || a.id - b.id),
    })),
  };
}

export interface Reveal {
  q: number;
  answer: number;
  tier: Tier;
  full: number;
}
export type PickError = "unknown" | "locked" | "off" | "out";

/** Lock a pick and reveal its tier, if the question is still open and the answer available. */
export function reveal(set: StoredSet, q: number, answer: number, now: number): Reveal | { error: PickError } {
  const question = set.questions.find((x) => x.q === q);
  const a = question?.answers.find((x) => x.id === answer);
  if (!question || !a) return { error: "unknown" };
  const state = questionState(set, question, now);
  if (state !== "open") return { error: state };
  if (isOut(set, a)) return { error: "out" };
  return { q, answer, tier: a.tier, full: a.full };
}

export interface PickResult {
  q: number;
  answer: number;
  /**
   * repick: his question is open but he's out, so the visitor picks again. waiting: no result yet.
   * void: he didn't play or his game was postponed; the pick counts for nothing, maximum included.
   */
  state: "open" | "repick" | "waiting" | "scored" | "void";
  tier?: Tier;
  full?: number;
  value?: number;
  place?: number | null;
  points?: number;
  /** Who finished first, once the question is settled. */
  first?: string[];
}

export interface DayResults {
  day: string;
  settled: boolean;
  final: boolean;
  picks: PickResult[];
}

/** How the visitor's picks are doing. An open question's result never includes a tier. */
export function results(set: StoredSet, picks: { q: number; answer: number }[], now: number): DayResults {
  const out: PickResult[] = [];
  for (const { q, answer } of picks) {
    const question = set.questions.find((x) => x.q === q);
    const a = question?.answers.find((x) => x.id === answer);
    if (!question || !a) continue;
    const state = questionState(set, question, now);
    if (question.settled && a.result) {
      const first = question.answers.filter((x) => x.place === 1).map((x) => x.name).sort();
      out.push(
        a.result === "void"
          ? { q, answer, state: "void", tier: a.tier, full: a.full, first }
          : { q, answer, state: "scored", tier: a.tier, full: a.full, value: a.value ?? 0, place: a.place, points: a.points ?? 0, first },
      );
    } else if (state === "open") {
      out.push({ q, answer, state: isOut(set, a) ? "repick" : "open" });
    } else if (state === "off") {
      out.push({ q, answer, state: "void", tier: a.tier, full: a.full });
    } else {
      out.push({ q, answer, state: "waiting", tier: a.tier, full: a.full });
    }
  }
  return { day: set.day, settled: set.settled, final: set.final, picks: out };
}

const PICKS = /^\d:\d{1,10}(,\d:\d{1,10}){0,6}$/;

/** "0:1610612738,1:203999" -> picks, one per question; null if it isn't that. */
export function parsePicks(raw: string | null): { q: number; answer: number }[] | null {
  if (!raw || !PICKS.test(raw)) return null;
  const picks = raw.split(",").map((p) => {
    const [q, answer] = p.split(":").map(Number);
    return { q, answer };
  });
  return new Set(picks.map((p) => p.q)).size === picks.length ? picks : null;
}
