# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries

Generated 2026-12-24T16:58:05+00:00 from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **20261222**.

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
| EDM | W | 58 | 39 | 0.476 | 100.0% | 100.0% | +0.0% | Connor McDavid | Evan Bouchard |
| MIN | W | 55 | 39 | 0.548 | 100.0% | 99.8% | -0.1% | Kirill Kaprizov | Quinn Hughes |
| VGK | W | 49 | 38 | 0.525 | 100.0% | 99.7% | -0.2% | Jack Eichel | Tomas Hertl |
| NJD | E | 54 | 38 | 0.539 | 99.7% | 99.9% | +0.2% | Jack Hughes | Arseny Gritsyuk |
| OTT | E | 51 | 38 | 0.537 | 99.6% | 99.4% | -0.2% | Tim Sttzle | Tim Sttzle |
| COL | W | 49 | 36 | 0.549 | 99.2% | 99.1% | -0.1% | Nathan MacKinnon | Devon Toews |
| FLA | E | 47 | 37 | 0.495 | 93.7% | 93.9% | +0.2% | Matthew Tkachuk | Aaron Ekblad |
| TBL | E | 45 | 37 | 0.538 | 90.2% | 86.8% | -3.5% | Nikita Kucherov | Jake Guentzel |
| DAL | W | 46 | 36 | 0.517 | 83.4% | 90.6% | +7.3% | Jason Robertson | Miro Heiskanen |
| MTL | E | 44 | 38 | 0.519 | 78.2% | 66.0% | -12.2% | Nick Suzuki | Lane Hutson |
| NSH | W | 46 | 37 | 0.481 | 77.4% | 78.1% | +0.8% | Filip Forsberg | Adam Wilsby |
| WSH | E | 38 | 34 | 0.558 | 65.4% | 60.4% | -5.0% | Cole Hutson | Cole Hutson |
| BUF | E | 43 | 37 | 0.505 | 63.8% | 64.2% | +0.4% | Tage Thompson | Zach Benson |
| NYI | E | 43 | 37 | 0.484 | 61.2% | 61.4% | +0.2% | Matthew Schaefer | Matthew Schaefer |
| STL | W | 46 | 39 | 0.496 | 57.3% | 58.0% | +0.6% | Robert Thomas | Jimmy Snuggerud |
| UTA | W | 45 | 39 | 0.547 | 57.1% | 53.3% | -3.8% | Clayton Keller | John Marino |
| SJS | W | 41 | 40 | 0.470 | 37.2% | 34.7% | -2.5% | Macklin Celebrini | Macklin Celebrini |
| ANA | W | 39 | 39 | 0.466 | 31.1% | 25.8% | -5.4% | Cutter Gauthier | Tristan Luneau |
| NYR | E | 41 | 38 | 0.501 | 29.9% | 33.0% | +3.1% | Adam Fox | Adam Fox |
| WPG | W | 43 | 39 | 0.480 | 25.1% | 19.8% | -5.2% | Kyle Connor | Dylan Samberg |
| LAK | W | 33 | 35 | 0.500 | 17.7% | 12.5% | -5.2% | Artemi Panarin | Brandt Clarke |
| SEA | W | 37 | 36 | 0.438 | 14.5% | 27.7% | +13.2% | Matty Beniers | Jared McCann |
| CBJ | E | 37 | 36 | 0.478 | 9.2% | 10.4% | +1.3% | Zach Werenski | Zach Werenski |
| PHI | E | 37 | 39 | 0.472 | 4.0% | 2.0% | -1.9% | Matvei Michkov | Denver Barkey |
| BOS | E | 39 | 37 | 0.507 | 3.7% | 21.3% | +17.6% | David Pastrnak | Hampus Lindholm |
| DET | E | 33 | 37 | 0.495 | 0.9% | 0.6% | -0.3% | Lucas Raymond | Alex DeBrincat |
| PIT | E | 33 | 37 | 0.517 | 0.6% | 0.7% | +0.1% | Evgeni Malkin | Rutger McGroarty |
| CGY | W | 32 | 38 | 0.453 | 0.1% | 0.9% | +0.8% | Joel Farabee | Zayne Parekh |
| TOR | E | 30 | 39 | 0.473 | 0.0% | 0.0% | -0.0% | Auston Matthews | Auston Matthews |
| CHI | W | 28 | 36 | 0.441 | 0.0% | 0.0% | +0.0% | Connor Bedard | Ian Cole |
| VAN | W | 18 | 39 | 0.408 | 0.0% | 0.0% | +0.0% | Brock Boeser | Kirill Kudryavtsev |

## Top load-bearing skaters

| Player | Team | GP | Missed | TOI/GP | xG swing/game | Win swing | Goal swing | Est. pts swing | Playoff odds delta | Driver | Label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Evan Bouchard | EDM | 39 | 0 | 19.6 | +0.25 | +0.000 | +0.77 | +7.2 | +0.0% | On-ice xG | Load-bearing |
| Connor McDavid | EDM | 39 | 0 | 16.7 | +0.28 | +0.000 | +0.58 | +6.8 | +0.0% | On-ice xG | Load-bearing |
| Leon Draisaitl | EDM | 39 | 0 | 16.3 | +0.25 | +0.000 | +0.44 | +5.8 | +0.0% | On-ice xG | Load-bearing |
| Vasily Podkolzin | EDM | 39 | 0 | 15.2 | +0.23 | +0.000 | +0.39 | +5.2 | +0.0% | On-ice xG | Load-bearing |
| Kirill Kudryavtsev | VAN | 10 | 0 | 16.5 | +0.22 | +0.000 | +0.38 | +5.0 | +0.0% | On-ice xG | Load-bearing |
| Zach Benson | BUF | 35 | 2 | 14.9 | +0.17 | +0.026 | +0.43 | +5.0 | +27.3% | On-ice xG | Load-bearing |
| Zach Werenski | CBJ | 36 | 0 | 21.5 | +0.13 | +0.000 | +0.61 | +5.0 | +6.8% | Goal differential | Load-bearing |
| Damon Severson | CBJ | 34 | 0 | 19.5 | +0.13 | +0.000 | +0.58 | +4.8 | +6.8% | Goal differential | Load-bearing |
| Macklin Celebrini | SJS | 38 | 2 | 16.4 | +0.21 | -0.005 | +0.39 | +4.7 | +20.1% | On-ice xG | Load-bearing |
| Adam Fox | NYR | 37 | 1 | 16.8 | +0.22 | +0.024 | +0.23 | +4.7 | +18.7% | On-ice xG | Load-bearing |
| Hampus Lindholm | BOS | 31 | 0 | 16.9 | +0.22 | +0.000 | +0.22 | +4.5 | +8.1% | On-ice xG | Load-bearing |
| Auston Matthews | TOR | 39 | 0 | 16.0 | +0.19 | +0.000 | +0.34 | +4.4 | +0.0% | On-ice xG | Load-bearing |
| Tristan Luneau | ANA | 39 | 0 | 18.2 | +0.19 | +0.000 | +0.29 | +4.2 | +16.7% | On-ice xG | Load-bearing |
| Brandt Clarke | LAK | 35 | 0 | 16.7 | +0.21 | +0.000 | +0.12 | +4.2 | +10.8% | On-ice xG | Load-bearing |
| Quinn Hughes | MIN | 33 | 6 | 23.0 | +0.21 | +0.034 | +0.15 | +4.2 | +0.5% | On-ice xG | Load-bearing |
| Lane Hutson | MTL | 38 | 0 | 20.6 | +0.25 | +0.000 | +0.01 | +4.0 | +19.7% | On-ice xG | Load-bearing |
| Artemi Panarin | LAK | 31 | 4 | 15.6 | +0.21 | +0.007 | +0.09 | +4.0 | +10.3% | On-ice xG | Load-bearing |
| Mattias Ekholm | EDM | 37 | 2 | 17.5 | +0.11 | +0.042 | +0.42 | +4.0 | +0.0% | Goal differential | Load-bearing |
| Cole Hutson | WSH | 34 | 0 | 16.5 | +0.15 | +0.000 | +0.26 | +3.9 | +21.0% | On-ice xG | Load-bearing |
| Adrian Kempe | LAK | 34 | 1 | 15.0 | +0.17 | +0.020 | +0.16 | +3.8 | +10.1% | On-ice xG | Load-bearing |
| Dylan Samberg | WPG | 39 | 0 | 19.1 | +0.18 | +0.000 | +0.23 | +3.8 | +14.2% | On-ice xG | Load-bearing |
| Jake Guentzel | TBL | 37 | 0 | 15.0 | +0.14 | +0.000 | +0.35 | +3.8 | +12.6% | On-ice xG | Load-bearing |
| Devon Toews | COL | 36 | 0 | 17.9 | +0.17 | +0.000 | +0.20 | +3.8 | +2.5% | On-ice xG | Load-bearing |
| Brandon Hagel | TBL | 22 | 3 | 14.3 | +0.21 | -0.006 | +0.07 | +3.7 | +6.4% | On-ice xG | Load-bearing |
| John Marino | UTA | 16 | 23 | 18.1 | +0.08 | +0.061 | +0.40 | +3.6 | +20.1% | Goal differential | Load-bearing |

## Current injuries / IR

114 listed injuries, 83 on IR.

