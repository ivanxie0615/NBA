# CLAUDE.md

Guidance for Claude Code when working in this repository. Read this first, every session.

## What this project is

An NBA game outcome and player stat forecaster with a website. The daily game is called **Seven Shots** (the user's choice, Dec 2026; only in `GAME_NAME` in `web/lib/site.ts`). The rest of the site has **no brand name** (the user's decision, Nov 2026): its title is **NBA Game Predictor** (`SITE_NAME` in `web/lib/site.ts`) and its mark is a plain basketball (`web/components/ball-mark.tsx`). "Tip-Off" was the old working name; it survives only in code identifiers (the `tipoff` Python package and CLI) and older docs headings.

- A **Python ML pipeline** (`ml/`) ingests NBA data, builds features, trains models, and writes daily predictions to Postgres.
- A **Next.js website** (`web/`) hosted on Vercel reads those predictions. The home page is **Seven Shots**, a 2D daily game (`components/shots/`, `lib/daily/`); the model's picks for today's games are at `/games`.
- The 3D site it replaces (hologram players, the shot cinematic) is archived: tag `3d-site-v1`, branch `archive/3d-site`, guide in `docs/3D_ARCHIVE.md`. Don't add three.js back without the user asking.
- The website also has technical docs explaining the ML, so it doubles as a portfolio piece.

The full specs live in `docs/`:

| File | What it covers |
|---|---|
| `docs/PRD.md` | Product requirements, user flow, pages, edge cases |
| `docs/DESIGN.md` | Visual design and each page's layout |
| `docs/ARCHITECTURE.md` | System design, repo layout, DB schema, data flow |
| `docs/ML_PLAN.md` | Data, features, leakage rules, models, evaluation |
| `docs/LAUNCH_SEVEN_SHOTS.md` | The daily game's launch checklist, in order, and how to roll back |
| `docs/3D_ARCHIVE.md` | The archived 3D site: where it is, how to run it, which files aren't in git |
| `docs/ASSET_PIPELINE.md` | Archived, for reference: how the 3D models/textures were made |
| `docs/ROADMAP.md` | Phased build plan with checkboxes. **Work from this.** |

## How to work in this repo

1. Find the first unchecked phase in `docs/ROADMAP.md`. Work on one phase at a time.
2. Before writing code for a phase, briefly plan it and confirm the plan with the user if the phase has open decisions.
3. When a task is done, tick its checkbox in `docs/ROADMAP.md` and note anything surprising under that phase's "Notes".
4. If a decision changes a spec, update the relevant `docs/*.md` file in the same change. The docs must stay true.
5. Prefer small, reviewable commits with clear messages.

## Repo layout (target)

```
.
├── CLAUDE.md
├── README.md
├── docs/                  # planning specs (not the website's docs pages)
├── shared/
│   └── teams.json         # single source of truth for 30 teams (ids, abbrevs, colors)
├── ml/                    # Python package (uv-managed)
│   ├── pyproject.toml
│   ├── src/tipoff/        # ingest/, features/, models/, predict/, publish/
│   ├── tests/
│   └── notebooks/         # exploration only; nothing imports from here
├── web/                   # Next.js (App Router, TypeScript)
│   ├── app/
│   ├── components/        # ui/, home/, game/, how-it-works/, odds/, performance/, team/, docs/
│   ├── content/docs/      # MDX for the website's /docs section
│   ├── lib/
│   └── public/
├── assets-src/            # raw art of the archived 3D site, git-ignored (docs/3D_ARCHIVE.md). Leave it alone.
├── scripts/pre-push       # git hook: runs pipeline.yaml locally (skips if `pipeline` isn't installed)
├── pipeline.yaml          # local CI for the `pipeline` runner; mirrors ci.yml
└── .github/workflows/
```

## Commands

ML (run from `ml/`):
```bash
uv sync                          # install deps
uv run pytest                    # tests
uv run ruff check . && uv run ruff format .
uv run tipoff --help             # typer CLI (also: uv run python -m tipoff ...)
uv run tipoff ingest              # stats + cdn, then stage/validate (idempotent; --dry-run, --force)
uv run tipoff ingest --source cdn # cdn.nba.com only (safe in CI)
uv run tipoff features           # build data/features/game_features.parquet + player_features.parquet (--tune-elo to re-tune Elo)
uv run tipoff train --only baselines   # train + evaluate on 2024-25, log to MLflow
uv run tipoff train --only game        # Optuna + calibration + champion kind -> ml/config/game_model.json
uv run tipoff evaluate                 # 2025-26 walk-forward + factor importance (add --test only for a new major version)
uv run tipoff evaluate --test --player  # the player models' one-time 2025-26 test (already run)
uv run tipoff evaluate --test --score   # the score models' one-time 2025-26 test (already run)
uv run tipoff evaluate --postseason     # the win model on the 2016-17..2024-25 postseasons -> ml/config/postseason.json
uv run tipoff evaluate --test --postseason   # the win model's one-time 2025-26 postseason test (already run)
uv run tipoff evaluate --postseason --score  # projected score on past postseasons -> ml/config/postseason_score.json
uv run tipoff evaluate --postseason --player # player projections on past postseasons -> ml/config/postseason_players.json
uv run tipoff evaluate --postseason --live-player    # live player lines on past postseasons -> ml/config/postseason_live_players.json
uv run tipoff evaluate --test --postseason --live-player  # their one-time 2025-26 postseason test (already run)
uv run tipoff evaluate --test --postseason --player  # the playoff player lines' one-time 2025-26 test (already run)
uv run tipoff evaluate --test --postseason --score  # the projected score's one-time 2025-26 postseason test (already run)
uv run tipoff train --only champion    # fit on all games, register tipoff-game@champion
uv run tipoff train --only player      # player projections: pick models on 2024-25 -> ml/config/player_model.json
uv run tipoff train --only player-champion   # fit on all player-games, register tipoff-player@champion
uv run tipoff train --only score       # projected score: margin + total models on rolling validation -> ml/config/score_model.json
uv run tipoff train --only score-champion   # fit on all games, register tipoff-score@champion
uv run tipoff sync [--target prod]     # games from cdn.nba.com (safe in CI)
uv run tipoff predict --date today     # champion predictions + factors (live/) and player projections (players/) in data/predictions/
uv run tipoff publish --date today [--target prod]   # games + player projections, pregame-only guard
uv run tipoff results [--target prod]  # fill projected players' actual lines from staged box scores
uv run tipoff stats [--target prod] [--rewrite]  # box scores (this season and last) for the site's advanced stats
# every backfill refuses to run if local data misses finished games, and says what to run first (--allow-stale skips the check)
uv run tipoff backfill [--target prod] # weekly walk-forward history, source='backfill' (--what players: this season's projections)
uv run tipoff backfill --what postseason [--target prod]  # play-in and playoff picks (2025-26 and this season)
uv run tipoff backfill --what postseason-scores [--target prod]  # their projected scores
uv run tipoff backfill --what postseason-players [--target prod]  # their player lines (2025-26)
uv run tipoff freshness-check [--target prod]
uv run tipoff simulate [--date today] [--target prod]   # season odds -> season_odds (part of daily)
uv run tipoff simulate --backtest      # score the simulator on 2021-22..2024-25, regular season and postseason (MLflow + reports)
uv run tipoff backfill --what odds [--target prod]   # season odds for every day this season
uv run tipoff backfill --what scores [--target prod] # projected scores, weekly walk-forward (2025-26 and this season)
uv run tipoff ingest --source pbp      # cdn.nba.com play-by-play since 2019-20 for the live model, and who's on the floor (cached gzipped; not part of all)
uv run tipoff train --only live        # live win probability: pick the model on 2024-25 -> ml/config/live_model.json
uv run tipoff evaluate --test --live   # the live model's one-time 2025-26 test (already run, for live-v1 and live-v2)
uv run tipoff train --only live-champion   # fit on 2019-20..2025-26, register tipoff-live@champion
uv run tipoff backfill --what live [--target prod]  # win-probability charts for finished games (2025-26 and this season)
uv run tipoff train --only live-player # live player lines: pick the model on 2024-25 -> ml/config/live_player_model.json
uv run tipoff evaluate --test --live-player  # the live player model's one-time 2025-26 test (already run)
uv run tipoff train --only live-player-champion  # fit on 2019-20..2025-26, register tipoff-live-player@champion
uv run tipoff live --target prod       # the game-night job (what .github/workflows/live.yml runs)
uv run tipoff late-news [--target prod]  # follow the injury report until today's last tip-off, re-publish changed games (what .github/workflows/late-news.yml runs, with --cloud)
uv run tipoff game-replay              # the daily game's scoring on 2021-22..2024-25 -> ml/reports/daily_game.md (never 2025-26)
uv run tipoff game publish [--target prod]   # the daily game: the next game day's 7 questions, once (part of daily)
uv run tipoff game settle [--target prod]    # its results from final box scores (part of live, results-sync and daily)
uv run tipoff game fit                 # how results spread around projections (2024-25) -> ml/config/daily_game_spread.json
uv run tipoff monitor [--target prod]  # model monitor: prediction and results checks (what .github/workflows/monitor.yml runs, with --pull)
uv run tipoff monitor --validate       # redo its rules on 2017-18..2024-25 -> ml/config/monitor.json + ml/reports/monitor_validation.md
uv run tipoff daily --target prod --if-needed        # local fallback (launchd, scripts/daily.sh)
uv run tipoff daily --cloud --target prod            # what .github/workflows/daily.yml runs (cdn only)
uv run tipoff state push --what all --target prod    # staged history + the champions (game, player, score) for the cloud job
uv run tipoff retrain --target prod --dry-run        # weekly retrain (what .github/workflows/retrain.yml runs, without --dry-run)
uv run tipoff predict --date today
uv run tipoff publish            # writes predictions to Postgres
uv run tipoff daily              # ingest -> features -> predict -> publish
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db   # MLflow UI at localhost:5000
uv run --group notebook jupyter nbconvert --to notebook --execute --inplace notebooks/01_eda.ipynb
```

Web (run from `web/`):
```bash
pnpm install
pnpm dev                         # localhost:3000
pnpm lint && pnpm typecheck     # typecheck runs `next typegen` first
pnpm test                        # Vitest
pnpm build
pnpm test:e2e                    # plays the daily game in Google Chrome on the last `pnpm build` (needs the test Postgres; skips without it)
pnpm db:generate                 # after editing lib/db/schema.ts (commit drizzle/*.sql)
pnpm db:migrate && pnpm db:seed  # uses DATABASE_URL (root .env)
```

Whole repo (from the root): `pipeline` runs `pipeline.yaml` (same checks as CI). `docker compose up -d db` starts local Postgres (port 5433) for development and the DB tests.

Next.js 16 has breaking changes from older versions. Read `web/AGENTS.md` and the bundled guides in `web/node_modules/next/dist/docs/` before writing web code.

(Keep this section updated as commands change.)

LightGBM on macOS needs `brew install libomp` (CI's Ubuntu image already has it).

## Hard rules

**Data and ML**
- **No data leakage.** Every feature for a game must be computable using only information available *before tip-off*. Rolling stats use `.shift(1)` or an equivalent. There's a test for this. Keep it passing.
- **Time-based splits only.** Never random-split games for train/test. Train 2015-16..2023-24, validate 2024-25, test 2025-26 (`tipoff.config`). Only each model's one-time final evaluation may touch the test season (the game model's in Phase 3, the player models' in Phase 9, the score models' in Phase 18, the postseason win picks' and projected scores' in Phase 19, the playoff player lines' in Phase 23, the playoff live lines' in Phase 25, the live win probability's in Phases 20 and 25, which trains on 2019-20..2023-24 because play-by-play starts there); `models/data.train_valid` and `models/players.player_train_valid` can't return it. The one-time tests already ran (`ml/reports/test_2025-26.json`, `ml/reports/test_player_2025-26.json`, `ml/reports/test_score_2025-26.json`, `ml/reports/test_postseason_2025-26.json`, `ml/reports/test_postseason_score_2025-26.json`, `ml/reports/test_postseason_player_2025-26.json`, `ml/reports/test_live_2025-26.json`, `ml/reports/test_postseason_live_player_2025-26.json`); `tipoff evaluate --test` refuses to run again without `--force-retest`, which is for a new major model version only. Never pick or tune a model based on test numbers.
- Always report against baselines (home team wins, Elo) next to any model metric.
- Log every training run to MLflow with params, metrics, and the model artifact. After registering a new champion, push it for the cloud job: `tipoff state push --what champion --target prod` (`--what player-champion` for the player model, `--what score-champion` for the score model).
- If a feature's definition changes, bump `FEATURES_VERSION` in `features/build.py` so `features_hash` changes.
- `stats.nba.com` blocks cloud and CI IP ranges. **Never call it from GitHub Actions or Vercel.** The cloud daily job (`daily --cloud`) uses cdn.nba.com box scores only; a test enforces this. Historical and box-score ingestion runs on the developer's machine. The `cdn.nba.com` live and schedule JSON endpoints are fine to call from CI.
- Be polite to NBA endpoints: rate-limit requests (about 0.6s between calls), cache raw responses to disk, and never re-fetch data you already have. All NBA HTTP goes through `tipoff.ingest.http` (shared limiter and retries).
- `cdn.nba.com` returns 403 without a full browser-like header set. Use `tipoff.ingest.http.cdn_headers()` (nba_api's live headers), never a bare User-Agent.

**Web**
- The website **never** runs model inference. It only reads precomputed predictions from Postgres.
- Server Components fetch data. Use Client Components only where a page needs interaction.
- Cache Components are on: cache database reads with `'use cache: remote'` and a lifetime from `lib/db/freshness.ts` (Neon's free plan: ARCHITECTURE, "Staying on Neon's free plan"), other data with `'use cache'` + `cacheLife(...)`, never `export const revalidate`. Anything per request (`searchParams`, "today", `Math.random`) goes inside `<Suspense>` after `await connection()`. Client hooks that read the URL (`usePathname`) in the layout need a `<Suspense>` boundary.
- Respect `prefers-reduced-motion`: animations hold still or skip to their end state.
- The site must stay usable on mobile: no sideways scrolling at 360 px wide.
- Keep the initial JS small (the home page loads about 154 KB gzipped).

**Brand and IP**
- Use team **city and nickname text and colors** only. No team logos, no league logo, no wordmark artwork, no official uniform designs, and never real player likenesses or headshots. Players are shown as name, number and initials. (The exceptions made for the 3D site ended with it.)
- The site says it's an unofficial fan project, not affiliated with the NBA, once: on the Docs → Limitations page (`web/content/docs/limitations.mdx`). The user's decision (Nov 2026): don't put it in the footer, on the home page, or in page descriptions.

**Database**
- The schema lives only in `web/lib/db/schema.ts` (Drizzle). Python reflects tables; never define them twice.
- Neon is on the free plan (100 compute hours and 5 GB out a month, shared by dev and prod): don't poll it, don't keep it awake outside game hours, and don't download stored state that hasn't changed.
- Commands write to the dev branch by default. Only the daily job (and explicit `--target prod`) writes to prod.

**Secrets**
- Never commit `.env*` files except `.env.example`. Secrets: `DATABASE_URL`, `DATABASE_URL_PROD`, and in Vercel only `CRON_SECRET` and `GITHUB_DISPATCH_TOKEN` (the Vercel Schedules that start the daily workflow). Don't print them or ask the user to paste them into chat.

## Tech stack (decided)

- ML: Python 3.12, uv, pandas, scikit-learn, LightGBM and/or XGBoost, SHAP, MLflow, pytest, ruff, nba_api
- DB: Postgres (Neon), Drizzle ORM on the web side, SQLAlchemy/psycopg on the Python side
- Web: Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, GSAP (the how-it-works scroll story), Recharts (charts), MDX (docs)
- Hosting: Vercel (web), Neon (DB), GitHub Actions (scheduled jobs that don't touch stats.nba.com)

Use the latest stable versions at setup time and pin them.
