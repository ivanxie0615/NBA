import { describe, expect, it } from "vitest";

import { dayHeadline, gamesLine, list, markOf, matches, ordinal, resultLine, shareText } from "./copy";
import { COURT, MARKER, RIM, spotFor } from "./court";
import type { PickResult, Tier } from "./rules";
import type { SavedDay, SavedPick } from "./storage";

const pick = (q: number, extra: Partial<SavedPick> = {}): SavedPick => ({
  q, kind: "most", stat: "pts", answer: 100 + q, name: `Secret${q}`, teamId: 1, tier: 1, full: 50, at: q, ...extra,
});
const day = (picks: SavedPick[], results: PickResult[]): SavedDay => ({
  day: "2026-12-28", prevDay: null, picks, finished: true, results, settled: false, final: false,
});

describe("the shot chart", () => {
  const tiers: Tier[] = [0, 1, 2, 3];
  it("keeps any seven shots on the court and apart", () => {
    const all = tiers.flatMap((t) => [0, 1, 2, 3, 4, 5, 6].map((q) => ({ t, q, ...spotFor(t, q) })));
    for (const s of all) {
      expect(s.x).toBeGreaterThanOrEqual(MARKER);
      expect(s.x).toBeLessThanOrEqual(COURT.width - MARKER);
      expect(s.y).toBeLessThanOrEqual(COURT.height - MARKER);
    }
    for (const a of all) {
      for (const b of all) if (a.q !== b.q) expect(Math.hypot(a.x - b.x, a.y - b.y), `${a.t}/${a.q} and ${b.t}/${b.q}`).toBeGreaterThanOrEqual(2 * MARKER);
    }
  });

  it("puts every shot in its tier's zone", () => {
    for (let q = 0; q < 7; q++) {
      const at = (t: Tier) => spotFor(t, q);
      const from = (t: Tier) => Math.hypot(at(t).x - RIM.x, at(t).y - RIM.y);
      expect(at(0).x > 170 && at(0).x < 330 && at(0).y < 190).toBe(true);
      expect(from(1) < 237 && !(at(1).x > 170 && at(1).x < 330 && at(1).y < 190)).toBe(true);
      expect(from(2)).toBeGreaterThan(238 + MARKER);
      expect(from(3)).toBeGreaterThan(from(2) + 60);
    }
  });
});

describe("results", () => {
  it("draws a full score, a partial one, a miss and a void", () => {
    const r = (points: number): PickResult => ({ q: 0, answer: 1, state: "scored", points });
    expect([markOf(r(50), 50), markOf(r(25), 50), markOf(r(0), 50), markOf({ q: 0, answer: 1, state: "void" }, 50), markOf(undefined, 50)]).toEqual([
      "made", "part", "miss", "void", "up",
    ]);
  });

  it("says how a pick did", () => {
    const p = pick(0);
    expect(resultLine(p, undefined)).toBe("Uncommon, worth up to 50");
    expect(resultLine(p, { q: 0, answer: 1, state: "scored", value: 24, place: 3, points: 25, first: ["A", "B"] })).toBe("3rd with 24 points. A and B finished first");
    expect(resultLine({ ...p, stat: "blk" }, { q: 0, answer: 1, state: "scored", value: 0, place: null, points: 0 })).toBe("0 blocks");
    expect(resultLine({ ...p, stat: "blk" }, { q: 0, answer: 1, state: "scored", value: 1, place: 1, points: 50, first: ["A"] })).toBe("1st with 1 block");
    expect(resultLine({ ...p, kind: "winner" }, { q: 0, answer: 1, state: "scored", value: 1, place: 1, points: 50 })).toBe("Won");
  });

  it("heads the day by where it stands", () => {
    const three = [pick(0), pick(1), pick(2, { full: 25 })];
    expect(dayHeadline(day(three, [])).title).toBe("3 shots up");
    const some = day(three, [{ q: 0, answer: 100, state: "scored", points: 25 }, { q: 1, answer: 101, state: "void" }]);
    expect(dayHeadline(some)).toEqual({ title: "25 points so far", detail: "1 still to land, of 75 in all. 1 void pick doesn't count." });
    expect(dayHeadline(day([pick(0)], [{ q: 0, answer: 100, state: "void" }])).title).toBe("No shots counted");
  });
});

describe("sharing", () => {
  it("gives the score and the shots, and no names, teams or questions", () => {
    const d = day(
      [pick(0, { tier: 0, full: 25 }), pick(1), pick(2), pick(3, { tier: 3, full: 100 })],
      [
        { q: 0, answer: 100, state: "scored", points: 25, first: ["Secret0"] },
        { q: 1, answer: 101, state: "scored", points: 25, first: ["Other"] },
        { q: 2, answer: 102, state: "scored", points: 0, first: ["Other"] },
        { q: 3, answer: 103, state: "void" },
      ],
    );
    expect(shareText("Seven Shots", "Mon, Dec 28", d, "https://x.test")).toBe(
      "Seven Shots, Mon, Dec 28\n50 points of 125\n\nRim ●\nMid-range ◐ ✕\nHalf court –\n\nhttps://x.test",
    );
  });
});

describe("words", () => {
  it("finds players however their name is typed", () => {
    for (const q of ["jokic", "Jokić", "nikola jok", "den jokic", "nuggets", ""]) expect(matches(q, "Nikola Jokić", "DEN", "Nuggets"), q).toBe(true);
    expect(matches("shai gilgeous alexander", "Shai Gilgeous-Alexander")).toBe(true);
    expect(matches("shai gilgeousalexander", "Shai Gilgeous-Alexander")).toBe(true);
    expect(matches("curry", "Nikola Jokić", "DEN")).toBe(false);
  });

  it("writes lists, places and games", () => {
    expect([list([]), list(["a"]), list(["a", "b"]), list(["a", "b", "c"])]).toEqual(["", "a", "a and b", "a, b and c"]);
    expect([1, 2, 3, 4, 11, 12, 21, 22].map(ordinal)).toEqual(["1st", "2nd", "3rd", "4th", "11th", "12th", "21st", "22nd"]);
    const g = [{ id: "a", home: "Celtics", away: "Cavaliers" }];
    expect(gamesLine({ kind: "winner", gameIds: ["a"], answers: [] }, g)).toBe("Cavaliers at Celtics");
  });
});
