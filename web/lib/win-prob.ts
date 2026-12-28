/**
 * Live win probability (Phase 20): types and the chart's arithmetic. The rows are written by the
 * game-night job (`tipoff live`) and the chart backfill; the site only reads them.
 */

/** [elapsed seconds, home win chance, home score, away score] */
export type WinProbPoint = [number, number, number, number];

export type WinProbability = {
  gameId: string;
  period: number;
  /** Seconds left in the period. */
  clock: number;
  homeScore: number;
  awayScore: number;
  homeWinProb: number;
  pregameProb: number;
  isFinal: boolean;
  points: WinProbPoint[];
  updatedAt: string;
  source: "live" | "backfill";
};

/** The latest chance for a game card. */
export type LiveChance = Pick<
  WinProbability,
  "gameId" | "period" | "clock" | "homeScore" | "awayScore" | "homeWinProb" | "isFinal"
>;

export const REGULATION = 2880;
const QUARTER = 720;
const OVERTIME = 300;
/** How often a page asks for new numbers while a game is on. */
export const POLL_MS = 30_000;

/** Seconds played at the start of a period (1-based; 5+ is overtime). */
export function periodStart(period: number): number {
  return Math.min(period - 1, 4) * QUARTER + Math.max(period - 5, 0) * OVERTIME;
}

/** Length of the game so far, at least regulation: overtime widens the chart. */
export function gameLength(points: WinProbPoint[], period = 4): number {
  const last = points.length ? points[points.length - 1][0] : 0;
  const periods = Math.max(period, 4);
  return Math.max(REGULATION, last, periodStart(periods) + (periods > 4 ? OVERTIME : 0));
}

export function periodName(period: number): string {
  if (period <= 4) return `Q${period}`;
  return period === 5 ? "OT" : `${period - 4}OT`;
}

function mmss(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** "Q3 4:12", "OT 0:48", "End of Q2", "Final". */
export function clockLabel(w: Pick<WinProbability, "period" | "clock" | "isFinal">): string {
  if (w.isFinal) return w.period > 4 ? `Final/${periodName(w.period)}` : "Final";
  if (w.clock <= 0) return `End of ${periodName(w.period)}`;
  return `${periodName(w.period)} ${mmss(w.clock)}`;
}

/** The moment `elapsed` seconds in, as "Q3 4:12" (the clock left in that period), or "Tip-off". */
export function momentLabel(elapsed: number): string {
  if (elapsed <= 0) return "Tip-off";
  let period = 1;
  while (period < 20 && elapsed > periodStart(period + 1)) period += 1;
  const length = period <= 4 ? QUARTER : OVERTIME;
  return `${periodName(period)} ${mmss(periodStart(period) + length - elapsed)}`;
}

/** Period boundaries for the chart's grid: [{at, label}], label centered in each period. */
export function periodMarks(length: number): { start: number; end: number; label: string }[] {
  const marks = [];
  for (let p = 1; periodStart(p) < length; p += 1) {
    const start = periodStart(p);
    marks.push({ start, end: Math.min(start + (p <= 4 ? QUARTER : OVERTIME), length), label: periodName(p) });
  }
  return marks;
}

/** The winner's lowest chance during a finished game, and when (null if they always led). */
export function winnersLow(w: WinProbability): { side: "home" | "away"; prob: number; elapsed: number } | null {
  if (!w.isFinal || w.points.length < 2) return null;
  const homeWon = w.homeScore > w.awayScore;
  let low = { prob: 1, elapsed: 0 };
  for (const [t, p] of w.points.slice(0, -1)) {
    const mine = homeWon ? p : 1 - p;
    if (mine < low.prob) low = { prob: mine, elapsed: t };
  }
  return low.prob < 0.5 ? { side: homeWon ? "home" : "away", ...low } : null;
}

/** How many times the favorite changed (the chance crossing 50%). */
export function leadSwings(points: WinProbPoint[]): number {
  let swings = 0;
  let side = 0;
  for (const [, p] of points) {
    const now = p > 0.5 ? 1 : p < 0.5 ? -1 : 0;
    if (now !== 0 && side !== 0 && now !== side) swings += 1;
    if (now !== 0) side = now;
  }
  return swings;
}

/** SVG path for the chart: x over `length` seconds into `width`, home 100% at the top. */
export function chartPath(points: WinProbPoint[], length: number, width: number, height: number): string {
  return points
    .map(([t, p], i) => {
      const x = (t / length) * width;
      const y = (1 - p) * height;
      return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join("");
}

/** How the live chance did over a season's finished games, at fixed moments (`/performance`). */
export type LiveGrades = {
  season: string;
  n: number;
  /** In order: tip-off (the pregame pick), then later moments. `right`: share where the team at 50%+ won. */
  moments: { label: string; n: number; right: number; logLoss: number }[];
};

/** The moments graded, in seconds of play (0 is the pregame pick). */
export const GRADED_MOMENTS: [number, string][] = [
  [0, "Tip-off"],
  [720, "After Q1"],
  [1440, "Halftime"],
  [2160, "After Q3"],
  [2520, "6 minutes left"],
  [2760, "2 minutes left"],
];
