import Link from "next/link";

import { tipoffET } from "@/lib/dates";
import { pickBlocker, predictedWinner, type SlateGame, winProb } from "@/lib/slate";
import { readableTeamColor } from "@/lib/team-colors";
import { requireTeam } from "@/lib/teams";

import "./game-list.css";

function status(game: SlateGame): string {
  if (game.status === "postponed") return "Postponed";
  if (game.status === "scheduled") return tipoffET(game.tipoffUtc) ?? "Time TBD";
  return game.status === "live" ? "Live" : "Final";
}

/** "Celtics 63%", or why there's no pick. */
function pick(game: SlateGame): string | null {
  const side = predictedWinner(game);
  if (!side) return pickBlocker(game);
  return `${game[side].name} ${Math.round((winProb(game, side) ?? 0) * 100)}%`;
}

function TeamRow({ game, side }: { game: SlateGame; side: "home" | "away" }) {
  const team = game[side];
  const score = side === "home" ? game.homeScore : game.awayScore;
  return (
    <span className="game-list__team">
      <span
        className="game-list__dot"
        style={{ background: readableTeamColor(requireTeam(team.teamId)) }}
        aria-hidden
      />
      <span>
        <span className="text-muted-foreground">{team.city}</span> <b>{team.name}</b>
      </span>
      {(game.status === "live" || game.status === "final") && score !== null && (
        <span className="game-list__score tabular">{score}</span>
      )}
    </span>
  );
}

/** One day's games, each linking to its breakdown (/game/[id]). */
export function GameList({ heading, games }: { heading: string; games: SlateGame[] }) {
  return (
    <section aria-labelledby="game-day" className="mt-10">
      <h2 id="game-day" className="eyebrow">
        {heading}
      </h2>
      <ul className="game-list">
        {games.map((g) => {
          const model = predictedWinner(g);
          return (
            <li key={g.gameId}>
              <Link href={`/game/${g.gameId}`} className="holo-panel">
                <span className="game-list__status tabular">
                  {status(g)}
                  {g.gameLabel && ` · ${g.gameLabel}`}
                </span>
                <span className="game-list__teams">
                  <TeamRow game={g} side="away" />
                  <TeamRow game={g} side="home" />
                </span>
                <span className="game-list__pick tabular" data-pending={model ? undefined : ""}>
                  {model && <span className="game-list__label">Model&apos;s pick</span>}
                  {pick(g)}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
