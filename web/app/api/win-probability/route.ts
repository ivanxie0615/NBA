import { getLiveChances } from "@/lib/db/queries";

const GAME_ID = /^\d{10}$/;

/** The latest chance for up to 20 games: `?ids=0022600101,0022600102` (a list of game cards). */
export async function GET(request: Request) {
  const raw = new URL(request.url).searchParams.get("ids") ?? "";
  const ids = [...new Set(raw.split(",").filter((id) => GAME_ID.test(id)))].sort().slice(0, 20);
  if (!ids.length) return Response.json([]);
  const rows = await getLiveChances(ids);
  return Response.json(rows, { headers: { "Cache-Control": "public, max-age=10" } });
}
