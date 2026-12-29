import { describe, expect, it } from "vitest";

import type { DayResults } from "./rules";
import { DailyStore, parseSaved, type SavedPick, scoreOf, STORAGE_KEY } from "./storage";

function fake(initial?: string) {
  const data = new Map<string, string>(initial === undefined ? [] : [[STORAGE_KEY, initial]]);
  return {
    data,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
}
const pick = (q: number, extra: Partial<SavedPick> = {}): SavedPick => ({
  q, kind: "most", stat: "pts", answer: 100 + q, name: `P${q}`, teamId: 1, tier: 1, full: 50, at: 1000 + q, ...extra,
});
const D = "2026-12-29";

describe("saving", () => {
  it("survives a reload", () => {
    const s = fake();
    const a = new DailyStore(s);
    a.savePick(D, "2026-12-27", pick(0));
    const other = new DailyStore(s);
    expect([a.finish(D), a.finish(D), other.finish(D)]).toEqual([true, false, false]);
    const b = new DailyStore(s);
    expect(b.day(D)).toMatchObject({ finished: true, prevDay: "2026-12-27", picks: [{ q: 0, answer: 100 }] });
    expect(b.persistent).toBe(true);
  });

  it("keeps a locked pick, except when he was ruled out", () => {
    const st = new DailyStore(fake());
    st.savePick(D, null, pick(0));
    expect(st.savePick(D, null, pick(0, { answer: 7 })).picks[0].answer).toBe(100);
    expect(st.savePick(D, null, pick(0, { answer: 7, at: 9999 }), true).picks[0].answer).toBe(7);
  });

  it("two tabs: the first pick wins, and a re-pick isn't undone by the other tab", () => {
    const s = fake();
    const a = new DailyStore(s);
    const b = new DailyStore(s);
    a.savePick(D, null, pick(0, { at: 1 }));
    b.savePick(D, null, pick(0, { answer: 7, at: 2 }));
    b.savePick(D, null, pick(1, { at: 3 }));
    a.refresh();
    expect(a.day(D)?.picks.map((p) => p.answer)).toEqual([100, 101]);
    b.savePick(D, null, pick(0, { answer: 8, at: 50 }), true);
    a.savePick(D, null, pick(2, { at: 60 }));
    expect(new DailyStore(s).day(D)?.picks.map((p) => p.answer)).toEqual([8, 101, 102]);
  });
});

describe("storage that fails", () => {
  it("plays from memory when it's missing or throws", () => {
    const broken = { getItem: () => { throw new Error("SecurityError"); }, setItem: () => { throw new Error("SecurityError"); } };
    for (const storage of [null, broken]) {
      const st = new DailyStore(storage);
      st.savePick(D, null, pick(0));
      st.savePick(D, null, pick(1));
      expect(st.persistent).toBe(false);
      expect(st.day(D)?.picks).toHaveLength(2);
    }
  });

  it("keeps going when it fills up", () => {
    const s = fake();
    const st = new DailyStore({ ...s, setItem: () => { throw new Error("QuotaExceededError"); } });
    st.savePick(D, null, pick(0));
    expect(st.persistent).toBe(false);
    expect(st.day(D)?.picks).toHaveLength(1);
  });

  it("doesn't lose this visit's picks when it's cleared, and saves them again", () => {
    const s = fake();
    const st = new DailyStore(s);
    st.savePick(D, null, pick(0));
    s.data.clear();
    st.refresh();
    st.savePick(D, null, pick(1));
    expect(new DailyStore(s).day(D)?.picks).toHaveLength(2);
  });

  it("drops damaged or foreign entries instead of trusting them", () => {
    for (const raw of ["", "{", "null", "[]", '"x"', '{"version":99,"days":{}}', '{"version":1,"days":null}']) {
      expect(parseSaved(raw)).toEqual({});
    }
    const good = { day: D, prevDay: "nonsense", picks: [pick(0), pick(0), { q: 1 }, null, pick(2, { tier: 9 as never })], finished: "yes" };
    const got = parseSaved(JSON.stringify({ version: 1, days: { [D]: good, junk: good, "2026-12-30": good } }));
    expect(Object.keys(got)).toEqual([D]);
    expect(got[D]).toMatchObject({ prevDay: null, finished: false, results: [] });
    expect(got[D].picks).toHaveLength(1);
  });
});

describe("streak", () => {
  const play = (st: DailyStore, day: string, prev: string | null, finish = true) => {
    st.savePick(day, prev, pick(0));
    if (finish) st.finish(day);
  };

  it("counts finished game days in a row and ignores days without games", () => {
    const st = new DailyStore(fake());
    play(st, "2026-12-23", "2026-12-22");
    play(st, "2026-12-25", "2026-12-23"); // no games on the 24th
    play(st, "2026-12-26", "2026-12-25");
    expect(st.streak("2026-12-26", "2026-12-25")).toBe(3);
    // A new day that isn't finished yet doesn't break it; a missed one does.
    expect(st.streak("2026-12-27", "2026-12-26")).toBe(3);
    play(st, "2026-12-27", "2026-12-26", false);
    expect(st.streak("2026-12-27", "2026-12-26")).toBe(3);
    expect(st.streak("2026-12-29", "2026-12-28")).toBe(0);
  });
});

describe("results", () => {
  it("adds up points and leaves voids out of the maximum", () => {
    const st = new DailyStore(fake());
    st.savePick(D, null, pick(0, { full: 75 }));
    st.savePick(D, null, pick(1, { full: 100 }));
    st.savePick(D, null, pick(2, { full: 25 }));
    const r: DayResults = {
      day: D, settled: false, final: false,
      picks: [
        { q: 0, answer: 100, state: "scored", points: 38, place: 2, value: 20 },
        { q: 1, answer: 101, state: "void" },
        { q: 2, answer: 102, state: "waiting" },
      ],
    };
    st.saveResults(r);
    expect(scoreOf(st.day(D)!)).toEqual({ points: 38, max: 100, settled: 1, waiting: 1, voids: 1 });
    expect(st.unsettled().map((d) => d.day)).toEqual([D]);
    st.saveResults({ ...r, settled: true, final: true });
    expect(st.unsettled()).toEqual([]);
    st.saveResults({ ...r, picks: [] }); // final results stay
    expect(st.day(D)?.results).toHaveLength(3);
  });

  it("a day of void picks has no score and no maximum", () => {
    const st = new DailyStore(fake());
    st.savePick(D, null, pick(0));
    st.saveResults({ day: D, settled: true, final: true, picks: [{ q: 0, answer: 100, state: "void", tier: 1, full: 50 }] });
    expect(scoreOf(st.day(D)!)).toEqual({ points: 0, max: 0, settled: 0, waiting: 0, voids: 1 });
  });

  it("final results stay as they are, and results for a day never played are ignored", () => {
    const st = new DailyStore(fake());
    st.savePick(D, null, pick(0));
    const result = (points: number, final: boolean): DayResults => ({
      day: D, settled: true, final, picks: [{ q: 0, answer: 100, state: "scored", points, place: 1, value: 30 }],
    });
    st.saveResults(result(50, false));
    expect(st.unsettled()).toHaveLength(1); // a correction can still come
    st.saveResults(result(25, true));
    st.saveResults(result(0, true));
    expect(scoreOf(st.day(D)!).points).toBe(25);
    expect(st.unsettled()).toEqual([]);
    st.saveResults({ ...result(50, true), day: "2026-12-01" });
    expect(st.day("2026-12-01")).toBeNull();
  });
});
