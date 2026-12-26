# Live win probability: test on 2025-26

Run once per version, after selection (Logistic + who's on the floor, picked on 2024-25). Fit on 2019-20..2024-25; scored on every 2025-26 game's state at each minute (1,316 games, 63,513 states).

| Model | Log loss | Brier | Regular | Postseason |
|---|---:|---:|---:|---:|
| Pregame chance alone | 0.5899 | 0.2025 | 0.5864 | 0.6367 |
| Margin and time (no pregame input) | 0.4893 | 0.1666 | 0.4879 | 0.5078 |
| LightGBM (15 leaves) | 0.4477 | 0.1495 | 0.4439 | 0.4991 |
| **Logistic + who's on the floor** | 0.4453 | 0.1486 | 0.4419 | 0.4921 |

## By minute of the game (log loss)

| Minutes | States | Pregame chance alone | Margin and time (no pregame input) | LightGBM (15 leaves) | **Logistic + who's on the floor** |
|---|---:|---:|---:|---:|---:|
| 0-6 | 7,896 | 0.5893 | 0.6771 | 0.5887 | 0.5848 |
| 6-12 | 7,896 | 0.5893 | 0.6376 | 0.5668 | 0.5639 |
| 12-18 | 7,896 | 0.5893 | 0.5959 | 0.5375 | 0.5343 |
| 18-24 | 7,896 | 0.5893 | 0.5409 | 0.4936 | 0.4905 |
| 24-30 | 7,896 | 0.5893 | 0.4860 | 0.4516 | 0.4494 |
| 30-36 | 7,896 | 0.5893 | 0.4174 | 0.3929 | 0.3932 |
| 36-42 | 7,896 | 0.5893 | 0.3385 | 0.3276 | 0.3257 |
| 42-48 | 7,896 | 0.5893 | 0.2185 | 0.2169 | 0.2160 |
| overtime | 345 | 0.7076 | 0.5464 | 0.5910 | 0.5547 |

## Calibration

| Predicted | Actual | States |
|---:|---:|---:|
| 0.037 | 0.030 | 7,638 |
| 0.149 | 0.174 | 5,043 |
| 0.250 | 0.282 | 4,972 |
| 0.350 | 0.376 | 4,973 |
| 0.450 | 0.491 | 5,411 |
| 0.550 | 0.568 | 5,557 |
| 0.651 | 0.668 | 5,768 |
| 0.751 | 0.756 | 6,545 |
| 0.850 | 0.840 | 6,852 |
| 0.964 | 0.979 | 10,754 |
