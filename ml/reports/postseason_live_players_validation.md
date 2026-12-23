# Live player lines on the postseason (Phase 25)

Play-in and playoff games of 2020-21..2024-25: 450 games, 7,153 projected player-games (each team's top 8), graded at every minute of play, each player-game weighing the same. The live recipe is fit on every regular season from 2019-20 through each one, and starts from the postseason lines the site publishes, learned on earlier postseasons only.

| Projected final (mean absolute error) | Points | Rebounds | Assists |
|---|---:|---:|---:|
| **Live model** | 3.347 | 1.315 | 0.876 |
| Pregame line alone | 4.544 | 1.740 | 1.131 |
| So far + pregame rate | 3.696 | 1.450 | 0.930 |

Rule, fixed before the run: shown only if the live model beats both baselines on every stat. **Shown.**

## By quarter (points)

| | Live model | Pregame line alone | So far + pregame rate |
|---|---:|---:|---:|
| quarter 1 | 4.87 | 5.14 | 4.87 |
| quarter 2 | 4.02 | 5.00 | 4.21 |
| quarter 3 | 3.04 | 4.56 | 3.46 |
| quarter 4 | 1.49 | 3.50 | 2.28 |
| overtime | 1.08 | 2.85 | 1.62 |

## By postseason

| Projected final (mean absolute error) | Points | Rebounds | Assists |
|---|---:|---:|---:|
| 2020-21: live model | 3.443 | 1.334 | 0.860 |
| 2020-21: pregame line alone | 4.463 | 1.759 | 1.066 |
| 2020-21: so far + pregame rate | 3.694 | 1.477 | 0.890 |
| 2021-22: live model | 3.400 | 1.335 | 0.870 |
| 2021-22: pregame line alone | 4.704 | 1.757 | 1.118 |
| 2021-22: so far + pregame rate | 3.835 | 1.467 | 0.930 |
| 2022-23: live model | 3.350 | 1.304 | 0.926 |
| 2022-23: pregame line alone | 4.629 | 1.689 | 1.223 |
| 2022-23: so far + pregame rate | 3.716 | 1.433 | 0.997 |
| 2023-24: live model | 3.224 | 1.314 | 0.855 |
| 2023-24: pregame line alone | 4.313 | 1.766 | 1.093 |
| 2023-24: so far + pregame rate | 3.486 | 1.436 | 0.895 |
| 2024-25: live model | 3.313 | 1.285 | 0.866 |
| 2024-25: pregame line alone | 4.602 | 1.729 | 1.157 |
| 2024-25: so far + pregame rate | 3.741 | 1.438 | 0.936 |

## Ranges

As the model gives them (2021-22..2024-25):

| | Points | Rebounds | Assists |
|---|---:|---:|---:|
| Share of 80% ranges holding the final line | 79.6% | 80.4% | 81.2% |

Width rescaled on earlier postseasons:

| | Points | Rebounds | Assists |
|---|---:|---:|---:|
| Share of 80% ranges holding the final line | 80.8% | 80.6% | 79.9% |

Extra scale used: pts x1.00, reb x1.00, ast x0.96.
