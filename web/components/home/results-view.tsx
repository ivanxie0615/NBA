"use client";

import Link from "next/link";
import { type CSSProperties, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { FinalBadge } from "@/components/game/final-badge";
import { ProjectedScoreLine } from "@/components/game/projected-score";
import { restLabel } from "@/components/game/team-numbers";
import { shortDate, tipoffET } from "@/lib/dates";
import type { Side } from "@/lib/scene-store";
import { roundedScore } from "@/lib/score";
import { faceOff, type GameExtras, predictedWinner, type SlateGame, verdict, winProb } from "@/lib/slate";
import { hologramMatchup, readableTeamColor } from "@/lib/team-colors";
import { teamPath } from "@/lib/team-page";
import { requireTeam } from "@/lib/teams";

import {
  ChanceBalls,
  PlayerBoard,
  RankStrips,
  ReasonWaterfall,
  RecordDonuts,
  ScoreLines,
  ScoringDumbbell,
} from "./results-visuals";
import "./results-view.css";

const other = (side: Side): Side => (side === "home" ? "away" : "home");
const pct = (p: number) => `${Math.round(p * 100)}%`;

type Tab = "team" | "game" | "players";

/** One half of the face-off: whose pick, the team, and a mark once the game has settled it. */
function DuelSide({ who, name, color, right, chance }: { who: string; name: string; color: string; right?: boolean; chance?: string }) {
  return (
    <div className="duel__side" style={{ "--c": color } as CSSProperties}>
      <span className="duel__who">
        {who}
        {right !== undefined && (
          <span className="duel__mark" data-right={right}>
            {right ? "✓ Right" : "✗ Wrong"}
          </span>
        )}
      </span>
      <span className="duel__team">
        {name}
        {chance && <span className="duel__chance tabular"> {chance}</span>}
      </span>
    </div>
  );
}

/**
 * After a pick (DESIGN.md section 5): no panel. The camera is close on the viewed team's player
 * near one edge; everything else on the screen is the numbers, straight on the scene over a soft
 * shade. On top, the verdict beside the win chance as ten basketballs; under it, three tabs of
 * charts that answer the pointer, all about the viewed team: the team (record donuts, a scoring
 * dumbbell, the last 10 as score lines, league rank strips), the game (the reasons as a waterfall
 * toward its win chance, the season series), and its projected players as a box score. The other
 * team's numbers are only ever shown through the switch in the corner.
 *
 * A corner button switches to the other team: its player takes the stage and every number
 * changes, as if it had been the pick (the headline then says what that pick would have been).
 */
export function ResultsView({
  game,
  pick,
  viewing,
  extras,
  onView,
  onHome,
}: {
  game: SlateGame;
  pick: Side;
  viewing: Side;
  /** Each team's last 10 and the season series (from the slate); the sections hide without it. */
  extras: GameExtras | null;
  onView: (side: Side) => void;
  onHome: () => void;
}) {
  const shown = game[viewing];
  const otherSide = other(viewing);
  const otherTeam = game[otherSide];
  const isPick = viewing === pick;
  const v = verdict(game, viewing);
  const duel = faceOff(game, pick);
  const shownColor = readableTeamColor(requireTeam(shown.teamId));
  const otherColor = readableTeamColor(requireTeam(otherTeam.teamId));
  // The teams' glow colors: bright on the dark background, and never alike.
  const colors = hologramMatchup(requireTeam(game.home.teamId), requireTeam(game.away.teamId));
  const shownP = winProb(game, viewing);
  const model = predictedWinner(game);
  const elo = game.prediction?.eloHomeWinProb ?? null;
  const shownElo = elo === null ? null : viewing === "home" ? elo : 1 - elo;
  const hasPlayers = game.players[viewing].length > 0;
  const advanced = extras?.advanced ?? null;

  const tabs: [Tab, string][] = [
    ["team", shown.name],
    ["game", "The game"],
    ...(hasPlayers ? ([["players", "Players"]] as [Tab, string][]) : []),
  ];
  const [tab, setTab] = useState<Tab>("team");
  const current = tabs.some(([t]) => t === tab) ? tab : "team";

  // The blocks wait for the camera to reach a newly shown team; a new tab's come in quickly.
  const [switched, setSwitched] = useState(false);
  const [quick, setQuick] = useState(false);

  const scroller = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const tabRefs = useRef<Partial<Record<Tab, HTMLButtonElement | null>>>({});
  // A new team: back to the top, focus on its headline.
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
    heading.current?.focus({ preventScroll: true });
  }, [viewing]);

  const choose = (t: Tab) => {
    setTab(t);
    setQuick(true);
    // Keep the tabs in view when the panel was scrolled down (phones).
    const el = tabRefs.current[t];
    if (el && scroller.current && scroller.current.scrollTop > el.offsetTop) scroller.current.scrollTo({ top: 0, behavior: "smooth" });
  };
  // Arrow keys move between tabs (WAI-ARIA tabs pattern).
  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    const i = tabs.findIndex(([t]) => t === current);
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    const to = e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : step ? (i + step + tabs.length) % tabs.length : -1;
    if (to < 0) return;
    e.preventDefault();
    const t = tabs[to][0];
    choose(t);
    tabRefs.current[t]?.focus();
  };

  // Nothing is right or wrong until the game is over; before that it's only you and the model.
  const settled = v?.judgedBy === "final";
  const headline = isPick
    ? (duel?.headline ?? (v ? (v.right ? "You're right." : "Not this time.") : "Pick made."))
    : settled
      ? v.right
        ? "That one wins."
        : "Not that one."
      : duel
        ? model === viewing
          ? "The model's pick."
          : "Not the model's pick."
        : "The other side.";
  const detail =
    v?.judgedBy === "final"
      ? `Final: ${game.away.abbr} ${game.awayScore}–${game.homeScore} ${game.home.abbr}.${
          shownP !== null ? ` The model gave the ${shown.name} ${pct(shownP)}.` : ""
        }`
      : shownP !== null
        ? `The model gives the ${shown.name} a ${pct(shownP)} chance.${game.status === "final" ? "" : " The final score settles it."}`
        : "";
  // The projected score from the viewed team's side, under the verdict.
  const projected = (() => {
    if (!game.score) return null;
    const r = roundedScore(game.score);
    const mine = viewing === "home" ? r.home : r.away;
    const theirs = viewing === "home" ? r.away : r.home;
    return `Projected score: ${shown.abbr} ${mine}, ${otherTeam.abbr} ${theirs}.`;
  })();
  // One at a time: each block fades in after the one before it, and its own drawing (bars growing,
  // dots sliding) starts as it appears (--at in results-view.css).
  let i = 0;
  const block = (extra?: CSSProperties) => ({ "--i": i++, ...extra }) as CSSProperties;

  return (
    <div
      className="results"
      data-side={viewing === "away" ? "right" : "left"}
      style={{ "--team": shownColor, "--glow": colors[viewing].color } as CSSProperties}
    >
      <div className="results__shade" aria-hidden />
      <button type="button" className="results__home" onClick={onHome}>
        <span aria-hidden>←</span> Home
      </button>

      <section ref={scroller} className="results__scroll" aria-labelledby="results-heading">
        <div key={viewing} className="results__content" data-switched={switched || undefined}>
          <p className="sr-only" aria-live="polite">
            {`${shown.city} ${shown.name}. ${headline} ${detail}${projected ? ` ${projected}` : ""}`}
          </p>

          {duel && (
            <div className="duel results__block" style={block()}>
              <DuelSide who="You" name={game[pick].name} color={colors[pick].color} right={duel.right?.you} />
              <span className="duel__vs">{duel.same ? "Same" : "vs"}</span>
              <DuelSide
                who="Model"
                name={game[duel.model].name}
                color={colors[duel.model].color}
                right={duel.right?.model}
                chance={pct(duel.modelP)}
              />
            </div>
          )}

          <header className="results__top">
            <div className="results__headline results__block" style={block()}>
              {(!duel || !isPick) && (
                <p className="eyebrow">{isPick ? `Your pick · ${shown.name}` : `The other side · ${shown.name}`}</p>
              )}
              <h2 id="results-heading" ref={heading} tabIndex={-1} className="results__verdict" data-right={settled ? v.right : undefined}>
                {headline}
              </h2>
              {detail && <p className="results__detail">{detail}</p>}
              {projected && <p className="results__muted results__small results__projected">{projected}</p>}
              {/* With a prediction, the face-off already says who was right. */}
              {!duel && (
                <div className="results__badge">
                  <FinalBadge game={game} />
                </div>
              )}
            </div>
            {shownP !== null ? (
              <div className="results__block results__chance" style={block()}>
                <ChanceBalls
                  p={shownP}
                  elo={shownElo}
                  color={colors[viewing].color}
                  otherColor={colors[otherSide].color}
                  abbr={shown.abbr}
                  otherAbbr={otherTeam.abbr}
                />
              </div>
            ) : (
              <p className="results__muted results__small results__no-pred results__block" style={block()}>
                {game.status === "scheduled"
                  ? "The prediction is published around 9 AM ET on game day."
                  : "No prediction was made before this game."}
              </p>
            )}
          </header>

          <div className="results__tabs results__block" role="tablist" aria-label="Breakdown" style={block()}>
            {tabs.map(([t, label]) => (
              <button
                key={t}
                ref={(el) => {
                  tabRefs.current[t] = el;
                }}
                type="button"
                role="tab"
                id={`results-tab-${t}`}
                aria-selected={current === t}
                aria-controls={`results-panel-${t}`}
                tabIndex={current === t ? 0 : -1}
                onClick={() => choose(t)}
                onKeyDown={onTabKey}
              >
                {label}
              </button>
            ))}
          </div>

          <div
            key={current}
            role="tabpanel"
            id={`results-panel-${current}`}
            aria-labelledby={`results-tab-${current}`}
            className="results__panel"
            data-quick={quick || undefined}
            style={{ "--lead": i } as CSSProperties}
          >
            {current === "team" && (
              <div className="results__grid">
                <div>
                  <div className="results__block" style={block()}>
                    <p className="eyebrow results__muted">
                      {shown.city} · {viewing === "home" ? "Home" : "Away"}
                    </p>
                    <h3 className="results__team-name">
                      <Link href={teamPath(shown.abbr)} className="team-name-link" title={`${shown.city} ${shown.name}: the season`}>
                        {shown.name}
                      </Link>
                    </h3>
                    <RecordDonuts stats={shown.stats} />
                  </div>
                  <div className="results__chips results__block" style={block()}>
                    {shown.stats.streak && (
                      <span className="chip" data-tone={shown.stats.streak.startsWith("W") ? "good" : "bad"}>
                        <span className="viz-label">Streak</span> <b className="tabular">{shown.stats.streak}</b>
                      </span>
                    )}
                    <span className="chip" data-tone={shown.stats.restDays === 0 ? "bad" : undefined}>
                      <span className="viz-label">Rest</span> <b>{restLabel(shown.stats.restDays)}</b>
                    </span>
                  </div>
                </div>
                <div>
                  <div className="results__block" style={block()}>
                    <h4 className="results__h">Scoring</h4>
                    <ScoringDumbbell stats={shown.stats} />
                  </div>
                  {extras && (
                    <div className="results__block" style={block()}>
                      <h4 className="results__h results__h--gap">Last 10 · points scored and allowed</h4>
                      <ScoreLines games={extras.form[viewing]} color={colors[viewing].color} />
                    </div>
                  )}
                </div>
                {advanced?.teams[viewing] && (
                  <div className="results__block results__wide" style={block()}>
                    <h4 className="results__h">Advanced · where they rank</h4>
                    <RankStrips stats={advanced.teams[viewing]} />
                  </div>
                )}
              </div>
            )}

            {current === "game" && (
              <div className="results__grid">
                <div className="results__block results__wide" style={block()}>
                  <h4 className="results__h">How the model got there</h4>
                  {game.prediction ? (
                    <ReasonWaterfall
                      game={game}
                      viewing={viewing}
                      colors={{ home: colors.home.color, away: colors.away.color }}
                    />
                  ) : (
                    <p className="results__muted results__small">No prediction for this game.</p>
                  )}
                  {game.prediction && (
                    <p className="results__muted results__small">
                      {game.prediction.source === "backfill"
                        ? "A walk-forward backtest: a model trained only on games before that week."
                        : "Published before tip-off, using only what was known by then."}{" "}
                      Step sizes are approximate.
                    </p>
                  )}
                </div>
                {game.score && (
                  <div className="results__block" style={block()}>
                    <h4 className="results__h">Projected score</h4>
                    <ProjectedScoreLine
                      game={game}
                      score={game.score}
                      colors={{ home: colors.home.color, away: colors.away.color }}
                      compact
                    />
                    <p className="results__muted results__small">
                      From separate margin and total models. Under a point reads as Even.
                    </p>
                  </div>
                )}
                <div className="results__block" style={block()}>
                  <h4 className="results__h">
                    Season series · {game.away.abbr} {game.headToHead.away}–{game.headToHead.home} {game.home.abbr}
                  </h4>
                  {extras?.series.length ? (
                    <ul className="results__series tabular">
                      {extras.series.map((g) => {
                        const homeWon = g.homeScore > g.awayScore;
                        return (
                          <li key={g.gameDate}>
                            <span className="results__muted">{shortDate(g.gameDate)}</span>
                            <span>
                              <b data-won={!homeWon}>
                                {requireTeam(g.awayTeamId).abbr} {g.awayScore}
                              </b>{" "}
                              @{" "}
                              <b data-won={homeWon}>
                                {requireTeam(g.homeTeamId).abbr} {g.homeScore}
                              </b>
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  ) : (
                    <p className="results__muted results__small">First meeting this season.</p>
                  )}
                  {game.status === "scheduled" && tipoffET(game.tipoffUtc) && (
                    <p className="results__muted results__small">Tip-off {tipoffET(game.tipoffUtc)}.</p>
                  )}
                </div>
              </div>
            )}

            {current === "players" && hasPlayers && (
              <div className="results__block" style={block()}>
                <PlayerBoard lines={game.players[viewing]} color={colors[viewing].color} advanced={advanced?.players} />
                <p className="results__muted results__small">
                  If he plays. Each range should hold the real number 8 times in 10.
                </p>
              </div>
            )}
          </div>
        </div>
      </section>

      <button
        type="button"
        className="results__switch"
        onClick={() => {
          setSwitched(true);
          setQuick(false);
          onView(otherSide);
        }}
        style={{ "--other": otherColor } as CSSProperties}
      >
        <span className="results__switch-label">See the</span> {otherTeam.name} <span aria-hidden>→</span>
      </button>
    </div>
  );
}
