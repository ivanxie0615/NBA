import { create } from "zustand";

/**
 * The home page's opening (docs/DESIGN.md section 2): the loading curtain covers the page while the
 * 3D scene gets ready, lifts off a black screen with only the header on it, and the moment it's
 * clear the scene and the page are drawn on.
 */
export type IntroStage = "loading" | "lifting" | "drawing" | "done";

/** How long the drawing takes: the outlines, then the color (components/scene/intro-effect.ts). */
export const DRAW_S = 2.8;
/** The curtain stays at least this long, so a quick load doesn't flash it. */
export const MIN_CURTAIN_MS = 900;
/** ...and at most this long, whatever happens to the scene. */
export const MAX_CURTAIN_MS = 12_000;

interface IntroStore {
  stage: IntroStage;
  /** The scene has drawn its first good frames (or there's no 3D to wait for). */
  ready: boolean;
  /** No shader drawing (2D version, or a phone without post-processing): CSS draws the scene on. */
  plain: boolean;
  /** performance.now() when the drawing began. */
  drawingSince: number;
  markReady: (plain: boolean) => void;
  setStage: (stage: IntroStage) => void;
  /** Back to the curtain: a new visit to the page. */
  restart: () => void;
}

export const useIntro = create<IntroStore>((set) => ({
  stage: "loading",
  ready: false,
  plain: false,
  drawingSince: 0,
  markReady: (plain) => set({ ready: true, plain }),
  setStage: (stage) => set(stage === "drawing" ? { stage, drawingSince: performance.now() } : { stage }),
  restart: () => set({ stage: "loading", ready: false, plain: false }),
}));
