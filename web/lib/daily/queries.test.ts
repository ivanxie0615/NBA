/** The daily set read from real Postgres (own database, so it can run beside lib/db/queries.test.ts). */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import * as schema from "@/lib/db/schema";
import { teams } from "@/lib/teams";

import { fetchDailyDay, fetchStoredSet } from "./queries";

const BASE = process.env.TEST_WEB_DATABASE_URL ?? "postgresql://tipoff:tipoff@localhost:5433/tipoff_web_test";
const SCHEMA = "daily_test"; // same database, separate schema
const BOS = 1610612738;
const NYK = 1610612752;
const MORNING = new Date("2026-12-28T15:00:00Z");

let pool: Pool;
let available = true;

beforeAll(async () => {
  pool = new Pool({ connectionString: BASE, max: 2, options: `-c search_path=${SCHEMA}` });
  try {
    await pool.query("select 1");
  } catch {
    available = false;
    return;
  }
  await pool.query(`drop schema if exists ${SCHEMA} cascade; create schema ${SCHEMA}`);
  const dir = path.resolve(__dirname, "../../drizzle");
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".sql")).sort()) {
    const text = readFileSync(path.join(dir, file), "utf8").replaceAll('"public".', `"${SCHEMA}".`);
    for (const stmt of text.split("--> statement-breakpoint")) if (stmt.trim()) await pool.query(stmt);
  }
  for (const t of teams) {
    await pool.query("insert into teams values ($1,$2,$3,$4,$5,$6)", [t.team_id, t.abbr, t.city, t.name, t.conference, t.division]);
  }
  const game = (id: string, day: string, tip: string, type = "regular") =>
    pool.query(
      `insert into games (game_id, season, season_type, game_date, tipoff_utc, home_team_id, away_team_id, status)
       values ($1,'2026-27',$2,$3,$4,$5,$6,'scheduled')`,
      [id, type, day, tip, BOS, NYK],
    );
  await game("g0", "2026-12-28", "2026-12-29T01:00:00Z", "cup_final"); // has no questions, ever
  await game("g1", "2026-12-29", "2026-12-30T00:30:00Z");
  await game("g2", "2026-12-31", "2026-12-31T18:00:00Z");
  await pool.query(`insert into daily_sets (game_day, season, rules, models) values ('2026-12-27','s','{}','{}'), ('2026-12-29','s','{}','{}')`);
  await pool.query(`insert into daily_questions values ('2026-12-29',0,'winner',null,'{g1}','2026-12-30T00:30:00Z')`);
  await pool.query(
    `insert into daily_options (game_day,q,answer_id,game_id,team_id,name,chance,tier,full_points) values
     ('2026-12-29',0,${BOS},'g1',${BOS},'Celtics',0.7,0,25), ('2026-12-29',0,${NYK},'g1',${NYK},'Knicks',0.3,1,50)`,
  );
});

afterAll(async () => {
  if (available) await pool.query(`drop schema if exists ${SCHEMA} cascade`);
  await pool?.end();
});

const db = () => drizzle(pool, { schema });

describe("the daily set in Postgres", () => {
  it("plays the next day with games when today has none", async (ctx) => {
    if (!available) return ctx.skip();
    expect(await fetchDailyDay(db(), "2026-12-28", MORNING)).toEqual({ state: "ready", day: "2026-12-29" });
  });

  it("keeps today's set after its games start, and says when questions aren't out yet", async (ctx) => {
    if (!available) return ctx.skip();
    expect(await fetchDailyDay(db(), "2026-12-29", new Date("2026-12-30T03:00:00Z"))).toEqual({ state: "ready", day: "2026-12-29" });
    expect(await fetchDailyDay(db(), "2026-12-30", new Date("2026-12-30T15:00:00Z"))).toEqual({ state: "soon", day: "2026-12-31" });
    // The day's only game has started and it never got a set: nothing left to play.
    expect(await fetchDailyDay(db(), "2026-12-31", new Date("2026-12-31T19:00:00Z"))).toEqual({ state: "none" });
  });

  it("reads a whole set, with the game day before it", async (ctx) => {
    if (!available) return ctx.skip();
    const s = await fetchStoredSet(db(), "2026-12-29");
    expect(s).toMatchObject({ day: "2026-12-29", prevDay: "2026-12-27", settled: false, final: false });
    expect(s!.games).toEqual([
      { id: "g1", day: "2026-12-29", tipoff: "2026-12-30T00:30:00.000Z", status: "scheduled", homeTeamId: BOS, awayTeamId: NYK },
    ]);
    expect(s!.questions[0]).toMatchObject({ kind: "winner", stat: null, gameIds: ["g1"], settled: false });
    expect(s!.questions[0].answers.map((a) => [a.name, a.tier, a.full, a.ruledOut])).toEqual([["Celtics", 0, 25, false], ["Knicks", 1, 50, false]]);
    expect(await fetchStoredSet(db(), "2026-12-30")).toBeNull();
  });
});
