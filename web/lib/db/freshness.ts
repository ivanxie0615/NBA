/**
 * How long a page's data may be reused before asking the database again. The database is on a free
 * plan with limited awake hours, and sleeps after five idle minutes: so data that can't have changed
 * isn't asked for, and between games the site leaves it asleep. Pure, so it's tested.
 */
export interface Life {
  /** Seconds the browser may reuse it, seconds until it's refreshed, and until it's thrown away. */
  stale: number;
  revalidate: number;
  expire: number;
}

interface Timed {
  gameDate: string;
  tipoffUtc: string | null;
  status: string;
}

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export const life = (seconds: number): Life => ({
  stale: Math.min(seconds, 5 * MINUTE),
  revalidate: seconds,
  // A quiet page isn't shown much older than that to the next visitor.
  expire: seconds + Math.max(MINUTE, seconds / 4),
});

/** The time left until `at`, as a lifetime between a minute and `most`. */
export const until = (at: number, now: number, most: number): number =>
  Math.round(Math.min(Math.max((at - now) / 1000, MINUTE), most));

/** For anything that shows `games`: the one that changes soonest decides. */
export function gamesLife(games: Timed[], now: number): Life {
  let seconds = 7 * DAY;
  for (const g of games) seconds = Math.min(seconds, gameSeconds(g, now));
  return life(games.length ? seconds : HOUR);
}

function gameSeconds(g: Timed, now: number): number {
  if (g.status === "live") return MINUTE;
  if (g.status === "scheduled" && g.tipoffUtc) {
    const tip = Date.parse(g.tipoffUtc);
    // Injury news can move a pick on the day; before that it's made once a morning.
    if (tip - now < DAY * 1000) return until(tip, now, 15 * MINUTE);
    return HOUR;
  }
  // Player results and corrections come in by the next morning. After that nothing changes.
  if (g.status === "final" && now - Date.parse(`${g.gameDate}T12:00:00Z`) > 3 * DAY * 1000) return 7 * DAY;
  return g.status === "final" ? HOUR / 2 : HOUR;
}
