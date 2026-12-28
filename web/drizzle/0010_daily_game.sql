CREATE TABLE "daily_options" (
	"game_day" date NOT NULL,
	"q" integer NOT NULL,
	"answer_id" integer NOT NULL,
	"game_id" text NOT NULL,
	"team_id" integer NOT NULL,
	"name" text NOT NULL,
	"chance" real NOT NULL,
	"tier" integer NOT NULL,
	"full_points" integer NOT NULL,
	"ruled_out_at" timestamp with time zone,
	"result" text,
	"value" integer,
	"place" integer,
	"points" integer,
	CONSTRAINT "daily_options_game_day_q_answer_id_pk" PRIMARY KEY("game_day","q","answer_id"),
	CONSTRAINT "daily_options_chance_check" CHECK ("daily_options"."chance" between 0 and 1),
	CONSTRAINT "daily_options_tier_check" CHECK ("daily_options"."tier" between 0 and 3),
	CONSTRAINT "daily_options_result_check" CHECK ("daily_options"."result" in ('scored', 'void'))
);
--> statement-breakpoint
CREATE TABLE "daily_questions" (
	"game_day" date NOT NULL,
	"q" integer NOT NULL,
	"kind" text NOT NULL,
	"stat" text,
	"game_ids" text[] NOT NULL,
	"lock_at" timestamp with time zone NOT NULL,
	"settled_at" timestamp with time zone,
	CONSTRAINT "daily_questions_game_day_q_pk" PRIMARY KEY("game_day","q"),
	CONSTRAINT "daily_questions_kind_check" CHECK ("daily_questions"."kind" in ('winner', 'most', 'fewest')),
	CONSTRAINT "daily_questions_stat_check" CHECK (("daily_questions"."kind" = 'winner') = ("daily_questions"."stat" is null))
);
--> statement-breakpoint
CREATE TABLE "daily_sets" (
	"game_day" date PRIMARY KEY NOT NULL,
	"season" text NOT NULL,
	"rules" jsonb NOT NULL,
	"models" jsonb NOT NULL,
	"published_at" timestamp with time zone DEFAULT now() NOT NULL,
	"settled_at" timestamp with time zone,
	"final_at" timestamp with time zone
);
--> statement-breakpoint
ALTER TABLE "daily_options" ADD CONSTRAINT "daily_options_game_id_games_game_id_fk" FOREIGN KEY ("game_id") REFERENCES "public"."games"("game_id") ON DELETE no action ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "daily_options" ADD CONSTRAINT "daily_options_team_id_teams_team_id_fk" FOREIGN KEY ("team_id") REFERENCES "public"."teams"("team_id") ON DELETE no action ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "daily_options" ADD CONSTRAINT "daily_options_game_day_q_daily_questions_game_day_q_fk" FOREIGN KEY ("game_day","q") REFERENCES "public"."daily_questions"("game_day","q") ON DELETE no action ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "daily_questions" ADD CONSTRAINT "daily_questions_game_day_daily_sets_game_day_fk" FOREIGN KEY ("game_day") REFERENCES "public"."daily_sets"("game_day") ON DELETE no action ON UPDATE no action;