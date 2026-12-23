# Following the injury report until tip-off (study, 2026-12-22)

Question: how much news arrives after the reports the site uses (09:00 ET, then 17:45 ET), and is
it worth updating for? Scripts: `ml/notebooks/late_news/` (`fetch.py`, `compare.py`, `players.py`).
Raw numbers: `late_news_study.json`, `late_news_players.json`. 2025-26 is never touched.

## Setup

- All 4,911 regular-season games of 2021-22..2024-25 (hourly reports) with a report both times.
  Tip-off times are read off the reports.
- **Site**: the last report the site used: 17:45 ET, or 09:00 ET for games before 18:05 ET.
- **Late**: the last report published at least 15 minutes before tip-off. Reports now come every
  15 minutes instead of hourly, so today's job sees somewhat fresher news than this study.
- Rotation players: 15+ minutes a game over their last 10 appearances.

## How often news arrives

| | Evening games (3,587) | Day games (1,324) |
|---|---|---|
| A rotation player's status changed | 2,391 (67%) | 458 (35%) |
| Someone still expected to play became Out or Doubtful | 1,287 (36%) | 312 (24%) |
| Such players | 1,788 | 598 |
| "Questionable" settled | 3,359 of 4,024 | 672 of 1,516 |

None of those 2,386 players played. Before, they kept a projected line until the game started.

## What a status means just before tip-off

Share who played, rotation players, 2021-22..2023-24 (`ml/config/injury_late_play_probs.json`):
Out 0.1%, Doubtful 4%, Questionable 62%, Probable 95%, Available 96%. At 09:00 "Available" is 74%
(mostly fringe players); late it means cleared to play.

## Win chances: no measurable gain

The current recipe, each season predicted from the seasons before it. Log loss difference per
game, 95% interval:

| | Games | Difference |
|---|---|---|
| Late vs site | 4,911 | −0.0004 ± 0.0012 |
| evening games | 3,587 | −0.0008 ± 0.0014 |
| day games | 1,324 | +0.0009 ± 0.0023 |
| Late odds vs late | 3,682 | −0.0008 ± 0.0007 (better in 3 of 3 seasons) |
| Late with late odds vs site | 3,682 | −0.0008 ± 0.0017 |

By season, late vs site: −0.0014, +0.0026, −0.0006, −0.0021. 396 games moved by 3 points or more
and 87 picks flipped, with no clear gain there either. A look at the first 1,378 games had shown
−0.0028 ± 0.0025 for the evening; it didn't hold up on all of them.

## Player lines: better

2024-25, model trained through 2023-24, 22,529 player-games (only players who played).
Mean absolute error, and the difference from the site's report averaged by game (95% interval):

| | Site | Late | Late, late odds | Late − site | Late odds − site |
|---|---|---|---|---|---|
| Minutes | 4.652 | 4.630 | 4.609 | −0.024 ± 0.010 | −0.042 ± 0.011 |
| Points | 4.759 | 4.761 | 4.737 | +0.001 ± 0.006 | −0.021 ± 0.006 |
| Rebounds | 1.966 | 1.967 | 1.958 | +0.002 ± 0.002 | −0.008 ± 0.002 |
| Assists | 1.409 | 1.411 | 1.403 | +0.002 ± 0.001 | −0.006 ± 0.002 |

Where teammates' expected lost minutes moved by 10 or more (3,066 rows), only
minutes got clearly better; points, rebounds and assists didn't.

## Decision

Follow the report from 2 hours before each game (`tipoff late-news`), with the late odds. The case
is the player lines: nobody ruled out keeps a line, and the rest get closer. Win chances follow the
same news so the page agrees with itself, but shouldn't be described as more accurate for it.
