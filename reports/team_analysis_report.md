# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries

Generated 2026-12-29T21:37:26+00:00 from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **20261227**.

## Method

- **Team strength:** 65% standings points percentage + 35% 5-on-5 xG share from MoneyPuck game logs.
- **Simulation:** 4,000 seeded Monte Carlo seasons of the remaining games; top 3 per division + 2 wild cards per conference qualify.
- **Injuries:** ESPN injury feed; IR/Out = unavailable for the current projection, Day-To-Day = 50% available. Adjusted player ROS points are in `current_season_projections`.
- **Load-bearing:** blends on-ice vs. off-ice 5-on-5 xG swing (0.18), actual 5-on-5 goal-difference swing (0.05), and team win% with vs. without the player (0.12 weight, shrunk by `eff_n/(eff_n+20)`). Weights were set conservatively from the historical comparison below so the noisier win/loss signal can lift subtle role players without overriding xG. With/without scenario odds use common random numbers. Physical/energy metrics (hits, blocks, penalties) are reported as context and were not included in the score.
- **Historical check (2021–2025):** split-half reliability of team win% with/without was 0.014 (n=2305); mean out-of-time Spearman correlations with next-season team underperformance when the player was out: xG swing -0.115, goal swing -0.059, win swing -0.026, energy -0.019. xG had the strongest/most consistent sign; win% swing and energy are noisy, so they are kept at reduced weight or as context rather than driving labels on their own.

## Playoff odds

| Team | Conf | Pts | GP | xG% | Playoff odds | Healthy odds | Injury impact | Top scorer | Load-bearing player |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| CAR | E | 61 | 38 | 0.596 | 100.0% | 100.0% | +0.0% | Sebastian Aho | Jackson Blake |
| EDM | W | 60 | 41 | 0.478 | 100.0% | 100.0% | +0.0% | Connor McDavid | Evan Bouchard |
| MIN | W | 57 | 41 | 0.544 | 100.0% | 99.7% | -0.3% | Kirill Kaprizov | Quinn Hughes |
| VGK | W | 51 | 40 | 0.524 | 99.5% | 99.1% | -0.4% | Jack Eichel | Shea Theodore |
| OTT | E | 51 | 39 | 0.539 | 98.9% | 98.0% | -0.8% | Tim Sttzle | Drake Batherson |
| COL | W | 49 | 37 | 0.551 | 98.2% | 98.2% | +0.0% | Nathan MacKinnon | Cale Makar |
| FLA | E | 51 | 39 | 0.500 | 97.7% | 97.2% | -0.5% | Matthew Tkachuk | Sam Bennett |
| NJD | E | 54 | 40 | 0.541 | 97.6% | 99.1% | +1.5% | Jack Hughes | Arseny Gritsyuk |
| NSH | W | 49 | 39 | 0.482 | 90.6% | 87.1% | -3.6% | Filip Forsberg | Adam Wilsby |
| MTL | E | 48 | 40 | 0.513 | 82.5% | 75.0% | -7.6% | Nick Suzuki | Lane Hutson |
| DAL | W | 47 | 37 | 0.518 | 80.8% | 91.7% | +10.9% | Jason Robertson | Miro Heiskanen |
| BUF | E | 45 | 39 | 0.505 | 74.4% | 57.7% | -16.7% | Tage Thompson | Zach Benson |
| WSH | E | 42 | 36 | 0.555 | 74.0% | 75.0% | +1.1% | Cole Hutson | Cole Hutson |
| TBL | E | 45 | 39 | 0.533 | 61.4% | 64.8% | +3.4% | Nikita Kucherov | Jake Guentzel |
| NYI | E | 45 | 39 | 0.481 | 57.4% | 54.1% | -3.2% | Matthew Schaefer | Matthew Schaefer |
| SJS | W | 45 | 42 | 0.471 | 53.1% | 41.9% | -11.2% | Macklin Celebrini | Macklin Celebrini |
| STL | W | 46 | 40 | 0.498 | 51.0% | 50.6% | -0.4% | Robert Thomas | Jimmy Snuggerud |
| UTA | W | 45 | 40 | 0.548 | 49.8% | 45.1% | -4.7% | Clayton Keller | John Marino |
| NYR | E | 43 | 39 | 0.499 | 38.5% | 37.8% | -0.7% | Adam Fox | Adam Fox |
| WPG | W | 45 | 41 | 0.484 | 24.8% | 23.5% | -1.2% | Kyle Connor | Dylan Samberg |
| LAK | W | 37 | 37 | 0.498 | 24.6% | 20.1% | -4.5% | Artemi Panarin | Artemi Panarin |
| ANA | W | 41 | 40 | 0.464 | 21.4% | 23.5% | +2.1% | Cutter Gauthier | Tristan Luneau |
| BOS | E | 43 | 39 | 0.505 | 8.9% | 34.9% | +25.9% | David Pastrnak | Hampus Lindholm |
| SEA | W | 37 | 36 | 0.438 | 6.0% | 18.5% | +12.4% | Matty Beniers | Jared McCann |
| CBJ | E | 38 | 38 | 0.479 | 5.2% | 4.9% | -0.3% | Zach Werenski | Zach Werenski |
| PHI | E | 37 | 40 | 0.471 | 1.9% | 0.8% | -1.2% | Matvei Michkov | Denver Barkey |
| DET | E | 35 | 39 | 0.495 | 1.4% | 0.5% | -0.9% | Lucas Raymond | Alex DeBrincat |
| PIT | E | 33 | 38 | 0.514 | 0.3% | 0.2% | -0.0% | Evgeni Malkin | Samuel Girard |
| CGY | W | 34 | 39 | 0.456 | 0.1% | 1.0% | +0.9% | Joel Farabee | Zayne Parekh |
| TOR | E | 31 | 40 | 0.477 | 0.0% | 0.0% | +0.0% | Auston Matthews | Auston Matthews |
| CHI | W | 30 | 37 | 0.444 | 0.0% | 0.0% | +0.0% | Connor Bedard | Ian Cole |
| VAN | W | 18 | 41 | 0.407 | 0.0% | 0.0% | +0.0% | Brock Boeser | Kirill Kudryavtsev |

## Top load-bearing skaters

| Player | Team | GP | Missed | TOI/GP | xG swing/game | Win swing | Goal swing | Est. pts swing | Playoff odds delta | Driver | Label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Evan Bouchard | EDM | 40 | 0 | 19.6 | +0.26 | +0.000 | +0.83 | +7.2 | +0.0% | On-ice xG | Load-bearing |
| Connor McDavid | EDM | 40 | 0 | 16.8 | +0.29 | +0.000 | +0.60 | +6.7 | +0.0% | On-ice xG | Load-bearing |
| Leon Draisaitl | EDM | 40 | 0 | 16.4 | +0.26 | +0.000 | +0.46 | +5.7 | +0.0% | On-ice xG | Load-bearing |
| Zach Benson | BUF | 36 | 2 | 14.9 | +0.18 | +0.028 | +0.49 | +5.2 | +28.7% | On-ice xG | Load-bearing |
| Vasily Podkolzin | EDM | 40 | 0 | 15.3 | +0.23 | +0.000 | +0.42 | +5.1 | +0.0% | On-ice xG | Load-bearing |
| Kirill Kudryavtsev | VAN | 11 | 0 | 16.3 | +0.20 | +0.000 | +0.38 | +4.6 | +0.0% | On-ice xG | Load-bearing |
| Adam Fox | NYR | 38 | 1 | 16.9 | +0.21 | +0.024 | +0.20 | +4.5 | +21.2% | On-ice xG | Load-bearing |
| Auston Matthews | TOR | 40 | 0 | 16.1 | +0.19 | +0.000 | +0.34 | +4.4 | +0.0% | On-ice xG | Load-bearing |
| Tristan Luneau | ANA | 40 | 0 | 18.2 | +0.20 | +0.000 | +0.32 | +4.3 | +13.8% | On-ice xG | Load-bearing |
| Quinn Hughes | MIN | 34 | 6 | 23.1 | +0.22 | +0.030 | +0.19 | +4.3 | +0.4% | On-ice xG | Load-bearing |
| Macklin Celebrini | SJS | 39 | 2 | 16.5 | +0.20 | -0.004 | +0.36 | +4.2 | +22.9% | On-ice xG | Load-bearing |
| Hampus Lindholm | BOS | 31 | 0 | 16.9 | +0.22 | +0.000 | +0.16 | +4.2 | +16.0% | On-ice xG | Load-bearing |
| Mattias Ekholm | EDM | 38 | 2 | 17.6 | +0.12 | +0.042 | +0.45 | +4.0 | +0.0% | Goal differential | Load-bearing |
| Lane Hutson | MTL | 40 | 0 | 20.8 | +0.25 | +0.000 | +0.03 | +3.8 | +17.4% | On-ice xG | Load-bearing |
| Artemi Panarin | LAK | 32 | 4 | 15.6 | +0.21 | +0.009 | +0.08 | +3.8 | +12.5% | On-ice xG | Load-bearing |
| Brandt Clarke | LAK | 36 | 0 | 16.7 | +0.20 | +0.000 | +0.11 | +3.7 | +12.3% | On-ice xG | Load-bearing |
| Jake Guentzel | TBL | 38 | 0 | 14.8 | +0.14 | +0.000 | +0.35 | +3.6 | +18.4% | On-ice xG | Load-bearing |
| Adrian Kempe | LAK | 35 | 1 | 15.0 | +0.16 | +0.021 | +0.15 | +3.5 | +11.8% | On-ice xG | Load-bearing |
| Cole Hutson | WSH | 35 | 0 | 16.4 | +0.14 | +0.000 | +0.25 | +3.5 | +17.5% | On-ice xG | Load-bearing |
| Dylan Samberg | WPG | 40 | 0 | 19.1 | +0.16 | +0.000 | +0.26 | +3.5 | +13.2% | On-ice xG | Load-bearing |
| Brandon Hagel | TBL | 23 | 15 | 13.9 | +0.20 | +0.006 | +0.08 | +3.4 | +19.4% | On-ice xG | Load-bearing |
| Miro Heiskanen | DAL | 32 | 5 | 17.8 | +0.21 | -0.022 | +0.04 | +3.4 | +15.1% | On-ice xG | Load-bearing |
| Cale Makar | COL | 33 | 4 | 17.5 | +0.25 | -0.029 | -0.09 | +3.4 | +3.4% | On-ice xG | Load-bearing |
| Alex DeBrincat | DET | 38 | 0 | 15.2 | +0.15 | +0.000 | +0.25 | +3.3 | +1.1% | On-ice xG | Load-bearing |
| Zach Werenski | CBJ | 38 | 0 | 21.4 | +0.08 | +0.000 | +0.48 | +3.3 | +3.8% | Goal differential | Load-bearing |

## Current injuries / IR

108 listed injuries, 84 on IR.

