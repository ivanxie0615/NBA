# Product requirements: Tip-Off

## 1. Vision

A website that makes an ML model fun to use: a **2D daily game** on the home page, built on the model's predictions for that day's NBA games, with each game's win probabilities and why the model thinks so behind it. Anyone curious can open the docs and see how the model works.

> **Changed Dec 2026:** the 3D home page (hologram players, the shot cinematic, the results screen) is archived; see [3D_ARCHIVE.md](3D_ARCHIVE.md), and this file at tag `3d-site-v1` for its requirements. The 2D game isn't designed yet: its rules and flow go in section 3 when they're decided. Until then the home page is a temporary list of today's games.

### Goals
1. Under 10 seconds from landing to seeing a prediction.
2. Honest, explainable predictions, with the model's track record shown publicly.
3. A portfolio-grade codebase built with industry-standard ML and web tooling.

### Non-goals (v1)
- Betting odds, betting advice, or any gambling features.
- User accounts, logins, saved picks.
- Live in-game win probability (possible v2).
- Real player likenesses, official uniforms, or official logos.

## 2. Users

- **Casual fan**: wants something quick to play and a quick answer.
- **Stats-curious fan**: wants the "why", player projections, and the model's accuracy.
- **Recruiter or engineer**: wants the docs, architecture, and evidence of rigor.

## 3. Core user flow

To be written with the 2D game.

### 3.1 Home page (`/`): Seven Shots
- Seven questions per game day, the same for everyone. Intro, 7 questions, the visitor's shot chart waiting for results, then the final score. Rules in ROADMAP Phase 27, design in DESIGN section 2.
- Returning visitors see how their last picks did first, then today's questions.
- A share button with the score and how each shot did, never player or team names.
- No accounts: picks, history and streak stay in the browser.

### 3.1b Today's games (`/games`)
- Today's games only (ET), in tip-off order: tip-off time (ET), live or final score, both teams, and the model's pick with its chance. Each links to `/game/[id]`.

### 3.4 Other pages (nav bar)

Top nav: **Seven Shots** (home) · **The model**, a menu with Today's games, How it works, Model performance, Season odds and Docs · GitHub link.

| Route | Audience | Content |
|---|---|---|
| `/how-it-works` | Casual fans | Scroll-driven visual explainer: data → features → model → prediction → games. No code, plain language, small illustrations or animated diagrams. |
| `/performance` | Everyone | The model's report card: season accuracy vs baselines, a rolling accuracy chart, a calibration chart, log loss and Brier score, the best and worst calls, the projected scores' average miss on the margin and total against Elo and the league scoring level (and their 80% range coverage), a recent predictions table. Once there are graded play-in or playoff games, a Playoffs view grades those apart (Phase 19). |
| `/odds` | Everyone | Season odds from 10,000 simulations of the rest of the season, updated each morning: both conferences' tables (record, projected record with an 80% range, the chance of every seed, the play-in, the playoffs, the conference finals and the title, and the change over a week) and one team's playoff and title chances over the season. Once the postseason starts, the real bracket on top: play-in results, each series' score and each team's chance to win it, round by round (Phase 19). |
| `/docs` + `/docs/[slug]` | Technical | MDX docs: architecture, data pipeline, features, leakage prevention, models and experiments, evaluation, MLOps, tech stack. Sidebar nav. |
| `/game/[id]` | Stats-curious | Static full breakdown of one game: win chance and reasons, the projected score with its 80% ranges, full player tables, team recent form charts, and head-to-head. Once the game tips off, a live win-probability chart that refreshes about every 30 seconds, kept for finished games (Phase 20). While a regular-season game is on, the player tables show each projected player's line so far and his projected final line with an 80% range, refreshing the same way (Phase 22). Shareable, with an OG image. |
| `/teams` | Everyone | All 30 teams by conference, each with its record, Elo rating and playoff chance. Not in the nav: reached from team names elsewhere (Phase 17). |
| `/teams/[abbr]` | Everyone | One team this season (lowercase abbreviation, e.g. `/teams/lal`; other casings redirect): its daily Elo rating and league rank, its season odds and how they moved, every game with the model's pick, the projected score and whether the pick was right (and the model's record on this team vs Elo), upcoming games with their predictions, and advanced stats vs league average. Team names on `/odds` and game pages link here. No logos. |

### 3.5 Footer
On every page: data source credit · GitHub link. The "unofficial fan project, not affiliated with the NBA" disclaimer appears once, on Docs → Limitations, not on every screen (the user's decision, Nov 2026).

## 4. Functional requirements

| ID | Requirement |
|---|---|
| F1 | Load today's games in under 2s on broadband. |
| F3 | Predictions exist for every scheduled game of the current day by 11 AM ET. |
| F4 | Past games show the stored prediction from **before** tip-off, never one regenerated afterward. |
| F5 | Every prediction records `model_version`, `generated_at`, and the features snapshot hash. |
| F6 | `/performance` numbers are computed from stored pre-game predictions joined to final results. |
| F7 | Works in current Chrome, Safari, Firefox, Edge; mobile Safari and Chrome. |

## 5. Edge cases

- **Game postponed or cancelled**: the list shows "Postponed".
- **Prediction missing** (pipeline failed): the game says the prediction is pending.
- **Live game**: the pick is still the pre-game one; the list shows "Live" and the score, the game page the live win chance.
- **Same team colors clash** (e.g. two red teams): use the away team's alternate color (see `shared/teams.json` `jersey.away`).
- **Timezones**: all times stored in UTC. Displayed in ET. "Today" is defined in America/New_York (the NBA schedule day).

## 6. Success metrics
- Time to first prediction: under 10s median.
- Lighthouse performance score of 80 or more on home (mobile).
- Model: beats the home-team baseline on accuracy **and** log loss on the held-out season.

## 7. Open questions
- ~~Project name~~: no brand name; the site is titled "NBA Game Predictor" (decided Nov 2026). Domain still open.
- ~~Whether to include predicted final score/spread~~: yes, as a projected score from separate margin and total models (Phase 18, decided 2026-12-08).
- ~~Whether player stat projections ship at launch~~: they shipped in Phase 9, after beating the last-10 baseline on the held-out season.
