import { connection } from "next/server";

import { getDailyDay, getStoredSet } from "@/lib/daily/queries";
import { publicSet } from "@/lib/daily/rules";
import { todayET } from "@/lib/dates";

/** The questions to play now: `{state: "ready", set}`, or `soon` / `none`. Never a tier or a chance. */
export async function GET() {
  await connection();
  const day = await getDailyDay(todayET());
  const set = day.state === "ready" ? await getStoredSet(day.day) : null;
  const body = set ? { state: "ready", set: publicSet(set, Date.now()) } : day;
  return Response.json(body, { headers: { "Cache-Control": "no-store" } });
}
