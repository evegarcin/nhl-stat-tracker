# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries

Generated 2026-12-22T20:23:38+00:00 from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **20261221**.

## Method

- **Team strength:** 65% standings points percentage + 35% 5-on-5 xG share from MoneyPuck game logs.
- **Simulation:** 4,000 seeded Monte Carlo seasons of the remaining games; top 3 per division + 2 wild cards per conference qualify.
- **Injuries:** ESPN injury feed; IR/Out = unavailable for the current projection, Day-To-Day = 50% available. Adjusted player ROS points are in `current_season_projections`.
- **Load-bearing:** player on-ice vs. off-ice 5-on-5 xG swing, shrunk for sample size, converted to team strength with a conservative 0.18 win-probability sensitivity per xG/game. With/without scenario odds use common random numbers.

## Playoff odds

| Team | Conf | Pts | GP | xG% | Playoff odds | Healthy odds | Injury impact | Top scorer | Load-bearing player |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| CAR | E | 57 | 36 | 0.596 | 100.0% | 100.0% | +0.0% | Sebastian Aho | Jackson Blake |
| MIN | W | 55 | 38 | 0.545 | 100.0% | 100.0% | -0.0% | Kirill Kaprizov | Quinn Hughes |
| EDM | W | 58 | 39 | 0.476 | 100.0% | 100.0% | +0.0% | Connor McDavid | Connor McDavid |
| VGK | W | 49 | 37 | 0.526 | 99.9% | 99.9% | -0.0% | Jack Eichel | Trevor Connelly |
| NJD | E | 54 | 37 | 0.539 | 99.9% | 100.0% | +0.1% | Jack Hughes | Jack Hughes |
| OTT | E | 51 | 38 | 0.537 | 99.6% | 99.4% | -0.2% | Tim Sttzle | Jordan Spence |
| COL | W | 49 | 36 | 0.547 | 99.3% | 99.0% | -0.3% | Nathan MacKinnon | Cale Makar |
| FLA | E | 47 | 37 | 0.496 | 95.2% | 94.7% | -0.5% | Matthew Tkachuk | Aaron Ekblad |
| TBL | E | 44 | 36 | 0.540 | 87.3% | 89.6% | +2.3% | Nikita Kucherov | Brandon Hagel |
| MTL | E | 43 | 37 | 0.517 | 85.8% | 70.2% | -15.7% | Nick Suzuki | Lane Hutson |
| NSH | W | 45 | 36 | 0.487 | 85.0% | 84.8% | -0.2% | Filip Forsberg | Adam Wilsby |
| DAL | W | 44 | 35 | 0.510 | 83.0% | 87.4% | +4.3% | Jason Robertson | Miro Heiskanen |
| WSH | E | 38 | 34 | 0.558 | 67.1% | 63.0% | -4.1% | Cole Hutson | Cole Hutson |
| UTA | W | 45 | 39 | 0.547 | 60.2% | 58.6% | -1.7% | Clayton Keller | MacKenzie Weegar |
| BUF | E | 41 | 36 | 0.506 | 56.0% | 57.1% | +1.1% | Tage Thompson | Zach Benson |
| NYI | E | 41 | 36 | 0.486 | 55.4% | 54.2% | -1.1% | Matthew Schaefer | Matthew Schaefer |
| STL | W | 44 | 38 | 0.494 | 53.4% | 52.9% | -0.5% | Robert Thomas | Dylan Holloway |
| SEA | W | 37 | 35 | 0.439 | 34.9% | 46.0% | +11.0% | Matty Beniers | Berkly Catton |
| NYR | E | 39 | 37 | 0.503 | 30.2% | 27.5% | -2.7% | Adam Fox | Adam Fox |
| SJS | W | 39 | 39 | 0.470 | 28.8% | 24.3% | -4.4% | Macklin Celebrini | Macklin Celebrini |
| ANA | W | 37 | 38 | 0.464 | 21.9% | 19.1% | -2.8% | Cutter Gauthier | Tristan Luneau |
| WPG | W | 41 | 38 | 0.473 | 18.0% | 16.2% | -1.8% | Kyle Connor | Viggo Bjrck |
| LAK | W | 31 | 34 | 0.506 | 15.0% | 9.5% | -5.5% | Artemi Panarin | Artemi Panarin |
| BOS | E | 39 | 36 | 0.505 | 13.4% | 33.7% | +20.3% | David Pastrnak | Hampus Lindholm |
| CBJ | E | 35 | 35 | 0.478 | 6.4% | 6.7% | +0.3% | Zach Werenski | Charlie Coyle |
| PHI | E | 37 | 39 | 0.472 | 2.4% | 1.8% | -0.6% | Matvei Michkov | Denver Barkey |
| PIT | E | 33 | 36 | 0.518 | 0.9% | 1.8% | +0.9% | Evgeni Malkin | Samuel Girard |
| DET | E | 31 | 36 | 0.490 | 0.4% | 0.4% | -0.1% | Lucas Raymond | Alex DeBrincat |
| CGY | W | 32 | 37 | 0.457 | 0.4% | 2.4% | +2.1% | Joel Farabee | Zayne Parekh |
| TOR | E | 30 | 38 | 0.477 | 0.1% | 0.1% | -0.0% | Auston Matthews | Auston Matthews |
| CHI | W | 28 | 36 | 0.441 | 0.0% | 0.0% | -0.0% | Connor Bedard | Frank Nazar |
| VAN | W | 18 | 39 | 0.408 | 0.0% | 0.0% | +0.0% | Brock Boeser | Kirill Kudryavtsev |

## Top load-bearing skaters

| Player | Team | GP | TOI/GP | xG swing/game | Est. pts swing | Playoff odds delta | Label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Connor McDavid | EDM | 39 | 16.7 | +0.28 | +4.3 | +0.0% | Load-bearing |
| Cale Makar | COL | 32 | 17.5 | +0.25 | +4.2 | +1.9% | Load-bearing |
| Evan Bouchard | EDM | 39 | 19.6 | +0.25 | +3.9 | +0.0% | Load-bearing |
| Leon Draisaitl | EDM | 39 | 16.3 | +0.25 | +3.9 | +0.0% | Load-bearing |
| Lane Hutson | MTL | 37 | 20.5 | +0.24 | +3.8 | +15.6% | Load-bearing |
| Quinn Hughes | MIN | 32 | 23.1 | +0.24 | +3.8 | +0.2% | Load-bearing |
| Hampus Lindholm | BOS | 31 | 16.9 | +0.22 | +3.7 | +15.0% | Load-bearing |
| Artemi Panarin | LAK | 30 | 15.7 | +0.21 | +3.6 | +8.6% | Load-bearing |
| Adam Fox | NYR | 36 | 16.8 | +0.22 | +3.6 | +15.3% | Load-bearing |
| Miro Heiskanen | DAL | 30 | 17.8 | +0.21 | +3.5 | +15.5% | Load-bearing |
| Vasily Podkolzin | EDM | 39 | 15.2 | +0.23 | +3.5 | +0.0% | Load-bearing |
| Brandt Clarke | LAK | 34 | 16.7 | +0.20 | +3.4 | +8.2% | Load-bearing |
| Brandon Hagel | TBL | 22 | 14.3 | +0.20 | +3.4 | +8.0% | Load-bearing |
| Kirill Kudryavtsev | VAN | 10 | 16.5 | +0.22 | +3.4 | +0.0% | Load-bearing |
| Macklin Celebrini | SJS | 37 | 16.4 | +0.21 | +3.3 | +13.2% | Load-bearing |
| Tristan Luneau | ANA | 38 | 18.2 | +0.20 | +3.2 | +10.4% | Load-bearing |
| Zach Benson | BUF | 34 | 14.9 | +0.19 | +3.1 | +18.4% | Load-bearing |
| Viggo Bjrck | WPG | 38 | 12.9 | +0.19 | +3.0 | +8.6% | Load-bearing |
| Adrian Kempe | LAK | 33 | 15.1 | +0.17 | +3.0 | +7.3% | Load-bearing |
| J.T. Miller | NYR | 37 | 14.2 | +0.18 | +3.0 | +13.1% | Load-bearing |

## Current injuries / IR

108 listed injuries, 83 on IR.

