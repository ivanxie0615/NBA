# Launching Seven Shots

The order matters: the home page needs its tables before the new site goes live, and the pipeline needs the new code before it can write the first set. Nothing here has been run on Neon yet. Steps marked **you** need the owner.

## Before anything else

1. **You: fix the Neon quota.** Since 2026-12-28 the project is over its limit and every read and write is refused, so all scheduled jobs fail and the live site can't load its data. Upgrade the plan or wait for the quota to reset, then check that a manual run of the `daily` workflow is green. Launch only once the current site is healthy.
2. **You: choose the analytics plan.** Vercel records custom events only on Pro and Enterprise, and this project is on Hobby. The game works the same either way; without Pro, its four events aren't recorded (page views still are).

## Preview

3. Migrate the Neon **dev** branch (from `web/`, with `DATABASE_URL` in `.env` pointing at dev):
   ```bash
   pnpm db:migrate
   ```
4. **You:** in Vercel → Settings → Environment Variables, add `DATABASE_URL` for **Preview**, branch `2d-game` only, with the dev branch's URL. Without it the preview reads prod, which doesn't have the tables yet, and the home page shows its error screen.
5. Put a day on dev: `uv run tipoff sync`, `predict --date today`, `publish --date today`, `game publish` (from `ml/`, all on dev by default).
6. Push `2d-game` and open the pull request. CI must be green, the browser test included. The preview link is on the pull request.
7. Play it on a real phone: all seven questions, close and reopen, Share. The next morning run `uv run tipoff sync` and `uv run tipoff game settle`, and check the score.

## Launch

Pick a time after the morning's `daily` run (about 9:15 AM ET) and well before the first tip-off, when no `daily`, `live` or `late-news` run is in progress.

8. **You: migrate prod.** It only adds three tables, and the current site ignores them (from `web/`):
   ```bash
   node -e 'process.loadEnvFile("../.env"); require("child_process").execSync("pnpm db:migrate", { stdio: "inherit", env: { ...process.env, DATABASE_URL: process.env.DATABASE_URL_PROD } })'
   ```
9. **You: merge the pull request.** Vercel deploys `main`. Until step 10 the home page says the questions come out in the morning.
10. Run the `daily` workflow by hand from `main`, with both boxes off. With the day's predictions already out it only builds the question set. Look for `game: <day>'s 7 questions published` in its log; `game: failed` or `game: no predictions` means there is no set.
11. Check the live site: `/` plays, `/api/daily` has no `tier`, `chance` or `points` in it, `/games` lists today's games, an old `/game/<id>` link opens, and a shared link shows the new image.

## The first night and morning

12. That evening, `late-news` marks players ruled out, and `live` settles each question as its games end. Look for `game: … questions settled` in its log.
13. The next morning, `daily` checks the results once more and publishes the new set.
14. In Vercel → Analytics, check page views, and on Pro the four events: `Game started`, `Question answered`, `Game finished`, `Result shared`.

## If something is wrong

- **The site:** Vercel → Deployments → the last good one → Instant Rollback. That brings the old site back; it doesn't use the new tables, so leave them.
- **One bad set:** a published set is never changed. If a day can't be played, it's better to leave it and fix the next one.
- **Settling:** `uv run tipoff game settle --target prod` is safe to run as often as needed.

## Known limits at launch

- Without accounts, someone calling the pick route by hand can see tiers before choosing an answer. The page itself never receives them.
- The scoring was tested on past regular seasons, not the playoffs, where most days have one or two games.
- The name hasn't been checked against other apps or trademarks.
