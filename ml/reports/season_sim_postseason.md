# Season simulator: the postseason (Phase 19)

Seasons 2021-22, 2022-23, 2023-24, 2024-25, simulated on the first day of the play-in and of each playoff round (4,000 simulations). **follows** keeps the real play-in results and series scores played so far and simulates the rest, with ratings updated through the real postseason games; **frozen** is the odds from before the play-in, carried forward. Lower is better.

| Stage | Config | playoffs (Brier) | round2 (Brier) | conf_finals (Brier) | finals (Brier) | title (Brier) |
|---|---|---|---|---|---|---|
| play-in | follows | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |
| play-in | frozen | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |
| round 1 | follows | 0.0000 | 0.0791 | 0.0893 | 0.0501 | 0.0243 |
| round 1 | frozen | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |
| round 2 | follows | 0.0000 | 0.0139 | 0.0782 | 0.0488 | 0.0225 |
| round 2 | frozen | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |
| conference finals | follows | 0.0000 | 0.0000 | 0.0000 | 0.0323 | 0.0215 |
| conference finals | frozen | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |
| finals | follows | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0112 |
| finals | frozen | 0.0381 | 0.0796 | 0.0907 | 0.0506 | 0.0242 |

## The bracket matches the real one

For every series already over on a stage's first day, the largest gap between its winner's chance of the next round and 1, and its loser's and 0 (0 = every simulation has the real bracket).

| Next round | Largest gap |
|---|---|
| round2 | 0.0000 |
| conf_finals | 0.0000 |
| finals | 0.0000 |
