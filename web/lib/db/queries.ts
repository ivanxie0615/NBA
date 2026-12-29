import { and, asc, desc, eq, gte, inArray, lte, or, sql } from "drizzle-orm";
import { cacheLife } from "next/cache";

import { leagueAdvanced, type PlayerAdvanced, playerAdvanced, type PlayerTotals, type TeamTotals } from "@/lib/advanced-stats";
import { seasonFor } from "@/lib/dates";
import type { StoredFactor } from "@/lib/factor-copy";
import type { SeasonOddsReport, TeamOdds } from "@/lib/odds";
import type { GradedGame } from "@/lib/performance";
import { type GamePlayers, NO_PLAYERS, type PlayerLine } from "@/lib/players";
import { seriesContext, type SeriesGame, seriesInfo } from "@/lib/postseason";
import { type ProjectedScore, toProjectedScore } from "@/lib/score";
import type { GameAdvanced, GameExtras, GameStatus, Slate, SlateGame, SlateTeam } from "@/lib/slate";
import { leagueAverage, type RatingPoint, type TeamGame, type TeamPageData } from "@/lib/team-page";
import { headToHead, type PastGame, type RecentGame, recentGames, seriesGames, teamStats } from "@/lib/team-stats";
import { getTeam, requireTeam } from "@/lib/teams";
import type { LivePlayerLines, LivePlayerRow } from "@/lib/live-lines";
import { GRADED_MOMENTS, type LiveChance, type LiveGrades, type WinProbability, type WinProbPoint } from "@/lib/win-prob";

import type { Db } from "./client";
import { gamesLife } from "./freshness";
import { currentGamePredictions, currentPlayerProjections, currentScorePredictions, games, livePlayerLines, winProbability } from "./schema";

function rows<T>(result: unknown): T[] {
  return (Array.isArray(result) ? result : (result as { rows: T[] }).rows) as T[];
}

/** The season's finished regular-season games before ``day`` (team stats are built from these). */
async function pastGames(db: Db, day: string): Promise<PastGame[]> {
  const result = await db.execute(sql`
    select game_date::text as game_date, home_team_id, away_team_id, home_score, away_score from games
      where season = ${seasonFor(day)} and season_type = 'regular' and status = 'final'
        and game_date < ${day} and home_score is not null and away_score is not null`);
  return rows<{ game_date: string; home_team_id: number; away_team_id: number; home_score: number; away_score: number }>(
    result,
  ).map((r) => ({
    gameDate: String(r.game_date),
    homeTeamId: Number(r.home_team_id),
    awayTeamId: Number(r.away_team_id),
    homeScore: Number(r.home_score),
    awayScore: Number(r.away_score),
  }));
}

const n = (v: unknown) => Number(v ?? 0);

/** Every team's summed box scores (and its opponents') this season before ``day``. */
async function teamTotals(db: Db, day: string): Promise<TeamTotals[]> {
  const result = await db.execute(sql`
    select t.team_id, count(*) as games, sum(t.minutes) as minutes, sum(t.pts) as pts,
           sum(t.fgm) as fgm, sum(t.fga) as fga, sum(t.fg3m) as fg3m, sum(t.fta) as fta,
           sum(t.ftm) as ftm, sum(t.oreb) as oreb, sum(t.dreb) as dreb, sum(t.tov) as tov,
           sum(t.poss) as poss,
           sum(o.pts) as o_pts, sum(o.fgm) as o_fgm, sum(o.fga) as o_fga, sum(o.fg3m) as o_fg3m,
           sum(o.fta) as o_fta, sum(o.ftm) as o_ftm, sum(o.oreb) as o_oreb, sum(o.dreb) as o_dreb,
           sum(o.tov) as o_tov, sum(o.poss) as o_poss
      from team_game_stats t
      join team_game_stats o on o.game_id = t.game_id and o.team_id = t.opp_team_id
     where t.season = ${seasonFor(day)} and t.game_date < ${day}
     group by t.team_id`);
  return rows<Record<string, unknown>>(result).map((r) => ({
    teamId: n(r.team_id),
    games: n(r.games),
    minutes: n(r.minutes),
    pts: n(r.pts),
    fgm: n(r.fgm),
    fga: n(r.fga),
    fg3m: n(r.fg3m),
    fta: n(r.fta),
    ftm: n(r.ftm),
    oreb: n(r.oreb),
    dreb: n(r.dreb),
    tov: n(r.tov),
    poss: n(r.poss),
    opp: {
      pts: n(r.o_pts),
      fgm: n(r.o_fgm),
      fga: n(r.o_fga),
      fg3m: n(r.o_fg3m),
      fta: n(r.o_fta),
      ftm: n(r.o_ftm),
      oreb: n(r.o_oreb),
      dreb: n(r.o_dreb),
      tov: n(r.o_tov),
      poss: n(r.o_poss),
    },
  }));
}

/** ``ids``' summed box scores this season before ``day`` (games they played), with their teams'
 *  totals in those games (for usage) and their last 5 games. */
async function playerTotals(db: Db, day: string, ids: readonly number[]): Promise<PlayerTotals[]> {
  if (!ids.length) return [];
  const result = await db.execute(sql`
    with p as (
      select p.*, t.minutes as t_minutes, t.fga as t_fga, t.fta as t_fta, t.tov as t_tov,
             row_number() over (partition by p.player_id order by p.game_date desc) as recent
        from player_game_stats p
        join team_game_stats t on t.game_id = p.game_id and t.team_id = p.team_id
       where p.season = ${seasonFor(day)} and p.game_date < ${day} and p.minutes > 0
         and p.player_id in (${sql.join(ids.map((id) => sql`${id}`), sql`, `)})
    )
    select player_id, count(*) as games, sum(minutes) as minutes, sum(pts) as pts,
           sum(oreb + dreb) as reb, sum(ast) as ast, sum(fga) as fga, sum(fg3m) as fg3m,
           sum(fg3a) as fg3a, sum(fta) as fta, sum(tov) as tov,
           sum(t_minutes) as t_minutes, sum(t_fga) as t_fga, sum(t_fta) as t_fta, sum(t_tov) as t_tov,
           count(*) filter (where recent <= 5) as l5_games,
           sum(pts) filter (where recent <= 5) as l5_pts,
           sum(minutes) filter (where recent <= 5) as l5_minutes
      from p group by player_id`);
  return rows<Record<string, unknown>>(result).map((r) => ({
    playerId: n(r.player_id),
    games: n(r.games),
    minutes: n(r.minutes),
    pts: n(r.pts),
    reb: n(r.reb),
    ast: n(r.ast),
    fga: n(r.fga),
    fg3m: n(r.fg3m),
    fg3a: n(r.fg3a),
    fta: n(r.fta),
    tov: n(r.tov),
    team: { minutes: n(r.t_minutes), fga: n(r.t_fga), fta: n(r.t_fta), tov: n(r.t_tov) },
    last5: { games: n(r.l5_games), pts: n(r.l5_pts), minutes: n(r.l5_minutes) },
  }));
}

/** Advanced stats for ``slate`` (games on ``day``): both teams with league ranks, and every
 *  projected player. Null for a game when nothing is stored for its season yet. */
async function advancedFor(db: Db, slate: readonly SlateGame[], day: string): Promise<Map<string, GameAdvanced | null>> {
  const ids = slate.flatMap((g) => [...g.players.home, ...g.players.away].map((p) => p.playerId));
  const [teams, players] = await Promise.all([teamTotals(db, day), playerTotals(db, day, [...new Set(ids)])]);
  const league = leagueAdvanced(teams);
  const byPlayer = new Map<number, PlayerAdvanced>();
  for (const t of players) {
    const a = playerAdvanced(t);
    if (a) byPlayer.set(t.playerId, a);
  }
  return new Map(
    slate.map((g) => {
      const home = league.get(g.home.teamId) ?? null;
      const away = league.get(g.away.teamId) ?? null;
      if (!home && !away && !byPlayer.size) return [g.gameId, null];
      const mine = [...g.players.home, ...g.players.away].filter((p) => byPlayer.has(p.playerId));
      return [g.gameId, { teams: { home, away }, players: Object.fromEntries(mine.map((p) => [p.playerId, byPlayer.get(p.playerId)!])) }];
    }),
  );
}

function selectGames(db: Db) {
  return db
    .select({
      gameId: games.gameId,
      gameDate: games.gameDate,
      seasonType: games.seasonType,
      tipoffUtc: games.tipoffUtc,
      status: games.status,
      homeTeamId: games.homeTeamId,
      awayTeamId: games.awayTeamId,
      homeScore: games.homeScore,
      awayScore: games.awayScore,
      isNeutral: games.isNeutral,
      gameLabel: games.gameLabel,
      homeWinProb: currentGamePredictions.homeWinProb,
      eloHomeWinProb: currentGamePredictions.eloHomeWinProb,
      factors: currentGamePredictions.factors,
      source: currentGamePredictions.source,
      modelVersion: currentGamePredictions.modelVersion,
      generatedAt: currentGamePredictions.generatedAt,
      scoreHomePts: currentScorePredictions.homePts,
      scoreAwayPts: currentScorePredictions.awayPts,
      scoreMargin: currentScorePredictions.margin,
      scoreTotal: currentScorePredictions.total,
      scoreMarginLo: currentScorePredictions.marginLo,
      scoreMarginHi: currentScorePredictions.marginHi,
      scoreTotalLo: currentScorePredictions.totalLo,
      scoreTotalHi: currentScorePredictions.totalHi,
      scoreEloMargin: currentScorePredictions.eloMargin,
      scoreLevelTotal: currentScorePredictions.levelTotal,
      scoreSource: currentScorePredictions.source,
    })
    .from(games)
    .leftJoin(currentGamePredictions, eq(games.gameId, currentGamePredictions.gameId))
    .leftJoin(currentScorePredictions, eq(games.gameId, currentScorePredictions.gameId));
}

/** Every finished game of the postseason series among ``ids`` (for series scores and labels). */
async function seriesGamesFor(db: Db, ids: readonly string[]): Promise<SeriesGame[]> {
  const keys = [...new Set(ids.map((id) => seriesInfo(id)?.key).filter((k): k is string => !!k))];
  if (!keys.length) return [];
  const result = await db.execute(sql`
    select game_id, home_team_id, away_team_id, home_score, away_score from games
     where substr(game_id, 1, 9) in (${sql.join(keys.map((k) => sql`${k}`), sql`, `)})
       and status = 'final' and home_score is not null and away_score is not null`);
  return rows<{ game_id: string; home_team_id: number; away_team_id: number; home_score: number; away_score: number }>(
    result,
  ).map((r) => ({
    gameId: r.game_id,
    homeTeamId: Number(r.home_team_id),
    awayTeamId: Number(r.away_team_id),
    homeScore: Number(r.home_score),
    awayScore: Number(r.away_score),
  }));
}

const abbrOf = (teamId: number) => getTeam(teamId)?.abbr ?? "";

/** A games row's projected score (null when none was published). */
function scoreOf(row: GameRow): ProjectedScore | null {
  return toProjectedScore({
    margin: row.scoreMargin,
    total: row.scoreTotal,
    home_pts: row.scoreHomePts,
    away_pts: row.scoreAwayPts,
    margin_lo: row.scoreMarginLo,
    margin_hi: row.scoreMarginHi,
    total_lo: row.scoreTotalLo,
    total_hi: row.scoreTotalHi,
    elo_margin: row.scoreEloMargin,
    level_total: row.scoreLevelTotal,
    score_source: row.scoreSource,
  });
}

function gamesBetween(db: Db, from: string, to: string) {
  return selectGames(db)
    .where(and(gte(games.gameDate, from), lte(games.gameDate, to)))
    .orderBy(asc(games.gameDate), asc(games.tipoffUtc), asc(games.gameId));
}

type GameRow = Awaited<ReturnType<typeof gamesBetween>>[number];

function team(teamId: number | null, past: PastGame[], day: string): SlateTeam {
  const t = requireTeam(teamId ?? -1);
  const stats = teamStats(past, t.team_id, day);
  return { teamId: t.team_id, abbr: t.abbr, city: t.city, name: t.name, ...stats.record, stats };
}

type ProjectionRow = typeof currentPlayerProjections.$inferSelect;

function playerLine(r: ProjectionRow): PlayerLine {
  const n = (v: number | null | undefined) => (v === null || v === undefined ? 0 : Number(v));
  const opt = (v: number | null | undefined) => (v === null || v === undefined ? null : Number(v));
  return {
    playerId: Number(r.playerId),
    teamId: Number(r.teamId),
    name: r.playerName ?? "",
    number: r.jerseyNumber ?? null,
    minutes: n(r.projMinutes),
    proj: { pts: n(r.pts), reb: n(r.reb), ast: n(r.ast) },
    range: {
      pts: [n(r.ptsLo), n(r.ptsHi)],
      reb: [n(r.rebLo), n(r.rebHi)],
      ast: [n(r.astLo), n(r.astHi)],
    },
    actual:
      r.actualMinutes === null || r.actualMinutes === undefined
        ? null
        : { minutes: Number(r.actualMinutes), pts: opt(r.actualPts), reb: opt(r.actualReb), ast: opt(r.actualAst) },
    status: r.injuryStatus ?? null,
  };
}

/** Each game's current projection set (one set per game: live beats backfill), by game id. */
async function playersFor(db: Db, rowsIn: GameRow[]): Promise<Map<string, GamePlayers>> {
  const ids = rowsIn.map((r) => r.gameId);
  const out = new Map<string, GamePlayers>();
  if (!ids.length) return out;
  const found = await db
    .select()
    .from(currentPlayerProjections)
    .where(inArray(currentPlayerProjections.gameId, ids))
    .orderBy(desc(currentPlayerProjections.projMinutes));
  const homeOf = new Map(rowsIn.map((r) => [r.gameId, r.homeTeamId]));
  for (const r of found) {
    const gameId = r.gameId ?? "";
    const entry = out.get(gameId) ?? { home: [], away: [], source: r.source === "live" ? "live" : "backfill" };
    (r.teamId === homeOf.get(gameId) ? entry.home : entry.away).push(playerLine(r));
    out.set(gameId, entry);
  }
  return out;
}

function toSlateGame(
  row: GameRow,
  past: PastGame[],
  day: string,
  players: GamePlayers = NO_PLAYERS,
  finished: readonly SeriesGame[] = [],
): SlateGame {
  const iso = (d: Date | string | null) => (d ? new Date(d).toISOString() : null);
  const series = seriesContext(
    { gameId: row.gameId, homeTeamId: Number(row.homeTeamId), awayTeamId: Number(row.awayTeamId) },
    finished,
    abbrOf,
  );
  return {
    gameId: row.gameId,
    gameDate: String(row.gameDate),
    seasonType: row.seasonType,
    tipoffUtc: iso(row.tipoffUtc),
    status: row.status as GameStatus,
    home: team(row.homeTeamId, past, day),
    away: team(row.awayTeamId, past, day),
    headToHead: headToHead(past, row.homeTeamId ?? -1, row.awayTeamId ?? -1, day),
    homeScore: row.homeScore,
    awayScore: row.awayScore,
    isNeutral: row.isNeutral,
    // Postseason games are labelled from their id and series (past ones have no schedule label).
    // The schedule carries sponsor names ("Emirates NBA Cup"); show the event name only.
    gameLabel: series?.label ?? (row.gameLabel?.replace(/^Emirates\s+/, "") || null),
    series,
    prediction:
      row.homeWinProb === null || row.homeWinProb === undefined
        ? null
        : {
            homeWinProb: row.homeWinProb,
            eloHomeWinProb: row.eloHomeWinProb ?? null,
            factors: (row.factors ?? []) as StoredFactor[],
            source: row.source === "backfill" ? "backfill" : "live",
            modelVersion: row.modelVersion ?? "",
            generatedAt: iso(row.generatedAt) ?? "",
          },
    players,
    score: scoreOf(row),
  };
}

async function withRecords(
  db: Db,
  rowsIn: GameRow[],
  day: string,
): Promise<{ games: SlateGame[]; details: Record<string, GameExtras> }> {
  // Records and stats are as of the games' day (games before it only).
  const ids = rowsIn.map((r) => r.gameId);
  const [past, players, finished] = await Promise.all([pastGames(db, day), playersFor(db, rowsIn), seriesGamesFor(db, ids)]);
  // An "if necessary" game whose series is already over isn't played: leave it out.
  const games = rowsIn
    .map((r) => toSlateGame(r, past, day, players.get(r.gameId), finished))
    .filter((g) => !(g.series?.decided && g.status === "scheduled"));
  const advanced = await advancedFor(db, games, day);
  // Each game's last 10s, season series and advanced stats, for the results screen's breakdown.
  const details = Object.fromEntries(
    games.map((g) => [
      g.gameId,
      {
        form: { home: recentGames(past, g.home.teamId, day), away: recentGames(past, g.away.teamId, day) },
        series: seriesGames(past, g.home.teamId, g.away.teamId, day),
        advanced: advanced.get(g.gameId) ?? null,
      },
    ]),
  );
  return { games, details };
}

/**
 * The home page's games: today's only (ET). When today has none, also the closest later day
 * that has games, so the page can offer it. Past days are never shown. Uncached.
 */
export async function fetchSlate(db: Db, today: string): Promise<Slate> {
  const todays = await gamesBetween(db, today, today);
  if (todays.length) {
    const { games: g, details } = await withRecords(db, todays, today);
    return { today, games: g, next: null, details };
  }
  const result = await db.execute(sql`select min(game_date)::text as day from games where game_date > ${today}`);
  const day = rows<{ day: string | null }>(result)[0]?.day ?? null;
  if (!day) return { today, games: [], next: null };
  const { games: g, details } = await withRecords(db, await gamesBetween(db, day, day), day);
  return { today, games: [], next: { day, games: g }, details };
}

// "use cache: remote" is shared by every server instance. Plain "use cache" lives in one instance's
// memory, which on Vercel is often gone by the next visit, so each visit would wake the database.

/** Cached slate, for as long as nothing in it can change (`freshness.ts`). */
export async function getSlate(today: string): Promise<Slate> {
  "use cache: remote";
  const { getDb } = await import("./client");
  const slate = await fetchSlate(getDb(), today);
  cacheLife(gamesLife([...slate.games, ...(slate.next?.games ?? [])], Date.now()));
  return slate;
}

/** One game in full for its breakdown page: the game, each team's last 10, the season series. */
export interface GameDetail {
  game: SlateGame;
  form: { home: RecentGame[]; away: RecentGame[] };
  series: PastGame[];
  advanced: GameAdvanced | null;
  /** The win-probability chart, once the game has started (Phase 20). */
  winProb: WinProbability | null;
  /** The projected players' live lines while the game is on (Phase 22). */
  livePlayers: LivePlayerLines | null;
}

/** ``gameId``'s breakdown, or null if there's no such game. Any day (past games included). Uncached. */
export async function fetchGameDetail(db: Db, gameId: string): Promise<GameDetail | null> {
  const [row] = await selectGames(db).where(eq(games.gameId, gameId)).limit(1);
  if (!row) return null;
  const day = String(row.gameDate);
  const [past, players, finished] = await Promise.all([pastGames(db, day), playersFor(db, [row]), seriesGamesFor(db, [gameId])]);
  const game = toSlateGame(row, past, day, players.get(gameId), finished);
  const [advanced, winProb, livePlayers] = await Promise.all([
    advancedFor(db, [game], day).then((m) => m.get(gameId) ?? null),
    fetchWinProbability(db, gameId),
    game.status === "live" ? fetchLivePlayerLines(db, gameId) : Promise.resolve(null),
  ]);
  return {
    game,
    advanced,
    winProb,
    livePlayers,
    form: {
      home: recentGames(past, game.home.teamId, day),
      away: recentGames(past, game.away.teamId, day),
    },
    series: seriesGames(past, game.home.teamId, game.away.teamId, day),
  };
}

/** Cached breakdown, for as long as nothing in it can change (`freshness.ts`). */
export async function getGameDetail(gameId: string): Promise<GameDetail | null> {
  "use cache: remote";
  const { getDb } = await import("./client");
  const detail = await fetchGameDetail(getDb(), gameId);
  cacheLife(gamesLife(detail ? [detail.game] : [], Date.now()));
  return detail;
}

export interface SeasonGrades {
  /** e.g. "2026-27" */
  season: string;
  /** Finished regular-season games with a pregame prediction, in date order. */
  games: GradedGame[];
}

/**
 * Every graded game (finished, pregame prediction; live beats backfill), grouped by season, newest
 * season first: regular-season games, or with ``postseason`` the play-in and playoffs. Uncached.
 */
export async function fetchGradedSeasons(db: Db, postseason = false): Promise<SeasonGrades[]> {
  const types = postseason ? sql`('playin', 'playoffs')` : sql`('regular')`;
  const result = await db.execute(sql`
    select g.season, g.game_id, g.game_date::text as game_date, h.abbr as home_abbr, a.abbr as away_abbr,
           g.home_score, g.away_score, p.home_win_prob, p.elo_home_win_prob, p.source,
           s.margin, s.total, s.home_pts, s.away_pts, s.margin_lo, s.margin_hi, s.total_lo, s.total_hi,
           s.elo_margin, s.level_total, s.source as score_source
      from games g
      join current_game_predictions p on p.game_id = g.game_id
      left join current_score_predictions s on s.game_id = g.game_id
      join teams h on h.team_id = g.home_team_id
      join teams a on a.team_id = g.away_team_id
     where g.status = 'final' and g.season_type in ${types}
       and g.home_score is not null and g.away_score is not null
     order by g.game_date, g.tipoff_utc, g.game_id`);
  const bySeason = new Map<string, GradedGame[]>();
  for (const r of rows<{
    season: string; game_id: string; game_date: string; home_abbr: string; away_abbr: string;
    home_score: number; away_score: number; home_win_prob: number; elo_home_win_prob: number | null; source: string;
  } & Record<string, unknown>>(result)) { // prettier-ignore
    const list = bySeason.get(r.season) ?? [];
    list.push({
      gameId: r.game_id,
      gameDate: String(r.game_date),
      homeAbbr: r.home_abbr,
      awayAbbr: r.away_abbr,
      homeScore: Number(r.home_score),
      awayScore: Number(r.away_score),
      homeWinProb: Number(r.home_win_prob),
      eloHomeWinProb: r.elo_home_win_prob === null ? null : Number(r.elo_home_win_prob),
      source: r.source === "live" ? "live" : "backfill",
      score: toProjectedScore(r),
    });
    bySeason.set(r.season, list);
  }
  return [...bySeason.entries()]
    .sort((a, b) => b[0].localeCompare(a[0]))
    .map(([season, games]) => ({ season, games }));
}

/** Cached graded games (results and predictions change a few times a day). */
export async function getGradedSeasons(postseason = false): Promise<SeasonGrades[]> {
  "use cache: remote";
  cacheLife("hours");
  const { getDb } = await import("./client");
  return fetchGradedSeasons(getDb(), postseason);
}

/** One season_odds row (joined with teams) as the page's type. */
function toTeamOdds(r: Record<string, unknown>): TeamOdds {
  return {
    teamId: n(r.team_id),
    abbr: String(r.abbr),
    city: String(r.city),
    name: String(r.name),
    conference: r.conference === "West" ? "West" : "East",
    winsNow: n(r.wins_now),
    lossesNow: n(r.losses_now),
    winsMean: n(r.wins_mean),
    lossesMean: n(r.losses_mean),
    winsP10: n(r.wins_p10),
    winsP90: n(r.wins_p90),
    seedProbs: (r.seed_probs as unknown[]).map(Number),
    top6Prob: n(r.top6_prob),
    playinProb: n(r.playin_prob),
    playoffProb: n(r.playoff_prob),
    round2Prob: n(r.round2_prob),
    confFinalsProb: n(r.conf_finals_prob),
    finalsProb: n(r.finals_prob),
    titleProb: n(r.title_prob),
    rating: n(r.rating),
  };
}

/**
 * The newest season odds (season_odds), the set from about a week earlier for the change column,
 * and every day's playoff and title chances this season for the trend chart. Null before the
 * simulator has run. Uncached.
 */
export async function fetchSeasonOdds(db: Db): Promise<SeasonOddsReport | null> {
  const latest = rows<{ season: string; as_of: string }>(
    await db.execute(sql`select season, max(as_of)::text as as_of from season_odds
      group by season order by season desc limit 1`),
  )[0];
  if (!latest?.as_of) return null;
  const { season } = latest;
  const asOf = String(latest.as_of);
  const prior = rows<{ as_of: string | null }>(
    await db.execute(sql`select max(as_of)::text as as_of from season_odds
      where season = ${season} and as_of <= ${asOf}::date - 7`),
  )[0]?.as_of;
  const select = (day: string) =>
    db.execute(sql`select o.*, t.abbr, t.city, t.name, t.conference from season_odds o
      join teams t on t.team_id = o.team_id where o.season = ${season} and o.as_of = ${day}`);
  const [now, before, hist, post] = await Promise.all([
    select(asOf),
    prior ? select(String(prior)) : Promise.resolve(null),
    db.execute(sql`select as_of::text as as_of, team_id, playoff_prob, title_prob from season_odds
      where season = ${season} order by as_of`),
    db.execute(sql`select game_id, game_date::text as game_date, status, home_team_id, away_team_id,
        home_score, away_score from games
      where season = ${season} and season_type in ('playin', 'playoffs')
        and home_team_id is not null and away_team_id is not null
      order by game_id`),
  ]);
  const teams = rows<Record<string, unknown>>(now).map(toTeamOdds);
  const first = rows<Record<string, unknown>>(now)[0];
  return {
    season,
    asOf,
    nSims: n(first?.n_sims),
    method: String(first?.method ?? ""),
    teams,
    weekAgo:
      before && prior
        ? { asOf: String(prior), teams: Object.fromEntries(rows<Record<string, unknown>>(before).map((r) => [n(r.team_id), toTeamOdds(r)])) }
        : null,
    history: rows<{ as_of: string; team_id: number; playoff_prob: number; title_prob: number }>(hist).map((r) => ({
      asOf: String(r.as_of),
      teamId: n(r.team_id),
      playoffProb: n(r.playoff_prob),
      titleProb: n(r.title_prob),
    })),
    postseason: rows<Record<string, unknown>>(post).map((r) => ({
      gameId: String(r.game_id),
      gameDate: String(r.game_date),
      status: String(r.status),
      homeTeamId: n(r.home_team_id),
      awayTeamId: n(r.away_team_id),
      homeScore: r.home_score === null ? null : n(r.home_score),
      awayScore: r.away_score === null ? null : n(r.away_score),
    })),
  };
}

/** Cached season odds (the simulator runs once a day, in the morning job). */
export async function getSeasonOdds(): Promise<SeasonOddsReport | null> {
  "use cache: remote";
  cacheLife("hours");
  const { getDb } = await import("./client");
  return fetchSeasonOdds(getDb());
}

/**
 * One team's season for /teams/[abbr]: its season_odds days (rating, rank among the teams that
 * day, odds), its games with their current pregame predictions, and its advanced stats before
 * ``today``. Null for an unknown team. Uncached.
 */
export async function fetchTeamPage(db: Db, abbr: string, today: string): Promise<TeamPageData | null> {
  const t = getTeam(abbr);
  if (!t) return null;
  const season = seasonFor(today);
  const [oddsRows, gameRows, totals] = await Promise.all([
    db.execute(sql`select * from (
        select o.*, t.abbr, t.city, t.name, t.conference, o.as_of::text as day,
               rank() over (partition by o.as_of order by o.rating desc) as rating_rank
          from season_odds o join teams t on t.team_id = o.team_id
         where o.season = ${season}) r
       where r.team_id = ${t.team_id} order by r.as_of`),
    selectGames(db)
      .where(and(eq(games.season, season), or(eq(games.homeTeamId, t.team_id), eq(games.awayTeamId, t.team_id))))
      .orderBy(asc(games.gameDate), asc(games.tipoffUtc), asc(games.gameId)),
    teamTotals(db, today),
  ]);
  const days = rows<Record<string, unknown>>(oddsRows);
  const ratings: RatingPoint[] = days.map((r) => ({ asOf: String(r.day), rating: n(r.rating), rank: n(r.rating_rank) }));
  const latest = days.at(-1);
  const iso = (d: Date | string | null) => (d ? new Date(d).toISOString() : null);
  const teamGames: TeamGame[] = gameRows.map((g) => {
    const atHome = g.homeTeamId === t.team_id;
    const mine = atHome ? g.homeScore : g.awayScore;
    const theirs = atHome ? g.awayScore : g.homeScore;
    const side = (p: number | null | undefined) => (p === null || p === undefined ? null : atHome ? p : 1 - p);
    return {
      gameId: g.gameId,
      gameDate: String(g.gameDate),
      tipoffUtc: iso(g.tipoffUtc),
      status: g.status as TeamGame["status"],
      seasonType: g.seasonType,
      atHome,
      opponentId: Number(atHome ? g.awayTeamId : g.homeTeamId),
      pointsFor: mine ?? null,
      pointsAgainst: theirs ?? null,
      winProb: side(g.homeWinProb),
      eloWinProb: side(g.eloHomeWinProb),
      source: g.source === "live" ? "live" : g.source === "backfill" ? "backfill" : null,
      score: scoreOf(g),
    };
  });
  const league = leagueAdvanced(totals);
  const finished = await seriesGamesFor(db, teamGames.map((g) => g.gameId));
  for (const g of teamGames) {
    const home = g.atHome ? t.team_id : g.opponentId;
    const away = g.atHome ? g.opponentId : t.team_id;
    const ctx = seriesContext({ gameId: g.gameId, homeTeamId: home, awayTeamId: away }, finished, abbrOf);
    g.stage = ctx?.label ?? null;
    g.decided = !!ctx?.decided && g.status === "scheduled";
  }
  return {
    team: { teamId: t.team_id, abbr: t.abbr, city: t.city, name: t.name, conference: t.conference, division: t.division },
    season,
    asOf: latest ? String(latest.day) : null,
    odds: latest ? toTeamOdds(latest) : null,
    oddsHistory: days.map((r) => ({
      asOf: String(r.day),
      teamId: t.team_id,
      playoffProb: n(r.playoff_prob),
      titleProb: n(r.title_prob),
    })),
    ratings,
    games: teamGames.filter((g) => !g.decided),
    advanced: league.get(t.team_id) ?? null,
    leagueAverage: leagueAverage(league.values()),
  };
}

/** Cached team page (ratings and odds change once a morning; results a few times a day). */
export async function getTeamPage(abbr: string, today: string): Promise<TeamPageData | null> {
  "use cache: remote";
  cacheLife("hours");
  const { getDb } = await import("./client");
  return fetchTeamPage(getDb(), abbr, today);
}

type WinProbRow = typeof winProbability.$inferSelect;

function toWinProbability(r: WinProbRow): WinProbability {
  return {
    gameId: r.gameId,
    period: r.period,
    clock: r.clock,
    homeScore: r.homeScore,
    awayScore: r.awayScore,
    homeWinProb: r.homeWinProb,
    pregameProb: r.pregameProb,
    isFinal: r.isFinal,
    points: r.points as WinProbPoint[],
    updatedAt: r.updatedAt.toISOString(),
    source: r.source,
  };
}

/** One game's win-probability chart, or null before it starts (Phase 20). */
export async function fetchWinProbability(db: Db, gameId: string): Promise<WinProbability | null> {
  const [row] = await db.select().from(winProbability).where(eq(winProbability.gameId, gameId)).limit(1);
  return row ? toWinProbability(row) : null;
}

/** The latest chance for each of ``ids`` that has one (the home page's cards). */
export async function fetchLiveChances(db: Db, ids: string[]): Promise<LiveChance[]> {
  if (!ids.length) return [];
  return db
    .select({
      gameId: winProbability.gameId,
      period: winProbability.period,
      clock: winProbability.clock,
      homeScore: winProbability.homeScore,
      awayScore: winProbability.awayScore,
      homeWinProb: winProbability.homeWinProb,
      isFinal: winProbability.isFinal,
    })
    .from(winProbability)
    .where(inArray(winProbability.gameId, ids));
}

/** The game-night job rewrites a live game's row about every 30 seconds: visitors share a
 * 15-second cache. */
const LIVE_CACHE = { stale: 15, revalidate: 15, expire: 60 };

/** A game's live player lines (Phase 22), or null when the game-night job hasn't written any. */
export async function fetchLivePlayerLines(db: Db, gameId: string): Promise<LivePlayerLines | null> {
  const [row] = await db.select().from(livePlayerLines).where(eq(livePlayerLines.gameId, gameId)).limit(1);
  if (!row) return null;
  return {
    gameId: row.gameId,
    period: row.period,
    clock: row.clock,
    isFinal: row.isFinal,
    updatedAt: row.updatedAt.toISOString(),
    players: row.players as LivePlayerRow[],
  };
}

export async function getLivePlayerLines(gameId: string): Promise<LivePlayerLines | null> {
  "use cache";
  cacheLife(LIVE_CACHE);
  const { getDb } = await import("./client");
  return fetchLivePlayerLines(getDb(), gameId);
}

export async function getWinProbability(gameId: string): Promise<WinProbability | null> {
  "use cache";
  cacheLife(LIVE_CACHE);
  const { getDb } = await import("./client");
  return fetchWinProbability(getDb(), gameId);
}

export async function getLiveChances(ids: string[]): Promise<LiveChance[]> {
  "use cache";
  cacheLife(LIVE_CACHE);
  const { getDb } = await import("./client");
  return fetchLiveChances(getDb(), ids);
}

/**
 * The live chance graded over ``season``'s finished games: at each moment in ``GRADED_MOMENTS``,
 * the last chart point at or before it (computed in Postgres, so the page never loads whole charts).
 */
export async function fetchLiveGrades(db: Db, season: string): Promise<LiveGrades | null> {
  const moments = sql.join(
    GRADED_MOMENTS.map(([t, label], i) => sql`(${t}::float8, ${label}::text, ${i}::int)`),
    sql`, `,
  );
  const result = await db.execute(sql`
    with g as (
      select w.points, (w.home_score > w.away_score)::int as y
        from win_probability w join games using (game_id)
        where w.is_final and games.season = ${season}
    ), m(mark, label, ord) as (values ${moments}),
    s as (
      select m.ord, m.label, g.y,
        (select (e.p->>1)::float8 from jsonb_array_elements(g.points) with ordinality e(p, i)
          where (e.p->>0)::float8 <= m.mark order by e.i desc limit 1) as p
        from g cross join m
    ), c as (select ord, label, y, least(greatest(p, 1e-6), 1 - 1e-6) as p from s where p is not null)
    select ord, label, count(*)::int as n,
      avg(case when (p >= 0.5)::int = y then 1.0 else 0.0 end)::float8 as "right",
      avg(-(y * ln(p) + (1 - y) * ln(1 - p)))::float8 as log_loss
      from c group by ord, label order by ord`);
  const found = rows<{ ord: number; label: string; n: number; right: number; log_loss: number }>(result);
  if (!found.length || !found[0].n) return null;
  return {
    season,
    n: Number(found[0].n),
    moments: found.map((r) => ({ label: r.label, n: Number(r.n), right: Number(r.right), logLoss: Number(r.log_loss) })),
  };
}

export async function getLiveGrades(season: string): Promise<LiveGrades | null> {
  "use cache: remote";
  cacheLife("hours");
  const { getDb } = await import("./client");
  return fetchLiveGrades(getDb(), season);
}
