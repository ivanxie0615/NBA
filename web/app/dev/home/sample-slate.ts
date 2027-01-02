import { TEAM_STATS, type TeamAdvanced, type TeamStatKey } from "@/lib/advanced-stats";
import type { PlayerLine } from "@/lib/players";
import type { GameExtras, Slate, SlateGame, SlateTeam } from "@/lib/slate";
import type { RecentGame } from "@/lib/team-stats";
import { requireTeam, teams } from "@/lib/teams";

/** Made-up numbers for the dev preview. Nothing here is a real result or a real player. */
const DAY = "2027-01-01";
const idOf = (abbr: string) => teams.find((t) => t.abbr === abbr)!.team_id;

function team(abbr: string, wins: number, losses: number, pointsFor: number, pointsAgainst: number): SlateTeam {
  const t = requireTeam(idOf(abbr));
  const homeWins = Math.ceil(wins / 2);
  const homeLosses = Math.floor(losses / 2);
  return {
    teamId: t.team_id, abbr, city: t.city, name: t.name, wins, losses,
    stats: {
      games: wins + losses,
      record: { wins, losses },
      home: { wins: homeWins, losses: homeLosses },
      away: { wins: wins - homeWins, losses: losses - homeLosses },
      last10: { wins: 6, losses: 4 },
      streak: "W2", pointsFor, pointsAgainst,
      margin: Math.round((pointsFor - pointsAgainst) * 10) / 10,
      restDays: 1,
    },
  }; // prettier-ignore
}

function form(teamId: number): RecentGame[] {
  const opponents = teams.filter((t) => t.team_id !== teamId);
  return Array.from({ length: 10 }, (_, i) => {
    const pointsFor = 112 + ((i * 7) % 17);
    const pointsAgainst = 110 + ((i * 11) % 19);
    return {
      gameDate: `2026-12-${String(30 - i * 2).padStart(2, "0")}`,
      opponentId: opponents[i * 2].team_id, atHome: i % 2 === 0,
      pointsFor, pointsAgainst, won: pointsFor > pointsAgainst,
    };
  }); // prettier-ignore
}

function advanced(seed: number): TeamAdvanced {
  const values = {} as Record<TeamStatKey, number>;
  const ranks = {} as Record<TeamStatKey, number>;
  TEAM_STATS.forEach((s, i) => {
    values[s.key] = s.kind === "rating" ? 112 + ((seed + i * 3) % 9) : 0.2 + ((seed + i * 5) % 30) / 100;
    ranks[s.key] = 1 + ((seed * 3 + i * 7) % 30);
  });
  return { games: 32, values, ranks, of: 30 };
}

const lines = (teamId: number): PlayerLine[] =>
  Array.from({ length: 8 }, (_, i) => {
    const pts = 25 - i * 2.6;
    return {
      playerId: teamId * 10 + i, teamId, name: `Sample Player ${"ABCDEFGH"[i]}`, number: String(i + 1),
      minutes: 35 - i * 2.5,
      proj: { pts, reb: 8 - i * 0.6, ast: 6 - i * 0.5 },
      range: { pts: [pts - 8, pts + 9], reb: [3, 11], ast: [2, 9] },
      actual: null,
    };
  }); // prettier-ignore

function game(id: string, away: SlateTeam, home: SlateTeam, homeWinProb: number): SlateGame {
  const favors = homeWinProb > 0.5 ? "home" : "away";
  const factor = (name: string, pp: number) => ({ factor: name, label: name, favors, pp, logit: pp * 4 }) as const;
  return {
    gameId: id, gameDate: DAY, seasonType: "regular", tipoffUtc: `${DAY}T23:30:00Z`, status: "scheduled",
    home, away, homeScore: null, awayScore: null, isNeutral: false, gameLabel: null,
    headToHead: { home: 0, away: 0 },
    prediction: {
      homeWinProb, eloHomeWinProb: homeWinProb > 0.5 ? homeWinProb - 0.04 : homeWinProb + 0.04,
      factors: [factor("elo", 0.11), factor("recent_form", 0.06), factor("rest", 0.03)],
      source: "live", modelVersion: "sample", generatedAt: `${DAY}T14:00:00Z`,
    },
    players: { home: lines(home.teamId), away: lines(away.teamId), source: "live" },
  }; // prettier-ignore
}

export function sampleSlate(): Slate {
  const games = [
    game("sample-1", team("LAL", 22, 10, 117.4, 111.2), team("NYK", 17, 15, 113.1, 112.8), 0.31),
    game("sample-2", team("BOS", 20, 12, 116.0, 110.9), team("MIA", 19, 13, 112.4, 110.1), 0.46),
    game("sample-3", team("DEN", 15, 17, 114.9, 115.8), team("OKC", 27, 5, 120.3, 106.7), 0.79),
    // Already played, and the model was wrong: picking the Suns beats it.
    {
      ...game("sample-4", team("PHX", 14, 18, 111.2, 114.0), team("GSW", 18, 14, 115.5, 113.9), 0.66),
      status: "final" as const, awayScore: 118, homeScore: 109,
    }, // prettier-ignore
  ];
  const details = Object.fromEntries(
    games.map((g, i): [string, GameExtras] => [
      g.gameId,
      {
        form: { home: form(g.home.teamId), away: form(g.away.teamId) },
        series: [],
        advanced: { teams: { home: advanced(i + 2), away: advanced(i + 11) }, players: {} },
      },
    ]),
  );
  return { today: DAY, games, next: null, details };
}
