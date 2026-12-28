"use client";

import { useRef, useState } from "react";

import { gamesLine, howItScores, matches, questionTitle } from "@/lib/daily/copy";
import type { PublicAnswer, PublicQuestion, PublicSet } from "@/lib/daily/rules";

import type { TeamMap } from "./types";

const CLOCK = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });

/** The search box appears only when there are enough players to need it. */
const SEARCH_FROM = 12;

export function Question({
  set,
  question,
  teams,
  today,
  busy,
  error,
  onShoot,
}: {
  set: PublicSet;
  question: PublicQuestion;
  teams: TeamMap;
  today: string;
  busy: boolean;
  error: string | null;
  onShoot: (answer: PublicAnswer) => void;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const form = useRef<HTMLFormElement>(null);

  const available = question.answers.filter((a) => !a.out);
  const choice = available.find((a) => a.id === picked) ?? null;
  const shown = question.answers.filter((a) => a.id === picked || matches(query, a.name, teams[a.teamId]?.abbr ?? "", teams[a.teamId]?.city ?? "", teams[a.teamId]?.name ?? ""));
  const names = set.games.map((g) => ({ id: g.id, home: teams[g.homeTeamId]?.name ?? "", away: teams[g.awayTeamId]?.name ?? "" }));
  const winner = question.kind === "winner";
  const locks = question.lockAt ? CLOCK.format(new Date(question.lockAt)) : null;

  return (
    <form
      ref={form}
      className="ask"
      onSubmit={(e) => {
        e.preventDefault();
        if (choice && !busy) onShoot(choice);
      }}
    >
      <div className="ask__head">
        <h2 id="ask-title" tabIndex={-1} className="ask__title" data-focus>
          {questionTitle(question.kind, question.stat)}
        </h2>
        <p className="ask__games">{gamesLine(question, names)}</p>
        <p className="ask__rule">
          {howItScores(question.kind)}
          {locks && ` Open until ${locks}${set.day === today ? "" : ` on game day`}.`}
        </p>
      </div>

      {question.answers.length >= SEARCH_FROM && (
        <div className="ask__search">
          <label htmlFor="player-search" className="sr-only">Find a player or team</label>
          <input
            id="player-search"
            type="search"
            placeholder="Find a player or team"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              // Enter searches; it must never take the shot by accident.
              if (e.key === "Enter") {
                e.preventDefault();
                form.current?.querySelector<HTMLInputElement>('input[type="radio"]:not(:disabled)')?.focus();
              }
            }}
          />
          <span className="sr-only" aria-live="polite">
            {query ? `${shown.length} found` : ""}
          </span>
        </div>
      )}

      <fieldset className={winner ? "answers answers--teams" : "answers"} aria-labelledby="ask-title">
        {shown.map((a) => {
          const team = teams[a.teamId];
          return (
            <label key={a.id} className={`answer${a.out ? " answer--out" : ""}`} style={{ "--team": team?.color } as React.CSSProperties}>
              <input type="radio" name="answer" value={a.id} checked={picked === a.id} disabled={a.out || busy} onChange={() => setPicked(a.id)} />
              <span className="answer__name">
                {winner && <small>{team?.city}</small>}
                {winner ? team?.name : a.name}
              </span>
              <span className="answer__side">{a.out ? "Out" : winner ? "" : team?.abbr}</span>
            </label>
          );
        })}
        {!shown.length && (
          <p className="answers__none">
            No one listed matches “{query}”. Try a last name or a team.
          </p>
        )}
      </fieldset>

      <div className="thumb">
        <p className="thumb__note" role={error ? "alert" : undefined}>
          {error ?? (choice ? `${choice.name}. No changes once you shoot.` : "You'll see how rare a pick is once it locks.")}
        </p>
        <button type="submit" className="btn" disabled={!choice || busy}>
          {busy ? "Shooting" : "Take the shot"}
        </button>
      </div>
    </form>
  );
}
