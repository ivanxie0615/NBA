"use client";

import { OrbitControls, useGLTF } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo } from "react";
import * as THREE from "three";
import { clone as cloneSkinned } from "three/addons/utils/SkeletonUtils.js";

import { PLAYER_HEIGHT_M, PLAYER_MODEL_URL } from "@/lib/scene-config";

const RAW_URL = "/dev-tmp/meshy_base.glb";
const X = [-1.8, -0.6, 0.6, 1.8];

function params() {
  return typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
}

/** Meshy's raw output: scaled to the player's height, feet on the floor, centered. */
function RawModel() {
  const gltf = useGLTF(RAW_URL);
  const scene = useMemo(() => {
    const s = gltf.scene.clone(true);
    const box = new THREE.Box3().setFromObject(s);
    const size = box.getSize(new THREE.Vector3());
    const k = PLAYER_HEIGHT_M / size.y;
    s.scale.setScalar(k);
    const c = box.getCenter(new THREE.Vector3());
    s.position.set(X[0] - c.x * k, -box.min.y * k, -c.z * k);
    return s;
  }, [gltf]);
  return <primitive object={scene} />;
}

function ShippedModel({ x, animate, hiRes }: { x: number; animate: boolean; hiRes: boolean }) {
  const shipped = useGLTF(PLAYER_MODEL_URL);
  const raw = useGLTF(RAW_URL);
  const { scene, mixer } = useMemo(() => {
    const s = cloneSkinned(shipped.scene);
    s.position.x = x;
    if (hiRes) {
      // Same mesh and UVs as the raw model, so its 2048 textures fit as they are.
      let rawMat: THREE.MeshStandardMaterial | undefined;
      raw.scene.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!rawMat && m.isMesh) rawMat = m.material as THREE.MeshStandardMaterial;
      });
      s.traverse((o) => {
        const m = o as THREE.SkinnedMesh;
        if (m.isSkinnedMesh && rawMat) m.material = rawMat;
      });
    }
    const mx = new THREE.AnimationMixer(s);
    return { scene: s, mixer: mx };
  }, [shipped, raw, x, hiRes]);

  const p = params();
  const clipName = p?.get("clip") ?? "Idle";
  const fixedT = p?.has("t") ? Number(p.get("t")) : null;

  useEffect(() => {
    if (!animate) return;
    const clip = shipped.animations.find((a) => a.name === clipName) ?? shipped.animations[0];
    const action = mixer.clipAction(clip);
    action.play();
    if (fixedT !== null) mixer.setTime(fixedT);
    return () => {
      action.stop();
    };
  }, [animate, clipName, fixedT, mixer, shipped]);

  useFrame((_, dt) => {
    if (animate && fixedT === null) mixer.update(dt);
  });
  return <primitive object={scene} />;
}

/** Keys 1-4 frame that figure's head, 0 the full row (no reload). */
function KeyFraming() {
  const camera = useThree((s) => s.camera);
  const controls = useThree((s) => s.controls) as unknown as {
    target: THREE.Vector3;
    update: () => void;
  } | null;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const n = Number(e.key);
      if (Number.isNaN(n) || n > 4) return;
      const pos = n === 0 ? [0, 1.2, 5.2] : [X[n - 1], 1.78, 0.75];
      const tgt = n === 0 ? [0, 1.0, 0] : [X[n - 1], 1.75, 0];
      camera.position.set(pos[0], pos[1], pos[2]);
      controls?.target.set(tgt[0], tgt[1], tgt[2]);
      controls?.update();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [camera, controls]);
  return null;
}

export default function CompareScene() {
  const p = params();
  // `?close=1` frames the heads and shoulders; `?face=N` zooms on figure N (0-3).
  const close = Boolean(p?.has("close"));
  const face = p?.has("face") ? Number(p.get("face")) : null;
  const camPos: [number, number, number] =
    face !== null ? [X[face], 1.78, 0.75] : close ? [0, 1.6, 2.6] : [0, 1.2, 5.2];
  const target: [number, number, number] =
    face !== null ? [X[face], 1.75, 0] : close ? [0, 1.55, 0] : [0, 1.0, 0];
  return (
    <Canvas dpr={[1, 2]} camera={{ position: camPos, fov: 40 }} className="absolute! inset-0">
      <color attach="background" args={["#1a1b1f"]} />
      <hemisphereLight args={["#ffffff", "#3a3026", 1.1]} />
      <directionalLight position={[3, 6, 5]} intensity={2.2} />
      <directionalLight position={[-4, 3, -4]} intensity={0.8} />
      <Suspense fallback={null}>
        <RawModel />
        <ShippedModel x={X[1]} animate={false} hiRes={false} />
        <ShippedModel x={X[2]} animate hiRes={false} />
        <ShippedModel x={X[3]} animate hiRes />
      </Suspense>
      <OrbitControls makeDefault target={target} />
      <KeyFraming />
    </Canvas>
  );
}
