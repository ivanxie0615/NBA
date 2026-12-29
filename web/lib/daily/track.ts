import { track } from "@vercel/analytics";

import { TIERS, type Tier } from "./rules";

/**
 * The game's four events in Vercel Web Analytics. Anonymous: never a pick, a player or a team.
 * They're recorded only where custom events are part of the Vercel plan (Pro and up); anywhere
 * else sending them does nothing.
 */
export const events = {
  /** Play pressed with nothing picked yet for this set. */
  started: () => track("Game started"),
  /** A first pick locked. A re-pick after an injury isn't counted again. */
  answered: (q: number, tier: Tier) => track("Question answered", { question: q + 1, tier: TIERS[tier] }),
  /** Nothing left to answer, once per set. `answered` is under 7 when some locked first. */
  finished: (answered: number) => track("Game finished", { answered }),
  /** The result was handed to a share sheet or copied; not when that was cancelled or blocked. */
  shared: (how: "sheet" | "copy") => track("Result shared", { how }),
};
