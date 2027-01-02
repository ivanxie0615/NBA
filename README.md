# NBA Game Predictor

**Who wins tonight?** Pick the winner of any NBA game by clicking a hologram player on a 3D court, watch your pick take the shot, then see what the model thinks: the win chance, the reasons behind it, the projected score, both teams' numbers and advanced stats, and each player's projected line. During games, the win chance and player lines update live.

**Live:** https://nba-alpha-olive.vercel.app

> Unofficial fan project. Not affiliated with or endorsed by the NBA or any team. Not betting advice.

![Picking the Jazz against the model: the camera swings round the Jazz player and stops as the ball leaves his hand, a purple trail follows the long jump shot through the far basket, and the results fade in beside a close-up of him: "You: Jazz" against "Model: Celtics 78%", with the headline "You vs. the model."](docs/images/cinematic.gif)

## What's on the site

- **Predict** (home): today's games, one at a time, as two hologram players standing at center court in the home team's arena. Hover a player and he pops out; click him to pick his team. The other player fades away, the camera swings round, and your pick shoots at the far basket. It always goes in before the final score; once a game is over, a wrong pick misses. The results sit beside a close-up of the player: your pick against the model's (settled by the final score), the team's record, form and scoring, its advanced stats with league ranks, its last 10 games and its top 8 projected player lines. Scroll the same column for the full breakdown: the model's win chance next to a simple Elo baseline, the reasons in plain words ("Hawks better rested"), the projected score, the advanced matchup, the season series and the other team. A corner button switches to the other team.
- **Game pages** (`/game/[id]`): the same breakdown for one game on a shareable page, with both teams' 8 projected player lines (80% ranges, true shooting and usage) and the real numbers marked against them once it's final. While a game is on, a win-probability chart follows the score and each projected player's line shows what he has so far and his projected final, refreshing about every 30 seconds. Finished games keep their chart.
- **Season odds** (`/odds`): 10,000 simulations of the rest of the season, updated each morning: every team's projected record, chance of each seed, and playoff and title chances, with how they've moved. Once the postseason starts, the real bracket goes on top, with each team's chance to win its series.
- **Team pages** (`/teams`, `/teams/[abbr]`): one team's season: its Elo rating and league rank over time, its season odds, every game with the model's pick and whether it was right, upcoming predictions and advanced stats.
- **Model performance** (`/performance`): the model graded on every finished game next to Elo and "always pick the home team": accuracy, log loss, Brier score, a rolling accuracy chart, calibration, the best and worst calls, the projected scores' average miss, and recent picks, for this season and last. Play-in and playoff games are graded in their own view.
- **How it works** (`/how-it-works`): a five-chapter scroll story from box scores to the 3D shot, following one example game.
- **Docs** (`/docs`): the technical write-up: data, features, leakage, models, calibration, explanations, player projections, projected scores, season odds, the live models, the pipeline and the limitations.

| | |
|---|---|
| ![The home page: Celtics at Jazz, two hologram players in their team's jerseys standing in the center circle of the Jazz's court with its logo, the stands behind them, and "The model has made its pick. Who's yours?" below.](docs/images/home.webp) | ![The results screen after picking the Jazz: "You vs. the model.", the Jazz's 22% chance as ten basketballs, their records, scoring and last 10 games, beside a close-up of the Jazz player.](docs/images/results.webp) |
| ![The Game tab of the results: a step chart of how the model got from an even game to a 22% chance for the Jazz, one reason at a time, each in the color of the team it helps.](docs/images/breakdown.webp) | ![A finished game's player lines: both teams' eight players with projected minutes, points, rebounds and assists, each with its range and the real number marked with a check or a cross, plus true shooting and usage.](docs/images/game-players.webp) |
| ![The model performance page: this season's accuracy, log loss and Brier score next to Elo and the home team, a rolling accuracy chart and the calibration chart.](docs/images/performance.webp) | ![The how-it-works scroll story, chapter 3: the example game's reasons stacking up from a 57% starting point toward the prediction.](docs/images/how-it-works.webp) |

![A docs page, Explaining predictions: how each prediction is split exactly into the reasons shown on the site.](docs/images/docs.webp)

<p align="center"><img src="docs/images/phone.webp" width="260" alt="The home page on a phone: the two hologram players side by side on the court under their team names, with 'The model has made its pick. Who's yours?' at the bottom."></p>

## How good it is

Every model is chosen without looking at the 2025-26 season, then scored on it **once** (the rules allow one re-test for a new major version, which the current game model, v4, and player model, v2, used). The site grades itself on every game since.

**Game outcomes** (2025-26, 1,230 games, model v4):

| | Accuracy | Log loss | Brier |
|---|---|---|---|
| Always pick the home team | 55.5% | 0.687 | 0.247 |
| Elo ratings | 69.2% | 0.598 | 0.205 |
| **The model** | 68.1% | **0.587** | **0.201** |

The model beats Elo on log loss, Brier score and AUC, the measures of how good its probabilities are, and that edge holds up statistically (log-loss gap −0.011, 95% interval −0.020 to −0.002); Elo still picked about one more winner in a hundred. The model was chosen on six held-out seasons (2019-20 to 2024-25), each predicted by a model trained only on the seasons before it, and it beat Elo on log loss in all six. The biggest recent gain came from the league's official injury report, read as it stood at 9 AM Eastern on game day (and again at 5:45 PM to update games that haven't started). Good NBA game models land in the mid to high 60s for accuracy, and the site doesn't promise more. Elo stays on the report card as the benchmark to beat, including this season, where the [performance page](https://nba-alpha-olive.vercel.app/performance) shows the live record.

**Player lines** (2025-26, 23,170 player-games): average miss of the model vs each player's last-10 average.

| | Last-10 average | Model | 80% range held |
|---|---|---|---|
| Minutes | 5.08 | 4.66 | |
| Points | 4.88 | 4.71 | 80.8% |
| Rebounds | 2.00 | 1.93 | 80.7% |
| Assists | 1.44 | 1.40 | 82.2% |

**Projected scores** (2025-26, 1,230 games): typical miss (RMSE) in points. The baseline is the Elo margin for the margin and the league's recent scoring level for the total.

| | Baseline | Model | 80% range held |
|---|---|---|---|
| Margin | 14.60 | 14.26 | 78.5% |
| Total | 19.89 | 18.99 | 79.3% |

**Live win chance** (2025-26, 1,316 games including the postseason, graded at every minute): log loss 0.445, against 0.489 for a model that knows only the margin and time, and 0.590 for the pregame chance left alone. The first version, without who's on the floor, scored 0.448; the gap is the same size as on the three past seasons the new one was chosen on, but one season alone is too short to be sure of it. Overtime is the weak spot: the margin-and-time model did slightly better there, on a small sample.

**Live player lines** (2025-26, 19,358 player-games, graded at every minute): average miss on the final line. "Pace" is the player's stat so far plus his pregame rate for his remaining minutes.

| | Pregame projection | Pace | Model | 80% range held |
|---|---|---|---|---|
| Points | 4.37 | 3.57 | 3.23 | 80.8% |
| Rebounds | 1.75 | 1.42 | 1.28 | 81.1% |
| Assists | 1.27 | 1.01 | 0.94 | 80.0% |

**Playoffs** (2025-26 play-in and playoffs, 91 games): the game model's log loss was 0.636 against Elo's 0.650, with 62.6% of winners right against 60.4%. Playoff player lines blend the projection with each player's recent games: an average miss of 4.44 points, 1.87 rebounds and 1.24 assists, against 4.81, 1.99 and 1.36 for his last-10 average. Live player lines run in the playoffs too: on the 2020-21 to 2024-25 postseasons they missed the final line by 3.35 points on average, against 3.70 for pace, and on the 2025-26 one by 3.10 against 3.48.

**Season odds** had a mixed 2025-26 test: better than a simpler simulation that knows only the standings and home court for the top six and the conference finals, worse for making the playoffs and the title. The odds have since started counting who each team is expected to have on the floor, a small gain on 2021-22 to 2024-25 and on 2025-26, where the same two weak spots remain.

## How it works

```mermaid
flowchart LR
  A["NBA.com box scores<br/>and schedules"] --> B["Features<br/>(only games before tip-off)"]
  I["Official injury report<br/>(as of 9 AM ET)"] --> B
  B --> C["Game model<br/>Elo + adjustments, calibrated"]
  B --> D["Player models<br/>minutes x per-minute rate"]
  B --> M["Score models<br/>margin and total"]
  C --> O["Season simulator<br/>10,000 seasons"]
  L["NBA.com live<br/>play-by-play"] --> W["Live models<br/>win chance, player lines"]
  A --> S["Season box-score stats"]
  C --> E[("Postgres<br/>(Neon)")]
  C --> W
  D --> W
  D --> E
  M --> E
  O --> E
  W --> E
  S --> E
  E --> F["Next.js site<br/>(Vercel, read-only)"]
```

- **Data:** every regular-season game since 2015-16 (about 13,000), team and player box scores, cached on disk.
- **Features:** 61 numbers per game (ratings, form, shooting, rest, travel, who's missing, lineup strength, the injury report) and 51 per player-game, all built only from games before tip-off and the injury report published before the prediction. Leakage tests perturb a day's results and delete the future, and the features must not change. Lineup strength rates each player by his Game Score per minute and weights him by his recent minutes, so it notices who has been out.
- **Game model:** starts from Elo's log-odds and learns adjustments from 37 features (rest, travel, availability, lineup strength, the injury report, recent form, home and road records), with a penalty on the adjustments only, so a noisy input can't pull it far from Elo; then Platt calibration. It was picked over logistic regression, LightGBM and an ensemble of the two. Each prediction is split exactly into 13 readable reasons.
- **Player model:** projected minutes times projected per-minute rates (LightGBM), with quantile models and a conformal correction for the 80% ranges. Players listed Out or Doubtful aren't projected; teammates' expected absences feed the minutes.
- **Score models:** separate margin and total models, each starting from its baseline (the Elo margin, the league's scoring level) and learning adjustments. Together they give the projected score, with an 80% range on each.
- **Season simulator:** plays out the remaining schedule 10,000 times from the current Elo ratings (today's games use the published win chances), shifted by the players each team is expected to have, updating the ratings after each simulated regular-season game, then tiebreakers, the play-in and the best-of-seven bracket. It follows the real results once the postseason begins.
- **Live models:** trained on play-by-play since 2019-20 (a logistic regression for the win chance, LightGBM for the player lines). They start from the published pregame pick and player lines and update with the score, the clock, who's on the floor and each player's night.
- **Advanced stats:** offensive, defensive and net rating, pace, the Four Factors with league ranks, and each player's true shooting, usage and recent scoring, computed on the site from season box scores the pipeline stores, using only games before the day.
- **In production:** a GitHub Actions job pulls the history from Postgres each morning, adds last night's games from cdn.nba.com box scores, reads the official injury report, predicts today's games and publishes them before tip-off, and re-publishes in the evening with the latest report. On game nights another job follows the live play-by-play and updates games in progress. A weekly job refits the game, player and score models and promotes each refit only if it's no worse than what was published, and a daily monitor opens a GitHub issue if a published model breaks or falls clearly behind its baseline. The website never runs a model; it only reads.

More in the [technical docs](https://nba-alpha-olive.vercel.app/docs) and in [`docs/`](docs/).

## Tech stack

- **ML:** Python 3.12, uv, pandas, scikit-learn, LightGBM, Optuna, MLflow, pandera, pytest, ruff
- **Data:** Postgres on Neon; Drizzle (the schema) on the web side, SQLAlchemy on the Python side
- **Web:** Next.js 16 (App Router, Cache Components), TypeScript, Tailwind CSS, three.js with React Three Fiber, drei and postprocessing, GSAP, zustand, Recharts, MDX
- **Hosting:** Vercel (site), Neon (database), GitHub Actions (daily predictions, live games, weekly retrain, monitoring, score sync)

## Repo layout

```
ml/            Python pipeline (uv): ingest, features, models, predict, simulate, publish, the `tipoff` CLI
web/           Next.js site: the 3D scene, pages, MDX docs, the database schema (lib/db/schema.ts)
shared/        teams.json (ids, names, colors) and factors.json (the readable reasons)
docs/          planning specs: PRD, design, architecture, ML plan, asset pipeline, roadmap
scripts/       the pre-push git hook
pipeline.yaml  local CI (the same checks as GitHub Actions)
.github/       CI and the scheduled jobs
```

## Getting started

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 26, pnpm 12 (`npm i -g pnpm@12`), Docker for the local database, and on macOS `brew install libomp` (for LightGBM).

```bash
cp .env.example .env            # then fill in the database URLs
docker compose up -d db         # local Postgres (port 5433) for development and tests

cd ml
uv sync
uv run pytest
uv run tipoff --help

cd ../web
pnpm install
pnpm db:migrate && pnpm db:seed
pnpm dev                        # http://localhost:3000
```

Historical ingest (`uv run tipoff ingest`) calls stats.nba.com, which blocks cloud IP ranges: run it on your own machine. Everything the scheduled jobs need comes from cdn.nba.com. See [`CLAUDE.md`](CLAUDE.md) for every command and [`docs/ROADMAP.md`](docs/ROADMAP.md) for what was built when.

## Scheduled jobs

| When (ET) | Job | What it does |
|---|---|---|
| 9:05 AM, retried 12:05 PM | `daily` | New box scores and season stats, then today's predictions, projected scores, player lines and season odds, published before tip-off; stops once today is done |
| 5:50 PM | `daily --refresh` | Re-publishes the games that haven't started with the 5:45 PM injury report |
| 10:50 AM and 6:05 PM | `late-news` | From 2 hours before a game until tip-off, reads the injury report every 5 minutes and re-publishes that game when its list changes |
| 11:40 AM and 6:30 PM | `live` | Follows today's games: win chance, player lines, scores and status about every 30 seconds until the last one ends |
| Daily, about 11:20 AM | `monitor` | Checks published predictions and results against the baselines; opens a `model-health` issue if something is wrong |
| Mondays, about 7 AM | `retrain` | Refits the game, player and score models; promotes a refit only if it's no worse than what was published over the last 4 weeks; opens an issue otherwise |
| Daily, about 6 AM | `schedule-sync` | Schedule changes (times, postponements, new games) |
| About 8 PM, 11 PM and 2 AM | `results-sync` | Scores and finals, as a backstop to `live` |
| 10:40 AM | `freshness-check` | Fails (and GitHub emails) if a game has no prediction |

GitHub starts scheduled workflows hours late, so Vercel Schedules (`web/vercel.json`) start `daily`, `late-news`, `live` and `freshness-check` at these times through a protected route that dispatches the workflow; their GitHub schedules stay as a backstop. The other jobs run on GitHub's schedule.

A local fallback for the daily job can be installed on a Mac (`ml/scripts/install_launchd.sh`); it acts only if the cloud job hasn't published. It isn't installed now: the cloud job has run cleanly every day.

## Credits

The 3D player was generated for this project with Meshy; the arena, court, crowd, hoop and effects are drawn in code. Team names and colors, plus each home team's logo at center court (trademarks of their teams and the NBA, from NBA.com, used only to identify the team); no league logo, wordmarks or real player likenesses. Data from NBA.com's public endpoints. Full credits in [`web/public/CREDITS.md`](web/public/CREDITS.md).

## License

MIT. See [`LICENSE`](LICENSE).
