# Live win probability: test on 2025-26

Run once, after selection (LightGBM (15 leaves), picked on 2024-25). Fit on 2019-20..2024-25; scored on every 2025-26 game's state at each minute (1,316 games, 63,513 states).

| Model | Log loss | Brier | Regular | Postseason |
|---|---:|---:|---:|---:|
| Pregame chance alone | 0.5899 | 0.2025 | 0.5864 | 0.6367 |
| Margin and time (no pregame input) | 0.4893 | 0.1666 | 0.4879 | 0.5078 |
| **LightGBM (15 leaves)** | 0.4477 | 0.1495 | 0.4439 | 0.4991 |

## By minute of the game (log loss)

| Minutes | States | Pregame chance alone | Margin and time (no pregame input) | **LightGBM (15 leaves)** |
|---|---:|---:|---:|---:|
| 0-6 | 7,896 | 0.5893 | 0.6771 | 0.5887 |
| 6-12 | 7,896 | 0.5893 | 0.6376 | 0.5668 |
| 12-18 | 7,896 | 0.5893 | 0.5959 | 0.5375 |
| 18-24 | 7,896 | 0.5893 | 0.5409 | 0.4936 |
| 24-30 | 7,896 | 0.5893 | 0.4860 | 0.4516 |
| 30-36 | 7,896 | 0.5893 | 0.4174 | 0.3929 |
| 36-42 | 7,896 | 0.5893 | 0.3385 | 0.3276 |
| 42-48 | 7,896 | 0.5893 | 0.2185 | 0.2169 |
| overtime | 345 | 0.7076 | 0.5464 | 0.5910 |

## Calibration

| Predicted | Actual | States |
|---:|---:|---:|
| 0.031 | 0.034 | 8,013 |
| 0.149 | 0.186 | 4,672 |
| 0.249 | 0.283 | 5,234 |
| 0.350 | 0.394 | 5,006 |
| 0.449 | 0.480 | 5,184 |
| 0.552 | 0.576 | 5,780 |
| 0.650 | 0.670 | 5,612 |
| 0.751 | 0.760 | 6,554 |
| 0.850 | 0.842 | 6,720 |
| 0.968 | 0.976 | 10,738 |
