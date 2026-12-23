# Live win probability: fouls and a star who goes missing (Phase 25)

What a game's situation adds to the margin, the clock and the pregame chance, at every minute of 3,953 games in 2022-23..2024-25, each season predicted by a fit on the seasons before it. Gaps in log loss with 95% intervals over games. Definitions: `notebooks/live_floor/fouls_and_absence.py`. 2025-26 isn't used.

| Model | Log loss | Gap |
|---|---:|---|
| Logistic | 0.4683 | |
| + fouls | 0.4683 | -0.0001 (-0.0010 to +0.0009) vs Logistic |
| + absence | 0.4679 | -0.0004 (-0.0011 to +0.0003) vs Logistic |
| Logistic + floor (live-v2) | 0.4669 | -0.0014 (-0.0024 to -0.0003) vs Logistic |
| live-v2 + fouls | 0.4671 | +0.0002 (-0.0005 to +0.0009) vs Logistic + floor (live-v2) |
| live-v2 + absence | 0.4667 | -0.0003 (-0.0009 to +0.0004) vs Logistic + floor (live-v2) |

Who's on the floor is the only one adopted. An addition needs its interval below zero.
