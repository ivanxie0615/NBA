"use client";

import { OrbitControls, useTexture } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useState } from "react";
import * as THREE from "three";

import { Player } from "@/components/scene/player";
import { NO_POSTURE } from "@/components/scene/posture";
import type { JerseyDetail } from "@/components/scene/tint-material";
import { hologramColor } from "@/lib/team-colors";
import { requireTeam } from "@/lib/teams";

// Cache-busted: the test build is rewritten in place while iterating.
const EDGE_URL = `/textures/player/uniform_edge.png?v=${Date.now()}`;
const HQ_URL = `/dev-tmp/player_hq.glb?v=${Date.now()}`;

/** Camera framings: 1 chest, 2 upper body, 3 full body (about the site's distance). */
const VIEWS: Record<string, { pos: [number, number, number]; target: [number, number, number] }> = {
  "1": { pos: [0, 1.38, 0.95], target: [0, 1.36, 0] },
  "4": { pos: [0, 1.46, 0.55], target: [0, 1.46, 0] },
  "5": { pos: [0, 1.72, 0.62], target: [0, 1.56, 0] }, // collar, from a little above
  "6": { pos: [0.75, 1.68, 0.45], target: [0.17, 1.5, 0] }, // left shoulder and armhole
  "2": { pos: [0, 1.4, 1.7], target: [0, 1.3, 0] },
  "3": { pos: [0, 1.15, 4.2], target: [0, 1.0, 0] },
};

function Framing({ view, back }: { view: string; back: boolean }) {
  const camera = useThree((s) => s.camera);
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null;
  useEffect(() => {
    const v = VIEWS[view] ?? VIEWS["2"];
    camera.position.set(v.pos[0], v.pos[1], back ? -v.pos[2] : v.pos[2]);
    controls?.target.set(...v.target);
    controls?.update();
  }, [camera, controls, view, back]);
  return null;
}

function Subject({ team, alt, holo, upgraded, mask, bind, raw }: { team: string; alt: boolean; holo: boolean; upgraded: boolean; mask: boolean; bind: boolean; raw: boolean }) {
  // The upgraded build (`--torso-weights --tex 2048`) carries its own 2048 textures.
  const edgeTex = useTexture(EDGE_URL);
  const edgeMap = useMemo(() => {
    const t = edgeTex.clone();
    t.flipY = false; // glTF UV convention
    t.colorSpace = THREE.NoColorSpace;
    t.generateMipmaps = false; // UV islands are packed edge to edge
    t.minFilter = THREE.LinearFilter;
    t.needsUpdate = true;
    return t;
  }, [edgeTex]);
  const detail = useMemo<JerseyDetail | undefined>(
    () => (upgraded ? { letteringPx: 1024, outline: true, fabric: true, edgeMap } : undefined),
    [upgraded, edgeMap],
  );
  const t = requireTeam(team);
  const jersey = alt ? t.jersey.alt : t.jersey.primary;
  return (
    <Player
      colors={jersey}
      chestText={t.jersey.chest_text}
      number={t.jersey.number}
      hologram={holo ? hologramColor(jersey) : null}
      clip={bind ? "none" : "Idle"}
      posture={bind || raw ? NO_POSTURE : undefined}
      idleVariety={false}
      detail={detail}
      modelUrl={upgraded ? HQ_URL : undefined}
      debugMask={mask}
    />
  );
}

export default function JerseyScene() {
  const p = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
  const team = (p?.get("team") ?? "BOS").toUpperCase();
  const alt = Boolean(p?.has("alt"));
  const holo = p?.get("look") === "holo";
  const mask = Boolean(p?.has("mask"));
  // `?bind=1`: no clip and no posture correction (the bind pose).
  const bind = Boolean(p?.has("bind"));
  // `?raw=1`: the Idle clip without the posture correction.
  const raw = Boolean(p?.has("raw"));
  // Keys: d toggles the upgrades, b the back, 1-3 the framing.
  const [upgraded, setUpgraded] = useState(Boolean(p?.has("detail")));
  const [back, setBack] = useState(false);
  const [view, setView] = useState("2");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "d") setUpgraded((u) => !u);
      else if (e.key === "b") setBack((b) => !b);
      else if (VIEWS[e.key]) setView(e.key);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <>
      <Canvas dpr={[1, 2]} camera={{ position: [0, 1.4, 1.7], fov: 40 }} className="absolute! inset-0">
        <color attach="background" args={[holo ? "#05070a" : "#1a1b1f"]} />
        <hemisphereLight args={["#ffffff", "#3a3026", 1.1]} />
        <directionalLight position={[3, 6, 5]} intensity={2.2} />
        <directionalLight position={[-4, 3, -4]} intensity={0.8} />
        <Suspense fallback={null}>
          <Subject team={team} alt={alt} holo={holo} upgraded={upgraded} mask={mask} bind={bind} raw={raw} />
        </Suspense>
        <OrbitControls makeDefault />
        <Framing view={view} back={back} />
      </Canvas>
      <div className="pointer-events-none absolute bottom-3 left-3 font-mono text-xs text-white/80">
        {upgraded ? "UPGRADED (exact edge, team trim, side stripes, outline, torso weights, 2048)" : "CURRENT (shipped)"}
      </div>
    </>
  );
}
