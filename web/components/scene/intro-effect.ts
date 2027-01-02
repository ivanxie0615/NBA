import { BlendFunction, Effect, EffectAttribute } from "postprocessing";
import * as THREE from "three";

import { DRAW_S } from "@/lib/intro";

/**
 * Draws the scene onto a black screen (lib/intro.ts). It works on the finished picture and its
 * depth, never on the room's own objects, so it keeps working whatever the floor, stands or players
 * become. ``uP`` runs 0 (black) to 1 (the untouched picture), ``uS`` is the same in seconds.
 *
 * Glowing outlines race out from center court; once they're finished the picture develops behind
 * them like a photo, the brightest parts first and the shadows last.
 */
const fragment = /* glsl */ `
uniform float uP;
uniform float uS;
uniform vec2 uRes;
uniform mat4 uInv;  // clip space -> world
uniform vec3 uTint; // the home team's glow
uniform vec3 uTint2; // the away team's

float h21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
vec3 pic(vec2 uv) { return texture2D(inputBuffer, uv).rgb; }

// How far along the drawing reaches a point: 0 at the players' feet, 1 at the far stands. Even
// steps of it are even steps on the screen, though the court is seen in perspective.
float reach(vec2 uv, float depth) {
  if (depth > 0.99999) return 1.0;
  vec4 w = uInv * vec4(vec3(uv, depth) * 2.0 - 1.0, 1.0);
  w.xyz /= w.w;
  float d = length(w.xz) + 0.8 * abs(w.y);
  return clamp(log(max(d, 0.5) / 0.5) / log(90.0), 0.0, 1.0);
}

// Outlines: where the surface bends or breaks (raw depth is straight across any flat surface), and
// where the color changes (court lines, lettering).
float outline(vec2 uv, float depth) {
  vec2 px = 1.25 * (uRes.y / 1080.0) / uRes;
  float l = readDepth(uv - vec2(px.x, 0.0)), r = readDepth(uv + vec2(px.x, 0.0));
  float t = readDepth(uv + vec2(0.0, px.y)), b = readDepth(uv - vec2(0.0, px.y));
  float bend = (abs(l + r - 2.0 * depth) + abs(t + b - 2.0 * depth)) / max(1.0 - depth, 1e-5);
  float gx = luma(pic(uv + vec2(px.x, 0.0))) - luma(pic(uv - vec2(px.x, 0.0)));
  float gy = luma(pic(uv + vec2(0.0, px.y))) - luma(pic(uv - vec2(0.0, px.y)));
  return clamp(smoothstep(0.02, 0.12, bend) + smoothstep(0.06, 0.3, length(vec2(gx, gy))), 0.0, 1.0);
}

// The pen: the outlines at a point d along, white where they've just been drawn.
vec3 penLines(vec2 uv, float depth, float d, float pen) {
  if (d >= pen) return vec3(0.0);
  vec3 tint = mix(uTint2, uTint, smoothstep(0.35, 0.65, uv.x));
  float wet = exp(-(pen - d) * 9.0);
  return outline(uv, depth) * (mix(tint, vec3(1.0), 0.35) * 0.9 + vec3(1.6) * wet);
}

// k is the color's own 0..1.
vec3 develop(vec3 full, vec3 lines, float k) {
  float from = 0.8 - 1.25 * k;
  return mix(lines * (1.0 - smoothstep(0.5, 1.0, k)), full, smoothstep(from, from + 0.45, sqrt(luma(full))));
}

vec3 drawn(vec3 full, vec2 uv, float depth) {
  vec2 cell = floor(uv * uRes / (7.0 * uRes.y / 1080.0));
  float d = reach(uv, depth) + 0.07 * (h21(cell) - 0.5);
  vec3 lines = penLines(uv, depth, d, uS / 1.353);
  float k = clamp((uS - 1.4) / 1.4, 0.0, 1.0);
  return k <= 0.0 ? lines : develop(full, lines, k);
}

void mainImage(const in vec4 inputColor, const in vec2 uv, const in float depth, out vec4 outputColor) {
  vec3 full = inputColor.rgb;
  vec3 c = full;
  if (uP <= 0.0) c = vec3(0.0);
  else if (uP < 1.0) c = drawn(full, uv, depth);
  outputColor = vec4(c, uP < 1.0 ? 1.0 : inputColor.a);
}
`;

export class IntroEffect extends Effect {
  constructor() {
    super("IntroEffect", fragment, {
      blendFunction: BlendFunction.NORMAL,
      // It samples the finished picture (bloom and all) around each pixel, so it needs its own pass.
      attributes: EffectAttribute.CONVOLUTION | EffectAttribute.DEPTH,
      uniforms: new Map<string, THREE.Uniform>([
        ["uP", new THREE.Uniform(0)],
        ["uS", new THREE.Uniform(0)],
        ["uRes", new THREE.Uniform(new THREE.Vector2(1, 1))],
        ["uInv", new THREE.Uniform(new THREE.Matrix4())],
        ["uTint", new THREE.Uniform(new THREE.Color("#ff4d5e"))],
        ["uTint2", new THREE.Uniform(new THREE.Color("#5b8cff"))],
      ]),
    });
  }

  /** The picture at ``progress`` (0 to 1) for this camera and screen (device px). */
  draw(progress: number, camera: THREE.Camera, width: number, height: number) {
    const u = this.uniforms;
    u.get("uP")!.value = progress;
    u.get("uS")!.value = progress * DRAW_S;
    (u.get("uRes")!.value as THREE.Vector2).set(width, height);
    camera.updateMatrixWorld();
    (u.get("uInv")!.value as THREE.Matrix4).multiplyMatrices(camera.matrixWorld, camera.projectionMatrixInverse);
  }

  tint(home: string, away: string) {
    (this.uniforms.get("uTint")!.value as THREE.Color).set(home);
    (this.uniforms.get("uTint2")!.value as THREE.Color).set(away);
  }
}
