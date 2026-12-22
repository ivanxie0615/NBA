/**
 * Play-in and playoff context (Phase 19), worked out from game ids and results: NBA postseason ids
 * carry the bracket, so past games (which have no schedule labels) get the same labels as this
 * season's.
 *
 * - Playoffs ``004YY00RSG``: round R (1-4), series S, game G. Round 1's series 0-3 are East and
 *   4-7 West; round 2's 0-1 East, 2-3 West; round 3's 0 East, 1 West; round 4 is the Finals.
 * - Play-in ``005YY00RS1``: round 1 series 0 and 2 are 7 v 8, 1 and 3 are 9 v 10 (East first);
 *   round 2 (for the 8 seed) series 0 East, 1 West.
 */

export type PostseasonKind = "playin" | "playoffs";
export type Conference = "East" | "West";

export interface SeriesInfo {
  kind: PostseasonKind;
  round: number;
  conference: Conference | null;
  /** The id prefix every game of the series shares (play-in games are one-game "series"). */
  key: string;
  /** The game's number in its series (playoffs only). */
  gameNumber: number | null;
  /** "East First Round", "NBA Finals", "East Play-In: 7 vs 8", ... */
  stage: string;
}

const ROUNDS = ["First Round", "Conference Semifinals", "Conference Finals", "NBA Finals"];

/** The series a postseason game belongs to; null for other games. */
export function seriesInfo(gameId: string): SeriesInfo | null {
  if (!/^00[45]\d{7}$/.test(gameId)) return null;
  const round = Number(gameId[7]);
  const series = Number(gameId[8]);
  const key = gameId.slice(0, 9);
  if (gameId.startsWith("004")) {
    if (round < 1 || round > 4) return null;
    const perConf = [4, 2, 1][round - 1];
    const conference: Conference | null = round === 4 ? null : series < perConf ? "East" : "West";
    const stage = round === 4 ? ROUNDS[3] : `${conference} ${ROUNDS[round - 1]}`;
    return { kind: "playoffs", round, conference, key, gameNumber: Number(gameId[9]), stage };
  }
  if (round === 1 && series <= 3) {
    const conference: Conference = series < 2 ? "East" : "West";
    return { kind: "playin", round, conference, key, gameNumber: null, stage: `${conference} Play-In: ${series % 2 ? "9 vs 10" : "7 vs 8"}` };
  }
  if (round === 2 && series <= 1) {
    const conference: Conference = series === 0 ? "East" : "West";
    return { kind: "playin", round, conference, key, gameNumber: null, stage: `${conference} Play-In: for the 8 seed` };
  }
  return null;
}

export interface SeriesGame {
  gameId: string;
  homeTeamId: number;
  awayTeamId: number;
  homeScore: number;
  awayScore: number;
}

/** Wins by team id in ``games`` (finished games of one series). */
export function seriesWins(games: readonly SeriesGame[]): Map<number, number> {
  const wins = new Map<number, number>();
  for (const g of games) {
    const winner = g.homeScore > g.awayScore ? g.homeTeamId : g.awayTeamId;
    wins.set(winner, (wins.get(winner) ?? 0) + 1);
  }
  return wins;
}

export interface SeriesContext {
  info: SeriesInfo;
  /** Each side's series wins before this game. */
  home: number;
  away: number;
  /** A team already had four wins before this game (an "if necessary" game that isn't played). */
  decided: boolean;
  /** The label shown next to the date: stage, game number and the series score going in. */
  label: string;
}

/**
 * ``gameId``'s context from its series' finished games (any of them: only earlier game numbers
 * count). ``abbr`` names a team id. Null for regular-season and NBA Cup games.
 */
export function seriesContext(
  game: { gameId: string; homeTeamId: number; awayTeamId: number },
  finished: readonly SeriesGame[],
  abbr: (teamId: number) => string,
): SeriesContext | null {
  const info = seriesInfo(game.gameId);
  if (!info) return null;
  if (info.kind === "playin") return { info, home: 0, away: 0, decided: false, label: info.stage };
  const before = finished.filter(
    (g) => g.gameId.startsWith(info.key) && Number(g.gameId[9]) < (info.gameNumber ?? 0),
  );
  const wins = seriesWins(before);
  const home = wins.get(game.homeTeamId) ?? 0;
  const away = wins.get(game.awayTeamId) ?? 0;
  const parts = [info.stage, `Game ${info.gameNumber}`];
  if (home + away > 0) {
    if (home === away) parts.push(`Series tied ${home}–${away}`);
    else {
      const [lead, hi, lo] = home > away ? [game.homeTeamId, home, away] : [game.awayTeamId, away, home];
      parts.push(`${abbr(lead)} ${hi === 4 ? "won" : "leads"} ${hi}–${lo}`);
    }
  }
  return { info, home, away, decided: Math.max(home, away) >= 4, label: parts.join(" · ") };
}

/** Why a game has no player projections when it's a postseason game (see ML_PLAN 6d). */
export const POSTSEASON_PLAYERS_NOTE =
  "Player lines in the playoffs blend the projection with each player's recent games, playoff games included.";
