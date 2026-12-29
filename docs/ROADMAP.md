# Roadmap: Tip-Off

Work top to bottom. One phase is roughly one or a few Claude Code sessions. Tick boxes as you go and add notes under each phase.

The ML track (Phases 1–4) and web track (Phases 5–8) can be interleaved. The web starts with **placeholder 3D and fixture data**, so it isn't blocked on the model or the Meshy assets.

---

## Phase 0: Repo setup
- [x] `git init`, `.gitignore`, `.env.example`, MIT license, `README.md` (files from planning are already here)
- [x] `ml/`: uv project (Python 3.12), ruff, pytest, `src/tipoff/` package skeleton, typer CLI with stub commands
- [x] `web/`: Next.js (App Router, TS, Tailwind, ESLint), pnpm, shadcn/ui init, Inter + Oswald fonts, dark theme tokens from DESIGN §1
- [x] Add `web/lib/teams.ts` with types for `shared/teams.json` (already present)
- [x] GitHub repo + `ci.yml` (ml lint/test, web lint/typecheck/build)
- [x] Vercel project linked to `web/` (it deploys the placeholder page)

Notes:
- The home directory (`~`) is itself a git repo. `NBA/` got its own repo with `git init`, so it no longer shows up there. The home-directory repo was left alone.
- GitHub: `ivanxie0615/NBA` (public). pnpm wasn't installed: added globally (`npm i -g pnpm@12`) and pinned via `packageManager`.
- Next.js is 16.4 (Turbopack, Tailwind v4 through the `@tailwindcss/turbopack` loader, no PostCSS; `cacheComponents` on). ESLint uses the flat config (`next lint` is gone). `pnpm typecheck` runs `next typegen` first so the global `LayoutProps`/`PageProps` types exist.
- shadcn 4.23 (`radix-nova` preset) replaces `clsx` + `tailwind-merge` with its own `cn` package.
- `web/` imports `../../shared/teams.json` directly. `turbopack.root` and `outputFileTracingRoot` are set to the repo root so this works in dev, build and on Vercel.
- The site is dark only: brand tokens from DESIGN §1 live in `:root`, mapped onto shadcn's semantic tokens, and `<html>` carries `dark`.
- CLI is `tipoff <cmd>` (typer), with `python -m tipoff` as an alias. CLAUDE.md commands now use 2015-16 as the first season, matching ML_PLAN.
- Vercel project `nba`, Root Directory `web`. Production is https://nba-alpha-olive.vercel.app and it deployed on the first try with pnpm 12 (no Corepack setting needed). Deploys from GitHub post a `Vercel` commit status. CI pins `astral-sh/setup-uv@v10.3.3` because setup-uv has no moving `v10` tag.
- Added `pipeline.yaml` and `scripts/pre-push` for the local `pipeline` runner. `pipeline` isn't installed on this machine yet, so the yaml hasn't been run; the hook skips with a warning until it is.

## Phase 1: Data ingestion (local)
- [x] `ingest/nba_stats.py`: team and player game logs for 2015-16 → current, with rate limit, retries and parquet cache
- [x] `ingest/nba_cdn.py`: schedule + scoreboard
- [x] pandera schemas for the raw tables, and a `tipoff ingest` CLI that's idempotent
- [x] EDA notebook: home win rate by season, score distributions, rest-day effects (keep the plots for the docs)

Notes:
- Advanced team stats come from `TeamGameLogs` (MeasureType=Advanced), one call per season, instead of per-game `BoxScoreAdvancedV3`. The full backfill (2015-16 to 2026-27, regular season + play-in + playoffs) is 102 calls, took about 2 minutes, and is 12 MB of parquet.
- Staged on 2026-11-14: 14,348 games, 28,696 team-games, 305,771 player-games, all passing validation.
- Neutral-site games: 11 (Paris, Mexico City, London/Berlin, NBA Cup semifinals). Both log rows say "@", which the first staging run caught. They're flagged `is_neutral` with a designated home that never depends on the result.
- NBA Cup final (game id prefix `006`) doesn't appear in the regular-season logs; staging would drop it if it did.
- cdn.nba.com is behind Akamai: curl and UA-only requests get 403; nba_api's live header set works, locally and from GitHub Actions (`cdn-probe` run on 2026-11-14 passed).
- cdn reports 0-0 for games that haven't started; those scores are stored as null. `postponedStatus` has only been seen as "N" so far; the postponed mapping is a guess until a real postponement appears.
- EDA headline numbers: home teams won 58–59% before 2019 and 54–55% in most seasons since; back-to-back teams win 44.6% vs 51.2% rested; combined scoring rose from about 205 to 231 points a game.

## Phase 2: Features + baselines
- [x] Elo (tuned K and home advantage), rolling form, four factors, schedule/rest/travel, availability v1
- [x] `features/build.py` produces one row per game
- [x] **`test_no_leakage.py` passes**
- [x] Baselines: home team, Elo-logistic, logistic regression, all logged to MLflow
- [x] Evaluation module: metrics table + calibration plot

Notes:
- 2014-15 is now ingested as a warm-up season (Elo and season priors for 2015-16); it never appears as a training row. Its play-in/playoff files came along (9 calls, not 3).
- Elo tuning (300 combinations, training seasons only) picked K = 15, carry-over 0.6, margin-of-victory on, and a **rolling** home edge from the previous two seasons; every fixed home edge did worse. The first grid's best sat on its edges, so it was widened until the optimum was interior. Train log loss 0.6222.
- Leakage tests run on a synthetic league in CI (perturbation + truncation + provenance) and on real data locally (truncation on 2024-12-25 and 2025-03-14). Two deliberately planted leaks (season-to-date sums including the current game; availability using the current game's box score) were each caught by both main tests.
- Four factors are computed from the base box score: the advanced endpoint's `oreb_pct` is missing for 799 team-games.
- First trial build showed `tz_crossed` up to 4 hours: comparing each arena's UTC offset on its own game date counted DST changes as travel. Fixed by comparing both on the current date.
- Validation (2024-25): Home team 54.4% / 0.6905 log loss, Elo 66.4% / 0.6083, LogReg 68.4% / 0.5960 (C = 0.1). The LogReg C curve is flat from 0.1 up, so the rule picks the strongest regularization within 0.0001 of the best.
- MLflow uses a SQLite store (`ml/mlflow.db`). MLflow 3.18 serializes sklearn models with skops, which needs `skops_trusted_types=["numpy.dtype"]` for our own models.
- Feature build on all data takes about 3 s; 13,392 regular-season games from 2015-16; features hash `a2aab4e98d28b7b5`.

## Phase 3: Main game model
- [x] LightGBM + Optuna tuning on the 2024-25 validation season
- [x] Calibration, then a final test on 2025-26 (once) and a walk-forward backtest
- [x] SHAP top factors per game, plus the feature → human copy mapping
- [x] Register `tipoff-game` with the `champion` alias in MLflow
- [x] Fill in the metrics table in `docs/ML_PLAN.md §5`

Notes:
- `brew install libomp` was needed for LightGBM on macOS.
- Tuned LightGBM (100 Optuna trials) didn't beat LogReg on validation (0.6001 vs 0.5955); Optuna chose 5-leaf trees, which suggests the signal is mostly linear. The ensemble's best weight was 0.9 LogReg. **Champion = LogReg + Platt**, as the plan allowed.
- **Test 2025-26 (run once): Elo 0.5978 / 69.2% edged out LogReg 0.6022 / 67.1%.** The gap isn't significant (bootstrap 95% CI for LogReg − Elo per-game log loss: [−0.0036, +0.0113]). The champion wasn't changed, because that would use the test as a tuning set. Elo becomes the challenger on live 2026-27 games (Phase 10), and `/performance` should show Elo beside the model.
- Explanations use exact additive contributions (LogReg terms or LightGBM's built-in TreeSHAP); no `shap` package. 11 factor groups live in `shared/factors.json`, shared by ml and web (`web/lib/factor-copy.ts`).
- Known explanation quirk: `elo_diff` includes the home edge, so some home advantage shows as "Team rating". Fix with the copy work in Phase 8 (split the feature).
- MLflow 3.18 registered the pyfunc via its logged-model id and printed a "no artifacts at path 'model'" warning; registration and loading by `models:/tipoff-game@champion` both work.
- Walk-forward predictions for 2025-26 are in `ml/data/predictions/backtest_2025-26.parquet` (git-ignored) for the Phase 4 backfill.

## Phase 4: Publish pipeline + DB
- [x] Neon project (dev + prod branches), schema from ARCHITECTURE §4 (Drizzle migrations in `web/`, the single source of truth). `dev` branch still to create (needed for local web dev in Phase 5).
- [x] `tipoff predict --date` + `tipoff publish` (with the pregame-only guard)
- [x] Backfill: walk-forward pregame predictions for the 2025-26 season and 2026-27 to date, so `/performance` has history
- [x] `ml/scripts/daily.sh` + a local scheduler (launchd/cron/Task Scheduler) with instructions in README
- [x] GitHub Actions: `schedule-sync`, `results-sync`, `freshness-check`

Notes:
- Built and tested against Postgres in Docker first, then went live on Neon (created via the Vercel integration; main branch = prod, Postgres 18). Local Docker and CI moved from Postgres 17 to 18 to match.
- With the Vercel integration, its `DATABASE_URL` is the **prod** (main branch) URL. Locally it lives in `DATABASE_URL_PROD` with the direct (non-`-pooler`) host; `DATABASE_URL` points at the dev database. The GitHub secret was set from `.env` without the value passing through chat.
- Prod on 2026-11-14: 1,200 games synced, 1,413 backfilled predictions (`game-v1-wf`: 2025-26 log loss 0.6014 vs Elo 0.5995; 2026-27 to date 0.5839 vs 0.5948 on 183 games). Live predictions start 2026-11-15; that night's games had already tipped when it went live.
- Pregame guard is enforced twice: Python skips started games, and the upsert has `WHERE games.tipoff_utc > now()`. A test proves a caller with a wrong clock can't overwrite a started game.
- Backfill first stored 2025-26 games as `scheduled` with no scores; fixed (backfilled games are written as final with their results).
- `daily --if-needed` only counts games that haven't tipped off, so evening runs don't fail on games that can no longer be predicted. The 10:37 GitHub freshness check still counts every game.
- launchd agent installed (09:30, hourly retries to 18:30, run at login); first run exited 0. If the Mac is off all day, that day gets no predictions. Moving the daily job to GitHub Actions with cdn.nba.com box scores is the planned follow-up.
- pnpm 12 fails CI on unreviewed install scripts: `esbuild` is explicitly denied in `web/pnpm-workspace.yaml` (it doesn't need its script).
- node-postgres warns that `sslmode=require` will mean something weaker in pg v9; today it's treated as `verify-full`. Revisit when upgrading `pg`.

## Phase 4b: Daily job in the cloud
- [x] Spike: box-score possession formula vs stats.nba.com (net rating r = 0.997) and cdn box scores vs stats.nba.com counting stats (identical with `turnoversTotal` and player-only rebounds; minutes rounded half up)
- [x] Formula-based pace/ratings for every season; `FEATURES_VERSION` in the features hash
- [x] cdn box-score ingest + incremental staging (`stage_incremental`), proven equal to a full rebuild
- [x] `pipeline_state` table (Drizzle) + `tipoff state push/pull`; champion v2 and staged history pushed to dev and prod
- [x] Re-selection on validation (champion v2 = ensemble + Platt), v2 walk-forward backfill (`game-v2-wf`)
- [x] `.github/workflows/daily.yml` (hourly 09:07–18:07 ET, `--if-needed`; manual `force` input)
- [x] After a week of clean cloud runs, uninstall the launchd fallback (`ml/scripts/install_launchd.sh --uninstall`): removed 2026-11-20, after six clean days in a row (every run since 2026-11-15, including the first on the Phase 9 code)

Notes:
- The first features rebuild kept the same `features_hash` because the hash didn't cover feature definitions; added `FEATURES_VERSION` (now v2) before retraining.
- `tipoff.db.tables()` reflected a fixed list that missed `pipeline_state`; the state round-trip test caught it.
- cdn's `turnovers` excludes team turnovers and `reboundsTotal` includes team rebounds; using `turnoversTotal` and offensive + defensive player rebounds matches stats.nba.com exactly. Player minutes needed half-up rounding (Python's `round` is half-to-even) to match.
- Rehearsed `daily --cloud` against the dev branch before enabling it on prod.

## Phase 5: Web skeleton with placeholder 3D
- [x] Layout, nav, footer (with the unofficial disclaimer), routes for all pages
- [x] Drizzle queries + `Slate` type. Use fixture JSON if the DB isn't ready yet.
- [x] Home: GameRail, GameCard, DateSwitcher, the no-games-today states, `?game=` and `?date=` URL state, random default game
- [x] `<Scene>` with placeholder players (capsules or a simple stand-in rigged model, e.g. three.js's example `Xbot.glb`, **for dev only**), floor, spotlights in team colors
- [x] zustand scene state machine (ARCHITECTURE §5)
- [x] 2D fallback when WebGL is unavailable

Notes:
- Placeholder players are built from primitives (no downloaded model, nothing to license); jersey number and chest text are drawn on a canvas texture in Oswald. Spotlights use each team's brightest brand color; the clash rule (away wears its alternate when primaries are within RGB distance 90) applies to jerseys, the 2D fallback and the result bar.
- Predict currently advances the state machine on short timers (reveal 0.7 s, shot 0.9 s) and shows a minimal result panel (winner, probability split, final-game check, live vs backtest note). Phases 7 and 8 replace both.
- Next 16 details that bit: `new Date()`/`Math.random` in a page need `await connection()`; `usePathname()` in the layout broke the build for `/game/[id]` until the nav got a `<Suspense>` boundary; `@next/env` needed `forceReload` to read the repo-root `.env`.
- Phones: players move closer and the camera distance is computed from the aspect ratio so both stay in frame; the game strip needed 13.5rem of room below the Predict button.
- Schedule labels carry sponsor names ("Emirates NBA Cup"); the UI shows the event name only.
- Live/final games with no pregame prediction say so instead of "Prediction pending".
- Client JS (gz): the three.js/scene chunk is 241 KB and loads after first paint; all other client chunks across every route total 190 KB. Measure the home page's initial JS properly in Phase 10 (budget: 150 KB excluding the 3D chunk).
- Dev server: the 3D chunk takes ~10 s to compile on a fresh navigation in `next dev`; production builds don't have this.

## Phase 6: Real 3D assets (follow ASSET_PIPELINE.md)
- [x] Base character images → Meshy model → rig + clips → `player.glb` optimized (`pnpm assets:player`, about 2 MB)
- [x] Jersey spike: BOS + LAL with approaches A and B. **Decision: B (shader tint)**, see ASSET_PIPELINE section 5.
- [x] Uniform mask baked automatically (`pnpm assets:mask`), `Player` component with tint material, `/dev/jerseys` lab
- [x] Celebration: Meshy library preset "Cheer with Both Hands Up"
- [x] Players' look: **holograms** in the jersey color (DESIGN.md section 1)
- [x] All 30 jerseys (+ alternates) checked in the lab (`/dev/jerseys/all`, `?alt=1`), clash rule implemented
- [x] Hologram players in the home scene: idle variety, offset loops, loser dims, reduced motion pauses, colors swap on card click
- [x] Home redesign: hologram chamber room (glossy floor, grid walls, bloom, pointer parallax), reference-style holograms (contour lines, sparkles, outline, solid lettering, front surface only), arcade game wheel on the left (today + 2 days back), big hero players, no wordmark/footer on home
- [x] Motion library: 63 extra clips (28 Text to Motion, 35 presets) in `motion-library.glb` for later (`pnpm assets:motions`); `Idle_03` trimmed to its shoulder stretch
- [x] Redesign 2 (Nov 2026): real-color hologram players (scan lines, team rim, floor fade) centered and big under their names; star-field room with point-ring pads; today's games only, as flat hologram cards in a left-edge drawer (hover to reveal, tab on touch), "No games today" with a next-day button; site restyled after the hologram reference (Archivo wide headings, mono labels, NBA blue/red, grain)
- [x] Redesign 3 (Nov 2026): pick a winner by clicking a player (hover grows and brightens him; no Predict button); the picked player's shot goes in if the pick is right (model before the game, final score after) and misses if wrong; results screen with the team's numbers and the game's, a corner button for the other team, and Home; arena drawn in light; still hexagonal platforms; tick column for today's games; bigger, livelier players with smaller names
- [x] Cursor look-at
- [x] ~~Poly Haven floor + HDRI~~ (replaced by the arena drawn in light, generated in code), `web/public/CREDITS.md`, CI size budget for `player.glb` (`lib/asset-budget.test.ts`)

Notes:
- No Blender needed. gltf-transform scripts rename clips, check drift and optimize; the uniform mask is generated from the base texture and mesh.
- Text to Motion clips export under their task id; map new ones in `prepare-player.mts`.
- three's GLTFLoader strips `:` from bone names: the hand bone is `mixamorigRightHand` at runtime.
- Meshy's web Retexture keeps the original UVs (verified), so approach A stays possible if we ever want photographic jerseys for a few teams.
- A Text to Motion celebration didn't look human; `Celebrate` is the library preset "Cheer with Both Hands Up". One-shot clips blend back into the idle when they end.
- The AI-generated model reads as slightly "off" when shaded realistically. A hologram variant of the player shader (team-colored, unlit, scanlines, rim glow) and a pixelated render (low `dpr` + `image-rendering: pixelated`) are prototyped in the lab as stylized alternatives. About 95 Meshy credits spent in Phase 6 before the motion library, then 290 more for it (balance 855). Library clips are free.
- The motion library's index marks 20 clips as not in place (hips drift > 0.15 m); see ASSET_PIPELINE section 4.
- Turbopack's dev server sometimes keeps serving a stale `app/globals.css`, even after a restart: stop the server and delete `web/.next`. Component styles live in their own CSS files (`components/home/game-drawer.css`, `home.css`), which reload reliably.
- Redesign 2 replaced the arcade wheel and the line-art holograms; the old look is in git history (commit b7e7033).
- The Neon `dev` branch had disappeared (Vercel-linked branches auto-delete; the create dialog defaults to 1 day), so local dev pointed at a dead endpoint. Recreated 2026-11-19 from main with auto-delete Never (see ARCHITECTURE section 6).
- Redesign 3 decisions (with the user): the picked player shoots and misses when the pick is wrong; "right" means the model's pick before the game and the final score after; team stats come from data already in Postgres (no pipeline change); the background is an arena drawn in light.
- Moving vertices in the hologram shader (for a glitch) speckled the surface: even an unused branch changed how the GPU computed positions, so the hologram no longer matched its depth pre-pass. Glitches are done per fragment instead.
- `player.glb` is about 2 MB; ~390 KB of it is glTF JSON for ~2,400 animation accessors. Trim static channels in Phase 10 if the payload needs it.

## Phase 7: The prediction cinematic
- [x] GSAP master timeline per DESIGN §4 (camera rig, winner turn, loser dim)
- [x] Ball attach to the hand bone → release at `JUMPSHOT_RELEASE_TIME` → Bezier flight
- [x] Confidence-based shot outcome (swish / back-iron / rattle)
- [x] Hoop reveal, swish net wobble, team-color flash + confetti
- [x] Skip / Esc, reduced-motion path, return-to-home reverse
- [x] Performance pass: `<PerformanceMonitor>`, DPR scaling, post-processing toggle

Notes:
- Decided with the user: the hoop is drawn in glowing lines (matching the room), the ball is a real basketball with a team-color trail, and "confetti" is a burst of light sparks.
- The cinematic never fights the home camera: it writes a target shot and a blend weight (`camera-override.ts`) and the rig lerps toward it, so push-in, hero shot and return are all one weight tween plus shot moves.
- The ball sits between both hands (the jump shot is two-handed) and leaves at 1.27 s into `JumpShot`, which looks right with the arms overhead. Shot timing depends only on the outcome, so the timeline is built up front; the real path is computed at release from where the ball is.
- `Player` now starts one-shot clips at their first frame (the idle offset that keeps the two players out of step was also applied to the jump shot).
- `PerformanceMonitor`: DPR starts at 1.5, rises to 1.75 on fast devices, drops to 1 on slow ones, and turns off bloom if it keeps struggling.
- Checked in Chrome with sample games in local Postgres: back iron (58%), swish (70%), rattle (51%), Skip/Esc, and Back. Reduced motion skips straight to results (no timeline), as before.

## Phase 8: Results + content pages
- [x] Results overlay: win prob bar, factor bars, Final-game ✓/✗ (player lines placeholder until Phase 9)
- [x] `/game/[id]` + OG image
- [x] `/performance`: tiles, rolling accuracy, calibration, recent table
- [x] `/docs` MDX setup with sidebar + TOC. Write the pages listed in ML_PLAN §8 and an architecture page.
- [x] `/how-it-works` scroll story

Notes:
- Part 1 done: the results screen's reasons are bars in the favored team's color, finished games get a "Final · … · ✓ Model correct" badge, and "Full breakdown" links to `/game/[id]`. That page works for any game (past ones too, for `/performance`): win chance with the Elo baseline and where the prediction came from (live or walk-forward backtest), the reasons, both teams' numbers and last-10 strips, the season series game by game, and a placeholder for player lines. Its link preview (`opengraph-image.tsx`) shows the matchup and both win chances in the teams' glow colors.
- Win bars use the teams' glow colors (`hologramMatchup`), not jersey colors: a black jersey (Heat) disappears on the dark background.
- Inner pages scroll under the fixed nav, so it now has a dark glass backing there (not on home).
- Part 2 done: `/performance` grades every finished regular-season game that had a pregame prediction (the `current_game_predictions` view: live beats backfill). This season mixes live picks and walk-forward backtest picks, labeled; a toggle shows last season's full backtest. Tiles (accuracy, log loss, Brier, games) show Elo and the home-team baseline under the model, the headline says plainly whether the model is ahead of or behind Elo, then the rolling 50-game accuracy, calibration from the favorite's side (50–60% … 90–100%, with a table), the most confident hits and misses, and the last 150 picks with filters (right/missed, live/backtest) linking to `/game/[id]`.
- Last season reads 67.0% vs Elo 69.2% on 1,230 games, matching the one-time test report (`ml/reports/test_2025-26.json`), so the page and the pipeline agree.
- The home-team baseline uses a constant 56.8% (the training home win rate), as `tipoff` does; home teams are only 49.5% this season so far.
- Recharts is pinned to 3.10.1: 3.11.0 was two days old.
- After adding a new `'use cache'` export to `lib/db/queries.ts`, the dev server served the old module ("… is not a function") until restarted with `web/.next` cleared.
- Part 3 done: `/docs` is `@next/mdx` (versions pinned; plugins named by string for Turbopack: remark-gfm, rehype-slug, rehype-pretty-code with Shiki's github-dark-dimmed) with our own layout: sections on the left, the page, "On this page" on the right (built from the MDX source's headings with github-slugger, the same slugs rehype-slug gives; the heading in view is marked). Eleven pages in `web/content/docs/`, written from ML_PLAN, ARCHITECTURE, the reports and the code; four report figures copied to `public/docs/figures` as WebP; two Mermaid diagrams (architecture, daily jobs), with Mermaid loaded only on pages that use one.
- Cache Components gotchas: reading the MDX files counts as uncached data, so the TOC read is `'use cache'` + `cacheLife('max')`; the page reads `params` inside `<Suspense>` (partial prefetching's instant-navigation check), yet all pages still prerender from `generateStaticParams`; `dynamicParams` doesn't exist with Cache Components (unknown slugs hit `notFound()`); a static property on a client component (`DocsSidebar.Fallback`) is `undefined` across the server boundary, so the fallback is its own export.
- The weekly retrain isn't built yet (Phase 10), so the docs say it's planned rather than describing it.
- Part 4 done: `/how-it-works` is a static scroll story in five chapters, following one made-up example game (Celtics at Knicks) whose reasons add up to its prediction (57% → 63%) with the real factor names and copy from `shared/factors.json` (tested in `lib/story.test.ts`, with the game counts matching the model docs: 11,979 learned from, 1,230 held out). The test-season numbers are the one-time report's. On wide, tall screens each chapter pins and its visual plays with the scroll (GSAP ScrollTrigger feeding a 0–1 progress to the visuals); elsewhere chapters flow. Chapter 5 is the home page's hologram player on his platform, loaded only when the chapter comes near, with a 2D fallback.
- `gsap.matchMedia` only runs its callback when one of its conditions matches, so the chapter adds an always-true one; without it nothing played on screens that weren't pinned.
- A function prop can't cross from a Server Component to a client one, so the big numbers take a `unit` (`"count"`/`"percent"`) instead of a formatter.
- The page-stub component is gone; every nav page is built.

## Phase 9: Player stat projections
- [x] Minutes model + per-minute rate models + quantile intervals, compared against the last-10 baseline
- [x] Publish to `player_projections`, show in the overlay and the game page
- [x] Docs page

Notes:
- Decisions: 80% ranges for points, rebounds and assists (the table gets `reb_lo/hi`, `ast_lo/hi`); usage computed from the box score, not ingested; the results screen shows the viewed team's top 5, the game page both teams' 8 with actual lines once final; this season gets a walk-forward backfill, labeled as backtest.
- Part 1 done (features): `features/players.py`, built by `tipoff features` (see ML_PLAN section 6, "As built"). `build_features` was split so the player builder reuses the same team tables (`build_tables`); the game feature hash didn't change. Projections are "if he plays": candidates for a scheduled game are the players who appeared in the team's previous game.
- The game logs have no starter flag, so "started" is a proxy: the team's five biggest minutes that night.
- Opening night uses last season's finale for candidates, so roster moves over the summer aren't reflected until a player has played for his new team.
- Part 2 done (models): minutes × per-minute rate (LightGBM), quantile ranges with a conformal correction; two-stage beat direct models for every stat. On the one-time 2025-26 test the projections beat each player's last-10 average on every stat (minutes −6.9%, points −3.1%, rebounds −3.2%, assists −2.9% MAE), and the 80% ranges held 80.7–81.3% of real lines. Registered `tipoff-player@champion` (v1). Details in ML_PLAN section 6.
- The player test season was scored once, as the game model's was; `tipoff evaluate --test --player` writes `ml/reports/test_player_2025-26.json` and refuses to run again without `--force-retest`.
- Part 3 done (pipeline): `player_projections` gained rebound and assist ranges, provenance (`generated_at`, `features_hash`, `source`) and the actual lines (`actual_*`), plus the `current_player_projections` view (migration `0002_player_projections`). `tipoff predict`/`publish` handle players too, `tipoff results` fills actual lines, `backfill --what players` runs the 2026-27 walk-forward, and `state push --what player-champion` gives the cloud job the model (`player_champion` key). Run on dev: tonight's 4 games (64 lines) live, 222 games backfilled with the same edge over the last-10 average as the test season.
- Each game's projection set is replaced whole on republish, so a player who drops out of the candidates between morning runs doesn't linger.
- No jersey numbers yet: the stats.nba.com logs don't carry them, so `jersey_number` stays empty and the site shows initials.
- Staging found a feed error: stats.nba.com listed 168 team minutes for Denver in 0022600231 (Nov 14), which made its pace 142 and failed validation. Staging now uses the longer of the two teams' minutes (both play the same length) and logs it; it's the only such game since 2014.
- Prod set up on 2026-11-19: migration `0002_player_projections` applied, `player_champion` pushed to `pipeline_state` (player-v1, trained through 2026-11-13), and the 2026-27 walk-forward backfilled (3,469 lines for all 222 finished games, with real lines). Live projections start with the first daily run after this code is on `main`.
- Part 4 done (web): the slate and game queries attach each game's projection set (`lib/players.ts`, from `current_player_projections`). The results screen lists the viewed team's top 5 (initials badge, short name, minutes, each stat with its range, the real line once final); the game page has a table per team with all 8, the real numbers marked ✓/✗ against the ranges, and a note saying whether the lines were live or a backtest. `/docs/player-projections` now describes what was built, with the test-season table and this season's backtest; the overview, architecture, pipeline and limitations pages no longer call projections upcoming.

## Phase 10: Launch polish
- [x] Lighthouse ≥ 80 mobile on home, a11y audit (keyboard, focus, aria-live)
- [x] Error and empty states, 404, loading skeletons
- [x] Analytics (Vercel Analytics), SEO metadata
- [x] Custom domain: not needed (the user's call, 2026-12-06): the site stays on vercel.app; set `NEXT_PUBLIC_SITE_URL` if one is ever connected
- [x] Final README with screenshots and a GIF of the cinematic
- [x] Weekly retrain job + champion/challenger promotion

Notes:
- Decisions: the weekly retrain runs on GitHub Actions from the staged history in Postgres and promotes a refit only if a 4-week walk-forward is no worse than what was published (otherwise it keeps the champion and opens an issue); the domain stays on vercel.app for now; Vercel Web Analytics and Speed Insights.
- Part 1 done (error, empty and loading states): a shared status page for "No such page" (unknown URLs and docs pages) and "No such game", an error boundary that keeps the nav and footer ("Try again" re-fetches; the docs are static so they're offered meanwhile), a global error page for a failed root layout, and skeletons in the shape of `/game/[id]` and `/performance`. The empty states (no games today, prediction pending, no graded games, no player lines) were already in place.
- Unknown docs pages and game IDs answer 200 rather than 404: `notFound()` runs inside a streamed Suspense boundary (params and data are read there under Cache Components), and the status can't change once streaming starts. Next adds `<meta name="robots" content="noindex">` to them, so they're never indexed. Unknown URLs get a real 404.
- Part 2 done (speed and accessibility). Lighthouse mobile, home, local production build, median of 4: **83** (75/83/83/85), up from 74–75; the live site scored 58 and then 80 on two runs before the changes (the variance is large: Lighthouse renders WebGL in software, and the first run after a deploy is cold). Blocking time went from 0.8–10 s to 0.3–0.5 s. What it took, measured one change at a time with a CPU-sampled profile:
  - the film grain (a fixed SVG noise filter with `mix-blend-mode: overlay` over the animated canvas) was half a second of main-thread work on its own; it's now a static noise tile (without 3D the page went from 79 to 93);
  - `Intl.DateTimeFormat` was built on every call (90 ms across the header and game cards), and `LocalTime` built one inside a `useSyncExternalStore` snapshot; formats are now made once;
  - the WebGL probe created a throwaway context (50 ms); it's a feature check now, and R3F still sends a failed context to the error boundary and the 2D fallback;
  - the reflection map moved out of the first commit (idle callback), shaders go through `compileAsync` with rendering paused;
  - phones start without bloom and add it after 8 s of smooth frames (it was being added as soon as headless Chrome saw a good frame rate, and its shader compile then landed inside the measured window: 1–1.6 s tasks).
  - Inner pages: `/performance` 84, `/game/[id]` 95, `/docs/*` 96, `/how-it-works` 94.
- Accessibility is 100 on every page. Fixed: the pick buttons' names now contain their visible text (WCAG 2.5.3; the visible text is wrapped in screen-reader-only "Pick the … to win" instead of an `aria-label`), the games tab's name includes its visible "N games", the smallest labels went from 9–10.4px to 11px on phones, the disclaimer is brighter (it failed contrast over the 2D fallback). Keyboard: skip link → nav → pick buttons → games tab (Enter opens the drawer, Tab moves into the cards, Escape closes); after a pick focus moves to the verdict, and Home now returns focus to the picked team's button instead of the page body; switching games is announced in a polite live region.
- Still flagged, not changed: Lighthouse's legible-text check (60% of text at 12px or more; home has 26%, the game page 47%) because the design's mono labels are 11–11.5px; raising them site-wide is a design change. The game page's meta description is missing from what Lighthouse reads (part 3).
- `.claude/launch.json` has a `web-prod` entry (`next start` on port 3100) for measuring production builds locally.
- Part 3 done (SEO and analytics): `lib/site.ts` (site URL, overridable with `NEXT_PUBLIC_SITE_URL`; `pageMeta()` for title, description, canonical, Open Graph and Twitter tags on every page), a default share image (`app/opengraph-image.tsx`), `/sitemap.xml` (main pages, docs, and every graded game: about 1,460 URLs), `/robots.txt` (everything but `/dev/`, which is also `noindex`), and Vercel Web Analytics plus Speed Insights in the root layout (pinned 2.0.1 and 2.1.0). Their scripts only exist once both are switched on in the Vercel project.
- Next merges `openGraph` shallowly, so a page that sets its own drops the inherited share image; `pageMeta` names the image every time. An explicit image also beats a file-based one, so the game pages pass their own `/game/[id]/opengraph-image`.
- Game-page metadata depends on the request, so Next streams it into the body for browsers (Lighthouse's "no meta description" on `/game/[id]`). Checked on a production build: Slackbot gets the full set in `<head>`, so shared links unfurl with the matchup image; Googlebot reads the streamed tags (it renders the page).
- Part 4 done (weekly retrain): `tipoff retrain` (`models/retrain.py`) and `.github/workflows/retrain.yml` (Mondays ~07:17 ET, before the daily job, in the same concurrency group). It refits both recipes on the cloud's staged history, runs a weekly walk-forward over the last 4 complete weeks, and promotes each refit only if it's no worse than what was published for the same games (game log loss within 0.005, player MAE ratio within 1%); the report goes in the job summary and a kept champion opens an issue. A dry run against prod took about 3 minutes and reproduced the stored backfill exactly (183 of the 191 games in the window were backfill made with the same recipe), which is a good check of the cloud refit; it becomes a real comparison as live picks accumulate. Details in ML_PLAN section 6.
- `--pull` unpacks the prod history into a temporary folder, so running the retrain on the Mac never overwrites `ml/data/staged`.
- The old plan's `retrain.sh` (local, MLflow) was dropped: the cloud champion lives in `pipeline_state`, and promoted refits are named `game-v2-r<date>` so they're never confused with the hand-trained MLflow versions.
- Part 5 done (README): rewritten for launch, with a GIF of the cinematic, six screenshots (`docs/images/`, WebP), the test-season numbers next to their baselines, an architecture diagram, the scheduled jobs and setup. Captured from a local production build on the dev data (refreshed with `tipoff daily --target dev`) by a headless Chrome on the Mac's GPU through puppeteer: screenshots at 1440×900 (and one phone at 390×844), and the cinematic as a CDP screencast (539 frames in 9.3 s), retimed from its frame timestamps and encoded with ffmpeg at 600px and 12 fps with a 96-color palette and ordered dithering (5.3 MB; the film grain and scan lines make error-diffusion GIFs two to three times larger).
- Design pass on 2026-11-20 (DESIGN.md sections 1–3 and 6): a site icon (`app/icon.svg`, `favicon.ico`, `apple-icon.png`) and no Next.js dev badge; the platforms and their light columns are gone, the players stand in the center circle of a hardwood court in an arena dressed in the matchup's colors (painted crowd, ribbon board, scoreboard, searchlights) that reacts to hover; hovering a player pops him out with a highlight and a floor ring; `/how-it-works` lost its boxes and dividers (outlined step numbers, pointer glow and tilt, a progress bar, hover readouts in every visual); and a site-wide interaction layer (pointer glow, panel spotlights, tilt, count-ups, scroll reveals). The README screenshots and GIF still show the platforms and need retaking.
- Second design pass on 2026-11-20, after feedback (DESIGN.md sections 1–4 and 6): the arena went back to real-life colors, after the audience in `kyledev223/lions-share`: tiers of seats in one color with fans in one color sitting in them (heads and shoulders in dust), no scoreboard, ribbon boards or colored searchlights. The pick's cinematic is new: the other player collapses into the floor while the camera swings round the shooter (a polar orbit with a midpoint pull-back, rise and wider lens) to a side-on shot of him and the court's real basket at the far end, with letterbox bars and light cuts; the shot is a long one (about 13.9 m), so its flight and arc scale with distance (`shotPath`'s new optional `flightS`/`apexM`). And no page outside home has framed panels any more; the tilt on the report-card tiles went with them.
- Third design pass on 2026-11-20: the court redrawn after a real NBA home court (maple, painted lanes and apron, every marking, baseline lettering, scorer's table and benches) with the site's own center crest for the home team (no real logos); the fans one color per side, in each team's color; the lions-share cursor (ring and dot) and its lens, with the fans near the cursor hopping; a gentler hover pop.
- `postprocessing` won't let one effect both move uvs (`mainUv`) and sample its input (convolution), so the lens does its magnify and ripple where it samples, in `mainImage`.
- Tailwind's CSS pipeline silently dropped everything after a `font:` shorthand that mixed `var()` with a `/line-height` (the cursor's label); written as longhands it compiles.
- 2026-11-20, at the user's request: the home team's official logo at center court (30 SVGs from `cdn.nba.com/logos/nba/{team_id}/primary/L/logo.svg`, cleaned and stored in `web/public/logos/`, 244 KB); CLAUDE.md's brand rule now allows exactly that and nothing more. The site's own crests stay as the fallback. Also: players keep one calm idle, the ball sits on the fingers, the letterbox and light cuts are gone, and the shot's camera is one continuous path; the shot's props are compiled at load (they froze the move for 300 ms when first drawn).
- The stands are unlit (`meshBasicMaterial`): lit by the court's key light, the seats read as a bright grey wall and hid the fans.
- Scroll reveals are a CSS scroll-driven animation rather than a script: tagging elements from a layout-level effect raced the streamed Suspense content and caused hydration mismatches. The pointer effects write only to `<html>` for the same reason.
- Results redesign on 2026-11-20 (DESIGN.md sections 4–5): the other player fades out instead of sinking into the floor and stays gone; after the shot the camera closes in on the shooter's upper body; the stats sit on the scene with no panel, in a column that scrolls through the whole breakdown (the slate now carries each team's last 10 and the season series, `Slate.details`); a corner button switches teams in one 1.3 s glide; the initials badges are gone. The "unofficial fan project" disclaimer is now said once, on Docs → Limitations (removed from the footer, the home corner, the error page, the share images and page descriptions; CLAUDE.md updated).
- Name and mark on 2026-11-20: the site dropped the "Tip-Off" name (title "NBA Game Predictor", no wordmark) and its icon became a plain basketball (`components/ball-mark.tsx`, icons from `web/scripts/make-icons.mjs`); the spinning CSS ball loader was replaced by `ArenaLoader`. Vercel saves a project's avatar from the favicon once, so the new mark has to be uploaded by hand (`web/public/brand/avatar.png`, Settings → General → Project Avatar).
- The launchd fallback (Phase 4) was removed on 2026-11-20: the cloud daily job had run clean every day since 2026-11-15, and the fallback only ever acted when the cloud hadn't published, so a seventh day added little. `ml/scripts/install_launchd.sh` reinstalls it.
- README refreshed on 2026-11-20 after the design passes, model v3 and advanced stats: the GIF and every screenshot retaken (plus a new `breakdown.webp` of the results column's lower half), the game numbers now v3's re-test, and the model, features and advanced stats described as built. Captured from the live production site this time (no local build needed) by headless Chrome (`puppeteer-core` driving the installed Chrome with `--use-angle=metal`, so WebGL runs on the GPU), with the crosshair cursor hidden by an injected style for the stills. The GIF is a CDP screencast (576 frames over 11.3 s) encoded at 540px, 10 fps and 64 colors (5.8 MB); the real-colored court made it nearly twice the size of the old one at the old settings.

## Phase 11: Model v2 (beat Elo reliably)
Study: `ml/reports/elo_gap_study.md`. The v1 champion lost to Elo on the 2025-26 test; across six
held-out seasons its edge over Elo is small and it loses in three of them.
- [x] Study: rolling validation over 2019-20..2024-25, input groups, margin rating, lineup headroom
- [x] Lineup strength as a pre-game feature (player Game Score ratings x last-5 minutes; bump `FEATURES_VERSION`), computable from cdn box scores in the cloud job
- [x] Elo-anchored model kind (adjustments on Elo's log-odds, penalty on the adjustments only), with contributions for the "Why" factors and factor copy for lineup strength
- [x] Model selection on rolling validation (2019-20..2024-25) instead of one season
- [x] Champion refit (`tipoff-game` v3, local registry) and 2025-26 walk-forward
- [x] Deploy: code pushed (`f74dedb`, CI and Vercel green), then the v3 champion pushed to prod state (`game-v3`); the cloud job needs `features/lineup.py` before the v3 model, so keep that order
- [x] The one-time re-test on 2025-26 for the new major version (`--force-retest`, approved by the user): v3 0.5952 vs Elo 0.5978 (CI −0.0104..+0.0051); v1's report kept as `test_2025-26_v1.*`
- [x] Backfill with v3 to prod (`game-v3-wf`, 1,456 games: all of 2025-26 and this season's games before live predictions began); live v2 picks are untouched (live beats backfill in `current_game_predictions`)
- [x] Later: official injury reports (worth up to about 0.004 more log loss): done in Phase 14

Notes:
- Rolling validation (2019-20..2024-25), pooled log loss: Elo 0.6287, LogReg 0.6228, LightGBM 0.6297, ensemble 0.6227, Elo-anchored (λ = 100) 0.6212, better than Elo in all 6 seasons: champion v3 with Platt. 2025-26 walk-forward: v3 0.5950 vs Elo 0.5979 (v2: 0.6024); accuracy 67.9% vs Elo 69.0%.
- Adding lineup strength also lifted the plain logistic regression from −0.0030 to −0.0059 vs Elo: it's the feature, not just the anchoring.
- This season so far (226 graded games: 189 v3 backfill, 37 live v2): log loss 0.6048 vs Elo 0.6065, but accuracy 64.2% vs 69.5%; the log-loss gap's 95% CI is −0.021..+0.016. Many close calls landed on the wrong side; worth watching as live v3 games accumulate.
- The study scripts in `ml/notebooks/elo_gap/` have relaxed ruff rules (math-style names); nothing imports them.

## Phase 12: Advanced stats on the site
- [x] `team_game_stats` and `player_game_stats` (migration `0003_box_score_stats`), written by `tipoff stats` from the staged box scores (this season and last, regular season) and by the daily job, local and cloud
- [x] `lib/advanced-stats.ts`: ratings, pace, Four Factors with league ranks; player true shooting, usage, per-36, last 5
- [x] Results screen: team tiles with ranks, the advanced matchup, player shooting and usage; game page: the matchup and TS%/USG% columns
- [x] Deploy (2026-11-20): prod migrated (`0003_box_score_stats`), `tipoff stats --target prod` (1,456 games: 2,912 team rows, 31,740 player rows), then the code pushed. Order matters: `tipoff.db.tables()` reflects the new tables, so the pipeline needs them before the code

Notes:
- Dev filled on 2026-11-20: 1,456 games (2,912 team rows, 31,740 player rows).

## Phase 13: Player motion and fit
- [x] Posture correction layer (`components/scene/posture.ts`), applied only while drawing; tuning lab in `/dev/jerseys`
- [x] Jump shot built in code with IK (`components/scene/jump-shot.ts`), release at 0.95 s
- [x] Smoother collar and armhole edges and a thinner trim (`pnpm assets:mask`)
- [x] Softer shoulder skin weights in the player build (`scripts/assets/skin-weights.mts`)
- [x] Blend timings tuned to the new shot

Notes:
- Mixamo has no basketball jump shot (only a dribble), so nothing was downloaded from it.
- The first posture version left its rotation on the bones between frames; the mixer saved it into the clips' starting pose when they blended, and it compounded until the arms pointed straight up. Applying it just before drawing and restoring right after fixed it (`posture.test.ts`).

## Phase 14: Official injury report
Study: `ml/reports/injury_report_study.md`.
- [x] Source checked: PDFs on `ak-static.cms.nba.com` back to 2019-20, reachable from GitHub Actions (probe workflow, 2026-11-21); publish time from `Last-Modified`
- [x] Fetch as of a cutoff, parse all four layouts, match names (`ingest/injury_report.py`, `tipoff ingest --source injury`); history staged locally (2,275 snapshots, morning 09:00 ET and evening 17:45 ET)
- [x] Game inputs: injury-adjusted lineup strength, minutes lost, filed flags (`features/injury.py`, `FEATURES_VERSION = 4`); chance of playing by status in `ml/config/injury_play_probs.json`
- [x] Player inputs and candidates: own status, teammates' minutes lost and back; Out/Doubtful not projected, returning players are (`PLAYER_FEATURES_VERSION = 2`)
- [x] Rolling validation 2019-20..2024-25 (game) and 2024-25 (players), against v3/v1, Elo, home team and last-10; logged to MLflow
- [x] Champions registered locally: `tipoff-game` v4 (anchored, 37 adjustments), `tipoff-player` v2
- [x] Daily job: morning report in the cloud run (never blocks predictions), evening `daily --refresh` re-publish, `state push --what injuries`
- [x] Site: `player_projections.injury_status` (migration `0004_injury_status`, recreates the view), status tag on the results screen and game page, "Injury report" factor, docs pages
- [x] One-time re-test on 2025-26 for the new major versions (user's OK, `--force-retest`): game v4 0.5866 vs Elo 0.5978 (CI −0.0200..−0.0023) and v3 0.5952; players minutes 4.658 vs v1 4.729. v3's and player v1's reports kept as `*_v3.*` / `*_v1.*`. Walk-forward 2025-26: v4 0.5862
- [x] Deploy (2026-11-21): prod migration `0004`, `state push --what injuries`, code pushed (`10848aa`, CI and Vercel green), `game-v4` and `player-v2` pushed to prod state, a manual cloud run published the day with v4 and the morning report, then backfill to prod (`game-v4-wf`: 1,456 games over 2025-26 and this season; `player-v2-wf`: 3,532 lines for 226 games). Live picks untouched
- [x] Watch the first live week: morning vs evening picks, late scratches (closed by the user, 2026-12-06)
- [x] Fixed-time triggers: Vercel Schedules (`web/vercel.json`, ET) call `/api/cron/<job>`, which dispatches `daily.yml` (09:05, 12:05, refresh 17:50: moved from 17:55 on 2026-11-22, when the dispatch landed at 18:04 and missed a 6 PM tip) and `freshness-check.yml` (10:40); GitHub's crons stay as a backstop
- [x] `CRON_SECRET` and `GITHUB_DISPATCH_TOKEN` set in Vercel (Production; token `nba-vercel-schedules` expires 2027-07-01), redeployed; a manual run of `daily-morning` dispatched `daily` (run 44984923813, exited: already published)

Notes:
- Rolling validation, chosen variant vs v3: morning report −0.0026 ± 0.0017 (5 of 6 seasons; 2019-20 can't change), evening report −0.0052 ± 0.0022 (6 of 6). Full selection: anchored 0.6186 pooled (Elo 0.6287), 2024-25 validation 0.5901 (v3 0.5952).
- Players, 2024-25: minutes MAE 4.771 → 4.688, points 4.787 → 4.766; minutes better in all four rolling seasons.
- `cdn_headers()` pins `Host: cdn.nba.com`, which the PDF host refuses with 403 (indistinguishable from "not published"). `static_headers()` drops it, and an ingest that finds no report in 10+ snapshots stops instead of caching misses.
- The PDF's filename isn't its publish time: the hourly `_09AM` file went up at 9:30. Every cutoff check uses `Last-Modified`.
- "Available" plays less often than "Probable" (74% vs 87%): it's mostly fringe and two-way players.
- Deploy-order trap: the pushed injury tables make the stored archive hold five files, and the code before this change refused any archive that wasn't exactly three, so the code had to go out before the next hourly cloud run (it did, 14 minutes before).
- This season after the backfill (189 graded games, v4 walk-forward): log loss 0.5946 vs Elo 0.5974, accuracy 67.2% vs 69.8%.
- GitHub ran every scheduled workflow in this repo 5–11 hours late from 2026-11-16 to 11-21 and skipped most hourly slots (about two `daily` runs a day), so the first publish of each day landed around 4:45–6:20 PM ET, and the first evening refresh (11-21) only ran by hand at 19:44. Manual dispatches start at once, hence the Vercel Schedules.
- The `current_player_projections` view selects `p.*`, which Postgres expands at creation, so the migration has to recreate it to show the new column.

## Phase 15: Team jerseys
> **Stopped (2026-12-28):** the 3D site is archived, so the open steps below aren't planned. The unfinished work is on branch `archive/3d-site`.

Replica jerseys (the user's decision, Nov 2026: each team's current Icon and Association uniform from NBA LockerVision, without the Nike swoosh, sponsor patches or NBA logo). Guide: `assets-src/prompts/team_retexture.md`.
- [x] Research: every team's Icon and Association trim from LockerVision; collar layers, lettering outline and side stripes in `shared/teams.json` (used by the shader-tint fallback)
- [x] Reference photos saved (`assets-src/jerseys/{ABBR}/lockervision_{primary,alt}.jpg`, git-ignored); ChatGPT prompt and Meshy steps written
- (not done) Pilot: LAL and BOS, both editions (4 Meshy retextures, user)
- (not done) Build: check UVs match, composite the uniform pixels onto the original texture, compress to `web/public/textures/jerseys/{ABBR}/{primary,alt}.webp` (≤ 400 KB), budget test
- (not done) Site: load only the two teams' textures; number drawn in code on top; hologram pass unchanged; shader tint as the fallback
- (not done) The other 28 teams (56 retextures, user), then review every jersey in `/dev/compare/jersey`
- (not done) Player build: torso skin-weight smoothing (`--torso-weights`) and 2048 textures, if the payload allows

Notes:
- The shared white base can't carry clean trim: Meshy painted its collar and armhole edges raggedly, so trim computed from them (UV mask, per-vertex distance, analytic cut, baked edge distance; all tried in `/dev/compare`) came out wobbly. The trim has to be painted into the texture along the garment, which Retexture does.
- The chest lettering tore when the torso bent: Meshy's auto-rig weights on the chest are noisy. Smoothing the weights over the whole jersey (`TORSO` in `skin-weights.mts`) fixes most of it.
- Meshy's subscription lapsed; Pro is needed again for downloads (about 600 credits for all 60 jerseys plus retries).

## Phase 16: Season simulator
Plan: 10,000 Monte Carlo seasons each morning from Elo (today's games at the published model probability), through the play-in and the Finals; a new `/odds` page (the user's choices, Nov 2026). Method: `docs/ML_PLAN.md` section 6b.
- [x] Simulator (`ml/src/tipoff/simulate/`): hot Elo ratings, missing Cup games vs a league-average opponent, simplified NBA tiebreakers, play-in and best-of-seven bracket; `features/elo.py` gains `current_ratings` and `season_home_adv`
- [x] Tests (`tests/test_simulate.py`): tiebreakers, bracket shape, sums, seeded determinism, no future results, overrides, missing games
- [x] Backtest 2021-22..2024-25 (`tipoff simulate --backtest`, MLflow, `ml/reports/season_sim_validation.md`): hot chosen over cold and the flat baseline
- [x] One-time test on 2025-26 (`ml/reports/season_sim_test_2025-26.md`): mixed, reported as is
- [x] `season_odds` table (migration `0005_season_odds`), `publish/odds.py`, `tipoff simulate`, `tipoff backfill --what odds`, a daily-job step that never blocks predictions
- [x] `/odds` page (nav: Season odds), `lib/odds.ts` + tests, docs page `season-odds.mdx`
- [x] Deploy (2026-12-06): prod migration `0005`, code pushed (`656dc87`), `tipoff backfill --what odds --target prod` (48 days, 2026-10-20..12-06, about 100 s), and the cloud `daily` run that morning (47659330036) wrote 2026-12-06 (30 team rows, 7 games at the published probabilities)

Notes:
- The simulation takes about a second (10,000 seasons, ~950 games left), so the backtest (72 runs at 4,000 seasons) takes about 20 s and the season's backfill about a minute.
- Cold (no in-season updates) is overconfident: on the top 6 it scored worse than the flat standings-only baseline. Hot fixed that.
- On the 2025-26 test, hot lost to the flat baseline on making the playoffs (0.116 vs 0.102) and on the title (0.036 vs 0.031) but won on the top 6 and the conference finals. Elo past today is the obvious weak spot (no injuries, trades or rest); a later version could blend in the game model's view of each team.
- `season_odds` is reflected in `publish/odds.py`, not in `tipoff.db.tables()`, so a database without the migration only fails the odds step (caught), never the predictions.
- Prod already had `0005` when the deploy was checked off (the morning cloud run had written its day), so `drizzle-kit migrate` had nothing to apply. The backfill re-wrote that day with the same `simulate_day` and 10,000 sims. `.env` can't be `source`d in zsh (an unquoted `&`): point `DATABASE_URL` at prod with `process.loadEnvFile` in Node instead.

## Phase 17: Team pages
A page per team at `/teams/{abbr}` (lowercase, e.g. `/teams/lal`) and a `/teams` index of all 30 by conference (the user's choices, 2026-12-06). This season only, from data already in Postgres: no new model, pipeline step or migration. No logos (CLAUDE.md): city, nickname and colors, as elsewhere. Reached from team names on `/odds`, game pages and the results screen; no new nav item.
- [x] Data: `getTeamPage(abbr)` in `lib/db/queries.ts` (`'use cache'`, `cacheLife("hours")`): the team's daily `season_odds` rows (rating, rank among the 30 that day, odds), its games this season with `current_game_predictions` (graded and upcoming), and season totals from `team_game_stats`; pure helpers in `lib/team-page.ts` + Vitest
- [x] Rating over time: daily Elo rating against the 1500 line, today's rank and the best and worst since the first simulation
- [x] Season odds: today's projected record (80% range), seed odds, playoff and title chances, and the playoff/title chart over the season (reuse the `/odds` one)
- [x] Results vs picks: every game this season with the score, the model's pick and probability, right or wrong; the model's record and log loss on this team's games vs Elo; each row links to `/game/[id]`
- [x] Upcoming games with their published predictions, and season advanced stats vs league average (reuse `lib/advanced-stats.ts`)
- [x] `/teams` index: both conferences, each team with its record, rating and playoff chance
- [x] Routing: any casing of the abbreviation redirects to lowercase; unknown teams get "No such team"; skeleton in the page's shape; metadata, OG image and sitemap entries for all 31 pages
- [x] Links: team names on `/odds`, `/game/[id]` and the results screen go to the team page
- [x] Mobile and reduced motion checked, Lighthouse on one team page, docs and PRD updated

Notes:
- Built 2026-12-06 and checked against the dev database (its data runs through Nov 28): `/teams/lal`, `/teams/bos`, `/teams`, an unknown team, links from `/odds` and the game page, a phone width, and `pnpm build` (the 30 pages prerender as shells with the season streamed in).
- Reading `params` at the top of the page (to redirect or 404 before streaming) trips Next 16's "instant navigation" check, so the page reads it inside `<Suspense>` like `/game/[id]`. That makes an unknown team a 200 with `noindex` (like unknown games), and the lowercase redirect moved to `proxy.ts`, which runs before rendering and stays a real 308.
- `TeamOdds` gained `rating`, so `/teams` and the team OG image read the morning's ratings from the cached `getSeasonOdds()`; rank is computed per day in SQL (`rank() over (partition by as_of order by rating desc)`).
- `/odds` team names are now links to the team pages; picking the trend chart's team is the dropdown only (clicking a row used to pick it).
- Lighthouse 13, mobile, live `/teams/lal` (2026-12-06, 4 runs): performance 91–93 (median 91.5), best practices 100, SEO 100; FCP 0.9 s, LCP 3.2 s, blocking time 60–160 ms, CLS 0. Accessibility was 96: the number tiles put their notes in a `<p>` inside the `<dl>`; as a second `<dd>` it scores 100 (local production build).
- Reduced motion, checked 2026-12-07 in headless Chrome with `prefers-reduced-motion: reduce` emulated over CDP (dev server, `/teams/lal` and `/teams`): no animation runs while scrolling the page, hovered rows don't shift (`transform: none`, `0s` transitions), the charts draw without the line sweep, Recharts' tooltip stops sliding (its default follows the media query), and the custom cursor and pointer glow stay off. The same run without the setting shows each of those moving, so the check does see motion.
- `lib/teams.test.ts` fails on the uncommitted Phase 15 `shared/teams.json` (collar arrays and side-stripe objects in the jersey colorways), not on this phase.

## Phase 18: Projected score
A projected final score for every game (the user's choices, 2026-12-08): two regression models, **margin** (home minus away) and **total**, combined as home = (total + margin) / 2, away = (total − margin) / 2. The margin is its own model, not a restatement of the win probability; on toss-ups the two can disagree, so margins under 1 point show as "Even" and the disagreement rate is reported. Wording is "projected score" and "margin": no sportsbook lines and no comparison to them. Shown on the game page, the results screen, `/performance` and the team pages.

Bar to beat (2024-25 validation, home margin SD 14.7): even game MAE 12.75 / RMSE 15.96, average home edge 12.61 / 15.88, **Elo margin (0.044 points per Elo point) 11.04 / 14.12**; total, last season's league average: MAE 15.79 (scoring drifts: 205 a game in 2015-16, 231 in 2025-26).
- [x] Targets and baselines: margin and total joined from staged games (regular season; overtime kept, flagged), baselines Elo margin and "even game" for the margin, last season's and the rolling league average for the total
- [x] Margin model: Elo-anchored ridge (`margin = a · Elo margin + b + w · z` on `ANCHOR_FEATURES`, penalty on `w` only) against plain ridge and LightGBM; residual SD for an 80% range
- [x] Total model: pace and offensive/defensive inputs plus the league's recent scoring level; ridge vs LightGBM
- [x] Selection on rolling validation (2019-20..2024-25), pooled MAE and RMSE next to the baselines, logged to MLflow; settings in `ml/config/score_model.json`; how often the margin's favorite differs from the win model's
- [x] The score models' one-time test on 2025-26 (after selection; never tuned on it): `tipoff evaluate --test --score`
- [x] Champion `tipoff-score@champion` (fit on everything: `tipoff train --only score-champion`; v1 through 2026-11-19, the local staged history); `tipoff state push --what score-champion` (prod at deploy)
- [x] Schema: `score_predictions` (game, model version, source, margin, total, range, the two baselines) and a `current_score_predictions` view; migration `0006` (dev migrated); Python reflects it
- [x] Pipeline: `predict` and `publish` write scores (pregame-only guard), the cloud daily job runs it, weekly retrain covers it; `tipoff backfill --what scores` (dev: 1,456 games, `score-v1-wf`)
- [x] Site: projected score on the game page (and the actual beside it once final), the results screen, team pages' Coming up and results; `/performance` section grading margin and total vs Elo this season
- [x] Docs (ML_PLAN, ARCHITECTURE, PRD, DESIGN, the site's /docs `projected-score`), mobile and reduced motion checked
- [x] Prod deploy (2026-12-08): prod migration `0006`, code pushed (`ce63e60`, CI green, Vercel live), `score-v1` pushed to prod state, `backfill --what scores --target prod` (`score-v1-wf`: 1,570 games, 2025-26 and all 340 finished games this season). Live projected scores start with the first daily run after the deploy (Dec 10's slate); Dec 8's games, published that morning, have none

Notes:
- Features v5 (`FEATURES_VERSION = 5`): the table gains the targets (`home_margin`, `total_pts`, overtime points included) and `SCORE_FEATURE_COLUMNS`: the league's scoring level (mean total and pace over the last 300 regular-season games on earlier dates) and 22 home-plus-away sums of pace and the four factors. The win model's 72 inputs are unchanged, value for value; the leakage tests now cover the new inputs too.
- Selection (`tipoff train --only score`, `ml/reports/score_selection_validation.md`, MLflow `tipoff-score`), pooled over 2019-20..2024-25 (7,059 games), RMSE: **margin** even game 15.12, average home edge 15.02, Elo margin 13.82, **anchored 13.60 (λ = 300; better than Elo in 6 of 6 seasons)**, ridge 13.65, LightGBM 13.70; **total** last season's mean 20.29, league level 19.87, **anchored 18.74 (λ = 1000; 6 of 6)**, ridge 18.75, LightGBM 18.86. Both anchored, like the win model; MAE margin 10.65 (Elo 10.83), total 14.85 (level 15.75), each team's points 9.21 (9.62).
- The 80% ranges (±1.28 σ, σ = 13.60 and 18.74) cover 81.2% of margins and 80.1% of totals out of time.
- The margin agrees with the win model: its implied win chance Φ(margin / σ) scores 0.6192 log loss against the win model's 0.6186 (uncalibrated; Elo's margin 0.6297), correlation 0.993 with its log-odds. The favorites differ in 3.6% of games, nearly all of them margins under 1 point (12.9% of games, shown as "Even"); outside those, 0.3%.
- One-time test on 2025-26 (2026-12-08, `ml/reports/test_score_2025-26.md`; marker `test_score_2025-26.json`), all refit on 2015-16..2024-25, 1,230 games, RMSE: **margin** Elo 14.60, **anchored 14.26** (paired-bootstrap gap −0.48..−0.19), ridge 14.32, LightGBM 14.42, even game 16.50; **total** league level 19.89, **anchored 18.99** (gap −1.24..−0.56), ridge 19.03, LightGBM 18.98 (a hair better than the champion here; not acted on: the test never picks). Ranges covered 78.5% / 79.3%; each team's points MAE 9.47 (baseline 9.80). The margin's implied win chance 0.5872 log loss vs the win model's 0.5866 (Elo margin 0.6017); favorites differ in 3.5% of games, 0.4% outside the Even ones.
- Pipeline: the score champion is a `ScorePair` (margin + total + the Elo-margin baseline), pushed to `pipeline_state` as `score_champion`. `predict` projects the same feature rows as the win model into `data/predictions/scores/`; a missing score champion or any failure there is logged and skipped, never stopping the win predictions (as with player projections). `publish_scores` has the same guards as the win predictions (Python skips started games; the upsert's `WHERE games.tipoff_utc > now()` refuses a started game even with a wrong clock; backfill never replaces live). The weekly retrain refits it too and promotes it if its RMSE on margin and total (as ratios to the published scores') is within 1%.
- Site: `components/game/projected-score.tsx` on the game page (with the 80% ranges, whether the real margin and total landed inside, and Elo's margin) and in the results screen's game tab (compact), plus a line under the verdict; team pages show it from the team's side in Coming up and the results table (both hidden on phones); `/performance` has a "Projected score" section from `scoreGrades`. Dev this season, 220 graded games: margin MAE 11.7 (Elo 11.8), total 14.6 (league level 15.7), each team's points 9.6; 75% of margins and 82% of totals inside their ranges.
- The first prod backfill stopped at Nov 19: `backfill` reads `data/features/game_features.parquet`, built from the local staged history. `tipoff state pull --target prod` (the cloud job's copy, through Dec 7) and `tipoff features` before re-running it filled in the rest. Pull and rebuild features first on any later backfill.
- Local-only snag while checking: the local cdn schedule (cached Dec 2) has the Dec 8 NBA Cup quarterfinals with team id 0, which `schedule_features` can't place; the cloud schedule is current and the daily runs that day were green. Not changed.

## Phase 19: Playoffs and play-in
Predictions for the postseason (the user's choices, 2026-12-08): win picks, projected scores, player projections and season odds all keep running through the play-in and the playoffs. **Same win model** as the regular season, with adjustments only where past postseasons show a clear miss (no series-state features). `/performance` grades the postseason in its own **Playoffs** view, leaving the regular-season numbers as they are; `/odds` shows a **bracket** once the playoffs start. The NBA Cup final (`006`) stays out. Due before the 2027 play-in (mid-April).

Validation is walk-forward on the 2016-17..2024-25 postseasons (fit on every regular-season game through that season, all played before its postseason). The 2025-26 postseason is a one-time test for each model, as the regular season was; nothing is picked or tuned on it.

First look (2026-12-08, exploration only, uncalibrated; postseason rows built by relabeling them as regular, so their form includes earlier postseason games), 779 games (748 playoff, 31 play-in), home teams won 58.5%:
- Win picks: home team 0.6787 log loss, Elo 0.6449, **the current recipe 0.6395** (accuracy 64.8%, Elo 64.6%); better than Elo in 7 of 9 postseasons.
- Projected score: margin RMSE 14.64 (Elo 14.66); total RMSE 20.23 (league level 20.78) but **8.9 points too high** on average, and the 80% ranges covered 77% / 76%. Needs a postseason adjustment.

- [x] Data: postseason rows in the feature table (`season_type` kept; regular-season training rows unchanged, so a `FEATURES_VERSION` bump only if their values move), series context from the cdn schedule (`seriesGameNumber`, `seriesText`, `ifNecessary`) on `games`
- [x] Win picks: walk-forward evaluation vs Elo and the home team, calibration checked (`tipoff evaluate --postseason`)
- [x] Win picks: the one-time 2025-26 postseason test (`tipoff evaluate --test --postseason`)
- [x] Win picks: `predict`/`publish` for play-in (`005`) and playoff (`004`) games, dropping a playoff game once its series is over; freshness check covers them
- [x] Win picks: backfill the 2025-26 postseason (after its test): `tipoff backfill --what postseason` (dev: 91 games)
- [x] Projected score: a postseason adjustment for the total (and the ranges), chosen walk-forward (`tipoff evaluate --postseason --score`); `predict` applies it
- [x] Projected score: the one-time 2025-26 postseason test (`tipoff evaluate --test --postseason --score`), then `tipoff backfill --what postseason-scores` (dev: 91 games)
- [x] Player projections: evaluate on past playoffs against the last-10 baseline (starters' minutes rise); adjust, or leave them off for the postseason if they fall short (`tipoff evaluate --postseason --player`: left off)
- [x] Season odds: the simulator follows the real play-in results and series scores (a series at 2-1 starts from 2-1); backtest from the start of each round
- [x] Site: postseason games on the home page, game pages, results screen and team pages with a series label ("West First Round · Game 3 · OKC leads 2–1"); `/performance` Playoffs view; `/odds` bracket (each series' score and each team's chance to advance, round by round, and the title)
- [x] Docs (ML_PLAN, ARCHITECTURE, PRD, DESIGN, the site's /docs), mobile and reduced motion checked, prod deploy

Notes:
- Already in place: postseason games are staged (`cdn_box` keeps `004`/`005`), synced to `games` with their `season_type`, and Elo updates on them. Feature rows, `predict`, `publish`, the player features and the simulator keep only regular-season games today.
- The cached cdn schedule only has this season's regular-season games so far; postseason entries appear once each round is set.
- Features v6 (2026-12-08): 919 playoff and 37 play-in rows join the 13,549 regular-season ones, which are unchanged value for value. `load_features()` drops the postseason rows unless `postseason=True`, so training, selection, the weekly retrain and the backfills stay regular-season.
- Win picks, walk-forward over the 2016-17..2024-25 postseasons (the champion recipe with its calibrator, `ml/reports/postseason_validation.md`), 779 games: log loss home team 0.6788, Elo 0.6437, **anchored 0.6412**; accuracy 58.5% / 64.4% / 64.2%; better than Elo in 7 of 9 postseasons. Calibration holds (60–70% picks won 70%, 70–80% won 75%). The one candidate adjustment, a Platt refit on earlier postseasons, made it worse (0.6491 vs 0.6454 on 2018-19..2024-25) and isn't used. The first look's 0.6395 was uncalibrated; the real recipe's edge on Elo is smaller.
- One-time test, 2025-26 postseason (2026-12-08, `ml/reports/test_postseason_2025-26.md`), 91 games, home teams won 56.0%: log loss home team 0.6859, Elo 0.6499, **anchored 0.6358**; accuracy 56.0% / 60.4% / 62.6%. Nothing changed after it.
- Backfill (dev, 2026-12-08): 91 postseason picks for 2025-26 (`game-v4-wf`, 6 play-in, 85 playoff), the test's own predictions to the digit (log loss 0.6358, 62.6% right). One fit per season, not weekly: the model only trains on regular-season games, so refitting during the playoffs would give the same model. `/performance` and the team pages' records keep only regular-season games, so these stay out of the regular-season grades until the Playoffs view.
- Projected score on the postseasons (`ml/reports/postseason_score_validation.md`, 779 games): margin RMSE 14.63 (Elo 14.66), total 19.94 (league level 21.33) but projected 8.3 points too high on average, every postseason (real totals 209–221, projected 214–229). Walk-forward on 2018-19..2024-25: a total offset from earlier postseasons cut total RMSE 20.65 → 18.66 and coverage 75.2% → 80.9% (adopted, −8.28 from all nine); a postseason margin sigma moved margin coverage 78.3% → 80.4% (adopted); a postseason total sigma would have dropped total coverage to 77.7% (not adopted). Applied on top of the champion, so the pickled `ScorePair` is unchanged.
- Projected score, one-time 2025-26 postseason test (2026-12-08, `ml/reports/test_postseason_score_2025-26.md`), 91 games: total RMSE 17.77 adjusted vs 20.67 as is (paired-bootstrap gap −4.23..−1.39) and 24.11 for the league level; margin 15.65 vs Elo 15.85 (gap −0.45..+0.06, not clearly better on one postseason). Ranges covered 75.8% / 83.5%. The dev backfill (`score-v1-wf`, 91 games) reproduces it exactly. Nothing changed after it.
- Player projections on past postseasons (`ml/reports/postseason_players_validation.md`, 11,670 appearances): left off. As is, the model projects bench minutes 3.2 too high and starters' 4.4 too low; the adopted minutes correction fixes minutes (5.54 vs last-10 5.67) and rebounds (2.01 vs 2.06), but points (5.12 vs 5.09, projected 1.6 too high) and assists (1.42 vs 1.38) still lose to the plain last-10 average, so the rule fixed beforehand keeps them off. No postseason test was run. The site should say player projections cover regular-season games only on play-in and playoff game pages.
- Season odds in the postseason (`ml/reports/season_sim_postseason.md`): the first backtest showed finished series with a winner below 100%. The tiebreak couldn't settle 2021-22's three-way 51-31 tie (Boston, Milwaukee, Philadelphia), so some simulations had the wrong bracket. Fix: the real seeds from play-in and round-1 game ids. A second bug: round 1's 8 seed is the play-in winner, not the regular-season 8 (2024-25 Miami was 10th), so round 1 only sets seeds 1–6. After both, every finished series is at 1/0 in every simulation. Scheduled bracket games count only once no regular-season game is left, so a backfilled earlier day can't see it (a test caught that). `load_inputs` keeps the whole schedule, and finished play-in and playoff games on it count with their own season type.
- Site (2026-12-10): past postseason games have no schedule labels, so the label comes from the game id and the series' finished games (`lib/postseason.ts`), and the bracket the same way (`lib/bracket.ts`); `games.series_game_number`/`if_necessary` aren't needed by the site. A scheduled game whose series already has four wins is left out. `/dev/bracket?season=2025-26&day=...` (dev only) draws a past postseason's bracket as of a day, to see `/odds`' bracket before this season reaches one. The Playoffs view on dev reproduces the one-time test (62.6% right, log loss 0.636 vs Elo 0.650). Game pages for postseason games say why there are no player lines.
- Deployed to prod (2026-12-11): migration 0007 first, then the push (CI green), then `tipoff backfill --what postseason` and `--what postseason-scores` with `--target prod` (91 games each, 2025-26). Live: postseason game pages carry the series label, `/performance` has the Playoffs view; `/odds` shows its bracket once this season's play-in starts (mid-April 2027). The bracket has no animation, so reduced motion changes nothing there. The cloud daily job needs nothing new: the features change (v6) adds postseason rows only and `predict` doesn't check the hash, and the score adjustment's config (`ml/config/postseason_score.json`) is in the repo.
- Series context: `games.series_game_number` and `games.if_necessary` from the cdn schedule (migration `0007`, dev migrated). The site works out the series score from finished games rather than trusting `seriesText`. A playoff game is skipped by `predict` and the freshness check once either team has 4 wins over the other that postseason.
- The injury report is fetched on this season's postseason days too (`known_games` adds `004`/`005` from the cdn schedule). Past postseasons were never staged, so the validation rows had no report (the model's `ir_filed` flag covers that).
- The 2020 Orlando bubble (2019-20 seeding games, play-in and playoffs) isn't flagged neutral in the staged data; it never was, for the regular-season rows either. Left as is.
- Deploy order matters: prod needs migration `0007` before this code, since `sync` writes the new columns.

## Phase 20: Live win probability
Each game's chance moving with the score (the user's choices, 2026-12-11): a **game-night job** in GitHub Actions updates every game in progress about every 30 seconds and writes the chance to Postgres; the site only reads it (it never runs the model). The game page shows the live chance and a **win-probability chart**; home page game cards show the current chance next to the live score. **Finished games keep their full chart**, this season and 2025-26.

Data: cdn.nba.com play-by-play (`liveData/playbyplay/playbyplay_{id}.json`), safe from CI. It covers 2019-20 on (2015-16..2018-19 return 403; checked 2026-12-11), about 6,000 regular-season games through 2023-24, so the in-game model trains on 2019-20..2023-24, validates on 2024-25 and has its one-time test on 2025-26, without touching stats.nba.com. The win model's own splits don't change.

The model's inputs at each play: time left (overtime included), home margin, who has the ball, and the **pregame chance**, so a game starts at the published pick and ends at 0 or 1. For training seasons the pregame chance comes out of time (fit on earlier seasons only, as the postseason backfill does), never from a model that saw the game. Every game weighs the same, however many plays it has.

Bar to beat: the pregame chance alone (it never moves), and a classic margin-and-time model with no pregame input. Reported overall and by minute of the game (the start is the pregame pick, so the gain shows late), with calibration.

- [x] Data: `tipoff ingest --source pbp` fetches and caches play-by-play for 2019-20 on (rate-limited, never re-fetched) and stages one row per play (game, play number, period, time left, scores, possession); finished games of this season too. Leakage test: a row's inputs use only plays up to it
- [x] Out-of-time pregame chances for 2019-20..2025-26 (one walk-forward fit per season) as the prior
- [x] Model: logistic with time-scaled terms (margin / √time left, prior × time share) against LightGBM with the margin as a monotone input; picked on 2024-25 by log loss, next to both baselines, logged to MLflow; settings in `ml/config/live_model.json`
- [x] The one-time 2025-26 test (`tipoff evaluate --test --live`); never tuned on it
- [x] Champion `tipoff-live@champion` (fit on 2019-20..2025-26), `tipoff state push --what live-champion`
- [x] Schema: `win_probability`, one row per game (latest period, clock, score and chance, the pregame pick, final flag, and the chart's points as JSON), so an update rewrites one row; migration `0008` (dev migrated); Python reflects it
- [x] Game-night job: `tipoff live --target prod` loops while any of today's games is live or about to start: scoreboard, then play-by-play for live games, then new points written, plus live status and scores on `games` (so results-sync becomes the backstop); each final game's last point is its result. A Vercel Schedule starts it before the day's first tip and it hands off to a fresh run before GitHub's 6-hour limit; one run at a time; never calls stats.nba.com (the cloud-only test covers it)
- [x] Backfill: every finished game this season and in 2025-26 (`tipoff backfill --what live`): 2025-26 from the fit on 2019-20..2024-25 (the test's), this season from the champion, so no chart comes from a model that saw its game
- [x] Site: game page chart (pregame pick at tip, period marks, 50% line, the result at the end) and live chance, polling about every 30 seconds while the game is on (a short server cache so visitors share reads); the live chance on home page game cards; reduced motion skips the line drawing; works on phones
- [x] `/performance` or the docs: how good the live chance is (calibration, by minute) this season
- [x] Docs (ML_PLAN 6e, ARCHITECTURE, PRD, DESIGN, the site's /docs `live-win-probability`), mobile and reduced motion checked
- [x] Prod deploy: migration `0008`, push, `tipoff state push --what live-champion --target prod`, `tipoff backfill --what live --target prod`, the two Vercel Schedules live

Notes:
- Play-by-play staged: 2019-20 865 games (a quarter of that season is missing on the CDN, all 403s, re-checked), then 1,171..1,320 a season through 2025-26; 19 skipped because the feed ends before the box score's final, 2 because the response never parses. About 31 KB gzipped per game.
- The out-of-time priors reuse the weekly walk-forward recipe (regular season) and the postseason backfill, cached in `ml/data/live/priors.parquet`. The 2025-26 regular season scores 0.586 log loss, the win model's known test, as a check.
- Graded on each game's state at every whole minute rather than every play, so long games with many plays don't count for more.
- Selection on 2024-25: LightGBM (15 leaves) 0.4561, logistic 0.4562, against the pregame chance 0.5952 and margin and time 0.5011. The two candidates tie in regulation; LightGBM is better in overtime. Test on 2025-26: 0.4477 against 0.5899 and 0.4893; in overtime (345 states) it trailed margin and time, 0.591 to 0.546. Not tuned on it.
- Storing one row per game (latest state plus the chart's points as JSON, thinned to score and period changes, moves of 2 points and every 20 seconds of play) instead of one row per play: an update rewrites one row, and a game page reads one row.
- Dev's pregame picks stop in mid-November (only the prod daily job keeps them current), so on dev 105 of this season's finished games have no chart; prod has a pick for every game.
- Deployed to prod 2026-12-12: migration `0008`, CI green, the champion pushed, 1,671 charts (all 1,316 of 2025-26 and all 355 finished games this season, every one with a pick). A hand-started `live.yml` run on prod loaded the champion, found no game yet and exited. The two Vercel Schedules (11:40 and 18:30 ET) first fire on 2026-12-12; `live.yml`'s own cron (23:45 UTC) is the backstop.

## Phase 21: Model monitoring alert
A daily check that tells the user when a published model has broken or gone clearly worse than its baseline (the user's choices, 2026-12-12), instead of waiting for someone to look at `/performance`. It watches the **win chance** (against Elo), the **projected score** (the margin against the Elo margin, the total against the league scoring level) and the **player projections** (points, rebounds and assists against each player's last-10 average). The live win probability waits until it has a season of live charts. The channel is a **GitHub issue** labeled `model-health`: opened once with the numbers, a comment each day it still holds, closed when every check is back to normal.

**Two checks** (the user's decision after the history check, 2026-12-12):
- **Prediction check** (same day, no results needed): the last 3 game days of published predictions against the baseline: correlation, mean shift and spread. An alert outside everything seen on 2017-18..2024-25. For pipeline breaks.
- **Results check** (slow drift): over the last 200 graded games, the model's error minus the baseline's (log loss, squared error, absolute error per player averaged per game); an alert when a one-sided test puts it above zero at z > 3.09 on 3 game days in a row.

Why not the rule first planned (results only, z > 1.645 on 7 game days in a row): checked on 2017-18..2024-25 it fired twice (29 game days in 2017-18, 9 in 2019-20: real stretches where the model trailed Elo), and single games are so noisy that even a model stuck at 50% took up to five weeks to catch. The original idea (worse than Elo over 50 games for two weeks) would have fired for weeks in 2025-26, when the model and Elo finished nearly tied.

- [x] Rules set and checked on history (`tipoff monitor --validate`, `ml/src/tipoff/models/monitor_history.py`): the win chance and projected score from the weekly walk-forward backfills, 2017-18..2024-25 (2016-17 has no earlier season for its calibrator), the player projections fit once per season on every earlier season (on 2024-25 within 0.01 of the weekly walk-forward's points error, at a fraction of the time). Prediction bounds just outside the history; the results rule the quickest of 27 tried (window 50/100/200, z 1.645/2.326/3.09, 3/5/7 days) that never fires on it. Report `ml/reports/monitor_validation.md`, settings `ml/config/monitor.json`; 2025-26 reported as a check
- [x] `tipoff monitor --target prod [--pull]`: reads the current published predictions and results for this season and last from Postgres, the players' last-10 averages from the staged box scores (the player features' own, so the player prediction check runs one day behind), prints a table per model and writes `alert` and the issue body to `$GITHUB_OUTPUT`. Tests: a noisy tie never alerts, a flat model trips the prediction check within 3 game days, the streak and the full window, player errors count once per game, reading from Postgres grades only finished games; Postgres and staged data only (the cloud-only test covers it)
- [x] Workflow: `.github/workflows/monitor.yml`, once a day (~11:23 ET, GitHub's cron; late is fine), `issues: write`, `gh` to create, comment on or close the open `model-health` issue. Its own workflow rather than a step in `daily.yml`, which starts hourly and mostly exits early, so the issue would get repeat comments
- [x] Docs: ML_PLAN section 7, ARCHITECTURE (the job, the layout), the pipeline docs page, CLAUDE.md commands
- [x] Prod deploy: push, a hand-started `monitor.yml` run against prod

Notes:
- Catching breaks (from each season's first January game, game days, across the 8 seasons): the prediction check caught a flat 50% win chance, a zero margin, a total 15 points high, player stats at half and every "wrong games" shuffle in 1–3 days, except the total put on the wrong games, which it can't see (the day's average doesn't move); the results check took 14–90 days for the game-level breaks and 3–10 for the player ones, and caught the shuffled total in 4 of 8 seasons.
- Prediction-check limits (agreement at least / shift within / spread at least): win chance 0.47 / −0.39..+0.44 log-odds / 0.17; margin 0.40 / −2.28..+2.67 / 1.25; total (not correlated: the level is one number a day) −16.2..+10.0 / 1.77; points 0.82 / −1.89..+2.60 / 3.48; rebounds 0.85 / −0.32..+0.75 / 1.58; assists 0.86 / −0.56..+0.62 / 1.33.
- 2025-26 (the check season): no alert from either check on any model.
- Run against dev on 2026-12-12: all clear, every model ahead of its baseline over its latest window.
- Deployed 2026-12-12 (CI green). A hand-started `monitor.yml` run on prod: all clear; every model ahead of its baseline over the 200 games through 2026-12-10 (win chance by 0.006 log loss a game, z −0.53; player points z −5.10), predictions in line with their baselines. No issue opened. The alert path (creating, commenting on and closing the issue) hasn't run for real yet.

## Phase 22: Live player lines
While a game is on, each projected player's line updates (the user's choices, 2026-12-15): points, rebounds and assists **so far**, plus a **projected final line with an 80% range** that tightens as the game goes on. Only the **eight projected players per team** (the ones with a pregame projection), **regular season only** (player projections stay off for the postseason, Phase 19). Shown on the **game page only**: its player tables refresh about every 30 seconds while the game is on, like the win-probability chart. Finished games keep the pregame projection against the real line, as now.

Data: the cdn.nba.com play-by-play the game-night job already fetches, so no new requests. Each action names its player: made shots with `pointsTotal`, `assistPersonId` on assisted makes, rebounds, personal fouls, and substitutions for minutes. One parser builds a player's line at any moment, for training and live alike. Minutes come from substitutions, with each period's starters inferred from who acts before being subbed in; the bar is that reconstructed minutes match the box score's within 1 minute for 95% of player-games. Same splits as Phase 20: train 2019-20..2023-24, validate 2024-25, test 2025-26 once.

The model starts from the pregame projection, as the live win chance starts from the pregame pick. For training seasons the pregame projections come out of time (the player recipe fit on earlier seasons only, as Phase 21's history does). Inputs at each moment: the player's stat and minutes so far, personal fouls, on the floor or not, starter, the pregame projected minutes and stat, time left, the score margin (a blowout benches starters), and overtime.

Bar to beat: the **pregame projection alone** (it never moves), and **so far plus the pregame rate**: the stat so far plus the pregame per-minute rate times the minutes left in the pregame projection. Graded on the projected final at each whole minute (absolute error), by minute of the game, with 80% range coverage.

- [x] Data: per-player lines from the cached play-by-play (2019-20 on; `ml/src/tipoff/ingest/pbp_players.py`), staged one row per player per minute of play; checks against the box score: points, rebounds and assists within 1 at the end (the box score is the final line), minutes within 1 for 95%. Leakage test: a row uses only actions up to it
- [x] Out-of-time pregame projections for 2019-20..2025-26 (one fit per season on every earlier season) as the starting point
- [x] Model: the remaining points, rebounds and assists (LightGBM against a ridge, with 80% ranges from quantiles, their width scaled on a held-out season), picked on 2024-25 by MAE next to both baselines, logged to MLflow; settings in `ml/config/live_player_model.json`
- [x] The one-time 2025-26 test (`tipoff evaluate --test --live-player`); never tuned on it
- [x] Champion `tipoff-live-player@champion` (fit on 2019-20..2025-26), `tipoff state push --what live-player-champion`
- [x] Schema: `live_player_lines`, one row per game (period, clock and each projected player's so far, projected final and range as JSON), rewritten each update; migration `0009`; Python reflects it
- [x] Game-night job: in the same loop as the win probability, after each live game's play-by-play, its players' lines written; a final game's last row matches the box score. Runs only for games with published projections. Never calls stats.nba.com (the cloud-only test covers it)
- [x] Site: the game page's player tables show "so far" and the projected final with its range while the game is on, refreshing about every 30 seconds (the same short server cache as the win-probability routes); a player who fouled out or is benched in a blowout shows it; works on phones; reduced motion holds still
- [x] The docs: how the live lines did (the 2025-26 test against both baselines). `/performance` can't grade this season yet: `live_player_lines` keeps only each game's latest row
- [x] Docs (ML_PLAN, ARCHITECTURE, PRD, DESIGN, a new /docs page `live-player-lines`)
- [x] Prod deploy: migration `0009`, push, `tipoff state push --what live-player-champion --target prod`, a live game's lines on the site

Notes:

- The play-by-play rebuilds the box score almost exactly. Points, rebounds and assists are counted from the actions; minutes come from substitutions, with each period's starters taken as the players who act before being subbed in. On 300 games per season, minutes are within 1 of the box score for 99.9%+ of player-games. Some 2019-20 games record a substitution as one "out" action naming the incoming player (`subsInPersonId`); without splitting it, 2019-20 minutes were right for only 11% of players.
- Final lines come from the box score, the official record: the feed never gets stat corrections made after a game (a rebound moved between teammates, an assist added), so in 2020-21 and 2021-22 about 1 game in 9 has a player off by one. A game is staged only if every player's points, rebounds and assists are within 1 and no more than one player's minutes are off by more than 1: 98-99% of regular-season games from 2020-21 on (717 for 2019-20, where a quarter of the season isn't on cdn.nba.com). `data/staged/pbp_players/`.
- Selection on 2024-25 (`ml/reports/live_player_selection_validation.md`): LightGBM (31 leaves) beat both baselines on every stat, mean absolute error of the projected final 3.26 points (pregame projection alone 4.42, so far plus pregame rate 3.60), 1.29 rebounds (1.76, 1.43), 0.93 assists (1.26, 1.00). Most of the gain is late: in the fourth quarter 1.50 points against 2.20; in the first, 4.67 against 4.74. Ridge 3.36; 63 leaves no better than 31.
- The planned conformal correction came out exactly 0 for every stat and left the ranges at 85-89% coverage: stats are whole numbers and late in a game many players add nothing, so a large share of final lines sit exactly on the low end of the range. The correction instead scales each range's width around the projection, the narrowest scale holding 80% (on the rounded ranges the site shows) on the last training season held out: points x0.86, rebounds x0.70, assists x0.58. 2024-25 coverage: 80.3%, 80.7%, 80.5%.
- The one-time 2025-26 test (2026-12-15, `ml/reports/test_live_player_2025-26.md`, marker `.json`; 19,358 player-games): projected final 3.23 points, 1.28 rebounds, 0.94 assists off on average, against 4.37 / 1.75 / 1.27 for the pregame projection alone and 3.57 / 1.42 / 1.01 for so far plus rate. Ahead of both in every quarter and in overtime; fourth quarter 1.48 points against 2.21. Ranges 80.8%, 81.1%, 80.0%.
- Champion `tipoff-live-player` v1 (`live-player-v1`, fit on 2019-20..2025-26; range scale points x0.86, rebounds x0.70, assists x0.60 from 2025-26 held out).
- Checked on dev with a real game's play-by-play cut at Q3 6:04 (the game marked live for the check, then put back): the tables, the on-floor dot and the polling route work, and the live table fits a 375px phone without scrolling.
- Known gap (closed in Phase 23): a projected player who is ruled out late still shows a projected final; the play-by-play never says a player is out.
- Deployed 2026-12-15 (migration `0009` on prod, CI green, `live-player-v1` pushed to `pipeline_state`). The game-night run already going that night had loaded its models before the push, so it wrote no player lines; the first live lines on prod came from later scheduled runs. Seen on prod 2026-12-22 (53 rows, last updated that morning).

## Phase 23: Smaller gaps
Three known gaps closed (the user's request, 2026-12-21): playoff player lines, late scratches, and season odds that knew nothing about who is out.

- [x] Late scratches: the game-night job reads the box score's inactive list after tip-off; the live table shows the player as Out
- [x] Playoff player lines: a blend that beats the last-10 average on every target on past postseasons, then the one-time 2025-26 test; `predict`, the backfill command and the game page cover play-in and playoff games
- [x] Season odds: expected rosters in every remaining game (`simulate/roster.py`), adopted on the 2021-22..2024-25 backtest
- [x] Docs (ML_PLAN 6b, 6d, 6f; the site's docs pages; README; CLAUDE.md)
- [x] Prod (2026-12-22): pushed; season odds backfilled for 64 days (2026-10-20 to 12-22) and 1,453 player lines for the 91 play-in and playoff games of 2025-26. Run `tipoff ingest` first: the backfill reads local data, which was 12 days old
- [x] Season odds with rosters scored on 2025-26 (`tipoff simulate --test --force-retest`, the user's decision, 2026-12-22): better than the version without them on three of four events, slightly worse on the title, still behind the standings alone on making the playoffs and the title

Notes:
- The season-odds gain is small and uneven (better in two of four seasons, slightly worse on the conference finals). It sees games missed, not diagnoses.
- Live player lines stay regular season only: a playoff game keeps its pregame lines while it's on.
- `tipoff backfill` now stops before writing if the local tables it reads miss finished games on a fresh cdn.nba.com schedule (`ingest/staleness.py`; `--allow-stale` skips it). Added after the prod odds backfill nearly ran on data 12 days old.
- No migration: `out` is a key in the live lines' JSON, and playoff lines use the same tables.

## Phase 24: Late injury news
Follow the injury report until tip-off instead of stopping at 17:45 ET (the user's request, 2026-12-22). Study: `ml/reports/late_news_study.md`.

- [x] Study on 2021-22..2024-25: how often news arrives late, and what it's worth for win chances and player lines
- [x] `tipoff late-news` (`predict/late_news.py`): from 2 hours before each game, every 5 minutes; re-publishes only the games whose list changed
- [x] Chance of playing by status measured just before tip-off (`ml/config/injury_late_play_probs.json`)
- [x] Workflow `late-news.yml` and Vercel Schedules (10:50 and 18:05 ET)
- [x] Docs (ML_PLAN, ARCHITECTURE, the site's docs pages, README, CLAUDE.md)
- [x] Deploy, and check the first night on prod (2026-12-23)

Notes:
- The gain is in the player lines (minutes −0.042 ± 0.011, points −0.021 ± 0.006, and no line for someone ruled out), not the win chances (−0.0008 ± 0.0017 log loss). A partial run of the study had suggested a real win-chance gain; the full one didn't.
- Day games matter too: until now they only ever saw the 09:00 report.
- Rehearsed on dev with 2026-12-23's games and a simulated scratch of the Lakers' top scorer: 61% to 50%, his line gone, only that game re-published (dev put back afterwards).
- First night on prod (15 games): 50 looks, 9 rounds of updates, all 15 games covered, every last update before the scheduled tip-off. Beyond each game's first look, news moved 7 games' picks, by 3.6 points at most in one update. In the 12 games finished when checked, nobody ruled out still had a line; three projected players sat out while active, which no report shows. That night's 22:15 ET `results-sync` failed on a one-off 403 from cdn.nba.com's schedule; the live job kept scores current.
- No migration.

## Phase 25: Known weak spots
Three weak spots on the list (the user's request, 2026-12-22): live player lines off in the playoffs, season odds behind the standings-only baseline on two events, and a live win chance that ignored fouls, lineups and a star leaving hurt. Each judged on seasons up to 2024-25 with a rule fixed beforehand.

- [x] Live player lines on past postseasons (`tipoff evaluate --postseason --live-player`): better than both baselines on every stat in all five; on for play-in and playoff games
- [x] Season odds with the game model's view of each team (`ml/reports/season_game_model_study.md`): not adopted, the odds stay as they are
- [x] Live win probability with who's on the floor (`ingest/pbp_floor.py`): adopted as `live-v2`
- [x] Fouls and a missing star in the live win probability (`ml/reports/live_floor_study.md`): no measurable gain, not adopted
- [x] Docs (ML_PLAN 6b, 6e, 6f; ARCHITECTURE; the site's docs pages; README; CLAUDE.md)
- [x] Deploy (2026-12-23): code pushed first (`c4b64ec`, CI green, Vercel live), then `tipoff state push --what live-champion --target prod` (the old code can't run `live-v2`)
- [x] Check the first game night on prod (2026-12-23)
- [x] The new versions scored once on 2025-26 (the user's decision, 2026-12-24)

Notes:
- `live-v2` gains 0.0024 log loss (95% interval 0.0006 to 0.0043) over 2022-23..2024-25, close to half of it from going back to the time-scaled logistic. On 2024-25 alone it's 0.0005.
- The feed never lists the starters. Between periods it records changes against the five who ended the last one, so once all ten are known (about six minutes in) substitutions are enough. An earlier version guessed that the starters open the third quarter and was wrong half the time.
- `data/staged/pbp_players/{season}_postseason.parquet` holds the playoff player lines, apart from the regular season's so training never picks them up.
- Past charts still come from `live-v1`; `backfill --what live` would redraw them, and never replaces one written live.
- One-time 2025-26 tests (2026-12-24): `live-v2` 0.4453 log loss against 0.4477 for live-v1, the validation gap again but not significant on one season (−0.0060 to +0.0011); live-v1's report is kept as `test_live_2025-26_v1`. Playoff live lines 3.10 / 1.31 / 0.84 against 3.48 / 1.43 / 0.90 for so far plus rate, ranges 80 to 82%. Nothing changed after them.
- First night on prod, checked with 12 of 15 games final and 3 on: all 15 charts on `live-v2`, final scores right. Replaying the 12 with the prod model gives the stored charts only with who's on the floor (average gap at most 0.0005; 0.003 to 0.028 without), so the lineups were used. 3 of about 190 players' final live lines differ from the box score by one rebound or assist, most likely corrections after the final update.
- No migration.

## Phase 26: Archive the 3D site
The home page becomes a 2D daily game (the user's decision, 2026-12-28). First the 3D site is archived and removed. Guide: `docs/3D_ARCHIVE.md`.

- [x] Tag `3d-site-v1` (main at `5763f95`) and branch `archive/3d-site` (the same plus the unfinished Phase 15 jerseys), both on GitHub
- [x] 3D scene, home experience, dev pages, asset scripts, models, textures, logos, tests and packages removed on branch `2d-game`
- [x] Temporary home page: today's games; how-it-works chapter 5 with flat jerseys instead of the hologram
- [x] Docs, site copy and share image
- [ ] Back up the raw 3D files that aren't in git (user; list in `docs/3D_ARCHIVE.md`)
- [ ] Merge `2d-game` to main (when the user says so)

Notes:
- Home page JavaScript (gzipped, production build, same data): 622 KB to 204 KB on desktop, 591 KB to 149 KB on phones. The 3D page also loaded about 1.8 MB of models and textures.
- Fixed on the way: `/performance`, `/how-it-works` and long game titles were wider than a phone's screen.
- Neon's quota ran out (HTTP 402) around 2026-12-27, which took down the live site's data and every scheduled job. Checks here ran on a local Postgres.

## Phase 27: The 2D daily game
Seven questions per game day, the same for everyone. A pick locks, then shows how rare it was (Common, Uncommon, Rare, Legendary); points come only from what happens in the games. No accounts, timer, money or betting language. Branch `2d-game`, dev database only; no merge, prod migration or prod data change without the user.

**Rules (the user's OK for the test, 2026-12-28):**
- A player's tier comes from his chance of finishing first **if he plays**; everyone else's chance of sitting out is simulated. A pick on a player who sits is void, so a tier that counted his own absence would hand out extra points for picking injured stars.
- Eligible players: each team's top 8 by projected minutes, minus players listed Out or Doubtful. A place needs at least 1 of the stat. Ties share the better place, and the next place skips (1, 1, 3).
- The maximum score is the full value of the player's own picks, without voided ones.
- One game on the day: 1 winner, points, rebounds, assists, blocks, steals or threes, and the shortlist.

### Step 1: test the scoring, then stop
- [x] Chances from earlier data only: winners from the game model, points/rebounds/assists simulated from projections and 80% ranges, blocks/steals/threes from recent per-minute rates and projected minutes, against a simple baseline
- [x] Question picker: 7 per day, 1 to 3 games per "most" question, days with 1 or 2 games, few early locks
- [x] Replay 2021-22..2024-25, each season predicted by models fit on earlier seasons. Thresholds and points chosen on 2021-22..2023-24, then checked on 2024-25. The replay code can't load 2025-26
- [x] Four strategies (favorite, longest shot, random, best expected score): average scores, how often each tier appears, predicted chances against reality
- [x] Report with 3 sample days: `ml/reports/daily_game.md` (`tipoff game-replay`)
- [x] **The user's OK** on the scores and the open rules (2026-12-28: winners Common from 45%, points unchanged)

Notes:
- Starting scores pass over a whole day (2021-22..2023-24: favorite 121, longest shot 38, best expected 144 points), but not on winner questions, where the favorite is as good as perfect play (32.0 of 32.4). Suggested: winners Common from 45%. Checked on 2024-25: favorite 123, longest shot 44, best expected 149.
- Common at 20 points instead of 25 would widen favorite to best from 20% to 34%, but the underdog would then beat the favorite on winner questions.
- Showing a score as a share of the player's own maximum favors dull picks (favorite 56%, best expected 41%), so points should be the headline.
- Regular season only: the playoffs, where 1 and 2 game days are common, use other projections and aren't tested yet.

### Step 2: data
- [x] Tables in `web/lib/db/schema.ts` with a migration (dev only); the pipeline writes each day's set once and never changes its questions or tiers
- [x] Sets for a future game day, kept apart from the graded predictions
- [x] Locks, re-picks, voids, postponed games; settled the same night, by the next morning at the latest
- [x] Server routes for picks and results; the page never receives unrevealed tiers or odds
- [x] Picks, history and streak in the browser, with blocked or cleared storage handled

Notes:
- Built and tested on local Postgres: the Neon dev branch is over its quota, so migration `0010_daily_game` hasn't run on Neon dev (or prod) yet.
- The game code does nothing where its tables don't exist, so it can be merged before the prod migration runs.
- End to end on 2026-12-28: a real set published once, a future day's set (nothing added to the graded predictions or their files), and Dec 27 settled from real box scores (398 answers, all equal to a separate calculation).
- Without accounts, someone calling the pick route by hand can look up tiers before settling on an answer. The page itself never receives them.

### Step 3: design
- [x] The user picks one of 5 names (kept in one constant): **Seven Shots**, `GAME_NAME` in `web/lib/site.ts`
- [x] Shot-chart game at `/`: intro, 7 questions, waiting, final score, returning visitors, spoiler-free share
- [x] Keyboard, screen reader, no meaning by color alone, reduced motion
- [x] Nav: the game first, the rest under "The model"; today's games list moved to `/games`

Notes:
- Checked in a browser at 360, 768, 860, 1000 and 1280 px: all 7 questions, a re-pick, a half score, a void, a miss, blocked and cleared storage, and the screen before the questions are out. The re-pick, void and half score used results set by hand in a scratch database.
- The day's set is cached 15 seconds, and at most 30 when nobody is on the site, so an old copy never reaches the first visitor after a quiet spell.

### Step 4: check
- [x] Tests: scoring, ties, voids, locks, time zones, days with no games, storage failures; a browser test that plays 7 questions, reloads and sees settled results
- [x] Tracking: game started, question answered, game finished, result shared
- [x] Docs, README, CLAUDE.md
- [x] Launch checklist: [LAUNCH_SEVEN_SHOTS.md](LAUNCH_SEVEN_SHOTS.md)
- [ ] Preview link (needs the Neon quota fixed, the dev database set for this branch in Vercel, and the branch pushed)

Notes:
- The browser test (`web/e2e/`, Playwright with the installed Google Chrome) runs the production build against its own schema in the test database, with the browser's clock in Tokyo. It covers a full day, a re-pick, a lock while the page is open, blocked, damaged and cleared storage, and days without questions or games. It writes the results itself; settling from real box scores is covered by the Python tests.
- Vercel records custom events only on Pro and Enterprise; the project is on Hobby, so the four events are sent but not recorded there.

## Later ideas
- (none yet)
