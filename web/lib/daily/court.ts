/**
 * The shot chart's geometry: a flat half court in units of a tenth of a foot (500 x 470), the hoop
 * at the top. A pick's tier sets how far out its shot is taken; its question picks the spot.
 */
import type { Tier } from "./rules";

export const COURT = { width: 500, height: 470 } as const;
export const RIM = { x: 250, y: 52 } as const;

/** Markers are 34 units across, so spots are at least that far apart. */
export const MARKER = 17;

export interface Spot {
  x: number;
  y: number;
}

const around = (r: number, degrees: number): Spot => ({
  x: Math.round(RIM.x + r * Math.cos((degrees * Math.PI) / 180)),
  y: Math.round(RIM.y + r * Math.sin((degrees * Math.PI) / 180)),
});

// One spot per question in every tier, so any seven picks fit without touching.
const SPOTS: Record<Tier, Spot[]> = {
  0: [
    { x: 206, y: 66 },
    { x: 294, y: 66 },
    { x: 250, y: 100 },
    { x: 206, y: 110 },
    { x: 294, y: 110 },
    { x: 226, y: 152 },
    { x: 274, y: 152 },
  ],
  1: [20, 160, 57, 123, 78, 102, 38].map((d) => around(180, d)),
  2: [90, 58, 122, 40, 140, 74, 106].map((d) => around(275, d)),
  3: [90, 67, 113, 56, 124, 78, 102].map((d) => around(368, d)),
};

export function spotFor(tier: Tier, q: number): Spot {
  return SPOTS[tier][((q % 7) + 7) % 7];
}

/** How far the shot is taken from, in feet. */
export function feet(tier: Tier, q: number): number {
  const s = spotFor(tier, q);
  return Math.round(Math.hypot(s.x - RIM.x, s.y - RIM.y) / 10);
}
