import { getStoredSet } from "@/lib/daily/queries";
import { type PickError, reveal } from "@/lib/daily/rules";
import { parseDay } from "@/lib/dates";

const STATUS: Record<PickError, number> = { unknown: 404, locked: 409, off: 409, out: 409 };

/** Lock one pick: `{day, q, answer}` -> its tier and full score. Nothing is stored here. */
export async function POST(request: Request) {
  const body = (await request.json().catch(() => null)) as Record<string, unknown> | null;
  const day = parseDay(body?.day as string | undefined);
  const { q, answer } = body ?? {};
  if (!day || !Number.isInteger(q) || !Number.isInteger(answer)) {
    return Response.json({ error: "bad_request" }, { status: 400 });
  }
  const set = await getStoredSet(day);
  const got = set ? reveal(set, q as number, answer as number, Date.now()) : { error: "unknown" as const };
  return Response.json(got, {
    status: "error" in got ? STATUS[got.error] : 200,
    headers: { "Cache-Control": "no-store" },
  });
}
