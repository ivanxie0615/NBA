/**
 * Bake the jersey edge (docs/ASSET_PIPELINE.md section 5):
 *
 *   pnpm assets:edge   # base texture + mesh -> public/textures/player/uniform_edge.png
 *
 * Every texel of the base texture is classified as fabric (the model's white uniform: bright and
 * unsaturated) or not (skin, hair, socks, shoes), exactly as Meshy painted it. Specks smaller than
 * MIN_SPECK texels are flipped to their surroundings. Then each texel gets its signed distance, in
 * 3D along the body, to the fabric/skin boundary: positive on the fabric. The shader colors the
 * uniform where the distance is positive (so it stops exactly at the model's own edge, antialiased)
 * and draws the collar and armhole trim as bands of exact width inside it.
 *
 * Stored in R as 128 + 4 * millimeters (so +-32 mm at 0.25 mm steps), 2048 square, with the gutters
 * between UV islands filled from their neighbors so texture filtering never reads garbage.
 */
import path from "node:path";
import { fileURLToPath } from "node:url";

import { NodeIO } from "@gltf-transform/core";
import { ALL_EXTENSIONS } from "@gltf-transform/extensions";
import sharp from "sharp";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const TEXTURE = path.join(repoRoot, "assets-src/base/textures/texture_0.png");
const MESH = path.join(repoRoot, "assets-src/base/meshy_rigged.glb");
const OUTPUT = path.join(repoRoot, "web/public/textures/player/uniform_edge.png");
const PLAYER_HEIGHT_M = 1.98;
/** Fabric: sRGB saturation below this and value above VALUE (skin is well above 0.3). */
const SATURATION = 0.2;
const VALUE = 0.36;
/** Only the uniform's heights (meters): above the socks, below the face. */
const ZONE_Y = [0.5, 1.8] as const;
/** Connected patches smaller than this (texels) take the class around them. */
const MIN_SPECK = 120;
/** Distances are stored up to this (meters). */
const RANGE_M = 0.032;
/** Two neighboring texels are next to each other on the body only if this close (meters). */
const ADJACENT_M = 0.004;
/**
 * The painted edge is smoothed before the distance is measured: near it, each texel takes the
 * class of the majority of fabric/skin texels within a Gaussian of this many meters (3D), which
 * irons out notches and specks a few millimeters across without moving the edge.
 */
const SMOOTH_SIGMA_M = 0.007;

export function encodeMm(dM: number): number {
  return Math.max(0, Math.min(255, Math.round(128 + 4 * dM * 1000)));
}

async function main() {
  const { data: tex, info } = await sharp(TEXTURE).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const size = info.width;
  const doc = await new NodeIO().registerExtensions(ALL_EXTENSIONS).read(MESH);
  const prim = doc.getRoot().listMeshes()[0].listPrimitives()[0];
  const pos = prim.getAttribute("POSITION")!.getArray()!;
  const uv = prim.getAttribute("TEXCOORD_0")!.getArray()!;
  const idx = prim.getIndices()!.getArray()!;
  const nV = pos.length / 3;
  let [x0, y0, z0, x1, y1, z1] = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
  for (let v = 0; v < nV; v++) {
    [x0, x1] = [Math.min(x0, pos[v * 3]), Math.max(x1, pos[v * 3])];
    [y0, y1] = [Math.min(y0, pos[v * 3 + 1]), Math.max(y1, pos[v * 3 + 1])];
    [z0, z1] = [Math.min(z0, pos[v * 3 + 2]), Math.max(z1, pos[v * 3 + 2])];
  }
  const k = PLAYER_HEIGHT_M / (y1 - y0);
  const [cx, cz] = [(x0 + x1) / 2, (z0 + z1) / 2];

  // Rasterize the mesh in UV space: each covered texel's 3D position (meters, feet at 0).
  const n = size * size;
  const P = new Float32Array(n * 3);
  const covered = new Uint8Array(n);
  for (let t = 0; t < idx.length; t += 3) {
    const [a, b, c] = [idx[t], idx[t + 1], idx[t + 2]];
    const [ax, ay, bx, by, qx, qy] = [a, b, c].flatMap((v) => [uv[v * 2] * size, uv[v * 2 + 1] * size]);
    const area = (bx - ax) * (qy - ay) - (qx - ax) * (by - ay);
    if (Math.abs(area) < 1e-12) continue;
    const xa = Math.max(0, Math.floor(Math.min(ax, bx, qx)));
    const xb = Math.min(size - 1, Math.ceil(Math.max(ax, bx, qx)));
    const ya = Math.max(0, Math.floor(Math.min(ay, by, qy)));
    const yb = Math.min(size - 1, Math.ceil(Math.max(ay, by, qy)));
    for (let y = ya; y <= yb; y++)
      for (let x = xa; x <= xb; x++) {
        const [sx, sy] = [x + 0.5, y + 0.5];
        const w0 = ((bx - sx) * (qy - sy) - (qx - sx) * (by - sy)) / area;
        const w1 = ((qx - sx) * (ay - sy) - (ax - sx) * (qy - sy)) / area;
        const w2 = 1 - w0 - w1;
        if (w0 < -0.02 || w1 < -0.02 || w2 < -0.02) continue;
        const o = y * size + x;
        covered[o] = 1;
        const l = (i: number) => pos[a * 3 + i] * w0 + pos[b * 3 + i] * w1 + pos[c * 3 + i] * w2;
        P[o * 3] = (l(0) - cx) * k;
        P[o * 3 + 1] = (l(1) - y0) * k;
        P[o * 3 + 2] = (l(2) - cz) * k;
      }
  }

  // Classify, in the zone.
  const fabric = new Uint8Array(n);
  const zone = new Uint8Array(n);
  for (let o = 0; o < n; o++) {
    if (!covered[o]) continue;
    const y = P[o * 3 + 1];
    if (y < ZONE_Y[0] || y > ZONE_Y[1]) continue;
    zone[o] = 1;
    const [r, g, b] = [tex[o * 3], tex[o * 3 + 1], tex[o * 3 + 2]];
    const hi = Math.max(r, g, b);
    const sat = hi ? (hi - Math.min(r, g, b)) / hi : 0;
    fabric[o] = sat < SATURATION && hi / 255 > VALUE ? 1 : 0;
  }

  // Remove specks: small 4-connected patches (within the zone, texels adjacent on the body) flip.
  const near = (o: number, q: number) =>
    zone[q] &&
    Math.hypot(P[o * 3] - P[q * 3], P[o * 3 + 1] - P[q * 3 + 1], P[o * 3 + 2] - P[q * 3 + 2]) < ADJACENT_M;
  const seen = new Uint8Array(n);
  let flipped = 0;
  const stack: number[] = [];
  const patch: number[] = [];
  for (let s = 0; s < n; s++) {
    if (!zone[s] || seen[s]) continue;
    const cls = fabric[s];
    patch.length = 0;
    stack.push(s);
    seen[s] = 1;
    while (stack.length) {
      const o = stack.pop()!;
      patch.push(o);
      const x = o % size;
      for (const q of [o - size, o + size, x > 0 ? o - 1 : -1, x < size - 1 ? o + 1 : -1]) {
        if (q < 0 || q >= n || seen[q] || fabric[q] !== cls || !near(o, q)) continue;
        seen[q] = 1;
        stack.push(q);
      }
    }
    // A patch cut by a UV island border can look small; only flip ones well inside an island.
    if (patch.length < MIN_SPECK) {
      for (const o of patch) fabric[o] = cls ? 0 : 1;
      flipped += patch.length;
    }
  }

  // Smooth the edge: near the raw boundary, re-class each texel by a Gaussian-weighted majority.
  const rawEdge = new Uint8Array(n);
  for (let o = 0; o < n; o++) {
    if (!zone[o]) continue;
    const x = o % size;
    for (const q of [x < size - 1 ? o + 1 : -1, o + size < n ? o + size : -1])
      if (q >= 0 && zone[q] && fabric[q] !== fabric[o] && near(o, q)) rawEdge[o] = rawEdge[q] = 1;
  }
  const sc = SMOOTH_SIGMA_M * 2;
  const samples = new Map<string, number[]>(); // every other texel: x, y, z, class
  const sk = (x: number, y: number, z: number) => `${Math.floor(x / sc)},${Math.floor(y / sc)},${Math.floor(z / sc)}`;
  for (let o = 0; o < n; o++) {
    if (!zone[o] || ((o % size) & 1) || ((Math.floor(o / size)) & 1)) continue;
    const key = sk(P[o * 3], P[o * 3 + 1], P[o * 3 + 2]);
    (samples.get(key) ?? samples.set(key, []).get(key)!).push(P[o * 3], P[o * 3 + 1], P[o * 3 + 2], fabric[o]);
  }
  // Texels within 2 sigma of the raw edge (found by growing the edge set over the grid).
  const edgeCells = new Set<string>();
  for (let o = 0; o < n; o++) if (rawEdge[o]) edgeCells.add(sk(P[o * 3], P[o * 3 + 1], P[o * 3 + 2]));
  const smoothed = fabric.slice();
  const inv2s2 = 1 / (2 * SMOOTH_SIGMA_M * SMOOTH_SIGMA_M);
  for (let o = 0; o < n; o++) {
    if (!zone[o]) continue;
    const [x, y, z] = [P[o * 3], P[o * 3 + 1], P[o * 3 + 2]];
    const [gx, gy, gz] = [Math.floor(x / sc), Math.floor(y / sc), Math.floor(z / sc)];
    let close = false;
    for (let dx = -1; dx <= 1 && !close; dx++)
      for (let dy = -1; dy <= 1 && !close; dy++)
        for (let dz = -1; dz <= 1 && !close; dz++) close = edgeCells.has(`${gx + dx},${gy + dy},${gz + dz}`);
    if (!close) continue;
    let w = 0;
    let acc = 0;
    for (let dx = -1; dx <= 1; dx++)
      for (let dy = -1; dy <= 1; dy++)
        for (let dz = -1; dz <= 1; dz++) {
          const pts = samples.get(`${gx + dx},${gy + dy},${gz + dz}`);
          if (!pts) continue;
          for (let i = 0; i < pts.length; i += 4) {
            const g = Math.exp(-((pts[i] - x) ** 2 + (pts[i + 1] - y) ** 2 + (pts[i + 2] - z) ** 2) * inv2s2);
            w += g;
            acc += g * pts[i + 3];
          }
        }
    if (w > 0) smoothed[o] = acc / w > 0.5 ? 1 : 0;
  }
  fabric.set(smoothed);

  // Boundary points: midpoints between body-adjacent texels of different class.
  const cell = 0.008;
  const grid = new Map<string, number[]>();
  const gk = (x: number, y: number, z: number) => `${Math.floor(x / cell)},${Math.floor(y / cell)},${Math.floor(z / cell)}`;
  let points = 0;
  for (let o = 0; o < n; o++) {
    if (!zone[o]) continue;
    const x = o % size;
    for (const q of [x < size - 1 ? o + 1 : -1, o + size < n ? o + size : -1]) {
      if (q < 0 || !zone[q] || fabric[q] === fabric[o] || !near(o, q)) continue;
      const m = [0, 1, 2].map((i) => (P[o * 3 + i] + P[q * 3 + i]) / 2);
      const key = gk(m[0], m[1], m[2]);
      (grid.get(key) ?? grid.set(key, []).get(key)!).push(m[0], m[1], m[2]);
      points++;
    }
  }

  // Signed distance per texel.
  const out = Buffer.alloc(n * 3);
  const done = new Uint8Array(n);
  const reach = Math.ceil(RANGE_M / cell);
  for (let o = 0; o < n; o++) {
    if (!covered[o]) continue;
    done[o] = 1;
    if (!zone[o]) {
      out[o * 3] = encodeMm(-RANGE_M); // outside the uniform's heights: never fabric
      continue;
    }
    const [x, y, z] = [P[o * 3], P[o * 3 + 1], P[o * 3 + 2]];
    const [gx, gy, gz] = [Math.floor(x / cell), Math.floor(y / cell), Math.floor(z / cell)];
    let best = RANGE_M * RANGE_M;
    for (let dx = -reach; dx <= reach; dx++)
      for (let dy = -reach; dy <= reach; dy++)
        for (let dz = -reach; dz <= reach; dz++) {
          const pts = grid.get(`${gx + dx},${gy + dy},${gz + dz}`);
          if (!pts) continue;
          for (let i = 0; i < pts.length; i += 3) {
            const d2 = (pts[i] - x) ** 2 + (pts[i + 1] - y) ** 2 + (pts[i + 2] - z) ** 2;
            if (d2 < best) best = d2;
          }
        }
    out[o * 3] = encodeMm((fabric[o] ? 1 : -1) * Math.sqrt(best));
  }

  // Fill the gutters between islands from covered neighbors.
  for (let pass = 0; pass < 12; pass++) {
    const fill: [number, number][] = [];
    for (let o = 0; o < n; o++) {
      if (done[o]) continue;
      const x = o % size;
      for (const q of [o - 1, o + 1, o - size, o + size]) {
        if (q < 0 || q >= n || !done[q] || (q === o - 1 && x === 0) || (q === o + 1 && x === size - 1)) continue;
        fill.push([o, out[q * 3]]);
        break;
      }
    }
    for (const [o, v] of fill) {
      out[o * 3] = v;
      done[o] = 1;
    }
  }
  for (let o = 0; o < n; o++) if (!done[o]) out[o * 3] = encodeMm(-RANGE_M);
  for (let o = 0; o < n; o++) out[o * 3 + 1] = out[o * 3 + 2] = out[o * 3];

  await sharp(out, { raw: { width: size, height: size, channels: 3 } })
    .toColourspace("b-w")
    .png({ compressionLevel: 9 })
    .toFile(OUTPUT);
  console.log(`specks flipped: ${flipped} texels; boundary points: ${points}; wrote ${path.relative(repoRoot, OUTPUT)}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
