import { EXAMPLE, EXAMPLE_PREDICTION } from "@/lib/story";
import { type HologramSide, hologramMatchup } from "@/lib/team-colors";
import { requireTeam, type Team } from "@/lib/teams";

const home = requireTeam(EXAMPLE.home);
const away = requireTeam(EXAMPLE.away);
const sides = hologramMatchup(home, away);
const homePct = Math.round(EXAMPLE_PREDICTION * 100);

/** A generic jersey in the team's colors, with its city and number: no logos or wordmark artwork. */
function Jersey({ team, side, pct }: { team: Team; side: HologramSide; pct: number }) {
  const { base, trim, text } = side.jersey;
  return (
    <div className="story-jersey" data-pick={pct > 50 || undefined} style={{ color: side.color }}>
      <svg viewBox="0 0 120 132" aria-hidden>
        <path
          d="M34 6 H45 Q60 36 75 6 H86 Q86 36 105 44 V126 H15 V44 Q34 36 34 6 Z"
          fill={base}
          stroke={trim}
          strokeWidth="3"
          strokeLinejoin="round"
        />
        <text x="60" y="58" textAnchor="middle" fontSize="12" fontWeight="800" fill={text}>
          {team.jersey.chest_text}
        </text>
        <text x="60" y="104" textAnchor="middle" fontSize="44" fontWeight="900" fill={text}>
          {team.jersey.number}
        </text>
      </svg>
      <p>
        {team.name} <b className="tabular">{pct}%</b>
      </p>
    </div>
  );
}

/** Chapter 5's visual: the example game's two jerseys and their win chances. */
export function MatchupJerseys() {
  return (
    <figure className="story-panel story-matchup">
      <div className="story-matchup__teams">
        <Jersey team={away} side={sides.away} pct={100 - homePct} />
        <span className="story-matchup__at">at</span>
        <Jersey team={home} side={sides.home} pct={homePct} />
      </div>
      <figcaption className="story-panel__head">
        <span>The example game&apos;s prediction</span>
      </figcaption>
    </figure>
  );
}
