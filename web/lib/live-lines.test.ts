import { describe, expect, it } from "vitest";

import { foulNote, liveByPlayer, liveLine, type LivePlayerLines, type LivePlayerRow } from "./live-lines";
import type { PlayerLine } from "./players";

const row = (over: Partial<LivePlayerRow> = {}): LivePlayerRow => ({
  playerId: 1,
  teamId: 10,
  minutes: 18.5,
  pf: 2,
  onFloor: true,
  pts: 12,
  reb: 4,
  ast: 3,
  projPts: 24.2,
  projPtsLo: 18,
  projPtsHi: 30,
  projReb: 7.1,
  projRebLo: 5,
  projRebHi: 10,
  projAst: 5.4,
  projAstLo: 4,
  projAstHi: 8,
  ...over,
});

const line = (playerId: number) => ({ playerId }) as PlayerLine;

describe("live player lines", () => {
  it("maps rows to the table's shape, for the projected players only", () => {
    const data: LivePlayerLines = {
      gameId: "0022600001",
      period: 3,
      clock: 300,
      isFinal: false,
      updatedAt: "2026-12-15T02:00:00Z",
      players: [row(), row({ playerId: 2 })],
    };
    const m = liveByPlayer(data, [line(1)]);
    expect([...m.keys()]).toEqual([1]);
    const l = m.get(1)!;
    expect(l.now).toEqual({ pts: 12, reb: 4, ast: 3 });
    expect(l.proj.pts).toBe(24.2);
    expect(l.range.reb).toEqual([5, 10]);
    expect(liveByPlayer(null, [line(1)]).size).toBe(0);
  });

  it("marks a late scratch, and treats older rows as playing", () => {
    expect(liveLine(row({ out: true })).out).toBe(true);
    expect(liveLine(row()).out).toBe(false);
  });

  it("flags foul trouble", () => {
    expect(foulNote(4)).toBeNull();
    expect(foulNote(5)).toBe("5 fouls");
    expect(foulNote(6)).toBe("Fouled out");
  });
});
