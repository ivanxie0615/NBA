import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { PerformanceView } from "@/components/performance/performance-view";
import { PerformanceSkeleton } from "@/components/skeleton";
import { getGradedSeasons, getLiveGrades } from "@/lib/db/queries";
import { seasonSummary } from "@/lib/performance";
import { pageMeta } from "@/lib/site";

export const metadata: Metadata = pageMeta({
  title: "Model performance · NBA Game Predictor",
  description:
    "How often the model calls NBA games right, next to Elo and the home team: accuracy, log loss, calibration and every recent pick.",
  path: "/performance",
});

async function Report() {
  // Results land through the day; read at request time (the query itself is cached).
  await connection();
  const [seasons, playoffs] = await Promise.all([getGradedSeasons(), getGradedSeasons(true)]);
  const summarize = (list: typeof seasons) => list.slice(0, 2).map((s) => seasonSummary(s.season, s.games));
  const live = seasons[0] ? await getLiveGrades(seasons[0].season) : null;
  return <PerformanceView seasons={summarize(seasons)} playoffs={summarize(playoffs)} live={live} />;
}

export default function Page() {
  return (
    <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 pt-28 pb-20 sm:px-6">
      <p className="eyebrow">Report card</p>
      <h1 className="mt-3 font-display text-[clamp(1.5rem,8.6vw,3rem)] leading-[0.95] font-extrabold uppercase sm:text-7xl">
        Model performance
      </h1>
      <p className="mt-5 max-w-2xl text-lg text-muted-foreground">
        Every prediction is graded once the game ends, next to two simple baselines: Elo ratings and
        always picking the home team.
      </p>
      <Suspense fallback={<PerformanceSkeleton />}>
        <Report />
      </Suspense>
    </main>
  );
}
