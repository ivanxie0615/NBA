"use client";

import dynamic from "next/dynamic";

const CompareScene = dynamic(() => import("./compare-scene"), { ssr: false });

const LABELS = [
  "Raw Meshy (static, 2048)",
  "Shipped (bind pose, 1024)",
  "Shipped (animated, 1024)",
  "Shipped (animated, 2048)",
];

export function CompareLab() {
  return (
    <main className="relative h-svh bg-[#1a1b1f]">
      <CompareScene />
      <div className="pointer-events-none absolute inset-x-0 top-3 grid grid-cols-4 text-center font-mono text-xs text-white/80">
        {LABELS.map((l) => (
          <span key={l}>{l}</span>
        ))}
      </div>
    </main>
  );
}
