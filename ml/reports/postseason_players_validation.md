# Player projections on the postseason (Phases 19 and 23)

The player champion's recipe fit on every regular-season player-game through each season, then that season's in-scope play-in and playoff appearances projected: 14,786 rows, 2016-17..2024-25. MAE, with the mean error (projected minus real) in brackets, on 2018-19..2024-25; anything learned from postseasons comes from earlier ones only.

| Projection | Minutes MAE (bias) | Points | Rebounds | Assists | Points in 80% | Rebounds in 80% | Assists in 80% |
|---|---|---|---|---|---|---|---|
| Champion as is | 6.64 (-0.09) | 5.28 (+1.13) | 2.11 (+0.19) | 1.42 (+0.42) | 79.0% | 78.8% | 82.7% |
| + minutes correction (Phase 19) | 5.54 (+0.28) | 5.12 (+1.60) | 2.01 (+0.23) | 1.42 (+0.54) | 78.2% | 77.8% | 82.0% |
| **Blend (Phase 23)** | 5.09 (+0.49) | 4.76 (-0.07) | 1.95 (-0.23) | 1.26 (-0.16) | 80.8% | 80.6% | 82.3% |
| Last 10 games | 5.67 | 5.09 | 2.06 | 1.38 | | | |
| Last 10 games, rescaled | 5.37 | 4.90 | 2.02 | 1.30 | | | |

The blend is a linear median regression per target on the champion's projection, the last-10 average and recent minutes; its ranges are the 10% and 90% regressions. Rule: shown on the site only if it beats both last-10 rows on every target (**yes**). Aiming at the median lowers the average miss and leaves the projections slightly under the mean, which big games pull up.

## Each team's top 8 by projected minutes (what the site shows)

| Projection | Minutes MAE (bias) | Points | Rebounds | Assists | Points in 80% | Rebounds in 80% | Assists in 80% |
|---|---|---|---|---|---|---|---|
| Blend | 5.07 (+0.36) | 5.09 (-0.10) | 2.03 (-0.27) | 1.36 (-0.19) | 80.0% | 80.1% | 81.5% |
| Last 10 games | 5.47 | 5.33 | 2.09 | 1.45 | | | |

## By postseason

| Projection | Minutes MAE (bias) | Points | Rebounds | Assists | Points in 80% | Rebounds in 80% | Assists in 80% |
|---|---|---|---|---|---|---|---|
| 2018-19 | 4.77 (+0.02) | 4.63 (-0.06) | 1.92 (-0.30) | 1.25 (-0.22) | 81.8% | 81.0% | 82.3% |
| 2018-19, last 10 | 5.40 | 4.91 | 2.05 | 1.36 | | | |
| 2019-20 | 4.94 (+0.01) | 4.51 (-0.68) | 1.94 (-0.37) | 1.21 (-0.31) | 83.4% | 79.9% | 82.9% |
| 2019-20, last 10 | 5.65 | 4.85 | 2.06 | 1.28 | | | |
| 2020-21 | 5.17 (+0.59) | 4.73 (-0.33) | 1.94 (-0.31) | 1.19 (-0.16) | 79.1% | 78.6% | 79.7% |
| 2020-21, last 10 | 5.79 | 5.04 | 2.06 | 1.32 | | | |
| 2021-22 | 5.24 (+0.84) | 4.97 (+0.25) | 1.99 (-0.18) | 1.26 (-0.13) | 78.5% | 79.7% | 82.3% |
| 2021-22, last 10 | 5.71 | 5.31 | 2.09 | 1.38 | | | |
| 2022-23 | 5.25 (+0.64) | 4.88 (+0.36) | 1.93 (-0.20) | 1.35 (-0.11) | 80.8% | 81.1% | 84.3% |
| 2022-23, last 10 | 5.86 | 5.23 | 2.04 | 1.49 | | | |
| 2023-24 | 4.98 (+0.15) | 4.72 (-0.18) | 1.98 (-0.22) | 1.26 (-0.15) | 82.3% | 82.8% | 85.3% |
| 2023-24, last 10 | 5.59 | 5.06 | 2.04 | 1.40 | | | |
| 2024-25 | 5.25 (+1.09) | 4.82 (+0.14) | 1.92 (-0.04) | 1.28 (-0.04) | 80.2% | 81.4% | 79.6% |
| 2024-25, last 10 | 5.70 | 5.19 | 2.04 | 1.44 | | | |
