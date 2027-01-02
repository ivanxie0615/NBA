import * as THREE from "three";

/**
 * The cinematic's camera (docs/DESIGN.md section 4) as one path in time, in three parts that share
 * the shot's own clock:
 *
 *   swing  from the home framing round the shooter to the side-on shot, arriving at the exact
 *          moment the ball leaves his hand;
 *   hold   dead still while the ball flies;
 *   back   from there to the close-up of him, the stats following the moment it stops.
 *
 * A framing is stored by where the camera stands (polar, about his feet) and where his chest sits
 * on the screen, not by a look-at point. Easing between two framings then eases his place on the
 * screen too, so he can't leave the frame on the way, whatever route the camera takes.
 */
export interface Framing {
  /** Angle about his feet from +z, horizontal distance and height (m). */
  a: number;
  r: number;
  y: number;
  /** Vertical field of view, degrees. */
  fov: number;
  /** His chest on the screen: -1..1 left to right and bottom to top. */
  sx: number;
  sy: number;
}

export interface Pose {
  position: THREE.Vector3;
  target: THREE.Vector3;
  fov: number;
}

/** The point on him that the framing places on the screen. */
export const CHEST_M = 1.25;

const D = THREE.MathUtils.DEG2RAD;
const lerp = THREE.MathUtils.lerp;
const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
/** The signed shortest turn from angle a to b. */
const turnTo = (a: number, b: number) => THREE.MathUtils.euclideanModulo(b - a + Math.PI, Math.PI * 2) - Math.PI;
/** Cosine ease: starts and ends at rest. */
const smooth = (x: number) => 0.5 - 0.5 * Math.cos(Math.PI * clamp01(x));
/**
 * The swing's ease: gathers speed gently and is still moving well into the jump, then settles in
 * its last moments. (A symmetrical ease looks finished long before it ends: the camera seemed to
 * stop, and then he shot.)
 */
export const swingEase = (x: number) => smooth(Math.pow(clamp01(x), 1.35));

/** How a camera at ``position`` looking at ``target`` frames a player standing at ``feet``. */
export function framingOf(feet: THREE.Vector3, { position, target, fov }: Pose, aspect: number): Framing {
  const cam = new THREE.PerspectiveCamera(fov, aspect, 0.1, 100);
  cam.position.copy(position);
  cam.lookAt(target);
  cam.updateMatrixWorld();
  const chest = feet.clone().setY(feet.y + CHEST_M).project(cam);
  const p = position.clone().sub(feet);
  return { a: Math.atan2(p.x, p.z), r: Math.hypot(p.x, p.z), y: p.y, fov, sx: chest.x, sy: chest.y };
}

/** The camera that gives ``f``: the exact pan and tilt that put his chest at (sx, sy). */
export function poseOf(feet: THREE.Vector3, f: Framing, aspect: number, out: Pose): Pose {
  out.position.set(feet.x + Math.sin(f.a) * f.r, feet.y + f.y, feet.z + Math.cos(f.a) * f.r);
  out.fov = f.fov;
  const dx = feet.x - out.position.x;
  const dz = feet.z - out.position.z;
  const dy = feet.y + CHEST_M - out.position.y;
  const t = Math.tan((f.fov / 2) * D);
  // The ray through (sx, sy) in the camera's frame is (h, v, -1); tilt it until its slope matches
  // the slope from the camera to his chest, then pan it onto him.
  const h = f.sx * t * aspect;
  const v = f.sy * t;
  const rise = (dy / Math.hypot(dx, dy, dz)) * Math.hypot(h, v, 1);
  const tilt = Math.asin(THREE.MathUtils.clamp(rise / Math.hypot(1, v), -1, 1)) - Math.atan2(v, 1);
  const ahead = Math.cos(tilt) - v * Math.sin(tilt);
  const pan = Math.atan2(dx, -dz) - Math.atan2(h, ahead);
  out.target
    .set(Math.sin(pan) * Math.cos(tilt), Math.sin(tilt), -Math.cos(pan) * Math.cos(tilt))
    .multiplyScalar(Math.hypot(dx, dz))
    .add(out.position);
  return out;
}

function between(a: Framing, b: Framing, k: number): Framing {
  return {
    a: a.a + turnTo(a.a, b.a) * k,
    r: lerp(a.r, b.r, k),
    y: lerp(a.y, b.y, k),
    fov: lerp(a.fov, b.fov, k),
    sx: lerp(a.sx, b.sx, k),
    sy: lerp(a.sy, b.sy, k),
  };
}

/** The swing pulls back (share of its distance) and rises (m) a little at its midpoint. */
const SWING = { pull: 0.1, rise: 0.25 };

export interface ShotCamera {
  feet: THREE.Vector3;
  aspect: number;
  /** The framing the shot starts from, the one the ball flies in, and the close-up. */
  from: Framing;
  flight: Framing;
  close: Framing;
  /** Seconds on the shot's clock. */
  swingAt: number;
  releaseAt: number;
  backAt: number;
  backFor: number;
}

/** Where the camera is at ``t`` seconds into the shot. */
export function shotCameraAt(c: ShotCamera, t: number, out: Pose): Pose {
  if (t < c.backAt) {
    const k = swingEase((t - c.swingAt) / (c.releaseAt - c.swingAt));
    const f = between(c.from, c.flight, k);
    const bump = Math.sin(Math.PI * k);
    f.r *= 1 + SWING.pull * bump;
    f.y += SWING.rise * bump;
    return poseOf(c.feet, f, c.aspect, out);
  }
  return poseOf(c.feet, between(c.flight, c.close, smooth((t - c.backAt) / c.backFor)), c.aspect, out);
}

/**
 * The still frame the ball flies in: him big on his own side, the basket on the other, the whole
 * arc between. ``side`` is -1 for the left player (who shoots at the right basket) and 1 for the
 * right one. The angle round him is solved for the screen's shape so the rim always lands at the
 * same place: nearly side-on on a wide screen, more over his shoulder on a phone.
 */
export function flightFraming(feet: THREE.Vector3, rim: THREE.Vector3, side: number, aspect: number): Framing {
  const portrait = aspect < 1;
  const base = portrait ? { r: 5.6, y: 1.9, fov: 54, sx: 0.42, sy: -0.42 } : { r: 4.2, y: 1.4, fov: 49, sx: 0.56, sy: -0.4 };
  const rimX = portrait ? 0.5 : 0.62;
  const cam = new THREE.PerspectiveCamera(base.fov, aspect, 0.1, 100);
  const pose: Pose = { position: new THREE.Vector3(), target: new THREE.Vector3(), fov: base.fov };
  const at = (angle: number): Framing => ({ ...base, a: side * angle, sx: side * base.sx });
  const rimAt = (angle: number) => {
    poseOf(feet, at(angle), aspect, pose);
    cam.position.copy(pose.position);
    cam.lookAt(pose.target);
    cam.updateMatrixWorld();
    return -side * rim.clone().project(cam).x;
  };
  // Further behind him, the rim slides in toward the middle: bisect between side-on and behind.
  let lo = 0.35;
  let hi = 1.45;
  for (let i = 0; i < 24; i++) {
    const mid = (lo + hi) / 2;
    if (rimAt(mid) > rimX) lo = mid;
    else hi = mid;
  }
  return at((lo + hi) / 2);
}
