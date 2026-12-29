/** The three routes: what they accept, what they answer, and that nothing secret leaks on the way. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET as daily } from "@/app/api/daily/route";
import { POST as pick } from "@/app/api/daily/pick/route";
import { GET as results } from "@/app/api/daily/results/route";

import { getDailyDay, getStoredSet } from "./queries";
import type { StoredSet } from "./rules";

vi.mock("next/server", () => ({ connection: async () => {} }));
vi.mock("./queries", () => ({ getDailyDay: vi.fn(), getStoredSet: vi.fn() }));

const answer = (id: number, tier: 0 | 1 | 2 | 3) => ({
  id, name: `Team ${id}`, teamId: id, gameId: "a", tier, full: 25 * (tier + 1), ruledOut: false, result: null, value: null, place: null, points: null,
});
const SET: StoredSet = {
  day: "2026-12-29",
  prevDay: null,
  settled: false,
  final: false,
  games: [{ id: "a", day: "2026-12-29", tipoff: "2026-12-30T00:30:00.000Z", status: "scheduled", homeTeamId: 1, awayTeamId: 2 }],
  questions: [{ q: 0, kind: "winner", stat: null, gameIds: ["a"], settled: false, answers: [answer(1, 0), answer(2, 1)] }],
};
const post = (body: unknown) =>
  pick(new Request("http://x/api/daily/pick", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body) }));
const ask = (query: string) => results(new Request(`http://x/api/daily/results?${query}`));

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-29T20:00:00Z") });
  vi.mocked(getStoredSet).mockImplementation(async (day) => (day === SET.day ? SET : null));
});
afterEach(() => vi.useRealTimers());

describe("GET /api/daily", () => {
  it("asks for the Eastern day, not the server's: 11 PM ET is still tonight", async () => {
    vi.setSystemTime(new Date("2026-12-30T04:00:00Z"));
    vi.mocked(getDailyDay).mockResolvedValue({ state: "ready", day: SET.day });
    await daily();
    expect(getDailyDay).toHaveBeenLastCalledWith("2026-12-29");
    vi.setSystemTime(new Date("2026-12-30T05:00:00Z"));
    await daily();
    expect(getDailyDay).toHaveBeenLastCalledWith("2026-12-30");
  });

  it("sends questions without tiers, or says there are none", async () => {
    vi.mocked(getDailyDay).mockResolvedValue({ state: "ready", day: SET.day });
    const res = await daily();
    const text = await res.text();
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(JSON.parse(text).set.questions).toHaveLength(1);
    expect(text).not.toMatch(/tier|full|chance|points/);
    for (const day of [{ state: "none" }, { state: "soon", day: "2026-12-31" }] as const) {
      vi.mocked(getDailyDay).mockResolvedValue(day);
      expect(await (await daily()).json()).toEqual(day);
    }
  });
});

describe("POST /api/daily/pick", () => {
  it("reveals the picked answer only while the question is open", async () => {
    const ok = await post({ day: SET.day, q: 0, answer: 2 });
    expect([ok.status, await ok.json()]).toEqual([200, { q: 0, answer: 2, tier: 1, full: 50 }]);
    vi.setSystemTime(new Date("2026-12-30T00:30:00Z")); // tip-off, to the second
    const late = await post({ day: SET.day, q: 0, answer: 2 });
    expect([late.status, await late.json()]).toEqual([409, { error: "locked" }]);
  });

  it("answers nonsense with an error, never a crash", async () => {
    for (const bad of ["{", "null", {}, { day: "2026-02-30", q: 0, answer: 1 }, { day: SET.day, q: "0", answer: 1 }, { day: SET.day, q: 0, answer: 1.5 }]) {
      expect((await post(bad)).status).toBe(400);
    }
    expect((await post({ day: SET.day, q: 0, answer: 99 })).status).toBe(404);
    expect((await post({ day: "2026-12-30", q: 0, answer: 1 })).status).toBe(404);
  });
});

describe("GET /api/daily/results", () => {
  it("answers for a known day and refuses the rest", async () => {
    expect(await (await ask("day=2026-12-29&picks=0:2")).json()).toEqual({
      day: SET.day, settled: false, final: false, picks: [{ q: 0, answer: 2, state: "open" }],
    });
    expect((await ask("day=2026-12-30&picks=0:2")).status).toBe(404);
    expect((await ask("day=2026-12-29&picks=0")).status).toBe(400);
    expect((await ask("picks=0:2")).status).toBe(400);
  });
});
