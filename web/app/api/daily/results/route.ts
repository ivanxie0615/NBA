import { getStoredSet } from "@/lib/daily/queries";
import { parsePicks, results } from "@/lib/daily/rules";
import { parseDay } from "@/lib/dates";

/** How a day's picks are doing: `?day=2026-12-29&picks=0:1610612738,1:203999`. */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const day = parseDay(params.get("day") ?? undefined);
  const picks = parsePicks(params.get("picks"));
  if (!day || !picks) return Response.json({ error: "bad_request" }, { status: 400 });
  const set = await getStoredSet(day);
  if (!set) return Response.json({ error: "unknown" }, { status: 404 });
  return Response.json(results(set, picks, Date.now()), { headers: { "Cache-Control": "no-store" } });
}
