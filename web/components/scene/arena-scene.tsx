"use client";

import { PerformanceMonitor } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";
import { type BloomEffect as BloomEffectType, EffectPass } from "postprocessing";
import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

import { DRAW_S, useIntro } from "@/lib/intro";
import { frameCamera } from "@/lib/scene-framing";
import { hologramMatchup } from "@/lib/team-colors";
import { requireTeam } from "@/lib/teams";
import type { Phase } from "@/lib/scene-store";
import type { Side, SlateGame } from "@/lib/slate";

import { cameraOverride } from "./camera-override";
import { IntroEffect } from "./intro-effect";
import { LensEffect } from "./lens-effect";
import { Arena, type ArenaTeams } from "./arena";
import { Matchup } from "./matchup";
import { geometryFrom, pointsMaterial, rng, tickPoints } from "./points";

export interface ArenaSceneProps {
  /** Null: the room alone (no games to show). */
  game: SlateGame | null;
  phase: Phase;
  /** The team the user picked (its player shoots). */
  pick: Side | null;
  /** Whose numbers the results screen shows (the camera frames that player). */
  viewing: Side | null;
  /** Clicking a player picks its team. */
  pickable: boolean;
  reducedMotion: boolean;
}

const FOV = 35;
/** Deep navy rather than black, so the room reads behind the players. */
const BG = "#060b1f";

/** Dust in the arena's light: faint white motes around and behind the players, twinkling slowly. */
function StarField({ still }: { still: boolean }) {
  const { geometry, material } = useMemo(() => {
    const random = rng(42);
    const pos: number[] = [];
    const col: number[] = [];
    const size: number[] = [];
    const white = new THREE.Color("#ffffff");
    for (let i = 0; i < 900; i++) {
      const z = -1 - random() * 18;
      pos.push((random() - 0.5) * 26, random() * 9, z);
      const c = white.clone().multiplyScalar(0.12 + random() * 0.35);
      col.push(c.r, c.g, c.b);
      size.push(0.8 + random() * 1.6);
    }
    return { geometry: geometryFrom(pos, col, size), material: pointsMaterial(14, 0.55) };
  }, []);
  const ref = useRef<THREE.ShaderMaterial>(null);
  useFrame(({ clock, viewport }) => tickPoints(ref.current, viewport.dpr, still ? null : clock.elapsedTime));
  return (
    <points geometry={geometry} frustumCulled={false}>
      <shaderMaterial ref={ref} args={[material]} />
    </points>
  );
}

/** Runs ``work`` once the browser is idle (soon after the first frames), not in the first commit. */
function whenIdle(work: () => void): () => void {
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(work, { timeout: 1500 });
    return () => window.cancelIdleCallback(id);
  }
  const id = window.setTimeout(work, 200);
  return () => window.clearTimeout(id);
}

/**
 * A soft room reflected in the floor and players (no network fetch, unlike drei's presets).
 * Building it renders a small room six times and blurs it, so it waits until the browser is idle
 * after the scene first appears: on a phone that keeps it out of the first, already long, task.
 */
function Reflections() {
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  useEffect(
    () =>
      whenIdle(() => {
        const pmrem = new THREE.PMREMGenerator(gl);
        const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
        pmrem.dispose();
        scene.environment = env;
      }),
    [gl, scene],
  );
  useEffect(
    () => () => {
      scene.environment?.dispose();
      scene.environment = null;
    },
    [scene],
  );
  return null;
}

/**
 * Compiles the scene's shaders without blocking before they're first drawn: rendering pauses,
 * `compileAsync` links the programs (in parallel where the browser supports it), then rendering
 * resumes. Mount it *after* anything that brings new materials (the players arrive later): its
 * passive effect then runs after theirs, once their hologram materials are in place.
 */
function CompileFirst() {
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  const camera = useThree((s) => s.camera);
  const setFrameloop = useThree((s) => s.setFrameloop);
  // Pause before the next frame can draw (layout effects run before the browser paints)...
  useLayoutEffect(() => {
    setFrameloop("never");
    return () => setFrameloop("always");
  }, [setFrameloop]);
  // ...then compile once every material is assigned, and resume.
  useEffect(() => {
    let live = true;
    gl.compileAsync(scene, camera)
      .catch(() => {}) // a failed compile shows up as an error on the first draw instead
      .finally(() => live && setFrameloop("always"));
    return () => {
      live = false;
    };
  }, [gl, scene, camera, setFrameloop]);
  return null;
}

/** Lets the curtain go up (lib/intro.ts) once the scene is really running: a few frames drawn after
 * everything compiled and the reflections, which cost a hitch, are in. */
function SignalReady({ plain }: { plain: boolean }) {
  const markReady = useIntro((s) => s.markReady);
  const frames = useRef(0);
  const waited = useRef(0);
  useFrame(({ scene }, dt) => {
    waited.current += Math.min(dt, 0.1);
    if (!scene.environment && waited.current < 2) return;
    if (++frames.current === 4) markReady(plain);
  });
  return null;
}

/** Frames the players and drifts the camera slightly with the pointer (parallax). */
function CameraRig({ parallax }: { parallax: boolean }) {
  const size = useThree((s) => s.size);
  const framing = useMemo(() => frameCamera({ width: size.width, height: size.height }, FOV), [size]);
  const pointer = useRef({ x: 0, y: 0 });
  const eased = useRef({ x: 0, y: 0 });
  useEffect(() => {
    if (!parallax) return;
    const onMove = (e: PointerEvent) => {
      pointer.current = { x: (e.clientX / window.innerWidth) * 2 - 1, y: (e.clientY / window.innerHeight) * 2 - 1 };
    };
    window.addEventListener("pointermove", onMove);
    return () => window.removeEventListener("pointermove", onMove);
  }, [parallax]);
  const home = useRef({ position: new THREE.Vector3(), target: new THREE.Vector3() });
  useFrame(({ clock, camera: sceneCamera }, dt) => {
    const camera = sceneCamera as THREE.PerspectiveCamera;
    const k = Math.min(1, dt * 2.5);
    eased.current.x += ((parallax ? pointer.current.x : 0) - eased.current.x) * k;
    eased.current.y += ((parallax ? pointer.current.y : 0) - eased.current.y) * k;
    const { distance, x, y } = framing;
    // Move the camera a little with the pointer but keep looking at the same spot, so the
    // players shift against the stars: that's what reads as depth.
    const h = home.current;
    h.position.set(x + eased.current.x * 0.3, y + 0.12 - eased.current.y * 0.12, distance);
    h.target.set(x, y, 0);
    // The cinematic takes over by blending toward its shot (camera-override.ts).
    const o = cameraOverride;
    const w = o.weight;
    camera.position.lerpVectors(h.position, o.position, w);
    const target = h.target.lerp(o.target, w);
    if (o.shake > 0) {
      const t = clock.elapsedTime * 60;
      camera.position.x += Math.sin(t * 1.7) * 0.025 * o.shake;
      camera.position.y += Math.sin(t * 2.3) * 0.02 * o.shake;
    }
    camera.lookAt(target);
    const fov = FOV + (o.fov - FOV) * w;
    if (Math.abs(camera.fov - fov) > 1e-3) {
      camera.fov = fov;
      camera.updateProjectionMatrix();
    }
  });
  return null;
}

type PostState = "on" | "fade-in" | "off";

function Stage({ game, phase, pick, viewing, pickable, reducedMotion, post }: ArenaSceneProps & { post: PostState }) {
  const size = useThree((s) => s.size);
  const framing = useMemo(() => frameCamera({ width: size.width, height: size.height }, FOV), [size]);
  // The room takes on the matchup's colors (crowd, court paint, ribbon boards, scoreboard).
  const teams = useMemo<ArenaTeams | null>(() => {
    if (!game) return null;
    const home = requireTeam(game.home.teamId);
    const away = requireTeam(game.away.teamId);
    const holo = hologramMatchup(home, away);
    const team = (t: typeof home, glow: string) => ({
      glow,
      paint: t.colors.primary,
      trim: t.colors.secondary,
      tertiary: t.colors.tertiary,
      abbr: t.abbr,
      name: t.name,
      city: t.city,
    });
    return { away: team(away, holo.away.color), home: team(home, holo.home.color) };
  }, [game]);

  return (
    <>
      <color attach="background" args={[BG]} />
      <fog attach="fog" args={[BG, 14, 58]} />
      <Reflections />
      {/* Key from the upper left in front, a cooler fill from the right, a back light for the outline,
          and a sky/floor fill so the court reads. */}
      <ambientLight intensity={0.25} />
      <hemisphereLight args={["#8fa8ff", "#3a2614", 0.55]} />
      <directionalLight position={[-3, 4, 5]} intensity={2.1} color="#fff6ee" />
      <directionalLight position={[4, 2, 3]} intensity={0.55} color="#dbe6ff" />
      <directionalLight position={[0, 3, -4]} intensity={1.2} color="#cfdcff" />
      {/* The arena's overhead lights: high and a little behind the players, the one light that casts
          shadows. Each player's own animated shadow falls forward from his feet onto the court, in
          view (from in front, a shadow behind him hides behind his body), which is what makes him
          read as standing on it. The shadow camera covers center court only. */}
      <directionalLight
        position={[-2, 9, -4.2]}
        intensity={0.35}
        color="#fff6ee"
        castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
        shadow-radius={4}
        shadow-camera-left={-4}
        shadow-camera-right={4}
        shadow-camera-top={3.5}
        shadow-camera-bottom={-3.5}
        shadow-camera-near={1}
        shadow-camera-far={20}
      />
      <CameraRig parallax={!reducedMotion} />
      <Arena teams={teams} still={reducedMotion} />
      <StarField still={reducedMotion} />
      <CompileFirst />

      <Suspense fallback={null}>
        {game && (
          <Matchup
            game={game}
            phase={phase}
            pick={pick}
            viewing={viewing}
            pickable={pickable}
            reducedMotion={reducedMotion}
            playerX={framing.playerX}
          />
        )}
        {/* After the players, so it compiles their hologram materials (a new game brings new ones). */}
        {game && <CompileFirst key={game.gameId} />}
        <SignalReady plain={post === "off"} />
      </Suspense>

      {/* Phones start without post-processing; slow devices drop it (ArenaScene below). */}
      {post !== "off" && <Post fadeIn={post === "fade-in"} lens={!reducedMotion} glow={teams && { home: teams.home.glow, away: teams.away.glow }} />}
    </>
  );
}

const BLOOM = 1.05;

function switchPass(pass: EffectPass, on: boolean) {
  pass.enabled = on;
}

/** Bloom and vignette. ``fadeIn`` eases the bloom up from nothing, so turning it on mid-session
 * reads as the glow warming up rather than popping in. */
function Post({ fadeIn, lens: withLens, glow }: { fadeIn: boolean; lens: boolean; glow: { home: string; away: string } | null }) {
  // The opening's drawing (intro-effect.ts), in a pass of its own (merged with the bloom, the glow
  // would be added on top of it), switched off once the scene is drawn.
  const sceneCamera = useThree((s) => s.camera);
  const { intro, introPass } = useMemo(() => {
    const effect = new IntroEffect();
    return { intro: effect, introPass: new EffectPass(sceneCamera, effect) };
  }, [sceneCamera]);
  useEffect(() => () => introPass.dispose(), [introPass]);
  useEffect(() => {
    if (glow) intro.tint(glow.home, glow.away);
  }, [intro, glow]);
  useFrame(({ camera, size, viewport }) => {
    const { stage, drawingSince } = useIntro.getState();
    const on = stage !== "done";
    switchPass(introPass, on);
    if (!on) return;
    const progress = stage === "drawing" ? (performance.now() - drawingSince) / (DRAW_S * 1000) : 0;
    intro.draw(Math.min(1, progress), camera, size.width * viewport.dpr, size.height * viewport.dpr);
  });
  // The cursor lens (lens-effect.ts): on while the cursor moves over the scene, gone a second after it stops.
  const lens = useMemo(() => new LensEffect(), []);
  useEffect(() => () => lens.dispose(), [lens]);
  const seen = useRef({ x: 9, y: 9, at: -10 });
  useFrame(({ pointer, size, viewport, clock }, dt) => {
    const u = lens.uniforms;
    const p = seen.current;
    if (pointer.x !== p.x || pointer.y !== p.y) Object.assign(p, { x: pointer.x, y: pointer.y, at: clock.elapsedTime });
    const live = withLens && clock.elapsedTime - p.at < 1.2 && Math.abs(pointer.x) < 1 && Math.abs(pointer.y) < 1;
    const strength = u.get("uStrength")!;
    strength.value += ((live ? 1 : 0) - strength.value) * Math.min(1, dt * 6);
    (u.get("uMouse")!.value as THREE.Vector2).set(pointer.x * 0.5 + 0.5, pointer.y * 0.5 + 0.5);
    (u.get("uRes")!.value as THREE.Vector2).set(size.width * viewport.dpr, size.height * viewport.dpr);
    u.get("uRadius")!.value = 60 * (size.height / 1080) * viewport.dpr;
    u.get("uClock")!.value = clock.elapsedTime;
  });
  const bloom = useRef<BloomEffectType>(null);
  // Fixed for the component's life: the Bloom wrapper rebuilds its effect when props change.
  const [start] = useState(fadeIn ? 0 : BLOOM);
  const level = useRef(start);
  useFrame((_, dt) => {
    if (!bloom.current || level.current >= BLOOM) return;
    level.current = Math.min(BLOOM, level.current + dt * 2);
    bloom.current.intensity = level.current;
  });
  return (
    <EffectComposer multisampling={0}>
      <Bloom ref={bloom} mipmapBlur intensity={start} luminanceThreshold={0.66} luminanceSmoothing={0.12} radius={0.72} />
      <Vignette offset={0.3} darkness={0.7} />
      {/* Before the lens: the last pass is the one that draws to the screen, so it must stay on. */}
      <primitive object={introPass} dispose={null} />
      <primitive object={lens} dispose={null} />
    </EffectComposer>
  );
}

/** Calls ``onFrame`` on every drawn frame (the phone's bloom decision counts them). */
function FrameCounter({ onFrame }: { onFrame: () => void }) {
  useFrame(() => onFrame());
  return null;
}

/** Phones: start light (density 1, no post-processing) and add the glow once frames keep up. */
const PHONE = "(max-width: 767px)";
/** How long a phone must run smoothly (and how smoothly) before the glow is added. */
const UPGRADE_AFTER_MS = 8000;
const UPGRADE_MIN_FPS = 50;

export default function ArenaScene(props: ArenaSceneProps) {
  // This module only loads in the browser (dynamic, ssr: false), so the media query is safe here.
  const [phone] = useState(() => window.matchMedia(PHONE).matches);
  // Start a little under the screen's density and adapt: up on fast devices, down to 1 on slow
  // ones, and without post-processing if it keeps struggling.
  const [dpr, setDpr] = useState(phone ? 1 : 1.5);
  const [post, setPost] = useState<PostState>(phone ? "off" : "on");
  const health = useRef({ frames: 0, since: 0, declined: false });
  const countFrame = useCallback(() => {
    const h = health.current;
    if (!h.since) h.since = performance.now();
    else h.frames++;
  }, []);

  // A phone gets bloom only after a sustained stretch of smooth frames, not on the first good
  // reading: compiling it costs a hitch, worth paying once the scene has settled and the phone has
  // shown it can afford the extra passes every frame.
  useEffect(() => {
    if (!phone) return;
    const id = window.setTimeout(() => {
      const h = health.current;
      const fps = h.since ? (h.frames * 1000) / (performance.now() - h.since) : 0;
      if (!h.declined && fps >= UPGRADE_MIN_FPS) setPost("fade-in");
    }, UPGRADE_AFTER_MS);
    return () => window.clearTimeout(id);
  }, [phone]);

  return (
    <Canvas
      dpr={dpr}
      camera={{ position: [0, 1.4, 6], fov: FOV, near: 0.1, far: 80 }}
      gl={{ antialias: false, powerPreference: "high-performance" }}
      shadows
      aria-hidden
    >
      <PerformanceMonitor
        flipflops={3}
        onIncline={() => setDpr(Math.min(1.75, window.devicePixelRatio))}
        onDecline={() => {
          health.current.declined = true;
          setDpr(1);
        }}
        onFallback={() => {
          health.current.declined = true;
          setDpr(1);
          setPost("off");
          useIntro.setState({ plain: true });
        }}
      />
      {phone && <FrameCounter onFrame={countFrame} />}
      <Stage {...props} post={post} />
    </Canvas>
  );
}
