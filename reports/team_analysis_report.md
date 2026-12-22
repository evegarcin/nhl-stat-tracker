# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries

Generated 2026-12-22T20:41:39+00:00 from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **20261221**.

## Method

- **Team strength:** 65% standings points percentage + 35% 5-on-5 xG share from MoneyPuck game logs.
- **Simulation:** 4,000 seeded Monte Carlo seasons of the remaining games; top 3 per division + 2 wild cards per conference qualify.
- **Injuries:** ESPN injury feed; IR/Out = unavailable for the current projection, Day-To-Day = 50% available. Adjusted player ROS points are in `current_season_projections`.
- **Load-bearing:** blends on-ice vs. off-ice 5-on-5 xG swing (0.18), actual 5-on-5 goal-difference swing (0.05), and team win% with vs. without the player (0.12 weight, shrunk by `eff_n/(eff_n+20)`). Weights were set conservatively from the historical comparison below so the noisier win/loss signal can lift subtle role players without overriding xG. With/without scenario odds use common random numbers. Physical/energy metrics (hits, blocks, penalties) are reported as context and were not included in the score.
- **Historical check (2021–2025):** split-half reliability of team win% with/without was 0.014 (n=2305); mean out-of-time Spearman correlations with next-season team underperformance when the player was out: xG swing -0.115, goal swing -0.059, win swing -0.026, energy -0.019. xG had the strongest/most consistent sign; win% swing and energy are noisy, so they are kept at reduced weight or as context rather than driving labels on their own.

## Playoff odds

| Team | Conf | Pts | GP | xG% | Playoff odds | Healthy odds | Injury impact | Top scorer | Load-bearing player |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| CAR | E | 57 | 36 | 0.596 | 100.0% | 100.0% | +0.0% | Sebastian Aho | Jackson Blake |
| MIN | W | 55 | 38 | 0.545 | 100.0% | 100.0% | -0.0% | Kirill Kaprizov | Quinn Hughes |
| EDM | W | 58 | 39 | 0.476 | 100.0% | 100.0% | +0.0% | Connor McDavid | Evan Bouchard |
| VGK | W | 49 | 37 | 0.526 | 100.0% | 99.9% | -0.1% | Jack Eichel | Tomas Hertl |
| NJD | E | 54 | 37 | 0.539 | 99.9% | 100.0% | +0.1% | Jack Hughes | Arseny Gritsyuk |
| OTT | E | 51 | 38 | 0.537 | 99.7% | 99.4% | -0.3% | Tim Sttzle | Tim Sttzle |
| COL | W | 49 | 36 | 0.547 | 99.1% | 99.0% | -0.1% | Nathan MacKinnon | Cale Makar |
| FLA | E | 47 | 37 | 0.496 | 95.4% | 94.7% | -0.7% | Matthew Tkachuk | Aaron Ekblad |
| TBL | E | 44 | 36 | 0.540 | 94.1% | 89.6% | -4.5% | Nikita Kucherov | Nikita Kucherov |
| NSH | W | 45 | 36 | 0.487 | 84.7% | 84.8% | +0.1% | Filip Forsberg | Adam Wilsby |
| MTL | E | 43 | 37 | 0.517 | 83.5% | 70.2% | -13.4% | Nick Suzuki | Lane Hutson |
| DAL | W | 44 | 35 | 0.510 | 80.6% | 87.4% | +6.8% | Jason Robertson | Mikko Rantanen |
| WSH | E | 38 | 34 | 0.558 | 69.4% | 63.0% | -6.3% | Cole Hutson | Cole Hutson |
| UTA | W | 45 | 39 | 0.547 | 63.1% | 58.6% | -4.6% | Clayton Keller | John Marino |
| NYI | E | 41 | 36 | 0.486 | 55.8% | 54.2% | -1.5% | Matthew Schaefer | Mathew Barzal |
| BUF | E | 41 | 36 | 0.506 | 54.4% | 57.1% | +2.7% | Tage Thompson | Zach Benson |
| STL | W | 44 | 38 | 0.494 | 53.2% | 52.9% | -0.2% | Robert Thomas | Jimmy Snuggerud |
| SEA | W | 37 | 35 | 0.439 | 32.6% | 46.0% | +13.4% | Matty Beniers | Berkly Catton |
| SJS | W | 39 | 39 | 0.470 | 28.5% | 24.3% | -4.2% | Macklin Celebrini | Macklin Celebrini |
| NYR | E | 39 | 37 | 0.503 | 27.3% | 27.5% | +0.2% | Adam Fox | Adam Fox |
| ANA | W | 37 | 38 | 0.464 | 23.6% | 19.1% | -4.6% | Cutter Gauthier | Tristan Luneau |
| WPG | W | 41 | 38 | 0.473 | 18.8% | 16.2% | -2.6% | Kyle Connor | Josh Morrissey |
| LAK | W | 31 | 34 | 0.506 | 15.6% | 9.5% | -6.1% | Artemi Panarin | Brandt Clarke |
| BOS | E | 39 | 36 | 0.505 | 7.8% | 33.7% | +25.9% | David Pastrnak | Hampus Lindholm |
| CBJ | E | 35 | 35 | 0.478 | 6.5% | 6.7% | +0.2% | Zach Werenski | Damon Severson |
| PHI | E | 37 | 39 | 0.472 | 4.2% | 1.8% | -2.5% | Matvei Michkov | Denver Barkey |
| PIT | E | 33 | 36 | 0.518 | 1.4% | 1.8% | +0.4% | Evgeni Malkin | Rutger McGroarty |
| DET | E | 31 | 36 | 0.490 | 0.8% | 0.4% | -0.4% | Lucas Raymond | Alex DeBrincat |
| CGY | W | 32 | 37 | 0.457 | 0.2% | 2.4% | +2.2% | Joel Farabee | Zayne Parekh |
| TOR | E | 30 | 38 | 0.477 | 0.1% | 0.1% | -0.0% | Auston Matthews | Auston Matthews |
| CHI | W | 28 | 36 | 0.441 | 0.0% | 0.0% | +0.0% | Connor Bedard | Ian Cole |
| VAN | W | 18 | 39 | 0.408 | 0.0% | 0.0% | +0.0% | Brock Boeser | Kirill Kudryavtsev |

## Top load-bearing skaters

| Player | Team | GP | Missed | TOI/GP | xG swing/game | Win swing | Goal swing | Est. pts swing | Playoff odds delta | Driver | Label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Evan Bouchard | EDM | 39 | 0 | 19.6 | +0.25 | +0.000 | +0.77 | +7.2 | +0.0% | On-ice xG | Load-bearing |
| Connor McDavid | EDM | 39 | 0 | 16.7 | +0.28 | +0.000 | +0.58 | +6.8 | +0.0% | On-ice xG | Load-bearing |
| Leon Draisaitl | EDM | 39 | 0 | 16.3 | +0.25 | +0.000 | +0.44 | +5.8 | +0.0% | On-ice xG | Load-bearing |
| Zach Benson | BUF | 34 | 2 | 14.9 | +0.19 | +0.025 | +0.44 | +5.4 | +29.8% | On-ice xG | Load-bearing |
| Quinn Hughes | MIN | 32 | 6 | 23.1 | +0.24 | +0.038 | +0.23 | +5.2 | +0.3% | On-ice xG | Load-bearing |
| Vasily Podkolzin | EDM | 39 | 0 | 15.2 | +0.23 | +0.000 | +0.39 | +5.2 | +0.0% | On-ice xG | Load-bearing |
| Kirill Kudryavtsev | VAN | 10 | 0 | 16.5 | +0.22 | +0.000 | +0.38 | +5.0 | +0.0% | On-ice xG | Load-bearing |
| Macklin Celebrini | SJS | 37 | 2 | 16.4 | +0.21 | -0.006 | +0.40 | +5.0 | +18.2% | On-ice xG | Load-bearing |
| Adam Fox | NYR | 36 | 1 | 16.8 | +0.22 | +0.023 | +0.18 | +4.6 | +17.3% | On-ice xG | Load-bearing |
| Damon Severson | CBJ | 33 | 0 | 19.4 | +0.11 | +0.000 | +0.58 | +4.6 | +5.0% | Goal differential | Load-bearing |
| Zach Werenski | CBJ | 35 | 0 | 21.5 | +0.11 | +0.000 | +0.57 | +4.6 | +5.0% | Goal differential | Load-bearing |
| Hampus Lindholm | BOS | 31 | 0 | 16.9 | +0.22 | +0.000 | +0.19 | +4.5 | +14.7% | On-ice xG | Load-bearing |
| Tristan Luneau | ANA | 38 | 0 | 18.2 | +0.20 | +0.000 | +0.29 | +4.4 | +14.5% | On-ice xG | Load-bearing |
| Auston Matthews | TOR | 38 | 0 | 16.0 | +0.18 | +0.000 | +0.32 | +4.2 | +0.1% | On-ice xG | Load-bearing |
| Mattias Ekholm | EDM | 37 | 2 | 17.5 | +0.11 | +0.042 | +0.42 | +4.0 | +0.0% | Goal differential | Load-bearing |
| Cole Hutson | WSH | 34 | 0 | 16.5 | +0.15 | +0.000 | +0.26 | +3.9 | +20.5% | On-ice xG | Load-bearing |
| Brandt Clarke | LAK | 34 | 0 | 16.7 | +0.20 | +0.000 | +0.10 | +3.9 | +8.9% | On-ice xG | Load-bearing |
| Artemi Panarin | LAK | 30 | 4 | 15.7 | +0.21 | +0.004 | +0.03 | +3.8 | +8.8% | On-ice xG | Load-bearing |
| Mikko Rantanen | DAL | 34 | 0 | 15.2 | +0.14 | +0.000 | +0.29 | +3.8 | +11.4% | On-ice xG | Load-bearing |
| Lane Hutson | MTL | 37 | 0 | 20.5 | +0.24 | +0.000 | -0.01 | +3.8 | +16.9% | On-ice xG | Load-bearing |
| Nikita Kucherov | TBL | 29 | 7 | 15.3 | +0.15 | +0.046 | +0.19 | +3.8 | +9.2% | On-ice xG | Load-bearing |
| Adrian Kempe | LAK | 33 | 1 | 15.1 | +0.17 | +0.019 | +0.11 | +3.7 | +8.6% | On-ice xG | Load-bearing |
| John Marino | UTA | 16 | 23 | 18.1 | +0.08 | +0.061 | +0.40 | +3.6 | +20.1% | Goal differential | Load-bearing |
| Brandon Hagel | TBL | 22 | 3 | 14.3 | +0.20 | -0.006 | +0.07 | +3.6 | +3.7% | On-ice xG | Load-bearing |
| Jake Guentzel | TBL | 36 | 0 | 15.0 | +0.12 | +0.000 | +0.35 | +3.6 | +8.9% | On-ice xG | Load-bearing |

## Current injuries / IR

108 listed injuries, 84 on IR.

