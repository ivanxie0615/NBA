# Season odds: the game model's view of each team (Phase 25)

Would the odds improve if future games used what the game model knows about the teams instead of mainly Elo? Terms, as of the 1st of each month: **model** (the game model's team-level adjustments: last-10 form, venue record, lineup strength, players missing), **net** (season net rating), **lineup** (lineup strength), **Elo shrunk** (ratings pulled toward the average). Script: `notebooks/season_odds/game_model.py`. 2025-26 isn't used.

## Picking a version on 2017-18..2020-21

Leave-one-season-out log loss of every remaining game (the best six of 28 tried, and the plain game-model version).

| Version | Log loss |
|---|---:|
| **Elo + rosters (live)** | 0.6428 |
| Elo + lineup + Elo shrunk | 0.6421 |
| Elo + net + lineup + Elo shrunk | 0.6424 |
| Elo + net + lineup | 0.6428 |
| Elo + rosters + net | 0.6429 |
| Elo + rosters + Elo shrunk | 0.6429 |
| Elo + rosters + net + Elo shrunk | 0.6429 |
| Elo + rosters + model | 0.6447 |

## Backtest on 2021-22..2024-25 (Brier)

| Version | Playoffs | Top 6 | Conference finals | Title | Average |
|---|---:|---:|---:|---:|---:|
| Elo + lineup + Elo shrunk | 0.1124 | 0.1130 | 0.1078 | 0.0246 | 0.0894 |
| Elo + rosters + model | 0.1108 | 0.1125 | 0.1088 | 0.0239 | 0.0890 |
| Standings only (flat) | 0.1222 | 0.1151 | 0.1058 | 0.0308 | 0.0935 |
| **Elo + rosters (live)** | 0.1099 | 0.1113 | 0.1071 | 0.0244 | 0.0882 |

Rule: replaces the live version only if it's lower on making the playoffs and on the average. **None adopted.**
