import { describe, expect, it } from "vitest";

import { lockAt, parsePicks, publicSet, questionState, results, reveal, type StoredAnswer, type StoredSet } from "./rules";

const DAY = "2026-12-29";
const EARLY = Date.parse("2026-12-29T15:00:00Z");
const at = (iso: string) => Date.parse(iso);

function answer(id: number, name: string, gameId: string, extra: Partial<StoredAnswer> = {}): StoredAnswer {
  return { id, name, teamId: 1, gameId, tier: 1, full: 50, ruledOut: false, result: null, value: null, place: null, points: null, ...extra };
}

function makeSet(): StoredSet {
  const game = (id: string, tipoff: string) => ({ id, day: DAY, tipoff, status: "scheduled" as const, homeTeamId: 1, awayTeamId: 2 });
  return {
    day: DAY,
    prevDay: "2026-12-27",
    settled: false,
    final: false,
    games: [game("a", "2026-12-30T00:00:00.000Z"), game("b", "2026-12-30T00:30:00.000Z")],
    questions: [
      { q: 0, kind: "winner", stat: null, gameIds: ["a"], settled: false, answers: [answer(1, "Celtics", "a", { tier: 0, full: 25 }), answer(2, "Knicks", "a")] },
      {
        q: 1, kind: "most", stat: "pts", gameIds: ["a", "b"], settled: false,
        answers: [answer(10, "Zed", "a", { tier: 0, full: 25 }), answer(11, "Abe", "b", { tier: 3, full: 100 }), answer(12, "Moe", "b", { tier: 2, full: 75 })],
      },
    ],
  };
}

describe("locks", () => {
  it("locks at the tip-off of the question's earliest game", () => {
    const s = makeSet();
    expect(lockAt(s, s.questions[1])).toBe("2026-12-30T00:00:00.000Z");
    expect(questionState(s, s.questions[1], at("2026-12-29T23:59:59Z"))).toBe("open");
    expect(questionState(s, s.questions[1], at("2026-12-30T00:00:00Z"))).toBe("locked");
  });

  it("compares moments, not clock text, whatever the zone or DST offset", () => {
    const s = makeSet();
    s.games[0].tipoff = "2026-12-29T19:15:00-05:00"; // 00:15Z, later than b at 00:10Z
    s.games[1].tipoff = "2026-12-30T00:10:00Z";
    expect(lockAt(s, s.questions[1])).toBe("2026-12-30T00:10:00Z");
  });

  it("locks when a game is under way early, and when its time is unknown", () => {
    const s = makeSet();
    s.games[1].status = "live";
    expect(questionState(s, s.questions[1], EARLY)).toBe("locked");
    expect(questionState(s, s.questions[0], EARLY)).toBe("open");
    s.games[0].tipoff = null;
    expect(questionState(s, s.questions[0], EARLY)).toBe("locked");
  });

  it("follows a postponement: the lock moves to the next game, or the question is off", () => {
    const s = makeSet();
    s.games[0].status = "postponed";
    expect(lockAt(s, s.questions[1])).toBe("2026-12-30T00:30:00.000Z");
    expect(questionState(s, s.questions[0], EARLY)).toBe("off");
    s.games[1].day = "2027-02-01"; // moved
    expect(questionState(s, s.questions[1], EARLY)).toBe("off");
  });
});

describe("what the page may know", () => {
  it("never carries a tier, a score or a chance, and lists answers by name", () => {
    const s = makeSet();
    const p = publicSet(s, EARLY);
    const text = JSON.stringify(p);
    for (const secret of ["tier", "full", "chance", "points", "place", "ruledOut"]) expect(text).not.toContain(`"${secret}"`);
    expect(p.questions[1].answers.map((a) => a.name)).toEqual(["Abe", "Moe", "Zed"]);
  });

  it("shows who can't be picked: ruled out, or his game is off", () => {
    const s = makeSet();
    s.questions[1].answers[0].ruledOut = true;
    s.games[1].status = "postponed";
    expect(publicSet(s, EARLY).questions[1].answers.map((a) => a.out)).toEqual([true, true, true]);
  });
});

describe("reveal", () => {
  it("gives only the picked answer's tier", () => {
    expect(reveal(makeSet(), 1, 11, EARLY)).toEqual({ q: 1, answer: 11, tier: 3, full: 100 });
  });

  it("refuses late, unknown and ruled-out picks without giving the tier away", () => {
    const s = makeSet();
    expect(reveal(s, 1, 11, at("2026-12-30T00:00:01Z"))).toEqual({ error: "locked" });
    expect(reveal(s, 1, 99, EARLY)).toEqual({ error: "unknown" });
    expect(reveal(s, 6, 11, EARLY)).toEqual({ error: "unknown" });
    s.questions[1].answers[1].ruledOut = true;
    expect(reveal(s, 1, 11, EARLY)).toEqual({ error: "out" });
    s.games[0].status = "postponed";
    expect(reveal(s, 0, 1, EARLY)).toEqual({ error: "off" });
  });
});

describe("results", () => {
  const picks = [{ q: 0, answer: 2 }, { q: 1, answer: 10 }];

  it("says nothing about tiers while a question is open", () => {
    expect(results(makeSet(), picks, EARLY).picks).toEqual([
      { q: 0, answer: 2, state: "open" },
      { q: 1, answer: 10, state: "open" },
    ]);
  });

  it("asks for a new pick if he's ruled out before the lock, not after", () => {
    const s = makeSet();
    s.questions[1].answers[0].ruledOut = true;
    expect(results(s, picks, EARLY).picks[1].state).toBe("repick");
    expect(results(s, picks, at("2026-12-30T01:00:00Z")).picks[1].state).toBe("waiting");
  });

  it("gives the settled result and who came first, ties included", () => {
    const s = makeSet();
    s.questions[1].settled = true;
    const [zed, abe, moe] = s.questions[1].answers;
    Object.assign(zed, { result: "scored", value: 30, place: 1, points: 25 });
    Object.assign(moe, { result: "scored", value: 30, place: 1, points: 75 });
    Object.assign(abe, { result: "void" });
    const late = at("2026-12-30T04:00:00Z");
    expect(results(s, picks, late).picks[1]).toEqual({
      q: 1, answer: 10, state: "scored", tier: 0, full: 25, value: 30, place: 1, points: 25, first: ["Moe", "Zed"],
    });
    expect(results(s, [{ q: 1, answer: 11 }], late).picks[0].state).toBe("void");
  });

  it("voids a pick at once when its question is off, and skips picks it doesn't know", () => {
    const s = makeSet();
    s.games[0].status = "postponed";
    expect(results(s, [{ q: 0, answer: 1 }, { q: 0, answer: 77 }], EARLY).picks).toEqual([
      { q: 0, answer: 1, state: "void", tier: 0, full: 25 },
    ]);
  });
});

it("parses the picks parameter strictly", () => {
  expect(parsePicks("0:1610612738,6:203999")).toEqual([{ q: 0, answer: 1610612738 }, { q: 6, answer: 203999 }]);
  for (const bad of [null, "", "0", "0:", "a:1", "0:1,", "0:1,0:2", "0:1;drop", "10:1", "0:12345678901"]) {
    expect(parsePicks(bad)).toBeNull();
  }
});
