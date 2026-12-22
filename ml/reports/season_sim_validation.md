# Season simulator: backtest

Seasons 2021-22, 2022-23, 2023-24, 2024-25 (82 games with the play-in), simulated as of the 1st of each month from November to April (720 team-dates per config, 4,000 simulations each). 2025-26 is the test season and isn't used. Lower is better. **flat** rates every team the same (standings so far plus home court); **cold** uses today's Elo ratings for every remaining game; **hot** also updates them after each simulated game; **roster** is hot plus a shift for the players each team is expected to have (`simulate/roster.py`, fit on 2015-16..2020-21).

Chosen for the daily job: **roster**. Hot against cold by pooled Brier on making the playoffs; roster replaces hot only if it's lower on that and on the four events' average.

## Pooled

| config | playoffs (Brier) | top6 (Brier) | conf_finals (Brier) | title (Brier) |
|---|---|---|---|---|
| cold | 0.1168 | 0.1210 | 0.1096 | 0.0242 |
| flat | 0.1222 | 0.1151 | 0.1058 | 0.0308 |
| hot | 0.1114 | 0.1116 | 0.1057 | 0.0246 |
| roster | 0.1099 | 0.1113 | 0.1071 | 0.0244 |

## By month

| month | config | playoffs (Brier) | top6 (Brier) | conf_finals (Brier) | title (Brier) |
|---|---|---|---|---|---|
| 11 | cold | 0.2175 | 0.2249 | 0.1198 | 0.0314 |
| 11 | flat | 0.2274 | 0.2159 | 0.1141 | 0.0318 |
| 11 | hot | 0.1923 | 0.1969 | 0.1145 | 0.0304 |
| 11 | roster | 0.1872 | 0.1980 | 0.1165 | 0.0294 |
| 12 | cold | 0.1478 | 0.1825 | 0.1175 | 0.0286 |
| 12 | flat | 0.1549 | 0.1639 | 0.1083 | 0.0308 |
| 12 | hot | 0.1416 | 0.1677 | 0.1111 | 0.0282 |
| 12 | roster | 0.1366 | 0.1643 | 0.1116 | 0.0279 |
| 1 | cold | 0.1283 | 0.1481 | 0.1140 | 0.0220 |
| 1 | flat | 0.1314 | 0.1363 | 0.1070 | 0.0305 |
| 1 | hot | 0.1252 | 0.1374 | 0.1076 | 0.0235 |
| 1 | roster | 0.1275 | 0.1382 | 0.1089 | 0.0239 |
| 2 | cold | 0.0923 | 0.0869 | 0.0996 | 0.0207 |
| 2 | flat | 0.0950 | 0.0880 | 0.1028 | 0.0305 |
| 2 | hot | 0.0926 | 0.0844 | 0.0970 | 0.0222 |
| 2 | roster | 0.0954 | 0.0857 | 0.0977 | 0.0222 |
| 3 | cold | 0.0651 | 0.0571 | 0.1024 | 0.0207 |
| 3 | flat | 0.0693 | 0.0574 | 0.1030 | 0.0303 |
| 3 | hot | 0.0670 | 0.0571 | 0.1001 | 0.0215 |
| 3 | roster | 0.0643 | 0.0563 | 0.1018 | 0.0207 |
| 4 | cold | 0.0496 | 0.0263 | 0.1045 | 0.0219 |
| 4 | flat | 0.0550 | 0.0290 | 0.0994 | 0.0307 |
| 4 | hot | 0.0494 | 0.0261 | 0.1040 | 0.0220 |
| 4 | roster | 0.0482 | 0.0254 | 0.1060 | 0.0223 |

## By season

| season | config | playoffs (Brier) | top6 (Brier) | conf_finals (Brier) | title (Brier) |
|---|---|---|---|---|---|
| 2021-22 | cold | 0.1399 | 0.1010 | 0.1146 | 0.0332 |
| 2022-23 | cold | 0.1429 | 0.1083 | 0.1084 | 0.0320 |
| 2023-24 | cold | 0.0832 | 0.1368 | 0.1023 | 0.0138 |
| 2024-25 | cold | 0.1011 | 0.1378 | 0.1132 | 0.0178 |
| 2021-22 | flat | 0.1489 | 0.1087 | 0.1034 | 0.0308 |
| 2022-23 | flat | 0.1395 | 0.1059 | 0.1113 | 0.0312 |
| 2023-24 | flat | 0.0941 | 0.1152 | 0.1032 | 0.0306 |
| 2024-25 | flat | 0.1061 | 0.1306 | 0.1052 | 0.0306 |
| 2021-22 | hot | 0.1283 | 0.0954 | 0.1097 | 0.0321 |
| 2022-23 | hot | 0.1328 | 0.1014 | 0.1054 | 0.0312 |
| 2023-24 | hot | 0.0849 | 0.1254 | 0.0989 | 0.0166 |
| 2024-25 | hot | 0.0995 | 0.1242 | 0.1089 | 0.0187 |
| 2021-22 | roster | 0.1314 | 0.1008 | 0.1155 | 0.0330 |
| 2022-23 | roster | 0.1275 | 0.0982 | 0.1052 | 0.0308 |
| 2023-24 | roster | 0.0803 | 0.1203 | 0.0969 | 0.0152 |
| 2024-25 | roster | 0.1003 | 0.1259 | 0.1107 | 0.0186 |
