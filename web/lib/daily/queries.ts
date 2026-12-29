import { sql } from "drizzle-orm";
import { cacheLife } from "next/cache";

import type { Db } from "@/lib/db/client";

import { dailyLife, daySeconds, setSeconds } from "./life";
import type { StoredAnswer, StoredGame, StoredQuestion, StoredSet, Tier } from "./rules";

function rows<T>(result: unknown): T[] {
  return (Array.isArray(result) ? result : (result as { rows: T[] }).rows) as T[];
}
const iso = (v: unknown) => (v ? new Date(v as string).toISOString() : null);
const num = (v: unknown) => (v === null || v === undefined ? null : Number(v));

/** Which day to play: `ready` has questions; `soon` has games but no questions yet. */
export type DailyDay = { state: "ready"; day: string } | { state: "soon"; day: string } | { state: "none" };

/**
 * Today's set if it's out; else today, if a game is still to start (its questions are on their
 * way); else the next day's. `now` only decides whether today still has a game to come.
 */
export async function fetchDailyDay(db: Db, today: string, now: Date): Promise<DailyDay> {
  const result = await db.execute(sql`
    select g.game_date::text as day, bool_or(s.game_day is not null) as ready
    from games g left join daily_sets s on s.game_day = g.game_date
    where g.game_date >= ${today} and g.season_type in ('regular', 'playin', 'playoffs')
    group by g.game_date
    having bool_or(s.game_day is not null)
        or bool_or(g.status = 'scheduled' and (g.tipoff_utc is null or g.tipoff_utc > ${now.toISOString()}::timestamptz))
    order by g.game_date limit 1`);
  const row = rows<{ day: string; ready: boolean }>(result)[0];
  return row ? { state: row.ready ? "ready" : "soon", day: row.day } : { state: "none" };
}

/** One day's set with every tier and result. Server only: `rules.ts` decides what a page may see. */
export async function fetchStoredSet(db: Db, day: string): Promise<StoredSet | null> {
  const head = rows<{ settled: boolean; final: boolean; prev: string | null }>(
    await db.execute(sql`
      select settled_at is not null as settled, final_at is not null as final,
             (select max(p.game_day)::text from daily_sets p where p.game_day < s.game_day) as prev
      from daily_sets s where s.game_day = ${day}`),
  )[0];
  if (!head) return null;
  const [q, o, g] = await Promise.all([
    db.execute(sql`select q, kind, stat, game_ids, settled_at is not null as settled
                   from daily_questions where game_day = ${day} order by q`),
    db.execute(sql`select q, answer_id, name, team_id, game_id, tier, full_points,
                          ruled_out_at is not null as ruled_out, result, value, place, points
                   from daily_options where game_day = ${day} order by q, answer_id`),
    db.execute(sql`select game_id, game_date::text as day, tipoff_utc, status, home_team_id, away_team_id
                   from games where game_id in (select unnest(game_ids) from daily_questions where game_day = ${day})
                   order by tipoff_utc, game_id`),
  ]);
  type Row = Record<string, unknown>;
  const answers = new Map<number, StoredAnswer[]>();
  for (const r of rows<Row>(o)) {
    const list = answers.get(Number(r.q)) ?? [];
    list.push({
      id: Number(r.answer_id),
      name: String(r.name),
      teamId: Number(r.team_id),
      gameId: String(r.game_id),
      tier: Number(r.tier) as Tier,
      full: Number(r.full_points),
      ruledOut: Boolean(r.ruled_out),
      result: (r.result as StoredAnswer["result"]) ?? null,
      value: num(r.value),
      place: num(r.place),
      points: num(r.points),
    });
    answers.set(Number(r.q), list);
  }
  return {
    day,
    prevDay: head.prev,
    settled: Boolean(head.settled),
    final: Boolean(head.final),
    games: rows<Row>(g).map((r) => ({
      id: String(r.game_id),
      day: String(r.day),
      tipoff: iso(r.tipoff_utc),
      status: r.status as StoredGame["status"],
      homeTeamId: Number(r.home_team_id),
      awayTeamId: Number(r.away_team_id),
    })),
    questions: rows<Row>(q).map((r) => ({
      q: Number(r.q),
      kind: r.kind as StoredQuestion["kind"],
      stat: (r.stat as StoredQuestion["stat"]) ?? null,
      gameIds: r.game_ids as string[],
      settled: Boolean(r.settled),
      answers: answers.get(Number(r.q)) ?? [],
    })),
  };
}

// Shared by every visitor and server instance, for as long as nothing can have happened (life.ts).
// Lock times are in the cached set and compared with the clock on each request, so a lock is never
// late.

export async function getStoredSet(day: string): Promise<StoredSet | null> {
  "use cache: remote";
  const { getDb } = await import("@/lib/db/client");
  const set = await fetchStoredSet(getDb(), day);
  cacheLife(dailyLife(set ? setSeconds(set, Date.now()) : 600));
  return set;
}

export async function getDailyDay(today: string): Promise<DailyDay> {
  "use cache: remote";
  const { getDb } = await import("@/lib/db/client");
  const day = await fetchDailyDay(getDb(), today, new Date());
  cacheLife(dailyLife(daySeconds(day)));
  return day;
}
