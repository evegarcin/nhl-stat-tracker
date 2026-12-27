# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries

Generated 2026-12-27T23:44:43+00:00 from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **20261226**.

## Method

- **Team strength:** 65% standings points percentage + 35% 5-on-5 xG share from MoneyPuck game logs.
- **Simulation:** 4,000 seeded Monte Carlo seasons of the remaining games; top 3 per division + 2 wild cards per conference qualify.
- **Injuries:** ESPN injury feed; IR/Out = unavailable for the current projection, Day-To-Day = 50% available. Adjusted player ROS points are in `current_season_projections`.
- **Load-bearing:** blends on-ice vs. off-ice 5-on-5 xG swing (0.18), actual 5-on-5 goal-difference swing (0.05), and team win% with vs. without the player (0.12 weight, shrunk by `eff_n/(eff_n+20)`). Weights were set conservatively from the historical comparison below so the noisier win/loss signal can lift subtle role players without overriding xG. With/without scenario odds use common random numbers. Physical/energy metrics (hits, blocks, penalties) are reported as context and were not included in the score.
- **Historical check (2021–2025):** split-half reliability of team win% with/without was 0.014 (n=2305); mean out-of-time Spearman correlations with next-season team underperformance when the player was out: xG swing -0.115, goal swing -0.059, win swing -0.026, energy -0.019. xG had the strongest/most consistent sign; win% swing and energy are noisy, so they are kept at reduced weight or as context rather than driving labels on their own.

## Playoff odds

| Team | Conf | Pts | GP | xG% | Playoff odds | Healthy odds | Injury impact | Top scorer | Load-bearing player |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| CAR | E | 59 | 37 | 0.596 | 100.0% | 100.0% | +0.0% | Sebastian Aho | Jackson Blake |
| EDM | W | 58 | 39 | 0.476 | 100.0% | 100.0% | -0.0% | Connor McDavid | Evan Bouchard |
| MIN | W | 55 | 40 | 0.544 | 99.9% | 99.4% | -0.4% | Kirill Kaprizov | Quinn Hughes |
| VGK | W | 50 | 39 | 0.524 | 99.7% | 99.2% | -0.5% | Jack Eichel | Shea Theodore |
| OTT | E | 51 | 38 | 0.537 | 99.5% | 99.5% | -0.0% | Tim Sttzle | Tim Sttzle |
| NJD | E | 54 | 39 | 0.539 | 99.5% | 99.8% | +0.4% | Jack Hughes | Jack Hughes |
| COL | W | 49 | 36 | 0.549 | 99.1% | 98.8% | -0.3% | Nathan MacKinnon | Devon Toews |
| FLA | E | 49 | 38 | 0.500 | 94.5% | 95.5% | +0.9% | Matthew Tkachuk | Sam Bennett |
| TBL | E | 45 | 38 | 0.533 | 92.5% | 79.2% | -13.3% | Nikita Kucherov | Jake Guentzel |
| NSH | W | 48 | 38 | 0.482 | 88.2% | 85.7% | -2.5% | Filip Forsberg | Adam Wilsby |
| BUF | E | 45 | 38 | 0.505 | 79.7% | 72.8% | -6.9% | Tage Thompson | Zach Benson |
| WSH | E | 40 | 35 | 0.555 | 77.9% | 70.3% | -7.5% | Cole Hutson | Cole Hutson |
| DAL | W | 46 | 36 | 0.517 | 77.5% | 90.5% | +13.0% | Jason Robertson | Miro Heiskanen |
| MTL | E | 46 | 39 | 0.515 | 76.6% | 70.1% | -6.5% | Nick Suzuki | Lane Hutson |
| STL | W | 46 | 39 | 0.496 | 58.2% | 58.2% | -0.0% | Robert Thomas | Jimmy Snuggerud |
| SJS | W | 43 | 41 | 0.471 | 43.3% | 38.9% | -4.4% | Macklin Celebrini | Macklin Celebrini |
| UTA | W | 45 | 40 | 0.548 | 42.1% | 37.6% | -4.5% | Clayton Keller | John Marino |
| NYI | E | 43 | 38 | 0.484 | 41.2% | 46.9% | +5.6% | Matthew Schaefer | Mathew Barzal |
| WPG | W | 45 | 40 | 0.484 | 33.8% | 28.4% | -5.4% | Kyle Connor | Dylan Samberg |
| NYR | E | 41 | 38 | 0.501 | 26.5% | 30.9% | +4.4% | Adam Fox | Adam Fox |
| LAK | W | 35 | 36 | 0.498 | 25.3% | 16.0% | -9.3% | Artemi Panarin | Artemi Panarin |
| ANA | W | 39 | 39 | 0.466 | 22.9% | 20.7% | -2.3% | Cutter Gauthier | Tristan Luneau |
| SEA | W | 37 | 36 | 0.438 | 9.7% | 25.2% | +15.5% | Matty Beniers | Jared McCann |
| BOS | E | 41 | 38 | 0.508 | 5.2% | 27.5% | +22.4% | David Pastrnak | Hampus Lindholm |
| CBJ | E | 37 | 37 | 0.479 | 4.8% | 5.8% | +1.0% | Zach Werenski | Zach Werenski |
| PHI | E | 37 | 40 | 0.472 | 1.7% | 1.1% | -0.6% | Matvei Michkov | Denver Barkey |
| DET | E | 33 | 38 | 0.495 | 0.4% | 0.4% | -0.0% | Lucas Raymond | Alex DeBrincat |
| CGY | W | 34 | 39 | 0.456 | 0.3% | 1.6% | +1.3% | Joel Farabee | Zayne Parekh |
| PIT | E | 33 | 38 | 0.514 | 0.0% | 0.3% | +0.3% | Evgeni Malkin | Samuel Girard |
| TOR | E | 31 | 40 | 0.477 | 0.0% | 0.0% | +0.0% | Auston Matthews | Auston Matthews |
| CHI | W | 30 | 37 | 0.441 | 0.0% | 0.0% | +0.0% | Connor Bedard | Ian Cole |
| VAN | W | 18 | 40 | 0.407 | 0.0% | 0.0% | +0.0% | Brock Boeser | Kirill Kudryavtsev |

## Top load-bearing skaters

| Player | Team | GP | Missed | TOI/GP | xG swing/game | Win swing | Goal swing | Est. pts swing | Playoff odds delta | Driver | Label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Evan Bouchard | EDM | 39 | 0 | 19.6 | +0.25 | +0.000 | +0.77 | +7.2 | +0.0% | On-ice xG | Load-bearing |
| Connor McDavid | EDM | 39 | 0 | 16.7 | +0.28 | +0.000 | +0.58 | +6.8 | +0.0% | On-ice xG | Load-bearing |
| Leon Draisaitl | EDM | 39 | 0 | 16.3 | +0.25 | +0.000 | +0.44 | +5.8 | +0.0% | On-ice xG | Load-bearing |
| Zach Benson | BUF | 36 | 2 | 14.9 | +0.18 | +0.028 | +0.49 | +5.3 | +25.7% | On-ice xG | Load-bearing |
| Vasily Podkolzin | EDM | 39 | 0 | 15.2 | +0.23 | +0.000 | +0.39 | +5.2 | +0.0% | On-ice xG | Load-bearing |
| Adam Fox | NYR | 37 | 1 | 16.8 | +0.22 | +0.024 | +0.23 | +4.7 | +16.5% | On-ice xG | Load-bearing |
| Kirill Kudryavtsev | VAN | 11 | 0 | 16.3 | +0.20 | +0.000 | +0.38 | +4.7 | +0.0% | On-ice xG | Load-bearing |
| Lane Hutson | MTL | 39 | 0 | 20.7 | +0.27 | +0.000 | +0.06 | +4.4 | +24.2% | On-ice xG | Load-bearing |
| Quinn Hughes | MIN | 34 | 6 | 23.1 | +0.22 | +0.030 | +0.19 | +4.4 | +0.8% | On-ice xG | Load-bearing |
| Auston Matthews | TOR | 40 | 0 | 16.1 | +0.19 | +0.000 | +0.34 | +4.4 | +0.0% | On-ice xG | Load-bearing |
| Macklin Celebrini | SJS | 39 | 2 | 16.5 | +0.20 | -0.004 | +0.36 | +4.3 | +20.3% | On-ice xG | Load-bearing |
| Tristan Luneau | ANA | 39 | 0 | 18.2 | +0.19 | +0.000 | +0.29 | +4.2 | +13.3% | On-ice xG | Load-bearing |
| Hampus Lindholm | BOS | 31 | 0 | 16.9 | +0.21 | +0.000 | +0.19 | +4.2 | +10.2% | On-ice xG | Load-bearing |
| Mattias Ekholm | EDM | 37 | 2 | 17.5 | +0.11 | +0.042 | +0.42 | +4.0 | +0.0% | Goal differential | Load-bearing |
| Artemi Panarin | LAK | 32 | 4 | 15.6 | +0.21 | +0.009 | +0.08 | +3.9 | +13.3% | On-ice xG | Load-bearing |
| Zach Werenski | CBJ | 37 | 0 | 21.5 | +0.09 | +0.000 | +0.53 | +3.8 | +3.1% | Goal differential | Load-bearing |
| Devon Toews | COL | 36 | 0 | 17.9 | +0.17 | +0.000 | +0.20 | +3.8 | +2.4% | On-ice xG | Load-bearing |
| Brandt Clarke | LAK | 36 | 0 | 16.7 | +0.20 | +0.000 | +0.11 | +3.7 | +13.0% | On-ice xG | Load-bearing |
| Jake Guentzel | TBL | 38 | 0 | 14.8 | +0.14 | +0.000 | +0.35 | +3.7 | +10.6% | On-ice xG | Load-bearing |
| Damon Severson | CBJ | 35 | 0 | 19.4 | +0.09 | +0.000 | +0.50 | +3.7 | +2.9% | Goal differential | Load-bearing |
| Adrian Kempe | LAK | 35 | 1 | 15.0 | +0.16 | +0.021 | +0.15 | +3.6 | +12.6% | On-ice xG | Load-bearing |
| Cole Hutson | WSH | 35 | 0 | 16.4 | +0.14 | +0.000 | +0.25 | +3.6 | +16.7% | On-ice xG | Load-bearing |
| Dylan Samberg | WPG | 40 | 0 | 19.1 | +0.16 | +0.000 | +0.26 | +3.5 | +16.0% | On-ice xG | Load-bearing |
| Brandon Hagel | TBL | 23 | 15 | 13.9 | +0.20 | +0.006 | +0.08 | +3.5 | +10.1% | On-ice xG | Load-bearing |
| Alex DeBrincat | DET | 38 | 0 | 15.2 | +0.15 | +0.000 | +0.25 | +3.4 | +0.4% | On-ice xG | Load-bearing |

## Current injuries / IR

119 listed injuries, 87 on IR.

