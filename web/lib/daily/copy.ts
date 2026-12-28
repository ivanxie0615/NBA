/** The game's words: questions, results and the text that gets shared. Pure, so it's all tested. */
import type { Kind, PickResult, PublicGameNames, PublicQuestion, Stat, Tier } from "./rules";
import { TIERS } from "./rules";
import { type SavedDay, type SavedPick, scoreOf } from "./storage";

const STAT: Record<Stat, { one: string; many: string; most: string }> = {
  pts: { one: "point", many: "points", most: "Who scores the most points?" },
  reb: { one: "rebound", many: "rebounds", most: "Who grabs the most rebounds?" },
  ast: { one: "assist", many: "assists", most: "Who has the most assists?" },
  blk: { one: "block", many: "blocks", most: "Who blocks the most shots?" },
  stl: { one: "steal", many: "steals", most: "Who gets the most steals?" },
  fg3m: { one: "three", many: "threes", most: "Who makes the most threes?" },
};

export function questionTitle(kind: Kind, stat: Stat | null): string {
  if (kind === "winner") return "Who wins?";
  if (kind === "fewest") return `Who scores the fewest ${STAT[stat ?? "pts"].many}?`;
  return STAT[stat ?? "pts"].most;
}

/** "a", "a and b", "a, b and c" */
export function list(items: string[]): string {
  if (items.length < 2) return items[0] ?? "";
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

export function howItScores(kind: Kind): string {
  if (kind === "winner") return "All or nothing: a win gets full points.";
  if (kind === "fewest") return "The lowest gets full points, the second lowest half.";
  return "1st gets full points, 2nd and 3rd half, 4th and 5th a quarter.";
}

export function gamesLine(question: Pick<PublicQuestion, "kind" | "gameIds" | "answers">, games: PublicGameNames[]): string {
  const names = list(
    question.gameIds.map((id) => games.find((g) => g.id === id)).filter((g) => g !== undefined).map((g) => `${g.away} at ${g.home}`),
  );
  if (question.kind === "winner") return names;
  if (question.kind === "fewest") return `Of these ${question.answers.length} players. Playing in ${names}.`;
  return `Of the players listed, in ${names}.`;
}

export const TIER_FROM: Record<Tier, string> = {
  0: "at the rim",
  1: "from mid-range",
  2: "from three",
  3: "from near half court",
};

export function ordinal(n: number): string {
  const tail = n % 100;
  if (tail >= 11 && tail <= 13) return `${n}th`;
  return `${n}${["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
}

export const points = (n: number) => `${n} ${n === 1 ? "point" : "points"}`;

/** How a shot is drawn: up = no result yet, made = full score, part = partial, miss, void. */
export type Mark = "up" | "made" | "part" | "miss" | "void";

export function markOf(r: PickResult | undefined, full: number): Mark {
  if (r?.state === "void") return "void";
  if (r?.state !== "scored") return "up";
  const got = r.points ?? 0;
  return got >= full ? "made" : got > 0 ? "part" : "miss";
}

export const MARK_WORD: Record<Mark, string> = {
  up: "Waiting",
  made: "Full score",
  part: "Partial score",
  miss: "Miss",
  void: "Void",
};

export function resultOf(d: SavedDay, p: SavedPick): PickResult | undefined {
  return d.results.find((r) => r.q === p.q && r.answer === p.answer);
}

/** One line on how a pick did. */
export function resultLine(p: Pick<SavedPick, "kind" | "stat" | "full" | "tier">, r: PickResult | undefined): string {
  if (!r || r.state === "open" || r.state === "waiting") return `${TIERS[p.tier]}, worth ${p.kind === "winner" ? "" : "up to "}${p.full}`;
  if (r.state === "repick") return "Ruled out before the game. Pick someone else.";
  if (r.state === "void") {
    return p.kind === "winner" ? "Void: the game was postponed. It doesn't count." : "Void: he didn't play. It doesn't count.";
  }
  if (p.kind === "winner") return r.points ? "Won" : "Lost";
  const value = r.value ?? 0;
  const s = STAT[p.stat ?? "pts"];
  const amount = `${value} ${value === 1 ? s.one : s.many}`;
  const place = r.place ? `${ordinal(r.place)} with ${amount}` : amount;
  const first = r.first ?? [];
  const who = first.length > 3 ? `${first.length} players tied for` : `${list(first)} finished`;
  const others = r.place !== 1 && first.length ? `. ${who} first` : "";
  return `${place}${others}`;
}

export interface Headline {
  title: string;
  detail: string;
}

export function dayHeadline(d: SavedDay): Headline {
  const s = scoreOf(d);
  const voids = s.voids ? ` ${s.voids} void ${s.voids === 1 ? "pick doesn't" : "picks don't"} count.` : "";
  if (s.settled === 0 && s.waiting > 0) {
    return {
      title: `${d.picks.length} ${d.picks.length === 1 ? "shot" : "shots"} up`,
      detail: `Worth up to ${points(s.max)}. Results come in as each game ends.${voids}`,
    };
  }
  if (s.waiting > 0) {
    return { title: `${points(s.points)} so far`, detail: `${s.waiting} still to land, of ${s.max} in all.${voids}` };
  }
  if (s.settled === 0) return { title: "No shots counted", detail: "Every pick was void, so this day has no score." };
  return { title: points(s.points), detail: `Of a possible ${s.max} with these picks.${voids}` };
}

const SHARE: Record<Mark, string> = { made: "●", part: "◐", miss: "✕", up: "○", void: "–" };
const SHARE_ROWS: [Tier, string][] = [
  [0, "Rim"],
  [1, "Mid-range"],
  [2, "Three"],
  [3, "Half court"],
];

/** Spoiler-free: the score and how each shot did by distance. No players, teams or questions. */
export function shareText(game: string, date: string, d: SavedDay, url: string): string {
  const s = scoreOf(d);
  const rows = SHARE_ROWS.map(([tier, name]) => {
    const shots = d.picks.filter((p) => p.tier === tier).map((p) => SHARE[markOf(resultOf(d, p), p.full)]);
    return shots.length ? `${name} ${shots.join(" ")}` : null;
  }).filter((r) => r !== null);
  return [`${game}, ${date}`, `${points(s.points)}${s.waiting ? " so far" : ` of ${s.max}`}`, "", ...rows, "", url].join("\n");
}

const strip = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/['’.-]/g, "").toLowerCase();

/** Search as people type: any word order, no accents or punctuation ("jokic", "dončić", "cj den"). */
export function matches(query: string, ...fields: string[]): boolean {
  const text = strip(fields.join(" "));
  return strip(query).split(/\s+/).every((w) => text.includes(w));
}
