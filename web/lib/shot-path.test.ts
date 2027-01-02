import { describe, expect, it } from "vitest";

import { APEX_ABOVE_M, FLIGHT_S, pickShot, shotPath, type Vec3 } from "@/lib/shot-path";

const release: Vec3 = { x: 0.6, y: 2.6, z: -0.2 };
const rim: Vec3 = { x: 0.6, y: 3.05, z: -6.8 };
const dist = (a: Vec3, b: Vec3) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);

describe("pickShot", () => {
  it("swishes when the pick is right, whatever the model thought, and misses when it's wrong", () => {
    for (const p of [0.75, 0.6, 0.52, 0.45]) expect(pickShot(true, p)).toBe("swish");
    expect(pickShot(false, 0.45)).toBe("rimOut");
    expect(pickShot(false, 0.25)).toBe("brick");
  });
});

describe("shotPath", () => {
  it("swish: starts in the hand, drops through the middle of the rim, ends on the floor below", () => {
    const path = shotPath(release, rim, "swish");
    expect(dist(path.at(0), release)).toBeLessThan(1e-9);
    expect(path.made).toBe(true);
    expect(path.decidedAt).toBe(FLIGHT_S);
    expect(dist(path.at(path.decidedAt), rim)).toBeLessThan(0.05);
    // Never touches the iron on the way through the net.
    for (let t = path.decidedAt; path.at(t).y > rim.y - 0.45; t += 0.01) {
      expect(Math.hypot(path.at(t).x - rim.x, path.at(t).z - rim.z)).toBeLessThan(0.1);
    }
    const end = path.at(path.duration);
    expect(end.y).toBeCloseTo(0.12, 2);
    expect(Math.hypot(end.x - rim.x, end.z - rim.z)).toBeLessThan(0.6);
    expect(path.at(path.duration + 5)).toEqual(end);
  });

  it("swish: doesn't stop at the rim", () => {
    const path = shotPath(release, rim, "swish");
    expect(path.at(path.decidedAt).y - path.at(path.decidedAt + 0.05).y).toBeGreaterThan(0.1);
  });

  for (const outcome of ["rimOut", "brick"] as const) {
    it(`${outcome}: touches the rim, then ends outside it and below`, () => {
      const path = shotPath(release, rim, outcome);
      expect(path.made).toBe(false);
      const touch = path.at(path.decidedAt);
      expect(Math.abs(Math.hypot(touch.x - rim.x, touch.z - rim.z) - 0.17)).toBeLessThan(0.03);
      const end = path.at(path.duration);
      expect(Math.hypot(end.x - rim.x, end.z - rim.z)).toBeGreaterThan(0.5);
      expect(end.y).toBeLessThan(rim.y - 1);
    });
  }

  for (const outcome of ["swish", "rimOut", "brick"] as const) {
    it(`${outcome}: moves smoothly (no jumps between samples)`, () => {
      const path = shotPath(release, rim, outcome);
      let prev = path.at(0);
      for (let t = 0.01; t <= path.duration; t += 0.01) {
        const p = path.at(t);
        expect(dist(p, prev)).toBeLessThan(0.25);
        prev = p;
      }
    });
  }

  it("arcs about 2.5 m over the higher end", () => {
    const path = shotPath(release, rim, "swish");
    let top = -Infinity;
    for (let t = 0; t <= FLIGHT_S; t += 0.005) top = Math.max(top, path.at(t).y);
    expect(top).toBeCloseTo(rim.y + 0.02 + APEX_ABOVE_M, 1);
  });
});
