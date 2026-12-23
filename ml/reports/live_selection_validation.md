# Live win probability: model selection on 2024-25

Fit on 2019-20..2023-24 (5,991 games, every play, each game weighing the same); scored on each 2024-25 game's state at every minute of play (1,315 games, 63,470 states; the final buzzer isn't graded). The pregame chance is out of time for every game.

| Model | Log loss | Brier | Regular | Postseason |
|---|---:|---:|---:|---:|
| Pregame chance alone | 0.5952 | 0.2049 | 0.5912 | 0.6495 |
| Margin and time (no pregame input) | 0.5011 | 0.1708 | 0.4989 | 0.5316 |
| Logistic, time-scaled | 0.4562 | 0.1522 | 0.4518 | 0.5162 |
| **Logistic + who's on the floor** | 0.4557 | 0.1521 | 0.4515 | 0.5124 |
| LightGBM (15 leaves) | 0.4561 | 0.1520 | 0.4519 | 0.5141 |
| LightGBM (63 leaves) | 0.4563 | 0.1521 | 0.4521 | 0.5145 |

## Against live-v1, season by season

Each season predicted by a fit on the seasons before it.

| Season | LightGBM (15 leaves) (live-v1) | Logistic + who's on the floor | Gap |
|---|---:|---:|---:|
| 2022-23 | 0.4921 | 0.4904 | -0.0017 |
| 2023-24 | 0.4598 | 0.4547 | -0.0051 |
| 2024-25 | 0.4561 | 0.4557 | -0.0005 |

Pooled over 3,953 games: -0.0024 (95% interval over games -0.0043 to -0.0006).

## By minute of the game (log loss)

| Minutes | States | Pregame chance alone | Margin and time (no pregame input) | Logistic, time-scaled | Logistic + who's on the floor | LightGBM (15 leaves) | LightGBM (63 leaves) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0-6 | 7,890 | 0.5949 | 0.6765 | 0.5876 | 0.5873 | 0.5893 | 0.5895 |
| 6-12 | 7,890 | 0.5949 | 0.6428 | 0.5697 | 0.5713 | 0.5721 | 0.5721 |
| 12-18 | 7,890 | 0.5949 | 0.6035 | 0.5421 | 0.5396 | 0.5424 | 0.5426 |
| 18-24 | 7,890 | 0.5949 | 0.5553 | 0.5046 | 0.5042 | 0.5041 | 0.5043 |
| 24-30 | 7,890 | 0.5949 | 0.5029 | 0.4653 | 0.4640 | 0.4659 | 0.4660 |
| 30-36 | 7,890 | 0.5949 | 0.4330 | 0.4059 | 0.4061 | 0.4052 | 0.4053 |
| 36-42 | 7,890 | 0.5949 | 0.3527 | 0.3359 | 0.3353 | 0.3344 | 0.3351 |
| 42-48 | 7,890 | 0.5949 | 0.2407 | 0.2346 | 0.2340 | 0.2335 | 0.2337 |
| overtime | 350 | 0.6503 | 0.5412 | 0.5443 | 0.5366 | 0.5062 | 0.5058 |

## Calibration: Logistic + who's on the floor

| Predicted | Actual | States |
|---:|---:|---:|
| 0.038 | 0.024 | 7,147 |
| 0.151 | 0.167 | 5,038 |
| 0.251 | 0.285 | 5,139 |
| 0.350 | 0.364 | 5,264 |
| 0.450 | 0.451 | 5,464 |
| 0.549 | 0.567 | 5,568 |
| 0.651 | 0.637 | 5,646 |
| 0.751 | 0.735 | 6,233 |
| 0.851 | 0.840 | 6,886 |
| 0.961 | 0.963 | 11,085 |
