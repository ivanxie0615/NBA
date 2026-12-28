import type { CSSProperties } from "react";

import { type Mark, MARK_WORD } from "@/lib/daily/copy";
import { COURT, MARKER, RIM, spotFor } from "@/lib/daily/court";
import { type Tier, TIERS } from "@/lib/daily/rules";

export interface Shot {
  q: number;
  tier: Tier;
  mark: Mark;
}

/** One shot's marker. The shape says the result; color never does so alone. */
export function ShotMark({ mark, label }: { mark: Mark; label?: string }) {
  const r = MARKER - 2;
  return (
    <g className={`mark mark--${mark}`}>
      {mark === "miss" ? (
        <>
          <path className="mark__halo" d="M-10 -10 L10 10 M10 -10 L-10 10" />
          <path className="mark__x" d="M-10 -10 L10 10 M10 -10 L-10 10" />
        </>
      ) : (
        <>
          <circle r={r} className="mark__disc" />
          {mark === "part" && <path className="mark__half" d={`M0 ${-r} A${r} ${r} 0 0 0 0 ${r} Z`} />}
          {mark === "void" ? (
            <path className="mark__dash" d="M-6 0 H6" />
          ) : (
            label && mark !== "part" && (
              <text className="mark__n" textAnchor="middle" y="6">
                {label}
              </text>
            )
          )}
        </>
      )}
    </g>
  );
}

// Where a circle of radius 322 around the rim meets the sidelines.
const DEEP_EDGE = `M0 0 V${Math.round(RIM.y + Math.sqrt(322 ** 2 - 250 ** 2))} A322 322 0 0 0 500 ${Math.round(RIM.y + Math.sqrt(322 ** 2 - 250 ** 2))} V0 Z`;

/** The marker on its own, for lists and the legend. */
export function MarkIcon({ mark, label }: { mark: Mark; label?: string }) {
  return (
    <svg viewBox="-18 -18 36 36" className="mark-icon" aria-hidden>
      <ShotMark mark={mark} label={label} />
    </svg>
  );
}

// Painted where no court line runs through them.
const POINTS: { tier: Tier; full: number; x: number; y: number }[] = [
  { tier: 0, full: 25, x: 250, y: 140 },
  { tier: 1, full: 50, x: 100, y: 125 },
  { tier: 2, full: 75, x: 250, y: 342 },
  { tier: 3, full: 100, x: 420, y: 425 },
];

/**
 * The flat half court. With `painted`, each zone shows its tier and what it's worth (the intro).
 * `fresh` is the shot just taken: it slides out from the rim to its spot, so a rarer pick travels
 * farther.
 */
export function Court({ shots, fresh, painted = false }: { shots: Shot[]; fresh?: number; painted?: boolean }) {
  const label = painted
    ? "Half court. Common picks are shots at the rim worth 25 points, Uncommon from mid-range 50, Rare from three 75, Legendary from near half court 100."
    : `Your shot chart. ${shots.map((s) => `Shot ${s.q + 1}: ${TIERS[s.tier]}, ${MARK_WORD[s.mark].toLowerCase()}`).join(". ") || "No shots yet"}.`;
  const last = shots.find((s) => s.q === fresh);
  const to = last && spotFor(last.tier, last.q);
  return (
    <svg viewBox={`-5 -5 ${COURT.width + 10} ${COURT.height + 10}`} role="img" aria-label={label} className="court">
      <rect width="500" height="470" className="court__deep" />
      {/* Inside about 32 feet is three-point paint; beyond it, Legendary range. */}
      <path d={DEEP_EDGE} className="court__arc" />
      <path d="M30 0 V141 A237.5 237.5 0 0 0 470 141 V0 Z" className="court__mid" />
      <rect x="170" width="160" height="190" className="court__paint" />
      <g className="court__lines">
        <rect width="500" height="470" />
        <path d="M30 0 V141 A237.5 237.5 0 0 0 470 141 V0" />
        <rect x="170" width="160" height="190" />
        <path d="M190 190 A60 60 0 0 0 310 190" />
        <path d="M190 470 A60 60 0 0 1 310 470" />
        <path d="M220 40 H280" />
        <circle cx={RIM.x} cy={RIM.y} r="8" />
      </g>
      {painted &&
        POINTS.map((p) => (
          <g key={p.tier} className={`court__worth court__worth--${p.tier}`} textAnchor="middle">
            <text x={p.x} y={p.y} className="court__points">
              {p.full}
            </text>
            <text x={p.x} y={p.y + 21} className="court__tier">
              {TIERS[p.tier]}
            </text>
          </g>
        ))}
      {last && to && <path key={`line-${fresh}`} className="court__track" pathLength={1} style={{ animationDuration: `${travelMs(last.tier)}ms` }} d={`M${RIM.x} ${RIM.y} L${to.x} ${to.y}`} />}
      {shots.map((s) => {
        const at = spotFor(s.tier, s.q);
        const isFresh = s.q === fresh;
        return (
          <g key={`${s.q}-${isFresh}`} transform={`translate(${at.x} ${at.y})`}>
            <g
              className={isFresh ? "shot shot--fresh" : "shot"}
              style={{ "--dx": `${RIM.x - at.x}px`, "--dy": `${RIM.y - at.y}px`, "--ms": `${travelMs(s.tier)}ms` } as CSSProperties}
            >
              <ShotMark mark={s.mark} label={String(s.q + 1)} />
            </g>
          </g>
        );
      })}
    </svg>
  );
}

/** Farther shots take longer, so the wait itself hints at the tier. */
export function travelMs(tier: Tier): number {
  return [350, 650, 950, 1300][tier];
}
