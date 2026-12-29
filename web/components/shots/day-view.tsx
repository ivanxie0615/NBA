"use client";

import { useState } from "react";

import { dayHeadline, markOf, MARK_WORD, questionTitle, resultLine, resultOf, shareText } from "@/lib/daily/copy";
import type { PublicSet } from "@/lib/daily/rules";
import { type SavedDay, scoreOf } from "@/lib/daily/storage";
import { events } from "@/lib/daily/track";
import { shortDate } from "@/lib/dates";
import { GAME_NAME, SITE_URL } from "@/lib/site";

import { Court, MarkIcon } from "./court";
import type { TeamMap } from "./types";

export const shotsOf = (d: SavedDay | null) =>
  (d?.picks ?? []).map((p) => ({ q: p.q, tier: p.tier, mark: markOf(resultOf(d!, p), p.full) }));

/** One day's shots: the score, the chart, every pick, and the share button once there's a result. */
export function DayView({
  day,
  set,
  teams,
  streak,
  onRepick,
  children,
}: {
  day: SavedDay;
  /** Today's questions when this is today, to list the ones that locked unanswered. */
  set?: PublicSet;
  teams: TeamMap;
  streak?: number;
  onRepick?: (q: number) => void;
  children?: React.ReactNode;
}) {
  const head = dayHeadline(day);
  const score = scoreOf(day);
  const again = day.picks.find((p) => resultOf(day, p)?.state === "repick");
  const missed = (set?.questions ?? []).filter((q) => q.state !== "open" && !day.picks.some((p) => p.q === q.q));
  return (
    <div className="stage">
      <div className="stage__court">
        <Court shots={shotsOf(day)} />
      </div>
      <div className="stage__side">
        <div className="score">
          <p className="score__day">{shortDate(day.day)}</p>
          <h2 className="score__title" tabIndex={-1} data-focus>
            {head.title}
          </h2>
          <p className="score__detail">{head.detail}</p>
          {streak !== undefined && streak > 1 && <p className="score__streak">{streak} game days in a row</p>}
        </div>
        {again && onRepick && (
          <div className="thumb">
            <p className="thumb__note">
              {again.name} was ruled out before the game, so question {again.q + 1} is open again.
            </p>
            <button type="button" className="btn" onClick={() => onRepick(again.q)}>
              Pick again
            </button>
          </div>
        )}
        {children}
        {score.settled > 0 && <Share day={day} />}
        <ol className="picks">
          {day.picks.map((p) => {
            const r = resultOf(day, p);
            const mark = markOf(r, p.full);
            return (
              <li key={p.q} className="pick">
                <MarkIcon mark={mark} label={String(p.q + 1)} />
                <div>
                  <p className="pick__q">
                    {p.q + 1}. {questionTitle(p.kind, p.stat)}
                  </p>
                  <p className="pick__a">
                    {p.name}
                    {p.kind !== "winner" && <span>{teams[p.teamId]?.abbr}</span>}
                  </p>
                  <p className="pick__r">
                    <span className="sr-only">{MARK_WORD[mark]}. </span>
                    {resultLine(p, r)}
                  </p>
                </div>
                {r?.state === "scored" && (
                  <p className="pick__pts" aria-label={`${r.points ?? 0} points`}>
                    {r.points ?? 0}
                  </p>
                )}
              </li>
            );
          })}
          {missed.map((q) => (
            <li key={`missed-${q.q}`} className="pick pick--missed">
              <MarkIcon mark="void" />
              <div>
                <p className="pick__q">
                  {q.q + 1}. {questionTitle(q.kind, q.stat)}
                </p>
                <p className="pick__r">{q.state === "off" ? "Postponed before you picked" : "Locked before you picked"}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

function Share({ day }: { day: SavedDay }) {
  const [note, setNote] = useState("");
  const [manual, setManual] = useState<string | null>(null);
  const text = shareText(GAME_NAME, shortDate(day.day), day, SITE_URL);

  async function share() {
    // Phones get their share sheet; everywhere else it's copied.
    if (navigator.share && window.matchMedia("(pointer: coarse)").matches) {
      try {
        await navigator.share({ text });
        events.shared("sheet");
        return;
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(text);
      events.shared("copy");
      setNote("Copied. No player names in it.");
    } catch {
      setNote("Copying is blocked here. Select the text below.");
      setManual(text);
    }
  }
  return (
    <div className="share">
      <button type="button" className="btn btn--line" onClick={share}>
        Share result
      </button>
      <p role="status">{note}</p>
      {manual && <textarea readOnly rows={8} value={manual} aria-label="Result to share" onFocus={(e) => e.target.select()} />}
    </div>
  );
}
