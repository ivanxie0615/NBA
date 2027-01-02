import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { frameCamera } from "@/lib/scene-framing";
import { flightFraming, framingOf, type Pose, poseOf, type ShotCamera, shotCameraAt } from "@/lib/shot-camera";
import { shotPath } from "@/lib/shot-path";

const SCREENS = [
  ["laptop", 1440, 900],
  ["square-ish", 1211, 908],
  ["full HD", 1920, 1080],
  ["ultrawide", 2560, 1080],
  ["tablet", 820, 1180],
  ["phone", 390, 844],
] as const;
const RIM_X = 12.75;
const newPose = (): Pose => ({ position: new THREE.Vector3(), target: new THREE.Vector3(), fov: 0 });

function project(pose: Pose, aspect: number, p: THREE.Vector3) {
  const cam = new THREE.PerspectiveCamera(pose.fov, aspect, 0.1, 100);
  cam.position.copy(pose.position);
  cam.lookAt(pose.target);
  cam.updateMatrixWorld();
  return p.clone().project(cam);
}

/** The shot as matchup.tsx sets it up, for the player on ``side`` (-1 left, 1 right). */
function setup(width: number, height: number, side: number) {
  const aspect = width / height;
  const home = frameCamera({ width, height }, 35);
  const feet = new THREE.Vector3(side * home.playerX, 0, 0);
  const rim = new THREE.Vector3(-side * RIM_X, 3.05, 0);
  const start: Pose = { position: new THREE.Vector3(0.1, home.y + 0.12, home.distance), target: new THREE.Vector3(0, home.y, 0), fov: 35 };
  const halfWidth = 2.7 * Math.tan((16 * Math.PI) / 180) * aspect;
  const x = feet.x - side * halfWidth * 0.6;
  const close: Pose =
    aspect < 1
      ? { position: new THREE.Vector3(feet.x, 1.95, 3.9), target: new THREE.Vector3(feet.x, 1.2, 0), fov: 32 }
      : { position: new THREE.Vector3(x, 1.5, 2.7), target: new THREE.Vector3(x, 1.4, 0), fov: 32 };
  const camera: ShotCamera = {
    feet,
    aspect,
    from: framingOf(feet, start, aspect),
    flight: flightFraming(feet, rim, side, aspect),
    close: framingOf(feet, close, aspect),
    swingAt: 0,
    releaseAt: 1.5,
    backAt: 3.2,
    backFor: 1.05,
  };
  return { aspect, feet, rim, start, close, camera };
}

describe("shot camera", () => {
  for (const [name, w, h] of SCREENS) {
    for (const side of [-1, 1]) {
      const label = `${name}, ${side < 0 ? "left" : "right"} player`;
      const { aspect, feet, rim, start, close, camera } = setup(w, h, side);
      const at = (t: number) => shotCameraAt(camera, t, newPose());

      it(`${label}: keeps the shooter on the screen the whole way`, () => {
        for (let t = 0; t <= 4.25; t += 0.02) {
          const pose = at(t);
          for (const y of [1.0, 1.85]) {
            const p = project(pose, aspect, feet.clone().setY(y));
            expect(Math.abs(p.x), `x at ${t.toFixed(2)}`).toBeLessThan(0.9);
            expect(Math.abs(p.y), `y at ${t.toFixed(2)}`).toBeLessThan(0.98);
          }
        }
      });

      it(`${label}: is moving as he jumps, stops at the release and holds still for the flight`, () => {
        expect(at(1.1).position.distanceTo(at(1.0).position)).toBeGreaterThan(0.15);
        const still = at(1.5);
        for (const t of [1.6, 2.4, 3.19]) {
          expect(at(t).position.distanceTo(still.position)).toBeLessThan(1e-9);
          expect(at(t).target.distanceTo(still.target)).toBeLessThan(1e-9);
        }
      });

      it(`${label}: has the rim and the whole arc in the still frame`, () => {
        const pose = at(2);
        const path = shotPath({ x: feet.x - side * 0.3, y: 2.45, z: 0 }, rim, "swish", 1.42, 3.2);
        for (let t = 0; t <= path.flightS; t += 0.02) {
          const q = path.at(t);
          const p = project(pose, aspect, new THREE.Vector3(q.x, q.y, q.z));
          expect(Math.abs(p.x)).toBeLessThan(0.95);
          expect(p.y).toBeLessThan(0.97);
        }
      });

      it(`${label}: starts at the home framing and ends on the close-up`, () => {
        for (const [pose, want] of [[at(0), start], [at(4.25), close]] as const) {
          expect(pose.position.distanceTo(want.position)).toBeLessThan(1e-6);
          const look = (p: Pose) => p.target.clone().sub(p.position).normalize();
          expect(look(pose).distanceTo(look(want))).toBeLessThan(1e-6);
          expect(pose.fov).toBeCloseTo(want.fov);
        }
      });
    }
  }

  it("poseOf undoes framingOf", () => {
    const feet = new THREE.Vector3(-0.8, 0, 0);
    const f = { a: 0.7, r: 4.2, y: 1.6, fov: 44, sx: -0.4, sy: 0.25 };
    const back = framingOf(feet, poseOf(feet, f, 1.6, newPose()), 1.6);
    for (const k of Object.keys(f) as (keyof typeof f)[]) expect(back[k]).toBeCloseTo(f[k], 6);
  });
});
