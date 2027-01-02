"use client";

import dynamic from "next/dynamic";
import { Component, type ReactNode, useEffect, useSyncExternalStore } from "react";

import { useIntro } from "@/lib/intro";
import { detectWebGL } from "@/lib/webgl";

import type { ArenaSceneProps } from "./arena-scene";
import { Fallback2D } from "./fallback-2d";

// The curtain (components/home/curtain.tsx) covers the page until the scene is ready.
const ArenaScene = dynamic(() => import("./arena-scene"), { ssr: false });

/** The 2D version has nothing to wait for. */
function Flat({ children }: { children: ReactNode }) {
  const markReady = useIntro((s) => s.markReady);
  useEffect(() => markReady(true), [markReady]);
  return children;
}

const noop = () => () => {};

class SceneErrorBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/** The 3D arena, or 2D team panels when WebGL is unavailable or the scene crashes (PRD F8). */
export function SceneHost(props: ArenaSceneProps) {
  const webgl = useSyncExternalStore<boolean | null>(noop, detectWebGL, () => null);
  const fallback = (
    <Flat>
      <Fallback2D game={props.game} winner={props.phase === "idle" ? null : props.pick} />
    </Flat>
  );
  if (webgl === null) return null;
  if (!webgl) return fallback;
  return (
    <SceneErrorBoundary fallback={fallback}>
      <ArenaScene {...props} />
    </SceneErrorBoundary>
  );
}
