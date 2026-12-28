import { type ProjectedScore, inRange, marginText, roundedScore } from "@/lib/score";
import type { SlateGame } from "@/lib/slate";

import "./projected-score.css";

/** "BOS by 21 to NYK by 13": a margin range from the home side, named by team. */
function marginRangeText(range: [number, number], home: string, away: string) {
  const [lo, hi] = range;
  return `${marginText({ margin: hi }, home, away)} to ${marginText({ margin: lo }, home, away)}`;
}

/**
 * The projected final score (Phase 18): the score in the teams' colors, the margin and total with
 * their 80% ranges, and, once the game is final, how the real game compared.
 */
export function ProjectedScoreLine({
  game,
  score,
  colors,
}: {
  game: SlateGame;
  score: ProjectedScore;
  colors: { home: string; away: string };
}) {
  const r = roundedScore(score);
  const home = game.home.abbr;
  const away = game.away.abbr;
  const final = game.status === "final" && game.homeScore !== null && game.awayScore !== null;
  const realMargin = final ? game.homeScore! - game.awayScore! : null;
  const realTotal = final ? game.homeScore! + game.awayScore! : null;
  return (
    <div className="proj-score">
      <p className="proj-score__line tabular" aria-label={`Projected: ${away} ${r.away}, ${home} ${r.home}`}>
        <span style={{ color: colors.away }}>
          {away} <b>{r.away}</b>
        </span>
        <span className="proj-score__dash" aria-hidden>
          –
        </span>
        <span style={{ color: colors.home }}>
          <b>{r.home}</b> {home}
        </span>
      </p>
      <dl className="proj-score__facts tabular">
        <div>
          <dt>Margin</dt>
          <dd>{marginText(score, home, away)}</dd>
        </div>
        <div>
          <dt>Total</dt>
          <dd>{Math.round(score.total)}</dd>
        </div>
        {final && (
          <div>
            <dt>Final</dt>
            <dd>
              {away} {game.awayScore}–{game.homeScore} {home}
            </dd>
          </div>
        )}
      </dl>
      <p className="proj-score__note">
        80% ranges: the margin from {marginRangeText(score.marginRange, home, away)}, the total from{" "}
        {Math.round(score.totalRange[0])} to {Math.round(score.totalRange[1])}.
        {final &&
          ` The real margin was ${inRange(realMargin!, score.marginRange) ? "inside" : "outside"} its range and the total ${
            inRange(realTotal!, score.totalRange) ? "inside" : "outside"
          } its range.`}
        {score.eloMargin !== null && ` Elo alone: ${marginText({ margin: score.eloMargin }, home, away)}.`}{" "}
        {score.source === "backfill"
          ? "A walk-forward backtest: models trained only on games before that week."
          : "From separate margin and total models, published with the win chance."}
      </p>
    </div>
  );
}
