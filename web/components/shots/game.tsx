"use client";

import { type CSSProperties, useCallback, useEffect, useRef, useState } from "react";

import { points, TIER_FROM } from "@/lib/daily/copy";
import { feet } from "@/lib/daily/court";
import { pollMs } from "@/lib/daily/life";
import { type DayResults, type PickError, type PublicAnswer, type PublicQuestion, type Reveal, TIERS } from "@/lib/daily/rules";
import type { SavedDay, SavedPick } from "@/lib/daily/storage";
import { events } from "@/lib/daily/track";
import { updateStore, useDailyStore } from "@/lib/daily/use-store";
import { shortDate, todayET } from "@/lib/dates";
import { GAME_NAME } from "@/lib/site";

import { Court, travelMs } from "./court";
import { DayView, shotsOf } from "./day-view";
import { Question } from "./question";
import type { Daily, TeamMap } from "./types";

const TICK_MS = 10_000;

const SHOT_ERROR: Record<PickError | "network", string> = {
  locked: "Its first game just started, so this question is locked.",
  off: "Its games were postponed, so this question is off.",
  out: "He was just ruled out. Pick someone else.",
  unknown: "That answer isn't on the list any more. Pick another.",
  network: "That didn't go through. Check your connection and shoot again.",
};

type View = "home" | "play" | "day";

async function getJson<T>(url: string, init?: RequestInit): Promise<T | null> {
  try {
    const res = await fetch(url, { cache: "no-store", ...init });
    // A refused pick is an answer too (409 with a reason).
    return res.ok || res.status === 404 || res.status === 409 ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

/** The questions the visitor can still answer, first to lock first asked in order. */
function openQuestions(questions: PublicQuestion[], saved: SavedDay | null, now: number, again: number[]): PublicQuestion[] {
  return questions.filter(
    (q) =>
      q.state === "open" &&
      q.lockAt !== null &&
      Date.parse(q.lockAt) > now &&
      (again.includes(q.q) || !saved?.picks.some((p) => p.q === q.q)),
  );
}

export function Game({ initial, now: serverNow, teams }: { initial: Daily; now: number; teams: TeamMap }) {
  const store = useDailyStore();
  const [daily, setDaily] = useState(initial);
  const [now, setNow] = useState(serverNow);
  const [view, setView] = useState<View>("home");
  const [reveal, setReveal] = useState<{ pick: SavedPick; day: string } | null>(null);
  const [again, setAgain] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const asked = useRef(0);

  const set = daily.state === "ready" ? daily.set : null;
  const saved = (set && store?.day(set.day)) || null;

  /** Fresh questions and lock states, and results for every day that isn't final yet. */
  const refresh = useCallback(async () => {
    asked.current = Date.now();
    const [next] = await Promise.all([
      getJson<Daily>("/api/daily"),
      ...updateStore((s) => s.unsettled())
        .slice(0, 5)
        .map(async (d) => {
          const picks = d.picks.map((p) => `${p.q}:${p.answer}`).join(",");
          const r = await getJson<DayResults>(`/api/daily/results?day=${d.day}&picks=${picks}`);
          if (r?.picks) updateStore((s) => s.saveResults(r));
        }),
    ]);
    if (next?.state) setDaily(next);
    setNow(Date.now());
  }, []);

  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const tick = setInterval(() => setNow(Date.now()), TICK_MS);
    return () => {
      clearTimeout(first);
      clearInterval(tick);
    };
  }, [refresh]);

  // Ask again only when there can be news, and only while the page is looked at.
  const every = pollMs(set, saved, now);
  useEffect(() => {
    const check = () => document.visibilityState === "visible" && asked.current > 0 && Date.now() - asked.current >= every && refresh();
    const poll = setInterval(check, TICK_MS);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(poll);
      document.removeEventListener("visibilitychange", check);
    };
  }, [every, refresh]);

  const open = set ? openQuestions(set.questions, saved, now, again) : [];
  // Questions that locked unanswered don't stop the day from counting as finished.
  const done = !!saved?.picks.length && !open.length;
  useEffect(() => {
    if (set && done && !saved?.finished && updateStore((s) => s.finish(set.day))) events.finished(saved?.picks.length ?? 0);
  }, [set, done, saved?.finished, saved?.picks.length]);

  /** Move on, and take the keyboard and screen reader along to the new heading. */
  const go = (to: View) => {
    setView(to);
    setReveal(null);
    setError(null);
    requestAnimationFrame(() => {
      window.scrollTo({ top: 0 });
      root.current?.querySelector<HTMLElement>("[data-focus]")?.focus({ preventScroll: true });
    });
  };

  function start() {
    if (!saved) events.started();
    go("play");
  }

  async function shoot(question: PublicQuestion, answer: PublicAnswer) {
    if (!set) return;
    setBusy(true);
    setError(null);
    const got = await getJson<Reveal | { error: PickError }>("/api/daily/pick", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ day: set.day, q: question.q, answer: answer.id }),
    });
    setBusy(false);
    if (!got || "error" in got) {
      const why = got?.error ?? "network";
      setError(SHOT_ERROR[why] ?? SHOT_ERROR.network);
      if (got) await refresh();
      return;
    }
    const pick: SavedPick = {
      q: question.q,
      kind: question.kind,
      stat: question.stat,
      answer: answer.id,
      name: answer.name,
      teamId: answer.teamId,
      tier: got.tier,
      full: got.full,
      at: Date.now(),
    };
    const repick = again.includes(question.q);
    const day = updateStore((s) => s.savePick(set.day, set.prevDay, pick, repick));
    if (!repick) events.answered(question.q, got.tier);
    setAgain((a) => a.filter((q) => q !== question.q));
    // Another tab may have answered this one first: show the pick that counts.
    setReveal({ pick: day.picks.find((p) => p.q === question.q) ?? pick, day: set.day });
    requestAnimationFrame(() => {
      window.scrollTo({ top: 0 });
      root.current?.querySelector<HTMLElement>("[data-focus]")?.focus({ preventScroll: true });
    });
  }

  const last = store?.history().find((d) => d.day !== set?.day && d.picks.length > 0) ?? null;
  const streak = set && store ? store.streak(set.day, set.prevDay) : 0;
  const today = todayET(new Date(now));
  const showing: View = view === "play" && !reveal && !open.length ? (saved ? "day" : "home") : view;
  const current = open[0];

  let body: React.ReactNode;
  if (reveal && set) {
    body = <Revealed pick={reveal.pick} saved={saved} left={open.length} onNext={() => go(open.length ? "play" : "day")} />;
  } else if (showing === "play" && set && current) {
    body = (
      <Question
        key={`${set.day}-${current.q}`}
        set={set}
        question={current}
        teams={teams}
        today={today}
        busy={busy}
        error={error}
        onShoot={(a) => shoot(current, a)}
      />
    );
  } else if (set && saved && (done || showing === "day")) {
    body = (
      <>
      <h1 className="wordmark wordmark--small">{GAME_NAME}</h1>
      <DayView
        day={saved}
        set={set}
        teams={teams}
        streak={streak}
        onRepick={(q) => {
          setAgain((a) => [...a, q]);
          go("play");
        }}
      >
        {error && <p role="alert">{error}</p>}
        <p className="next-up">
          {saved.settled ? "New questions come out on the morning of the next game day." : "Come back after the games, or leave this open: it updates by itself."}
        </p>
      </DayView>
      </>
    );
  } else {
    body = <Home daily={daily} saved={saved} last={last} open={open.length} ready={!!store} teams={teams} today={today} onStart={start} />;
  }

  const playing = !!set && (reveal !== null || (showing === "play" && !!current));
  return (
    <div ref={root} className="shots" data-wait={store ? undefined : ""}>
      {playing && <Progress count={set.questions.length} saved={saved} current={reveal?.pick.q ?? current?.q} />}
      {body}
      {store && !store.persistent && (
        <p className="blocked" role="status">
          This browser is blocking storage, so your picks last only until you close or reload this page.
        </p>
      )}
    </div>
  );
}

function Progress({ count, saved, current }: { count: number; saved: SavedDay | null; current?: number }) {
  const taken = new Set(saved?.picks.map((p) => p.q));
  return (
    <div className="progress">
      <h1 className="progress__name">{GAME_NAME}</h1>
      <p className="progress__count">
        <span className="sr-only">Question </span>
        {(current ?? 0) + 1} of {count}
      </p>
      <ol aria-hidden>
        {Array.from({ length: count }, (_, i) => (
          <li key={i} data-state={i === current ? "now" : taken.has(i) ? "taken" : "ahead"} />
        ))}
      </ol>
    </div>
  );
}

/** The tier, once the pick is locked: the shot slides out from the rim to where it's taken. */
function Revealed({ pick, saved, left, onNext }: { pick: SavedPick; saved: SavedDay | null; left: number; onNext: () => void }) {
  const worth = pick.kind === "winner" ? "if they win" : pick.kind === "fewest" ? "if he's lowest" : "if he finishes first";
  return (
    <div className="stage">
      <div className="stage__court">
        <Court shots={shotsOf(saved)} fresh={pick.q} />
      </div>
      <div className="stage__side" style={{ "--ms": `${travelMs(pick.tier)}ms` } as CSSProperties}>
        <div className="tier">
          <h2 className="tier__name" tabIndex={-1} data-focus>
            {TIERS[pick.tier]}
          </h2>
          <p className="tier__line">
            {pick.name}, {feet(pick.tier, pick.q)} feet out, {TIER_FROM[pick.tier]}. Worth {points(pick.full)} {worth}.
          </p>
        </div>
        <div className="thumb">
          <button type="button" className="btn" onClick={onNext}>
            {left ? "Next question" : "See your shot chart"}
          </button>
        </div>
      </div>
    </div>
  );
}

function Home({
  daily,
  saved,
  last,
  open,
  ready,
  teams,
  today,
  onStart,
}: {
  daily: Daily;
  saved: SavedDay | null;
  last: SavedDay | null;
  open: number;
  ready: boolean;
  teams: TeamMap;
  today: string;
  onStart: () => void;
}) {
  const set = daily.state === "ready" ? daily.set : null;
  const day = daily.state === "none" ? null : daily.state === "ready" ? daily.set.day : daily.day;
  const when = day && (day === today ? "tonight's" : `${shortDate(day)}'s`);
  const start = set && open > 0 && (
    <button type="button" className="btn" onClick={onStart} disabled={!ready}>
      {saved ? "Keep playing" : "Play"}
    </button>
  );
  const status = !day
    ? "No games are scheduled right now. Questions come back with the schedule."
    : !set
      ? `${day === today ? "Tonight's" : `${shortDate(day)}'s`} questions come out in the morning, around 9:15 AM Eastern.`
      : !open
        ? "Every question has locked for today. New ones come out on the morning of the next game day."
        : open < set.questions.length && !saved
          ? `${open} of ${set.questions.length} questions are still open.`
          : day === today
            ? null
            : `No games today. These are for ${shortDate(day)}.`;

  // Back again: first how the last picks did, then today's questions.
  if (last && !saved) {
    return (
      <>
        <h1 className="wordmark wordmark--small">{GAME_NAME}</h1>
        <DayView day={last} teams={teams}>
          <div className="thumb">
            <p className="thumb__note">{status ?? `${when![0].toUpperCase()}${when!.slice(1)} seven questions are ready.`}</p>
            {start}
          </div>
        </DayView>
      </>
    );
  }
  return (
    <div className="stage stage--intro">
      <div className="stage__side">
        <h1 className="wordmark">{GAME_NAME}</h1>
        <p className="lede">
          Seven questions on {when ?? "the next"} NBA games. Every pick is a shot: the rarer it is, the farther out you take it, and the more it&apos;s worth.
        </p>
        <div className="thumb">
          {status && <p className="thumb__note">{status}</p>}
          {start}
        </div>
      </div>
      <div className="stage__court">
        <Court shots={[]} painted />
      </div>
    </div>
  );
}
