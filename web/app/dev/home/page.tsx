import { notFound } from "next/navigation";
import { Suspense } from "react";

import { HomeExperience } from "@/components/home/home-experience";

import { sampleSlate } from "./sample-slate";

/**
 * Dev-only: the home page on made-up games, so the shot can be tried at any time of day without a
 * database: picking the favorite swishes; the underdog rims out (Celtics game) or bricks (the
 * others). The Suns game is already played, and the model got it wrong.
 */
export default function HomePreviewPage() {
  if (process.env.NODE_ENV === "production") notFound();
  const slate = sampleSlate();
  return (
    <Suspense>
      <HomeExperience slate={slate} initialGameId={slate.games[0].gameId} syncUrl={false} />
    </Suspense>
  );
}
