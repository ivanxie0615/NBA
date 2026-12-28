import type { PublicSet } from "@/lib/daily/rules";

/** What GET /api/daily answers, and what the page renders first. */
export type Daily = { state: "ready"; set: PublicSet } | { state: "soon"; day: string } | { state: "none" };

export interface TeamInfo {
  abbr: string;
  city: string;
  name: string;
  color: string;
}
export type TeamMap = Record<number, TeamInfo>;
