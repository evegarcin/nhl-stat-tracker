# Playoff Predictor — Historical Performers and Title Odds

Generated 2026-12-29T21:37:30+00:00 from NHL.com playoff brackets and club playoff stats.

## Method

- **Historical data:** NHL official playoff brackets and team playoff skater/goalie stats across cached seasons.
- **Playoff performers:** each player's playoff production is compared with their regular-season production in the same season (skater points/GP; goalie save%). Career clutch scores are shrunk for playoff games played.
- **Series model:** out-of-time validated logistic regression of historical series winners using regular-season team strength and prior playoff performer features. The selected specification is reported below.
- **Title odds:** simulated remaining season with the same team-strength model as Team analysis, then a seeded best-of-7 bracket using the series model.


## Playoff picture changes

Movement window: last 7 days (complete=True); baseline snapshot: 2026-12-22T21:15:00+00:00.

- **Projected field in:** DAL
- **Projected field out:** UTA
- **Bracket changes:** OTT/MTL → OTT/TBL; FLA/TBL → FLA/MTL; MIN/UTA → MIN/DAL; OTT/TBL → TBL/FLA; MIN/COL → DAL/COL; CAR/TBL → CAR/FLA
- **Playoff odds moves:** TBL -32.0 pp; SEA -28.2 pp; SJS +25.1 pp; BUF +19.8 pp; UTA -13.6 pp
- **Finals/title odds moves:** TBL finals -6.7 pp; DAL finals +3.5 pp; VGK finals -3.0 pp; FLA finals +2.9 pp

## Series model validation

Selected: **xg_plus_experience** with features `reg_xg_pct_diff, prior_playoff_gp_diff`.

| Candidate | Holdout n | AUC | Brier | Log loss |
| --- | ---: | ---: | ---: | ---: |
| xg_only | 45 | 0.847165991902834 | 0.2341 | 0.6609 |
| xg_plus_experience | 45 | 0.8279352226720649 | 0.2176 | 0.6276 |
| xg_experience_clutch | 45 | 0.8279352226720649 | 0.2163 | 0.6246 |
| xg_plus_goal_diff | 45 | 0.7995951417004048 | 0.2332 | 0.6590 |
| xg_goal_experience | 45 | 0.8259109311740891 | 0.2175 | 0.6273 |
| full | 45 | 0.7489878542510122 | 0.2162 | 0.6243 |

## Current title odds

| Team | Conf | Playoff odds | Conf title | Finals | Title | Prior playoff GP | Clutch | Goalie delta |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAR | E | 100.0% | 41.8% | 41.8% | 31.4% | 38.1 | -0.033 | -0.0141 |
| COL | W | 98.4% | 30.3% | 30.3% | 16.3% | 23.0 | -0.060 | -0.0088 |
| VGK | W | 99.6% | 20.3% | 20.3% | 9.0% | 28.8 | -0.103 | +0.0123 |
| MIN | W | 99.9% | 16.4% | 16.4% | 7.1% | 13.2 | +0.025 | -0.0030 |
| DAL | W | 79.8% | 15.2% | 15.2% | 7.1% | 31.4 | -0.089 | +0.0022 |
| FLA | E | 97.4% | 12.1% | 12.1% | 5.6% | 34.4 | -0.017 | +0.0036 |
| WSH | E | 74.1% | 9.5% | 9.5% | 4.4% | 8.4 | -0.058 | +0.0053 |
| OTT | E | 99.0% | 11.3% | 11.3% | 4.2% | 9.6 | -0.106 | -0.0010 |
| NJD | E | 97.4% | 8.7% | 8.7% | 3.2% | 7.9 | -0.029 | -0.0358 |
| MTL | E | 83.8% | 7.0% | 7.0% | 2.6% | 20.3 | -0.087 | -0.0371 |
| EDM | W | 100.0% | 7.4% | 7.4% | 2.4% | 35.5 | +0.018 | +0.0000 |
| TBL | E | 62.2% | 5.8% | 5.8% | 2.1% | 15.5 | -0.155 | -0.0133 |
| UTA | W | 48.5% | 4.6% | 4.6% | 2.0% | 7.2 | -0.003 | -0.0043 |
| NSH | W | 91.2% | 1.9% | 1.9% | 0.6% | 7.8 | -0.065 | -0.0023 |
| BUF | E | 73.6% | 1.7% | 1.7% | 0.5% | 10.9 | +0.006 | -0.0123 |
| NYR | E | 38.6% | 0.8% | 0.8% | 0.3% | 12.5 | -0.068 | +0.0000 |
| LAK | W | 24.3% | 0.7% | 0.7% | 0.3% | 14.9 | -0.042 | -0.0121 |
| STL | W | 51.6% | 1.4% | 1.4% | 0.3% | 8.8 | +0.030 | +0.0000 |
| WPG | W | 25.8% | 0.7% | 0.7% | 0.2% | 12.5 | -0.027 | -0.0019 |
| SJS | W | 53.5% | 0.8% | 0.8% | 0.1% | 8.0 | -0.034 | +0.0000 |
| NYI | E | 54.9% | 0.7% | 0.7% | 0.1% | 4.2 | -0.027 | -0.0111 |
| BOS | E | 10.4% | 0.2% | 0.2% | 0.1% | 12.7 | -0.124 | +0.0084 |
| CBJ | E | 5.1% | 0.2% | 0.2% | 0.0% | 6.4 | -0.042 | -0.0120 |
| SEA | W | 6.1% | 0.1% | 0.1% | 0.0% | 4.8 | -0.042 | +0.0000 |
| PHI | E | 2.1% | 0.0% | 0.0% | 0.0% | 8.8 | -0.104 | -0.0026 |
| PIT | E | 0.2% | 0.0% | 0.0% | 0.0% | 7.0 | -0.098 | +0.0113 |
| ANA | W | 21.2% | 0.2% | 0.2% | 0.0% | 10.2 | -0.012 | -0.0101 |
| DET | E | 1.2% | 0.0% | 0.0% | 0.0% | 4.6 | -0.017 | +0.0000 |
| TOR | E | 0.0% | 0.0% | 0.0% | 0.0% | 14.8 | -0.108 | -0.0002 |
| CGY | W | 0.1% | 0.0% | 0.0% | 0.0% | 1.5 | +0.004 | +0.0000 |
| CHI | W | 0.0% | 0.0% | 0.0% | 0.0% | 3.0 | -0.005 | +0.0000 |
| VAN | W | 0.0% | 0.0% | 0.0% | 0.0% | 6.1 | -0.045 | +0.0000 |

## Recent champions

| Season | Champion |
| --- | --- |
| 2025-26 | Carolina Hurricanes |
| 2024-25 | Florida Panthers |
| 2023-24 | Florida Panthers |
| 2022-23 | Vegas Golden Knights |
| 2021-22 | Colorado Avalanche |
| 2020-21 | Tampa Bay Lightning |
| 2019-20 | Tampa Bay Lightning |
| 2018-19 | St. Louis Blues |
| 2017-18 | Washington Capitals |
| 2016-17 | Pittsburgh Penguins |

## Top historical playoff performers (skaters, min 10 playoff GP)

| Player | Last team | Playoff GP | Goals | Assists | Points | Playoff PPG | Regular PPG | Delta | Clutch |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Clarke MacArthur | OTT | 19 | 3 | 6 | 9 | 0.474 | 0.000 | +0.474 | +0.231 |
| Evan Bouchard | EDM | 81 | 21 | 67 | 88 | 1.086 | 0.802 | +0.285 | +0.228 |
| Sam Bennett | FLA | 96 | 37 | 37 | 74 | 0.771 | 0.514 | +0.257 | +0.213 |
| Cam Fowler | STL | 20 | 4 | 15 | 19 | 0.950 | 0.534 | +0.416 | +0.208 |
| Dustin Byfuglien | WPG | 23 | 7 | 17 | 24 | 1.043 | 0.675 | +0.368 | +0.197 |
| Bobby Ryan | OTT | 19 | 6 | 9 | 15 | 0.789 | 0.403 | +0.386 | +0.188 |
| Tyler Bertuzzi | TOR | 14 | 6 | 8 | 14 | 1.000 | 0.562 | +0.438 | +0.180 |
| Evan Rodrigues | FLA | 61 | 13 | 28 | 41 | 0.672 | 0.480 | +0.192 | +0.145 |
| Jackson Blake | CAR | 34 | 10 | 16 | 26 | 0.765 | 0.540 | +0.224 | +0.141 |
| Brett Howden | VGK | 65 | 23 | 10 | 33 | 0.508 | 0.338 | +0.169 | +0.130 |
| Anthony Beauvillier | WSH | 65 | 18 | 19 | 37 | 0.569 | 0.404 | +0.165 | +0.127 |
| Logan Couture | SJS | 36 | 20 | 15 | 35 | 0.972 | 0.788 | +0.185 | +0.119 |
| Ryan Johansen | NSH | 47 | 13 | 27 | 40 | 0.851 | 0.686 | +0.165 | +0.116 |
| Vasily Podkolzin | EDM | 30 | 6 | 10 | 16 | 0.533 | 0.344 | +0.189 | +0.113 |
| Adrian Kempe | LAK | 32 | 16 | 15 | 31 | 0.969 | 0.789 | +0.179 | +0.110 |
| Josh Bailey | NYI | 49 | 12 | 27 | 39 | 0.796 | 0.642 | +0.154 | +0.109 |
| Austin Watson | NSH | 45 | 10 | 9 | 19 | 0.422 | 0.272 | +0.151 | +0.104 |
| Mark Letestu | CBJ | 19 | 5 | 6 | 11 | 0.579 | 0.370 | +0.209 | +0.102 |
| Devon Toews | COL | 97 | 14 | 52 | 66 | 0.680 | 0.560 | +0.120 | +0.100 |
| Jakob Silfverberg | ANA | 21 | 10 | 6 | 16 | 0.762 | 0.570 | +0.192 | +0.098 |
| Carter Verhaeghe | FLA | 92 | 33 | 45 | 78 | 0.848 | 0.730 | +0.118 | +0.097 |
| Matt Calvert | COL | 26 | 5 | 8 | 13 | 0.500 | 0.338 | +0.162 | +0.091 |
| Dylan Coghlan | VGK | 13 | 1 | 2 | 3 | 0.231 | 0.000 | +0.231 | +0.091 |
| Brendan Smith | NJD | 32 | 1 | 8 | 9 | 0.281 | 0.137 | +0.144 | +0.088 |
| Connor Murphy | EDM | 15 | 2 | 5 | 7 | 0.467 | 0.261 | +0.206 | +0.088 |
