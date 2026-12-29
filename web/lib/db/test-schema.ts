/** Tests only: a schema of its own in the test database, from the real migrations, with the teams. */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Pool } from "pg";

import { teams } from "@/lib/teams";

export const TEST_DATABASE_URL =
  process.env.TEST_WEB_DATABASE_URL ?? "postgresql://tipoff:tipoff@localhost:5433/tipoff_web_test";

/** Drops and recreates `schema`. The pool's search_path must already point at it. */
export async function freshSchema(pool: Pool, schema: string): Promise<void> {
  await pool.query(`drop schema if exists ${schema} cascade; create schema ${schema}`);
  const dir = path.resolve(process.cwd(), "drizzle");
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".sql")).sort()) {
    const text = readFileSync(path.join(dir, file), "utf8").replaceAll('"public".', `"${schema}".`);
    for (const stmt of text.split("--> statement-breakpoint")) if (stmt.trim()) await pool.query(stmt);
  }
  for (const t of teams) {
    await pool.query("insert into teams values ($1,$2,$3,$4,$5,$6)", [t.team_id, t.abbr, t.city, t.name, t.conference, t.division]);
  }
}
