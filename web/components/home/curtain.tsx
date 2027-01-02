"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { ArenaLoader } from "@/components/arena-loader";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { DRAW_S, MAX_CURTAIN_MS, MIN_CURTAIN_MS, useIntro } from "@/lib/intro";

import "./curtain.css";

/**
 * The home page's loading screen (lib/intro.ts). It sits in the layout, beside the header, so that
 * it can cover the header and then reveal it; being in the static shell, it's there from the first
 * paint. Once the scene is ready it goes up like a curtain, and the drawing starts the instant
 * it's gone. Reduced motion: it just goes.
 */
export function HomeCurtain() {
  const pathname = usePathname();
  return pathname === "/" || pathname === "/dev/home" ? <Curtain /> : null;
}

function Curtain() {
  const { stage, ready, setStage, restart } = useIntro();
  const reducedMotion = useReducedMotion();

  // Leaving the page resets it, so coming back starts behind the curtain again.
  useEffect(() => restart, [restart]);

  useEffect(() => {
    if (stage === "loading") {
      const id = window.setTimeout(
        () => setStage(reducedMotion ? "done" : "lifting"),
        ready ? MIN_CURTAIN_MS : MAX_CURTAIN_MS,
      );
      return () => window.clearTimeout(id);
    }
    if (stage === "drawing") {
      const id = window.setTimeout(() => setStage("done"), DRAW_S * 1000);
      return () => window.clearTimeout(id);
    }
  }, [stage, ready, reducedMotion, setStage]);

  if (stage === "drawing" || stage === "done") return null;
  return (
    <div
      className="curtain"
      data-lifting={stage === "lifting" || undefined}
      onAnimationEnd={(e) => e.target === e.currentTarget && setStage("drawing")}
    >
      <ArenaLoader />
      <noscript>
        <style>{".curtain{display:none}main [data-draw]{visibility:visible!important}"}</style>
      </noscript>
    </div>
  );
}
