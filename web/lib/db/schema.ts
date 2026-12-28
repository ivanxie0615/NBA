/**
 * Database schema: the single source of truth (docs/ARCHITECTURE.md section 4).
 * Change it here, run `pnpm db:generate`, commit the SQL in web/drizzle/, then `pnpm db:migrate`.
 * The Python pipeline (ml/) reflects these tables at runtime instead of redefining them.
 */
import { sql } from "drizzle-orm";
import {
  boolean,
  check,
  customType,
  date,
  foreignKey,
  index,
  integer,
  jsonb,
  pgTable,
  pgView,
  primaryKey,
  real,
  text,
  timestamp,
} from "drizzle-orm/pg-core";

export const teams = pgTable("teams", {
  teamId: integer("team_id").primaryKey(), // NBA team id, e.g. 1610612738
  abbr: text("abbr").notNull().unique(),
  city: text("city").notNull(),
  name: text("name").notNull(),
  conference: text("conference").notNull(),
  division: text("division").notNull(),
});

export const GAME_STATUSES = ["scheduled", "live", "final", "postponed"] as const;

export const games = pgTable(
  "games",
  {
    gameId: text("game_id").primaryKey(), // e.g. 0022600123
    season: text("season").notNull(), // 2026-27
    seasonType: text("season_type").notNull().default("regular"),
    gameDate: date("game_date").notNull(), // ET schedule date
    tipoffUtc: timestamp("tipoff_utc", { withTimezone: true }),
    homeTeamId: integer("home_team_id").references(() => teams.teamId),
    awayTeamId: integer("away_team_id").references(() => teams.teamId),
    status: text("status", { enum: GAME_STATUSES }).notNull(),
    homeScore: integer("home_score"),
    awayScore: integer("away_score"),
    isNeutral: boolean("is_neutral").notNull().default(false),
    gameLabel: text("game_label"), // e.g. "Emirates NBA Cup", "East First Round"
    // Postseason (Phase 19): the game's number in its series, and whether it's an "if necessary"
    // game (games 5-7) that may not be played. The series score is worked out from finished games.
    seriesGameNumber: integer("series_game_number"),
    ifNecessary: boolean("if_necessary").notNull().default(false),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("games_game_date_idx").on(t.gameDate),
    check("games_status_check", sql`${t.status} in ('scheduled', 'live', 'final', 'postponed')`),
  ],
);

export const modelVersions = pgTable("model_versions", {
  modelVersion: text("model_version").primaryKey(), // e.g. game-v1
  kind: text("kind").notNull(), // game | player | score | live | live-player
  trainedAt: timestamp("trained_at", { withTimezone: true }).notNull(),
  trainWindow: text("train_window"),
  metrics: jsonb("metrics"),
  mlflowRunId: text("mlflow_run_id"),
});

export const PREDICTION_SOURCES = ["live", "backfill"] as const;

export const gamePredictions = pgTable(
  "game_predictions",
  {
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    modelVersion: text("model_version")
      .notNull()
      .references(() => modelVersions.modelVersion),
    generatedAt: timestamp("generated_at", { withTimezone: true }).notNull(),
    homeWinProb: real("home_win_prob").notNull(),
    /** Top factors: [{factor, label, favors, pp, logit}] (see shared/factors.json). */
    factors: jsonb("factors").notNull(),
    featuresHash: text("features_hash").notNull(),
    isPregame: boolean("is_pregame").notNull().default(true),
    /** live = published before tip-off; backfill = walk-forward backtest (data cutoff before the game). */
    source: text("source", { enum: PREDICTION_SOURCES }).notNull().default("live"),
    /** Elo's own pregame probability: the challenger shown beside the model on /performance. */
    eloHomeWinProb: real("elo_home_win_prob"),
  },
  (t) => [
    primaryKey({ columns: [t.gameId, t.modelVersion] }),
    check("game_predictions_prob_check", sql`${t.homeWinProb} between 0 and 1`),
    check("game_predictions_source_check", sql`${t.source} in ('live', 'backfill')`),
  ],
);

export const playerProjections = pgTable(
  "player_projections",
  {
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    playerId: integer("player_id").notNull(),
    teamId: integer("team_id").references(() => teams.teamId),
    playerName: text("player_name").notNull(),
    jerseyNumber: text("jersey_number"),
    modelVersion: text("model_version")
      .notNull()
      .references(() => modelVersions.modelVersion),
    projMinutes: real("proj_minutes"),
    pts: real("pts"),
    reb: real("reb"),
    ast: real("ast"),
    // 80% ranges
    ptsLo: real("pts_lo"),
    ptsHi: real("pts_hi"),
    rebLo: real("reb_lo"),
    rebHi: real("reb_hi"),
    astLo: real("ast_lo"),
    astHi: real("ast_hi"),
    generatedAt: timestamp("generated_at", { withTimezone: true }).notNull().defaultNow(),
    featuresHash: text("features_hash"),
    /** live = published before tip-off; backfill = walk-forward backtest (data cutoff before the game). */
    source: text("source", { enum: PREDICTION_SOURCES }).notNull().default("live"),
    /** The real line once the game is final (minutes 0 = didn't play); filled by `tipoff results`. */
    actualMinutes: real("actual_minutes"),
    actualPts: integer("actual_pts"),
    actualReb: integer("actual_reb"),
    actualAst: integer("actual_ast"),
    /** His status on the official injury report when projected (e.g. "Questionable"); null if not listed. */
    injuryStatus: text("injury_status"),
  },
  (t) => [
    primaryKey({ columns: [t.gameId, t.playerId, t.modelVersion] }),
    check("player_projections_source_check", sql`${t.source} in ('live', 'backfill')`),
  ],
);

/**
 * Projected score (Phase 18): the margin and total models' prediction for a game, from the score
 * champion (model versions `score-vN`). Home points = (total + margin) / 2, away = (total - margin) / 2.
 */
export const scorePredictions = pgTable(
  "score_predictions",
  {
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    modelVersion: text("model_version")
      .notNull()
      .references(() => modelVersions.modelVersion),
    generatedAt: timestamp("generated_at", { withTimezone: true }).notNull(),
    /** Home minus away, in points. */
    margin: real("margin").notNull(),
    total: real("total").notNull(),
    homePts: real("home_pts").notNull(),
    awayPts: real("away_pts").notNull(),
    // 80% ranges
    marginLo: real("margin_lo"),
    marginHi: real("margin_hi"),
    totalLo: real("total_lo"),
    totalHi: real("total_hi"),
    /** The baselines shown beside the model on /performance: Elo's margin and the league's scoring level. */
    eloMargin: real("elo_margin"),
    levelTotal: real("level_total"),
    featuresHash: text("features_hash"),
    isPregame: boolean("is_pregame").notNull().default(true),
    /** live = published before tip-off; backfill = walk-forward backtest (data cutoff before the game). */
    source: text("source", { enum: PREDICTION_SOURCES }).notNull().default("live"),
  },
  (t) => [
    primaryKey({ columns: [t.gameId, t.modelVersion] }),
    check("score_predictions_source_check", sql`${t.source} in ('live', 'backfill')`),
  ],
);

/**
 * Live win probability (Phase 20): one row per game, rewritten by the game-night job about every
 * 30 seconds while the game is on (`tipoff live`), and by `tipoff backfill --what live` for finished
 * games. `points` is the chart: [[elapsed seconds, home win chance, home score, away score], ...]
 * in play order, starting at tip-off with the pregame pick. A final game's last point is its result.
 */
export const winProbability = pgTable(
  "win_probability",
  {
    gameId: text("game_id")
      .primaryKey()
      .references(() => games.gameId),
    modelVersion: text("model_version")
      .notNull()
      .references(() => modelVersions.modelVersion),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull(),
    /** The latest state: period (5+ = overtime), seconds left in it, score, home win chance. */
    period: integer("period").notNull(),
    clock: real("clock").notNull(),
    homeScore: integer("home_score").notNull(),
    awayScore: integer("away_score").notNull(),
    homeWinProb: real("home_win_prob").notNull(),
    /** The pregame chance the chart starts from. */
    pregameProb: real("pregame_prob").notNull(),
    isFinal: boolean("is_final").notNull().default(false),
    points: jsonb("points").notNull(),
    /** live = written during the game; backfill = computed afterwards from its play-by-play. */
    source: text("source", { enum: PREDICTION_SOURCES }).notNull().default("live"),
  },
  (t) => [check("win_probability_source_check", sql`${t.source} in ('live', 'backfill')`)],
);

/**
 * Live player lines (Phase 22): one row per game, rewritten by the game-night job about every 30
 * seconds while the game is on, for the players who have a published pregame projection.
 * `players` is [{playerId, teamId, minutes, pf, onFloor, pts, reb, ast (so far), projPts,
 * projPtsLo, projPtsHi, projReb, ..., projAstHi (the projected final and its 80% range)}, ...].
 * A final game's row holds each player's final line (the projection equals it).
 */
export const livePlayerLines = pgTable("live_player_lines", {
  gameId: text("game_id")
    .primaryKey()
    .references(() => games.gameId),
  modelVersion: text("model_version")
    .notNull()
    .references(() => modelVersions.modelVersion),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull(),
  period: integer("period").notNull(),
  clock: real("clock").notNull(),
  isFinal: boolean("is_final").notNull().default(false),
  players: jsonb("players").notNull(),
});

/** Latest pregame prediction per game; live predictions win over backfilled ones. */
export const currentGamePredictions = pgView("current_game_predictions", {
  gameId: text("game_id"),
  modelVersion: text("model_version"),
  generatedAt: timestamp("generated_at", { withTimezone: true }),
  homeWinProb: real("home_win_prob"),
  factors: jsonb("factors"),
  featuresHash: text("features_hash"),
  isPregame: boolean("is_pregame"),
  source: text("source"),
  eloHomeWinProb: real("elo_home_win_prob"),
}).as(
  sql`select distinct on (game_id) * from game_predictions where is_pregame order by game_id, (source = 'live') desc, generated_at desc`,
);

/** Latest pregame projected score per game; live wins over backfill. */
export const currentScorePredictions = pgView("current_score_predictions", {
  gameId: text("game_id"),
  modelVersion: text("model_version"),
  generatedAt: timestamp("generated_at", { withTimezone: true }),
  margin: real("margin"),
  total: real("total"),
  homePts: real("home_pts"),
  awayPts: real("away_pts"),
  marginLo: real("margin_lo"),
  marginHi: real("margin_hi"),
  totalLo: real("total_lo"),
  totalHi: real("total_hi"),
  eloMargin: real("elo_margin"),
  levelTotal: real("level_total"),
  featuresHash: text("features_hash"),
  isPregame: boolean("is_pregame"),
  source: text("source"),
}).as(
  sql`select distinct on (game_id) * from score_predictions where is_pregame order by game_id, (source = 'live') desc, generated_at desc`,
);

/**
 * One projection set per game: the newest live set if there is one, else the newest backfill.
 * (Whole sets, so a game never mixes players from two runs.)
 */
export const currentPlayerProjections = pgView("current_player_projections", {
  gameId: text("game_id"),
  playerId: integer("player_id"),
  teamId: integer("team_id"),
  playerName: text("player_name"),
  jerseyNumber: text("jersey_number"),
  modelVersion: text("model_version"),
  projMinutes: real("proj_minutes"),
  pts: real("pts"),
  reb: real("reb"),
  ast: real("ast"),
  ptsLo: real("pts_lo"),
  ptsHi: real("pts_hi"),
  rebLo: real("reb_lo"),
  rebHi: real("reb_hi"),
  astLo: real("ast_lo"),
  astHi: real("ast_hi"),
  generatedAt: timestamp("generated_at", { withTimezone: true }),
  featuresHash: text("features_hash"),
  source: text("source"),
  actualMinutes: real("actual_minutes"),
  actualPts: integer("actual_pts"),
  actualReb: integer("actual_reb"),
  actualAst: integer("actual_ast"),
  injuryStatus: text("injury_status"),
}).as(
  sql`select p.* from player_projections p join (select distinct on (game_id) game_id, model_version from player_projections order by game_id, (source = 'live') desc, generated_at desc) pick using (game_id, model_version)`,
);

const bytea = customType<{ data: Buffer; driverData: Buffer }>({
  dataType: () => "bytea",
});

/**
 * Pipeline state for the cloud daily job (not read by the website): the compressed staged game
 * history ("staged") and the champion model bundle ("champion"), written by `tipoff state push`.
 */
export const pipelineState = pgTable("pipeline_state", {
  key: text("key").primaryKey(),
  data: bytea("data").notNull(),
  sha256: text("sha256").notNull(),
  bytes: integer("bytes").notNull(),
  meta: jsonb("meta"),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

/**
 * Box scores for the advanced stats (docs/DESIGN.md section 5): one row per team per game and one
 * per player per game, regular season, this season and last. Written by `tipoff stats` (part of
 * the daily job) from the staged box scores; the website aggregates them into season-to-date
 * ratings, the Four Factors and player shooting and usage, from games before the day only.
 */
const boxColumns = {
  minutes: integer("minutes").notNull(),
  pts: integer("pts").notNull(),
  fgm: integer("fgm").notNull(),
  fga: integer("fga").notNull(),
  fg3m: integer("fg3m").notNull(),
  fg3a: integer("fg3a").notNull(),
  ftm: integer("ftm").notNull(),
  fta: integer("fta").notNull(),
  oreb: integer("oreb").notNull(),
  dreb: integer("dreb").notNull(),
  ast: integer("ast").notNull(),
  stl: integer("stl").notNull(),
  blk: integer("blk").notNull(),
  tov: integer("tov").notNull(),
  pf: integer("pf").notNull(),
};

export const teamGameStats = pgTable(
  "team_game_stats",
  {
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    teamId: integer("team_id")
      .notNull()
      .references(() => teams.teamId),
    oppTeamId: integer("opp_team_id")
      .notNull()
      .references(() => teams.teamId),
    season: text("season").notNull(),
    gameDate: date("game_date").notNull(),
    isHome: boolean("is_home").notNull(),
    ...boxColumns,
    oppPts: integer("opp_pts").notNull(),
    /** Possessions (box-score estimate, the same formula as the ML features). */
    poss: real("poss").notNull(),
  },
  (t) => [
    primaryKey({ columns: [t.gameId, t.teamId] }),
    index("team_game_stats_season_date_idx").on(t.season, t.gameDate),
  ],
);

export const playerGameStats = pgTable(
  "player_game_stats",
  {
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    playerId: integer("player_id").notNull(),
    teamId: integer("team_id")
      .notNull()
      .references(() => teams.teamId),
    season: text("season").notNull(),
    gameDate: date("game_date").notNull(),
    playerName: text("player_name").notNull(),
    ...boxColumns,
  },
  (t) => [
    primaryKey({ columns: [t.gameId, t.playerId] }),
    index("player_game_stats_player_date_idx").on(t.playerId, t.gameDate),
  ],
);

/**
 * Season odds from the Monte Carlo season simulator (ml/src/tipoff/simulate), one row per team per
 * day. History is kept for the trend chart on /odds.
 */
export const seasonOdds = pgTable(
  "season_odds",
  {
    season: text("season").notNull(),
    asOf: date("as_of").notNull(), // ET date the simulation ran for (games before it count)
    teamId: integer("team_id")
      .notNull()
      .references(() => teams.teamId),
    winsNow: integer("wins_now").notNull(),
    lossesNow: integer("losses_now").notNull(),
    winsMean: real("wins_mean").notNull(),
    lossesMean: real("losses_mean").notNull(),
    winsP10: real("wins_p10").notNull(),
    winsP90: real("wins_p90").notNull(),
    /** Chance of each conference seed 1..15. */
    seedProbs: real("seed_probs").array().notNull(),
    top6Prob: real("top6_prob").notNull(),
    playinProb: real("playin_prob").notNull(),
    playoffProb: real("playoff_prob").notNull(),
    round2Prob: real("round2_prob").notNull(),
    confFinalsProb: real("conf_finals_prob").notNull(),
    finalsProb: real("finals_prob").notNull(),
    titleProb: real("title_prob").notNull(),
    /** Elo rating going into the as_of date. */
    rating: real("rating").notNull(),
    nSims: integer("n_sims").notNull(),
    method: text("method").notNull(), // e.g. elo-hot-v1
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    primaryKey({ columns: [t.season, t.asOf, t.teamId] }),
    check("season_odds_title_check", sql`${t.titleProb} between 0 and 1`),
  ],
);

/**
 * The daily game (Phase 27): one set of seven questions per game day, the same for everyone.
 * Written once by the pipeline (ml/src/tipoff/daily_game/store.py). After that only an answer's
 * `ruled_out_at` and the result columns change: never a question, a chance or a tier. Kept apart
 * from game_predictions, so a set made for a future day never reaches /performance.
 */
export const dailySets = pgTable("daily_sets", {
  gameDay: date("game_day").primaryKey(), // ET schedule date
  season: text("season").notNull(),
  /** The scoring in force: {most, fewest, winner} -> {cuts, points}. */
  rules: jsonb("rules").notNull(),
  /** Where the chances came from: {game, player, spread}. */
  models: jsonb("models").notNull(),
  publishedAt: timestamp("published_at", { withTimezone: true }).notNull().defaultNow(),
  /** Every question has a result. */
  settledAt: timestamp("settled_at", { withTimezone: true }),
  /** Checked again the next morning for box-score corrections; never changes after this. */
  finalAt: timestamp("final_at", { withTimezone: true }),
});

export const DAILY_KINDS = ["winner", "most", "fewest"] as const;
export const DAILY_STATS = ["pts", "reb", "ast", "blk", "stl", "fg3m"] as const;

export const dailyQuestions = pgTable(
  "daily_questions",
  {
    gameDay: date("game_day")
      .notNull()
      .references(() => dailySets.gameDay),
    q: integer("q").notNull(), // 0..6, the order they're asked in
    kind: text("kind", { enum: DAILY_KINDS }).notNull(),
    stat: text("stat", { enum: DAILY_STATS }), // null for winner
    gameIds: text("game_ids").array().notNull(),
    /** Tip-off of its earliest game when published. The live lock follows `games.tipoff_utc`. */
    lockAt: timestamp("lock_at", { withTimezone: true }).notNull(),
    settledAt: timestamp("settled_at", { withTimezone: true }),
  },
  (t) => [
    primaryKey({ columns: [t.gameDay, t.q] }),
    check("daily_questions_kind_check", sql`${t.kind} in ('winner', 'most', 'fewest')`),
    check("daily_questions_stat_check", sql`(${t.kind} = 'winner') = (${t.stat} is null)`),
  ],
);

export const dailyOptions = pgTable(
  "daily_options",
  {
    gameDay: date("game_day").notNull(),
    q: integer("q").notNull(),
    answerId: integer("answer_id").notNull(), // player id, or team id for winner
    gameId: text("game_id")
      .notNull()
      .references(() => games.gameId),
    teamId: integer("team_id")
      .notNull()
      .references(() => teams.teamId),
    name: text("name").notNull(),
    /** Secret until a pick locks: the page must never be sent these three for an unpicked answer. */
    chance: real("chance").notNull(), // of finishing first, if he plays
    tier: integer("tier").notNull(), // 0 Common, 1 Uncommon, 2 Rare, 3 Legendary
    fullPoints: integer("full_points").notNull(),
    /** Listed Out before the question locked: he can't be picked, and his pickers pick again. */
    ruledOutAt: timestamp("ruled_out_at", { withTimezone: true }),
    /** scored | void (sat out, or his game was postponed); null until settled. */
    result: text("result", { enum: ["scored", "void"] }),
    value: integer("value"), // his stat, or 1/0 for winner
    place: integer("place"), // null: no place
    points: integer("points"),
  },
  (t) => [
    primaryKey({ columns: [t.gameDay, t.q, t.answerId] }),
    foreignKey({
      columns: [t.gameDay, t.q],
      foreignColumns: [dailyQuestions.gameDay, dailyQuestions.q],
    }),
    check("daily_options_chance_check", sql`${t.chance} between 0 and 1`),
    check("daily_options_tier_check", sql`${t.tier} between 0 and 3`),
    check("daily_options_result_check", sql`${t.result} in ('scored', 'void')`),
  ],
);

export type Game = typeof games.$inferSelect;
export type GamePrediction = typeof gamePredictions.$inferSelect;
export type PlayerProjection = typeof currentPlayerProjections.$inferSelect;
export type SeasonOdds = typeof seasonOdds.$inferSelect;
export type ScorePrediction = typeof currentScorePredictions.$inferSelect;
