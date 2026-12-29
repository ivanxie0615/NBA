import { describe, expect, it } from "vitest";

import { daySeconds, pollMs, setSeconds } from "./life";
import { publicSet, type StoredSet } from "./rules";
import type { SavedDay } from "./storage";

const at = (t: string) => Date.parse(t);
const NOON = at("2026-12-29T17:00:00Z");
const MIN = 60_000;

function makeSet(): StoredSet {
  const game = (id: string, tipoff: string) => ({ id, day: "2026-12-29", tipoff, status: "scheduled" as const, homeTeamId: 1, awayTeamId: 2 });
  const answer = (id: number, gameId: string) => ({
    id, name: `P${id}`, teamId: 1, gameId, tier: 0 as const, full: 25, ruledOut: false, result: null, value: null, place: null, points: null,
  });
  return {
    day: "2026-12-29", prevDay: null, settled: false, final: false,
    games: [game("a", "2026-12-30T00:00:00Z"), game("b", "2026-12-30T03:00:00Z")],
    questions: [
      { q: 0, kind: "winner", stat: null, gameIds: ["a"], settled: false, answers: [answer(1, "a")] },
      { q: 1, kind: "winner", stat: null, gameIds: ["b"], settled: false, answers: [answer(2, "b")] },
    ],
  };
}
const saved = (state?: "scored"): SavedDay => ({
  day: "2026-12-29", prevDay: null, finished: false, settled: false, final: false,
  picks: [{ q: 0, kind: "winner", stat: null, answer: 1, name: "P1", teamId: 1, tier: 0, full: 25, at: 1 }],
  results: state ? [{ q: 0, answer: 1, state, points: 25 }] : [],
});
const poll = (s: StoredSet, d: SavedDay | null, now: number) => pollMs(publicSet(s, now), d, now);

describe("how long the day's set is reused", () => {
  it("lets the database sleep by day, and is quick near a lock and during the games", () => {
    const s = makeSet();
    expect(setSeconds(s, NOON)).toBe(15 * 60);
    expect(setSeconds(s, at("2026-12-29T23:30:00Z"))).toBe(180);
    expect(setSeconds(s, at("2026-12-29T23:59:00Z"))).toBe(60);
    expect(setSeconds(s, at("2026-12-30T01:00:00Z"))).toBe(60);
  });

  it("slows down again once there's a result, and when settling is stuck", () => {
    const s = makeSet();
    expect(setSeconds(s, at("2026-12-30T15:00:00Z"))).toBe(15 * 60);
    expect(setSeconds({ ...s, settled: true }, NOON)).toBe(30 * 60);
    expect(setSeconds({ ...s, settled: true, final: true }, NOON)).toBe(7 * 86400);
    s.games.forEach((g) => (g.status = "scheduled"));
    s.games.forEach((g) => (g.day = "2027-02-01")); // all postponed
    expect(setSeconds(s, NOON)).toBe(30 * 60);
  });

  it("looks for questions that aren't out yet every 10 minutes", () => {
    expect(daySeconds({ state: "soon", day: "2026-12-29" })).toBe(600);
    expect(daySeconds({ state: "ready", day: "2026-12-29" })).toBe(3600);
    expect(daySeconds({ state: "none" })).toBe(3600);
  });
});

describe("how often an open page asks", () => {
  it("rarely before the games, every minute while its own picks are being played", () => {
    const s = makeSet();
    const playing = at("2026-12-30T01:00:00Z");
    expect(poll(s, saved(), NOON)).toBe(15 * MIN);
    expect(poll(s, saved(), playing)).toBe(MIN);
    // Nothing of theirs is on: only the next lock matters.
    expect(poll(s, null, playing)).toBe(15 * MIN);
    expect(poll(s, saved("scored"), playing)).toBe(15 * MIN);
  });

  it("hardly at all when the day is over or there's nothing to play", () => {
    expect(poll({ ...makeSet(), settled: true }, saved("scored"), NOON)).toBe(60 * MIN);
    expect(pollMs(null, null, NOON)).toBe(15 * MIN);
  });
});
