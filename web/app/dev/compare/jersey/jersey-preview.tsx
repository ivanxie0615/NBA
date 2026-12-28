"use client";

import dynamic from "next/dynamic";

const JerseyScene = dynamic(() => import("./jersey-scene"), { ssr: false });

export function JerseyPreview() {
  return (
    <main className="relative h-svh bg-[#1a1b1f]">
      <JerseyScene />
    </main>
  );
}
