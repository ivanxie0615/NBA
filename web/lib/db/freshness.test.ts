import { describe, expect, it } from "vitest";

import { gamesLife } from "./freshness";

const NOW = Date.parse("2026-12-29T18:00:00Z");
const game = (status: string, tipoffUtc: string | null, gameDate = "2026-12-29") => ({ status, tipoffUtc, gameDate });
const seconds = (...games: ReturnType<typeof game>[]) => gamesLife(games, NOW).revalidate;

describe("how long games are reused", () => {
  it("a minute while one is on, whatever the others are doing", () => {
    expect(seconds(game("final", null), game("live", null), game("scheduled", "2026-12-30T03:00:00Z"))).toBe(60);
  });

  it("long enough between games for the database to sleep, but never past a tip-off", () => {
    expect(seconds(game("scheduled", "2026-12-30T00:30:00Z"))).toBe(900);
    expect(seconds(game("scheduled", "2026-12-29T18:04:00Z"))).toBe(240);
    // Its tip-off has passed and the live job hasn't marked it yet.
    expect(seconds(game("scheduled", "2026-12-29T17:59:00Z"))).toBe(60);
    expect(seconds(game("scheduled", "2027-01-05T00:30:00Z", "2027-01-04"))).toBe(3600);
  });

  it("half an hour for a fresh final, a week once nothing can change", () => {
    expect(seconds(game("final", null, "2026-12-28"))).toBe(1800);
    expect(seconds(game("final", null, "2026-11-10"))).toBe(7 * 86400);
    expect(seconds(game("postponed", null))).toBe(3600);
    expect(seconds()).toBe(3600);
  });

  it("is thrown away soon after it should have been refreshed", () => {
    for (const g of [game("live", null), game("final", null)]) {
      const l = gamesLife([g], NOW);
      expect(l.expire).toBeGreaterThan(l.revalidate);
      expect(l.expire).toBeLessThanOrEqual(l.revalidate * 2);
      expect(l.stale).toBeLessThanOrEqual(300);
    }
  });
});
