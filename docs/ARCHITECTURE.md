# Architecture: Tip-Off

## 1. Overview

```
 ┌────────────────────────── Developer machine (residential IP) ───────────────────────────┐
 │  tipoff.ingest  ── stats.nba.com (via nba_api) ──►  ml/data/raw/  (parquet, cached)      │
 │        │                                                                                 │
 │        ▼                                                                                 │
 │  tipoff.features ─► ml/data/features/*.parquet                                           │
 │        │                                                                                 │
 │        ▼                                                                                 │
 │  tipoff.train ─► MLflow (ml/mlflow.db or remote) ─► registered model "tipoff-game" v{N}   │
 │        │                                                                                 │
 │        ▼                                                                                 │
 │  tipoff.predict ─► predictions + SHAP factors + player projections                       │
 │        │                                                                                 │
 │        ▼                                                                                 │
 │  tipoff.publish ─────────────────────────────────────────────┐                           │
 └──────────────────────────────────────────────────────────────┼───────────────────────────┘
                                                                ▼
 ┌──────────── GitHub Actions (cloud) ────────────┐     ┌──────────────┐     ┌────────────────────┐
 │ schedule-sync: cdn.nba.com schedule/scoreboard │ ──► │ Neon Postgres│ ◄── │ Next.js on Vercel  │ ◄── visitors
 │ results-sync:  final scores → grade preds      │     └──────────────┘     │ (reads only, ISR)  │
 │ CI: tests, lint, typecheck, build              │                          └────────────────────┘
 └────────────────────────────────────────────────┘
```

**Why it's split this way**
- `stats.nba.com` drops connections from cloud and CI IP ranges, so anything that needs it (historical game logs, box scores, advanced stats) runs locally on a schedule. `cdn.nba.com` (schedule, scoreboard) works from anywhere, so schedule and result syncing can run in GitHub Actions. It sits behind Akamai, which returns 403 unless requests carry a full browser-like header set (nba_api's live headers); the manual `cdn-probe` workflow confirmed GitHub-hosted runners get through with those headers. The official injury report PDFs (`ak-static.cms.nba.com`, a static S3 host behind Akamai) also answer GitHub-hosted runners (probed 2026-11-21), with the same headers minus `Host`.
- Predictions change at most once a day, so the website reads precomputed rows. No Python runs on Vercel. That keeps the site fast, cheap, and simple.

## 2. Daily schedule (all times ET)

| Time | Where | Job | What it does |
|---|---|---|---|
| ~06:07 | GitHub Actions | `schedule-sync` | `tipoff sync --target prod`: upserts the whole current season's games from the cdn schedule (which also carries final scores) |
| 09:05 and 12:05 (Vercel Schedules), plus GitHub's ~09:07, 12:07 and 15:07 as a backstop | GitHub Actions, started by Vercel | `daily` → `tipoff daily --cloud --target prod --if-needed` | pull staged history + champions from `pipeline_state` → cdn.nba.com box scores for newly finished games → incremental stage → push history back → sync → the official injury report as of 09:00 ET (staged and pushed) → predict today and project its players → publish both → fill projected players' actual lines → box scores → season odds (`tipoff simulate`: 10,000 simulations of the rest of the season, today's games at the published probabilities) → freshness check. The player, box-score and odds steps run after the game predictions are out and never stop the job; neither does a missing injury report (predictions go out without it). Exits immediately once today is published |
| 17:50 (Vercel Schedule), plus GitHub's ~17:52 and ~18:52 as a backstop | GitHub Actions, started by Vercel | `daily` → `tipoff daily --cloud --target prod --refresh` | the evening refresh: once the 17:45 ET injury report snapshot is due, stage it, re-predict today's games and players and re-publish the ones that haven't started (the pregame guard keeps started games untouched). Once a day: a later run, or a day with no evening report, does nothing |
| 09:30, retried hourly to 18:30, and at login | Local launchd agent (`ml/scripts/daily.sh`), **fallback** | `tipoff daily --target prod --if-needed` | same job using stats.nba.com; only acts if the cloud run hasn't published. **Uninstalled 2026-11-20** after six clean cloud days; `ml/scripts/install_launchd.sh` reinstalls it if the cloud job ever needs a backup |
| 10:40 (Vercel Schedule), plus GitHub's ~10:37 | GitHub Actions, started by Vercel | `freshness-check` | syncs, then fails (GitHub emails) if any of today's games (play-in and playoffs included; not a playoff "if necessary" game whose series is already over) lacks a live prediction |
| ~20:17, 23:17 and 02:17 | GitHub Actions | `results-sync` | same sync, plus live status/scores from today's scoreboard |
| ~11:23 (GitHub's cron, best effort) | GitHub Actions | `monitor` → `tipoff monitor --target prod --pull` | the model monitor (Phase 21): pulls the staged history (for the players' last-10 averages), then checks the win chance, projected score and player projections twice: the last 3 game days of published predictions against the baseline (agreement, shift, spread; limits from 2017-18..2024-25) and the last 200 graded games (error against the baseline, one-sided z > 3.09 on 3 game days in a row). Settings in `ml/config/monitor.json`. On an alert it opens one issue labeled `model-health`, comments once a day while it lasts and closes it when every check is back to normal (`issues: write`). Never calls stats.nba.com |
| 10:50 and 18:05 (Vercel Schedules), plus GitHub's ~18:20 as a backstop | GitHub Actions, started by Vercel | `late-news` → `tipoff late-news --cloud --target prod` | late injury news (Phase 24, `predict/late_news.py`): from 2 hours before each game until it tips off, reads the official injury report every 5 minutes; when a game's list changes, predicts the day again and re-publishes only that game (win chance, projected score, player lines). Only games that already have a live pick, and never one that has started (the usual publish guards). A game the current report doesn't list is left alone. If the evening refresh, running late, writes an older pick over a newer one, the next look puts it back. Stages and pushes nothing, so it can run next to `daily` (own `concurrency: late-news`). Same time limit and handoff as `live`. Never calls stats.nba.com |
| 11:40 and 18:30 (Vercel Schedules), plus GitHub's ~18:45 as a backstop | GitHub Actions, started by Vercel | `live` → `tipoff live --target prod` | the game-night job (Phase 20): while any of today's games is on or tips off within 20 minutes, about every 30 seconds: today's scoreboard (status and score onto `games`), then each live game's cdn.nba.com play-by-play, its chances from the live champion (`pipeline_state`, `live_champion`) starting at the published pregame pick, written to `win_probability`. Since live-v2 (Phase 25) the chances know who's on the floor (`ingest/pbp_floor.py`): players are rated once at the start from the box scores in `staged` (`pipeline_state`), and without them both fives count as even. From the same play-by-play document, the projected players' live lines (Phase 22) from the live player champion (`live_player_champion`), written to `live_player_lines`, for games with published projections (play-in and playoffs included since Phase 25); a failure there never stops the chart. A finished game gets its final row (the last point is the result). A run with no game due before its 340-minute limit exits at once; one that reaches the limit with games still on starts the next run itself (`gh workflow run`, `actions: write`). One run at a time (`concurrency: live`). Never calls stats.nba.com |
| Mon ~07:17 | GitHub Actions | `retrain` → `tipoff retrain --target prod` | pull staged history + both champions from `pipeline_state` → refit each recipe on every completed game → weekly walk-forward over the last 4 complete weeks, compared with what was published for the same games → push a refit (`game-v4-r<date>`, `player-v2-r<date>`) only if it's no worse (log loss within 0.005; player MAE ratio within 1%) → report in the job summary; an issue when a champion is kept. Shares the daily job's concurrency group |

GitHub cron runs in UTC, so Actions times drift by an hour with DST (shown for EST), and GitHub treats scheduled runs as best effort: from 2026-11-16 to 11-21 every scheduled workflow in this repo started 5–11 hours late and most hourly slots never ran, so the day's first publish landed around 4:45–6:20 PM ET. Manual (`workflow_dispatch`) runs start at once. So Vercel Schedules (`web/vercel.json`, in `America/New_York`, so no DST drift; Hobby starts each run within 15 minutes of its time) call `POST /api/cron/<job>` (`web/app/api/cron/[job]/route.ts`), which checks `Authorization: Bearer $CRON_SECRET` and asks the GitHub API to dispatch the workflow on `main` with a fine-grained token (`GITHUB_DISPATCH_TOKEN`: this repo only, Actions read and write). Both secrets live only in Vercel's environment. The workflows keep their own cron as a backstop; every job is idempotent, so a second run does nothing. The site only starts the workflows: it never runs a model or writes to the database. The daily job no longer needs the Mac: cdn.nba.com box scores carry every counting stat the features use (verified field by field against stats.nba.com), and pace and ratings come from the box-score possession formula for every season, so history and new games match. stats.nba.com is still used locally for historical ingest and rebuilds.

**Pipeline state** (`pipeline_state` table, written by `tipoff state push`): `staged` = the three staged parquet tables plus the staged injury report snapshots (`injury_reports.parquet`, `injury_snapshots.parquet`) (tar.gz, ~5 MB), `champion` = the champion `GameModel` (joblib) with its provenance, `player_champion` = the champion `PlayerModel` (joblib) with its provenance. `score_champion` = the projected-score champion `ScorePair` (joblib, Phase 18) with its provenance. `live_champion` = the live win-probability `LiveModel` (joblib, Phase 20), read by the game-night job. `live_player_champion` = the live player-line `LivePlayerModel` (joblib, Phase 22); without it the game-night job writes the win probability only. The cloud job reads them and pushes `staged` back after adding games; without a `player_champion` (or `score_champion`) it still publishes game predictions and skips the projections (or projected scores); a failure in either never stops the win predictions. Pulls verify a SHA-256 and only unpack the expected files (the injury tables are optional, so archives from before them still unpack). After registering a new champion locally, run `tipoff state push --what champion --target prod` (`--what player-champion` for the player model, `--what score-champion` for the score model, `--what live-champion` for the live model, `--what live-player-champion` for the live player lines).

## 3. Repo layout

```
.
├── shared/teams.json, shared/factors.json   # factors: feature groups + copy for explanations
├── ml/
│   ├── pyproject.toml            # uv; ruff; pytest config
│   ├── src/tipoff/
│   │   ├── config.py             # paths, seasons, constants (pydantic-settings)
│   │   ├── seasons.py            # season strings, season types, game-id prefixes
│   │   ├── ingest/
│   │   │   ├── http.py           # shared rate limiter, retries, cdn headers
│   │   │   ├── pbp.py            # cdn.nba.com play-by-play: gzipped raw cache, one staged row per game state (2019-20 on)
│   │   │   ├── pbp_floor.py      # who is on the floor at each play, from the plays so far, and how strong each five is (live-v2)
│   │   │   ├── nba_stats.py      # nba_api wrappers with rate limit + disk cache + manifest
│   │   │   ├── nba_cdn.py        # schedule/scoreboard from cdn.nba.com
│   │   │   ├── injury_report.py  # official injury report PDFs: as-of fetch, parse, name matching
│   │   │   ├── stage.py          # raw -> validated games / team_games / player_games
│   │   │   └── schemas.py        # pandera schemas
│   │   ├── features/
│   │   │   ├── timeline.py       # played + scheduled games, one row per team-game
│   │   │   ├── team_form.py      # rolling team stats (shifted!) blended with priors
│   │   │   ├── elo.py            # Elo + grid-search tuning (params in ml/config/elo_params.json)
│   │   │   ├── schedule.py       # rest days, back-to-backs, travel, time zones
│   │   │   ├── availability.py   # who's out (missed the previous game)
│   │   │   ├── lineup.py         # lineup strength (recent minutes × player rating)
│   │   │   ├── injury.py         # the injury report: adjusted lineup strength, player inputs
│   │   │   ├── columns.py, schemas.py
│   │   │   └── build.py          # assembles the game-level feature table + features_hash
│   │   ├── models/
│   │   │   ├── data.py           # load features, time-based splits (test season unreachable)
│   │   │   ├── baselines.py      # home team, Elo-logistic, LogReg
│   │   │   ├── train_baselines.py
│   │   │   ├── game_outcome.py   # GameModel: LogReg / LightGBM / log-odds ensemble + calibrator
│   │   │   ├── train_game.py     # Optuna, out-of-time calibration, champion kind (validation only)
│   │   │   ├── final.py          # one-time test, walk-forward, champion registration
│   │   │   ├── players.py        # PlayerModel: minutes × per-minute rates, quantile ranges + CQR
│   │   │   ├── train_player.py   # selection on 2024-25, one-time test, tipoff-player@champion
│   │   │   ├── live.py           # LiveModel (live win probability): inputs (with who's on the floor), out-of-time priors, minute grid
│   │   │   ├── train_live.py     # selection on 2024-25 and season by season against live-v1, one-time test, tipoff-live@champion
│   │   │   ├── live_players.py   # LivePlayerModel (live player lines): inputs, baselines, out-of-time pregame projections
│   │   │   ├── train_live_players.py # selection on 2024-25, one-time test, tipoff-live-player@champion
│   │   │   └── monitor_history.py # the monitor's rules set and checked on 2017-18..2024-25
│   │   ├── evaluate/             # backtest, metrics, calibration, plots
│   │   ├── predict/              # inference; explain.py turns contributions into top factors; players.py projects lines (+ backfill); live.py is the game-night job and the chart backfill; live_players.py the live player lines (a late scratch from the box score's inactive list); late_news.py follows the injury report until tip-off
│   │   ├── publish/              # writes to Postgres (SQLAlchemy); players.py: projections + actual lines; monitor.py: the model monitor's checks
│   │   └── cli.py                # typer CLI: tipoff ingest|features|train|predict|publish|results|backfill|daily|live|monitor|state
│   ├── tests/
│   │   ├── test_no_leakage.py
│   │   ├── test_features.py
│   │   └── test_publish_schema.py
│   ├── scripts/daily.sh            # local fallback for the daily job (launchd)
│   ├── data/                     # git-ignored: raw/stats, raw/cdn, staged, features
│   ├── reports/figures/          # PNGs from notebooks, reused by the website docs
│   └── notebooks/                # EDA only
├── web/
│   ├── app/
│   │   ├── page.tsx                      # home: Seven Shots, the daily game (components/shots, lib/daily)
│   │   ├── games/page.tsx                # today's games with the model's picks
│   │   ├── how-it-works/page.tsx         # static scroll story (content in lib/story.ts)
│   │   ├── performance/page.tsx
│   │   ├── odds/page.tsx                 # season odds (season_odds)
│   │   ├── docs/[[...slug]]/page.tsx     # MDX
│   │   ├── game/[id]/page.tsx (+ opengraph-image.tsx)
│   ├── components/
│   │   ├── home/                 # GameList (today's games)
│   │   ├── how-it-works/         # Chapter (ScrollTrigger progress), the chapter visuals
│   │   ├── charts/               # WinProbBar, FactorBars, CalibrationChart, RollingAccuracy
│   │   └── ui/                   # shadcn components
│   ├── lib/
│   │   ├── db/ (schema.ts, client.ts, queries.ts)   # Drizzle
│   │   ├── teams.ts               # imports ../../shared/teams.json
│   │   └── factor-copy.ts         # feature name → human copy
│   ├── content/docs/*.mdx
│   └── public/
├── assets-src/                   # raw art of the archived 3D site (git-ignored; docs/3D_ARCHIVE.md)
├── scripts/pre-push              # local CI before each push
└── .github/workflows/ ci.yml, schedule-sync.yml, results-sync.yml, freshness-check.yml, live.yml, monitor.yml
```

## 4. Database schema (Postgres)

```sql
-- Teams are static; seeded from shared/teams.json
create table teams (
  team_id      integer primary key,          -- NBA team id, e.g. 1610612738
  abbr         text unique not null,         -- BOS
  city         text not null,
  name         text not null,
  conference   text not null,
  division     text not null
);

-- Source of truth: web/lib/db/schema.ts (Drizzle) -> web/drizzle/*.sql. This block summarizes it.
create table games (
  game_id       text primary key,            -- NBA game id, e.g. 0022600123
  season        text not null,               -- 2026-27
  season_type   text not null default 'regular', -- regular | playin | playoffs | cup_final
  game_date     date not null,               -- ET schedule date
  tipoff_utc    timestamptz,
  home_team_id  integer references teams,
  away_team_id  integer references teams,
  status        text not null,               -- scheduled | live | final | postponed
  home_score    integer,
  away_score    integer,
  is_neutral    boolean not null default false,
  game_label    text,                        -- e.g. "Emirates NBA Cup"
  series_game_number integer,                -- postseason: the game's number in its series (Phase 19)
  if_necessary  boolean not null default false, -- playoff games 5-7, played only if the series is still on
  updated_at    timestamptz default now()
);
create index on games (game_date);

create table model_versions (
  model_version text primary key,            -- e.g. game-v7 (MLflow registered version)
  kind          text not null,               -- game | player
  trained_at    timestamptz not null,
  train_window  text,                        -- "2015-16..2025-26"
  metrics       jsonb,                       -- validation metrics
  mlflow_run_id text
);

create table game_predictions (
  game_id        text references games,
  model_version  text references model_versions,
  generated_at   timestamptz not null,
  home_win_prob  real not null,
  factors        jsonb not null,             -- [{factor, label, favors, pp, logit}] top 5 (shared/factors.json)
  features_hash  text not null,
  is_pregame     boolean not null default true,  -- data cutoff before tip-off
  source         text not null default 'live',   -- live | backfill (walk-forward backtest)
  elo_home_win_prob real,                    -- Elo's own pregame probability (challenger)
  primary key (game_id, model_version)
);

create table player_projections (
  game_id        text references games,
  player_id      integer not null,
  team_id        integer references teams,
  player_name    text not null,
  jersey_number  text,
  model_version  text references model_versions,
  proj_minutes   real,
  pts real, reb real, ast real,
  pts_lo real, pts_hi real,                  -- 80% ranges
  reb_lo real, reb_hi real, ast_lo real, ast_hi real,
  generated_at   timestamptz not null default now(),
  features_hash  text,
  source         text not null default 'live',   -- live | backfill (walk-forward backtest)
  actual_minutes real,                        -- the real line once final (0 = didn't play)
  actual_pts integer, actual_reb integer, actual_ast integer,
  injury_status  text,                        -- e.g. 'Questionable' on the official report when projected
  primary key (game_id, player_id, model_version)
);

-- Projected score (Phase 18): home = (total + margin) / 2, away = (total - margin) / 2
create table score_predictions (
  game_id        text references games,
  model_version  text references model_versions,   -- score-vN (backfill: score-vN-wf)
  generated_at   timestamptz not null,
  margin real not null, total real not null,      -- home minus away; both teams' points
  home_pts real not null, away_pts real not null,
  margin_lo real, margin_hi real,                 -- 80% ranges
  total_lo real, total_hi real,
  elo_margin real,                                -- baselines shown on /performance:
  level_total real,                               --   Elo's margin, the league's scoring level
  features_hash  text,
  is_pregame     boolean not null default true,
  source         text not null default 'live',    -- live | backfill (walk-forward backtest)
  primary key (game_id, model_version)
);

-- Latest pregame projected score per game (live beats backfill)
create view current_score_predictions as
select distinct on (game_id) * from score_predictions where is_pregame
order by game_id, (source = 'live') desc, generated_at desc;

-- One whole projection set per game: newest live set, else newest backfill
create view current_player_projections as
select p.* from player_projections p join (
  select distinct on (game_id) game_id, model_version from player_projections
  order by game_id, (source = 'live') desc, generated_at desc
) pick using (game_id, model_version);

-- Convenience view the website uses: latest pregame prediction per game (live beats backfill)
create view current_game_predictions as
select distinct on (game_id) *
from game_predictions
where is_pregame
order by game_id, (source = 'live') desc, generated_at desc;

-- Box scores for the advanced stats (migration 0003_box_score_stats): regular season, this
-- season and last. Facts, upserted by `tipoff stats` (part of the daily job).
create table team_game_stats (
  game_id text references games, team_id int references teams, opp_team_id int references teams,
  season text, game_date date, is_home boolean,
  minutes int, pts int, fgm int, fga int, fg3m int, fg3a int, ftm int, fta int,
  oreb int, dreb int, ast int, stl int, blk int, tov int, pf int,
  opp_pts int, poss real,              -- box-score possession estimate (same as the ML features)
  primary key (game_id, team_id)
);
create table player_game_stats (
  game_id text references games, player_id int, team_id int references teams,
  season text, game_date date, player_name text,
  minutes int, pts int, fgm int, fga int, fg3m int, fg3a int, ftm int, fta int,
  oreb int, dreb int, ast int, stl int, blk int, tov int, pf int,
  primary key (game_id, player_id)
);

-- Season odds (migration 0005_season_odds): one row per team per day from the season simulator
-- (ml/src/tipoff/simulate), written by `tipoff simulate` (part of the daily job). History is kept.
create table season_odds (
  season text, as_of date, team_id int references teams,
  wins_now int, losses_now int,        -- record before as_of
  wins_mean real, losses_mean real, wins_p10 real, wins_p90 real,
  seed_probs real[],                   -- chance of each conference seed 1..15
  top6_prob real, playin_prob real, playoff_prob real, round2_prob real,
  conf_finals_prob real, finals_prob real, title_prob real,
  rating real,                         -- Elo going into as_of
  n_sims int, method text,             -- e.g. elo-hot-v1
  created_at timestamptz default now(),
  primary key (season, as_of, team_id)
);

-- Live win probability (migration 0008_win_probability, Phase 20): one row per game, rewritten by
-- the game-night job (`tipoff live`) about every 30 seconds while the game is on, and by
-- `tipoff backfill --what live` for finished games (source 'backfill', never over a live row).
create table win_probability (
  game_id text primary key references games,
  model_version text not null references model_versions,   -- live-vN (live-vN-wf: fit before the season)
  updated_at timestamptz not null,
  period int not null, clock real not null,                  -- latest state; period 5+ = overtime
  home_score int not null, away_score int not null,
  home_win_prob real not null, pregame_prob real not null,
  is_final boolean not null default false,
  points jsonb not null,                                     -- [[elapsed s, home chance, home pts, away pts], ...]
  source text not null default 'live' check (source in ('live', 'backfill'))
);

-- Live player lines (migration 0009_live_player_lines, Phase 22): one row per game, rewritten by
-- the game-night job about every 30 seconds while the game is on, for the players with a
-- published pregame projection. A final game's row holds the final lines.
create table live_player_lines (
  game_id text primary key references games,
  model_version text not null references model_versions,   -- live-player-vN
  updated_at timestamptz not null,
  period int not null, clock real not null,
  is_final boolean not null default false,
  players jsonb not null   -- [{playerId, teamId, minutes, pf, onFloor, pts, reb, ast, projPts, projPtsLo, projPtsHi, ...}, ...]
);
```

**Integrity rules**
- `publish` refuses to write a live prediction for a game whose `tipoff_utc` has passed. The upsert also carries `WHERE games.tipoff_utc > now()`, so a started game's prediction can't be replaced even if the local clock is wrong. Past predictions are immutable.
- Backfilled rows (`source = 'backfill'`, model version `game-vN-wf`) are weekly walk-forward predictions: each comes from a model trained only on games before its week. They're labelled so `/performance` can say which history is a backtest and which was published live. They never replace live rows.
- `/performance` joins `current_game_predictions` with `games where status = 'final'`.
- Player projections follow the same rules: live sets are only written for games that haven't tipped off (checked against the database clock in the write's transaction, with the games' rows locked), each game's set is replaced whole for its model version so a player who drops out doesn't linger, and backfilled sets (`player-vN-wf`) never touch live rows. Play-in and playoff games use the postseason blend (`player-vN-post`, backfilled as `player-vN-post-wf`). `tipoff results` fills `actual_*` from the staged box scores once a game is final; a projected player missing from a final box score gets `actual_minutes = 0`.

### The daily game (migration 0010_daily_game, Phase 27)

| Table | One row per | Holds |
|---|---|---|
| `daily_sets` | game day | season, the rules and models used, `published_at`, `settled_at` (every question has a result), `final_at` (the next morning's check is done) |
| `daily_questions` | question (0 to 6) | kind (`winner`, `most`, `fewest`), stat, its games, the lock time when published, `settled_at` |
| `daily_options` | answer | player or team, chance, tier, full points, `ruled_out_at`, then the result (`scored` or `void`), value, place, points |

`ml/src/tipoff/daily_game/store.py` is the only writer. Every step does nothing if the tables don't exist, and none can stop the job it runs in.

- **Publish** (`daily`, after the predictions; `tipoff game publish`): the next day with a game still to start, once, in one transaction. Today's set uses the published predictions. A later day's (no games today) uses predictions made for the set only: nothing goes to `game_predictions` or the files `publish` reads.
- **Lock:** the tip-off now of the question's earliest game that isn't postponed or moved. The same rule is in `store.py` (`LOCKS`) and `web/lib/daily/rules.ts`.
- **Ruled out** (`daily`, evening refresh, `late-news`): players listed Out before the lock can't be picked, and whoever picked them picks again. Later, or if he just doesn't play, the pick is void. So is a pick on a postponed or moved game.
- **Settle** (`live` as games end, hourly `results-sync`, `daily` the next morning; `tipoff game settle`): from final cdn.nba.com box scores, question by question. From 9 AM ET the next day one more check picks up stat corrections, then the set is final.

## 5. Web data flow

Next.js 16 with **Cache Components** (`cacheComponents: true`): route-segment `revalidate` no longer exists.

- `app/page.tsx` renders a static shell and, inside `<Suspense>`, the day's games: it calls `await connection()`, computes "today" in ET, loads the slate and lists it (`components/home/game-list.tsx`, a Server Component with no JavaScript of its own). Temporary, until the 2D game.
- `getSlate(today)` (`lib/db/queries.ts`) is a `'use cache: remote'` function whose lifetime depends on its games (see "Staying on Neon's free plan"). It wraps `fetchSlate(db, today)`, a plain function that the tests run against Postgres. It returns today's games in tip-off order and, only when today has none, the closest later day with games (`next`), with `current_game_predictions` (live beats backfill). It also loads the season's finished regular-season games before that day and works out each team's numbers (`lib/team-stats.ts`: record, home/away, last 10, streak, points for/against, margin, rest) and the season series, so a game's full breakdown needs no extra request. Advanced stats come with it (`advancedFor`): one query sums every team's box scores (and its opponents') this season before the day, one sums the projected players' (with their teams' totals in those games, for usage, and their last 5); `lib/advanced-stats.ts` turns the sums into ratings, pace, the Four Factors, league ranks, true shooting, usage and per-36. `fetchGameDetail` does the same for one game. Each game also carries its projected player lines from `current_player_projections` (one whole set per game, split by team, most projected minutes first; `lib/players.ts`) and its projected score from `current_score_predictions` (a left join; `score` is null without one; `lib/score.ts`). Past days are never returned. The team pages and `/performance` (`fetchGradedSeasons`) join the same view, and `/performance` grades it with `scoreGrades` (mean absolute errors against Elo's margin and the league scoring level, 80% range coverage).
- `/docs/[[...slug]]` imports `web/content/docs/{slug}.mdx` (`@next/mdx`; `mdx-components.tsx` maps links and adds `<Diagram>`), prerendered for every page in `lib/docs.ts` (`DOC_SECTIONS`, the single list behind the sidebar, static params and previous/next). "On this page" comes from `docToc(slug)`, which reads the MDX source's headings (cached for good).
- `/performance` reads `getGradedSeasons()` (cached, `cacheLife('hours')`, after `await connection()` so the page renders per request and CI builds need no database): every finished regular-season game with its `current_game_predictions` row, by season. `lib/performance.ts` turns a season into a summary (metrics vs Elo and the home-team baseline, rolling accuracy, calibration, best and worst calls, the last 150 picks) that a client component charts with Recharts.
- Live win probability (Phase 20): `fetchGameDetail` adds the game's `win_probability` row (null before tip-off); the game page's chart (`components/game/win-probability.tsx`, a client component) asks `GET /api/win-probability/[id]` about every 30 seconds while the game is on and the tab is visible. `GET /api/win-probability?ids=...` (up to 20 games) gives a list of games their latest chances; nothing calls it since the 3D home page was archived, and it's kept for the 2D game. Both routes read through `'use cache'` helpers with a 15-second `cacheLife` (`getWinProbability`, `getLiveChances`), so visitors share reads; the job rewrites a live row about every 30 seconds. `lib/win-prob.ts` holds the clock labels and chart arithmetic.
- Live player lines (Phase 22): for a live game, `fetchGameDetail` adds its `live_player_lines` row; the game page's player tables (`components/game/live-player-tables.tsx`, a client component) ask `GET /api/live-player-lines/[id]` about every 30 seconds while the game is on and the tab is visible, through `getLivePlayerLines` (the same 15-second `cacheLife`). `lib/live-lines.ts` shapes the rows; the site computes nothing.
- `/odds` reads `getSeasonOdds()` (cached, `cacheLife('hours')`, after `await connection()`): the newest `season_odds` day, the day about a week earlier (the change column) and every day's playoff and title chances this season (the trend chart). `lib/odds.ts` formats and sorts; a client component draws both conference tables and the chart.
- `/teams/[abbr]` reads `getTeamPage(abbr, today)` (cached, `cacheLife('hours')`, after `await connection()`): the team's `season_odds` days this season (rating, rank that day, odds), its games with `current_game_predictions` (graded and upcoming) and its `team_game_stats` totals. No new tables: everything comes from what the daily job already writes. `lib/team-page.ts` holds the pure helpers. The 30 pages are prerendered shells (`generateStaticParams`); `proxy.ts` sends any other casing (`/teams/LAL`) to the lowercase URL with a 308 before rendering. `/teams` reads `getSeasonOdds()`, which now carries each team's `rating`.
- `/game/[id]` reads `getGameDetail(id)` (cached for as long as the game can't change; wraps `fetchGameDetail`): the game for any day (with its player lines and, once final, their real numbers), plus each team's last 10 results and the season series, from the same finished-games query. The page reads `params` inside `<Suspense>` (no `generateStaticParams`), and `generateMetadata` and `opengraph-image.tsx` use the same cached call.
- DB driver (`lib/db/client.ts`, server-only): Neon's HTTP driver for `*.neon.tech` URLs, node-postgres otherwise (local Docker, CI).
- Env: `next.config.ts` loads the repo-root `.env` with `@next/env` (`forceReload`, because Next has already cached `web/`'s env by then). Vercel sets `DATABASE_URL` itself.

- The daily game (`lib/daily/`): three routes over one server-only read of the day's set, cached only as long as it can't change (`life.ts`). `GET /api/daily` gives the questions and answers in name order, never a tier, chance or score. `POST /api/daily/pick` checks the lock and injury list, then returns the picked answer's tier and full points. `GET /api/daily/results?day=&picks=` gives the results of the picks sent. Nothing about a visitor is stored on the server: `storage.ts` keeps picks, history and streak in the browser, and in memory when storage is blocked or full.

### Staying on Neon's free plan

The free plan gives the project (prod and dev together) 100 compute hours and 5 GB of outgoing transfer a month, then stops the database until the next period. It ran out on 2026-12-27. Compute counts while the database is awake, and it sleeps after 5 idle minutes. So:

- **Stored state is downloaded only when it changed.** `tipoff.state.pull` asks for the checksum first and uses the copy in `TIPOFF_STATE_CACHE` if it matches; the workflows keep that folder with `actions/cache`. The bytes come in binary: as text they're twice the size (12.5 MB a pull before, 6.3 MB now, 0.2 KB when unchanged).
- **Table definitions are read once per run** (`tipoff.db.table`). The live job used to read them again on every update, about 116 KB every 30 seconds. It also reads the pregame picks and projections once per game.
- **`late-news` looks at the report every 5 minutes, but at the database every 30** unless the report changed or a tip-off is within 20 minutes.
- **The site's database reads use `'use cache: remote'`**, shared by all server instances, for as long as the data can't change (`web/lib/db/freshness.ts`): a minute during a game, up to 15 minutes before one, a week for old games. Only the live chart and live player lines keep a 15-second cache, and only pages of a game in progress ask for them.
- **The daily game asks only when there can be news** (`web/lib/daily/life.ts`): an open page checks every minute while its picks' games are on, every 3 minutes in the hour before a lock, otherwise every 15 minutes or less often, and never while it's in the background. So a player ruled out early in the day can take up to 15 minutes to show as out.
- **Backstop schedules run three times a day**, not hourly.

When adding a job or a page, keep the database asleep outside game hours, and never poll it for something that can't have changed. Neon's autoscaling maximum should be 0.25 CU: a bigger size uses the hours up to 8 times faster.

### Search and analytics

- **Metadata:** every page builds its title, description, canonical URL and Open Graph/Twitter tags with `pageMeta()` (`lib/site.ts`; Next merges these objects shallowly, so each page sets them in full). The share image is `app/opengraph-image.tsx` (static), or the game's own `app/game/[id]/opengraph-image.tsx`. Metadata that depends on request data (the game pages) streams into the body for browsers; HTML-limited bots (Slackbot, X, Facebook, Bingbot and Google's crawlers among them, Next's default list) get it in `<head>` before the page streams, so link previews work. Googlebot also renders the body.
- **`/sitemap.xml`** (`app/sitemap.ts`, per request): the main pages, the docs, and every graded game (this season and last) from the cached graded-games query; the static pages alone if the database is unreachable. **`/robots.txt`**: everything allowed except `/dev/`, which also carries `noindex`.
- **Vercel Web Analytics** (cookieless page views) and **Speed Insights** (real-user Core Web Vitals) are in the root layout (`@vercel/analytics`, `@vercel/speed-insights`, inside `<Suspense>`). Their scripts are served by Vercel at `/_vercel/insights` and `/_vercel/speed-insights` only once each is enabled in the Vercel project; elsewhere they 404 and record nothing.
- **Game events** (`lib/daily/track.ts`): `Game started`, `Question answered` (question number, tier), `Game finished` (how many were answered) and `Result shared` (share sheet or copy). Never a pick, player or team. Vercel records custom events only on Pro and Enterprise plans.

## 6. Environments and secrets

| Var | Used by | Where set |
|---|---|---|
| `DATABASE_URL` | ml (dev runs), web | local `.env`: the Neon `dev` branch, **direct** host (branched from main with its data; auto-delete set to Never). Vercel: set by the Neon integration (main branch) |
| `DATABASE_URL_PROD` | ml daily job | local `.env`: Neon main branch, **direct** (non-`-pooler`) host. GitHub secret `DATABASE_URL` holds the same value (mapped to `DATABASE_URL_PROD` in workflows) |
| `MLFLOW_TRACKING_URI` | ml | local `.env` (default `sqlite:///<repo>/ml/mlflow.db`, artifacts in `ml/mlartifacts/`) |
| `NEXT_PUBLIC_SITE_URL` | web (canonical links, sitemap, share images) | optional; defaults to the production vercel.app URL (`web/lib/site.ts`). Set in Vercel when a custom domain is connected |

The Neon project was created through the Vercel integration; its main branch is prod (Postgres 18). The site only reads, so Vercel previews reading prod is harmless and needs no separate setting. A Neon `dev` branch is for local web development (the Neon HTTP driver can't talk to plain Postgres). Branches in this Vercel-linked project are tied to Vercel deployments and the create dialog defaults to auto-deleting after a day, so `dev` must be created by hand with auto-delete set to Never (Branches → Create a branch manually); if it disappears, recreate it that way and copy its direct connection string into `.env`. The pipeline's dev runs and the DB tests use Postgres 18 in Docker (`docker compose up -d db`, port 5433). Migrations: `pnpm db:generate` → commit `web/drizzle/*.sql` → `pnpm db:migrate` (dev, then `DATABASE_URL=$DATABASE_URL_PROD pnpm db:migrate`) → `pnpm db:seed`.

## 7. CI (GitHub Actions)
- `ci.yml` (on PR and main): `ml` ruff + pytest (fixture data, no network, plus DB tests against a Postgres 17 service using the real Drizzle migrations), `web` lint + typecheck + test + build + browser test (`web/e2e/`: plays the daily game in the runner's Google Chrome against the build, with its own schema in the test database).
- Scheduled workflows listed in §2. None of them call `stats.nba.com`.
