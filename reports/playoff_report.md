# Playoff Predictor — Historical Performers and Title Odds

Generated 2026-12-24T16:58:10+00:00 from NHL.com playoff brackets and club playoff stats.

## Method

- **Historical data:** NHL official playoff brackets and team playoff skater/goalie stats across cached seasons.
- **Playoff performers:** each player's playoff production is compared with their regular-season production in the same season (skater points/GP; goalie save%). Career clutch scores are shrunk for playoff games played.
- **Series model:** out-of-time validated logistic regression of historical series winners using regular-season team strength and prior playoff performer features. The selected specification is reported below.
- **Title odds:** simulated remaining season with the same team-strength model as Team analysis, then a seeded best-of-7 bracket using the series model.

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
| CAR | E | 100.0% | 42.4% | 42.4% | 31.8% | 38.1 | -0.033 | -0.0141 |
| COL | W | 99.1% | 30.7% | 30.7% | 15.4% | 23.0 | -0.060 | -0.0088 |
| VGK | W | 100.0% | 21.0% | 21.0% | 10.4% | 28.9 | -0.103 | -0.0069 |
| MIN | W | 100.0% | 16.4% | 16.4% | 7.1% | 13.2 | +0.026 | -0.0030 |
| DAL | W | 82.0% | 13.4% | 13.4% | 5.8% | 31.6 | -0.090 | +0.0022 |
| TBL | E | 91.1% | 11.3% | 11.3% | 4.8% | 15.5 | -0.155 | -0.0133 |
| WSH | E | 64.8% | 9.7% | 9.7% | 4.6% | 8.4 | -0.057 | +0.0053 |
| NJD | E | 99.5% | 9.1% | 9.1% | 3.7% | 7.9 | -0.029 | -0.0358 |
| OTT | E | 99.6% | 8.9% | 8.9% | 3.2% | 9.6 | -0.106 | -0.0010 |
| FLA | E | 94.2% | 8.3% | 8.3% | 3.0% | 34.3 | -0.017 | +0.0036 |
| EDM | W | 100.0% | 8.2% | 8.2% | 3.0% | 35.6 | +0.018 | +0.0000 |
| MTL | E | 77.5% | 6.5% | 6.5% | 2.8% | 20.2 | -0.088 | -0.0371 |
| UTA | W | 55.6% | 4.8% | 4.8% | 1.9% | 7.2 | -0.004 | -0.0043 |
| STL | W | 60.1% | 1.7% | 1.7% | 0.5% | 8.8 | +0.030 | +0.0000 |
| BUF | E | 63.6% | 1.8% | 1.8% | 0.4% | 10.9 | +0.006 | -0.0123 |
| NSH | W | 77.5% | 1.4% | 1.4% | 0.4% | 7.8 | -0.065 | -0.0023 |
| NYI | E | 61.7% | 0.8% | 0.8% | 0.3% | 4.2 | -0.028 | -0.0111 |
| ANA | W | 31.9% | 0.5% | 0.5% | 0.2% | 10.3 | -0.012 | -0.0101 |
| WPG | W | 25.3% | 0.5% | 0.5% | 0.2% | 12.5 | -0.027 | -0.0019 |
| NYR | E | 29.7% | 0.8% | 0.8% | 0.1% | 11.7 | -0.063 | +0.0000 |
| SJS | W | 35.2% | 0.5% | 0.5% | 0.1% | 8.0 | -0.034 | +0.0000 |
| LAK | W | 16.7% | 0.6% | 0.6% | 0.1% | 14.9 | -0.042 | -0.0121 |
| CBJ | E | 9.4% | 0.2% | 0.2% | 0.0% | 6.4 | -0.042 | -0.0120 |
| SEA | W | 16.5% | 0.1% | 0.1% | 0.0% | 4.8 | -0.042 | +0.0000 |
| DET | E | 0.8% | 0.0% | 0.0% | 0.0% | 4.6 | -0.017 | +0.0000 |
| BOS | E | 3.4% | 0.1% | 0.1% | 0.0% | 12.9 | -0.125 | +0.0084 |
| PHI | E | 4.2% | 0.0% | 0.0% | 0.0% | 8.8 | -0.104 | -0.0026 |
| PIT | E | 0.5% | 0.0% | 0.0% | 0.0% | 7.0 | -0.099 | +0.0113 |
| TOR | E | 0.0% | 0.0% | 0.0% | 0.0% | 14.8 | -0.109 | -0.0002 |
| CGY | W | 0.2% | 0.0% | 0.0% | 0.0% | 1.5 | +0.004 | +0.0000 |
| CHI | W | 0.0% | 0.0% | 0.0% | 0.0% | 3.1 | -0.005 | +0.0000 |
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
