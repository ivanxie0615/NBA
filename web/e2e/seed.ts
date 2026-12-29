/** A game day for the browser test: invented players, real rules, one evening's results. */
import { Pool } from "pg";

import { freshSchema, TEST_DATABASE_URL } from "@/lib/db/test-schema";
import { addDays, todayET } from "@/lib/dates";

const SCHEMA = "e2e";
const OPTIONS = `-c search_path=${SCHEMA}`;
export const E2E_DATABASE_URL = `${TEST_DATABASE_URL}?options=${encodeURIComponent(OPTIONS)}`;

const BOS = 1610612738;
const NYK = 1610612752;
const LAL = 1610612747;
const DEN = 1610612743;
export const FULL = [25, 50, 75, 100];
const FIRST = ["Ari", "Beck", "Cato", "Dov", "Ezra", "Finn", "Gus", "Hal", "Ike", "Jude", "Kit", "Lev", "Moss", "Ned"];
const LAST = ["", "", "Points", "Rebound", "Assist", "Block", "Shortlist"];

/** Player `i` of question `q`; the lower `i`, the likelier. Tiers go 0, 1, 2, then 3 for the rest. */
export const player = (q: number, i: number) => `${FIRST[i]} ${LAST[q]}`;
const idOf = (q: number, i: number) => q * 1000 + i;
export const today = () => todayET();

const QUESTIONS = [
  { kind: "winner", stat: null, games: ["e1"] },
  { kind: "winner", stat: null, games: ["e2"] },
  { kind: "most", stat: "pts", games: ["e1", "e2"] },
  { kind: "most", stat: "reb", games: ["e1", "e2"] },
  { kind: "most", stat: "ast", games: ["e1", "e2"] },
  { kind: "most", stat: "blk", games: ["e2"] },
  { kind: "fewest", stat: "pts", games: ["e1", "e2"] },
] as const;

export const pool = new Pool({ connectionString: TEST_DATABASE_URL, max: 1, options: OPTIONS });

/** Two games today, both two hours away, and their seven questions. */
export async function seed(): Promise<void> {
  await freshSchema(pool, SCHEMA);
  const day = today();
  for (const [id, home, away] of [["e1", BOS, NYK], ["e2", LAL, DEN]] as const) {
    await pool.query(
      `insert into games (game_id, season, season_type, game_date, tipoff_utc, home_team_id, away_team_id, status)
       values ($1,'2026-27','regular',$2, now() + interval '2 hours',$3,$4,'scheduled')`,
      [id, day, home, away],
    );
  }
  await pool.query("insert into daily_sets (game_day, season, rules, models) values ($1,'2026-27','{}','{}')", [day]);
  for (const [q, { kind, stat, games }] of QUESTIONS.entries()) {
    await pool.query("insert into daily_questions values ($1,$2,$3,$4,$5, now() + interval '2 hours')", [day, q, kind, stat, games]);
    const answers =
      kind === "winner"
        ? (q === 0 ? [[BOS, "Celtics"], [NYK, "Knicks"]] : [[LAL, "Lakers"], [DEN, "Nuggets"]]).map(([id, name]) => ({ id, name, team: id, game: games[0] }))
        : Array.from({ length: kind === "fewest" ? 5 : 14 }, (_, i) => {
            const game = games[i % games.length];
            return { id: idOf(q, i), name: player(q, i), team: game === "e1" ? BOS : LAL, game };
          });
    for (const [i, a] of answers.entries()) {
      const tier = Math.min(i, 3);
      await pool.query(
        `insert into daily_options (game_day,q,answer_id,game_id,team_id,name,chance,tier,full_points) values ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
        [day, q, a.id, a.game, a.team, a.name, [0.6, 0.3, 0.1, 0.01][tier], tier, FULL[tier]],
      );
    }
  }
}

export async function ruleOut(name: string): Promise<void> {
  await pool.query("update daily_options set ruled_out_at = now() where name = $1", [name]);
}

/** Both games end. `places`: each picked answer's [place, value, points]; null is a void pick. */
export async function finish(places: Record<string, [number | null, number, number] | null>): Promise<void> {
  await pool.query("update games set status = 'final', tipoff_utc = now() - interval '3 hours'");
  await pool.query("update daily_options set result = 'scored', value = 0, points = 0");
  for (const [name, r] of Object.entries(places)) {
    await pool.query("update daily_options set result = $2, place = $3, value = $4, points = $5 where name = $1", [
      name, r ? "scored" : "void", r?.[0] ?? null, r?.[1] ?? null, r?.[2] ?? null,
    ]);
  }
  await pool.query("update daily_questions set settled_at = now()");
  await pool.query("update daily_sets set settled_at = now()");
}

/** The schedule after today's set is gone: nothing, or one game two days from now. */
export async function clearDay(next: boolean): Promise<void> {
  for (const t of ["daily_options", "daily_questions", "daily_sets", "games"]) await pool.query(`delete from ${t}`);
  if (!next) return;
  await pool.query(
    `insert into games (game_id, season, season_type, game_date, tipoff_utc, home_team_id, away_team_id, status)
     values ('e3','2026-27','regular',$1, now() + interval '2 days',$2,$3,'scheduled')`,
    [addDays(today(), 2), BOS, NYK],
  );
}
