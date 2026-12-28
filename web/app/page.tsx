import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { Court } from "@/components/shots/court";
import { Game } from "@/components/shots/game";
import "@/components/shots/shots.css";
import type { Daily, TeamMap } from "@/components/shots/types";
import { getDailyDay, getStoredSet } from "@/lib/daily/queries";
import { publicSet } from "@/lib/daily/rules";
import { STORAGE_KEY } from "@/lib/daily/storage";
import { todayET } from "@/lib/dates";
import { GAME_DESCRIPTION, GAME_IMAGE, GAME_NAME, pageMeta } from "@/lib/site";
import { teams } from "@/lib/teams";

export const metadata: Metadata = pageMeta({
  title: `${GAME_NAME}: the daily NBA prediction game`,
  description: GAME_DESCRIPTION,
  path: "/",
  image: GAME_IMAGE,
});

const TEAMS: TeamMap = Object.fromEntries(teams.map((t) => [t.team_id, { abbr: t.abbr, city: t.city, name: t.name, color: t.colors.primary }]));

async function Today() {
  // "Today" and the locks are per request, never part of a prerender.
  await connection();
  const now = new Date();
  const day = await getDailyDay(todayET(now));
  const set = day.state === "ready" ? await getStoredSet(day.day) : null;
  const daily: Daily = set ? { state: "ready", set: publicSet(set, now.getTime()) } : day.state === "ready" ? { state: "none" } : day;
  return <Game initial={daily} now={now.getTime()} teams={TEAMS} />;
}

/** The same first screen without today's part, so nothing jumps when the questions arrive. */
function Shell() {
  return (
    <div className="shots" data-wait="">
      <div className="stage stage--intro">
        <div className="stage__side">
          <h1 className="wordmark">{GAME_NAME}</h1>
          <p className="lede">
            Seven questions on tonight&apos;s NBA games. Every pick is a shot: the rarer it is, the farther out you take it, and the more it&apos;s worth.
          </p>
          <div className="thumb">
            <button type="button" className="btn" disabled>
              Play
            </button>
          </div>
        </div>
        <div className="stage__court">
          <Court shots={[]} painted />
        </div>
      </div>
    </div>
  );
}

// Runs before the first paint: storage says whether to hold back the intro (shots.css).
const PLAYED = `try{if(localStorage.getItem(${JSON.stringify(STORAGE_KEY)}))document.documentElement.dataset.played=""}catch{}`;

export default function Page() {
  return (
    <main id="main" className="flex-1">
      <script dangerouslySetInnerHTML={{ __html: PLAYED }} />
      <Suspense fallback={<Shell />}>
        <Today />
      </Suspense>
    </main>
  );
}
