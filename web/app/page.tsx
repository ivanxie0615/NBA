import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { ArenaLoader } from "@/components/arena-loader";
import { GameList } from "@/components/home/game-list";
import { dayLabel, shortDate, todayET } from "@/lib/dates";
import { getSlate } from "@/lib/db/queries";
import { pageMeta, SITE_DESCRIPTION } from "@/lib/site";

export const metadata: Metadata = pageMeta({ title: "NBA Game Predictor", description: SITE_DESCRIPTION, path: "/" });

/** Today's games, or the next game day's when today has none. */
async function Games() {
  // "Today" is per request, never part of a prerender.
  await connection();
  const { today, games, next } = await getSlate(todayET());
  if (games.length) return <GameList heading={shortDate(today)} games={games} />;
  if (!next) return <p className="mt-8 text-muted-foreground">No games today, and none are scheduled yet.</p>;
  return (
    <>
      <p className="mt-8 text-muted-foreground">No games today. The next ones:</p>
      <GameList heading={dayLabel(next.day, today)} games={next.games} />
    </>
  );
}

/** Temporary home page: a plain list of today's games, until the 2D daily game replaces it. */
export default function Page() {
  return (
    <main id="main" className="mx-auto w-full max-w-3xl flex-1 px-4 pt-28 pb-20 sm:px-6">
      <h1 className="font-display text-4xl leading-none font-extrabold uppercase sm:text-6xl">Today&apos;s games</h1>
      <p className="mt-4 max-w-prose text-muted-foreground">
        The model&apos;s pick for every game. Open one for the reasons, the projected score and the player lines.
      </p>
      <Suspense
        fallback={
          <div className="h-80">
            <ArenaLoader label="Loading today's games" />
          </div>
        }
      >
        <Games />
      </Suspense>
    </main>
  );
}
