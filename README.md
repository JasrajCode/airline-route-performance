# Which airline routes make money?

Airlines don't publish which of their routes make money. This project estimates it for 1,027 US routes flown by Southwest, Alaska and Frontier, using free government data. It also looks at what changed in a year, where flights run late, and how many passengers to expect next quarter.

**Every route profit here is an estimate.** It combines a 40% sample of real tickets with the costs each airline reports to the government. Added up, the estimates match those reports ([how they work](#how-the-estimates-work)).

Figures cover the 12 months to September 2026 unless they say otherwise, and are rounded. Built with SQL (DuckDB), Python and Excel, with a Tableau dashboard.

**[Open the interactive dashboard](https://public.tableau.com/app/profile/jasraj.gosal/viz/Whichairlineroutesmakemoney/Whichroutesmakemoney)**

## The short version

1. **Frontier's revenue grew 59% in a year, but it lost more money.** Its costs grew by more than its revenue, mainly because of extra flying, fuel and aircraft.
2. **The most profitable routes are not the fullest ones.** The best fifth of routes fill 73% of their seats, the worst fifth 76%. The difference is how much each passenger pays per mile.
3. **New routes rank near the bottom, and San Diego has the most of them.** 68% of new routes are in the worst fifth.
4. **Half of these airlines' San Francisco flights ran late** from April to September 2026, up from 31% a year earlier, after the airport lost a third of its landing capacity.
5. **Canada–US air travel in July to September 2026 was still 7% below 2024.** Canadians cut back. Americans did not.
6. **My passenger forecast missed by 8% in 2026, against 11% for simply repeating last year.**

## 1. Frontier: 59% more revenue, a bigger loss

![Waterfall chart of Frontier's estimated domestic profit, from −$150M in Q3 2025 to −$200M in Q3 2026. More passengers and higher prices add $445M; more flying, fuel, aircraft and other costs take away more.](outputs/charts/frontier_bridge.png)

Between Q3 2025 and Q3 2026, Frontier's domestic revenue from tickets and fees went from $754M to $1,199M, but its costs grew by more. Splitting a change in profit into its causes is called a *variance analysis*. This one shows:

- **Prices did most of the work.** Higher fares added $323M. More passengers added $122M.
- **Growth was expensive.** Frontier flew 20% more *seat miles* (one seat flown one mile), which cost $181M.
- **Fuel went from $2.41 to $3.80 a gallon**, which cost $143M.
- **Aircraft rent and depreciation cost $111M more.** Over the same year, flights on its newer, larger A321neo rose 76%.

Frontier's own filings point the same way: its reported domestic operating loss grew from $69M to $105M. My loss is larger because I leave out loyalty and other income, which cannot be tied to a route.

**Why did prices rise?** Fuel got more expensive at all three airlines, and fares also rose at Southwest (+21%) and Alaska (+14%). Frontier lost a competitor too, when [Spirit Airlines shut down on May 2, 2026](https://www.pbs.org/newshour/economy/spirit-airlines-goes-out-of-business-after-34-years-ceases-operations-immediately). Where Spirit had at least 5% of the seats, fares at these three airlines rose 4.9 to 5.9 percentage points more than elsewhere, after allowing for distance, airline and added seats. That suggests Spirit's exit played a part, but it isn't proof.

It did not help everywhere. Southwest's Orlando–San Juan route had the largest fall in estimated profit of any busy route, with its quarterly loss growing from $3.7M to $10.7M. Fares there rose only 2%, as the other airlines added more seats than Spirit had left behind.

**One caution.** The two sources disagree on how much Frontier's fares rose. Its accounts show an increase of 40% per passenger, while the ticket survey shows 29%. I have used the figure from the accounts, although I could not find the reason for the gap.

## 2. The most profitable routes are not the fullest ones

I ranked the 1,027 routes by estimated profit margin, then compared the best fifth with the worst.

| | Best fifth | Middle fifth | Worst fifth |
|---|---:|---:|---:|
| Estimated margin | 7% | −12% | −33% |
| Seats filled (*load factor*) | 73% | 78% | 76% |
| Revenue per passenger mile (*yield*) | 27.9¢ | 16.4¢ | 12.9¢ |
| Typical distance, miles | 586 | 946 | 1,050 |
| Rival airlines between the same cities | 1.3 | 1.7 | 2.0 |

![Two scatter charts of 1,027 routes. Margin barely changes with the share of seats filled, but climbs steadily with how much a route earns per passenger mile compared with what is normal for its distance.](outputs/charts/route_drivers.png)

**The fare matters most.** Short flights normally earn more per mile, so I compared each route with what its airline usually earns at that distance. Earning more than usual explains about two thirds of the difference between good and bad routes.

**The best routes are not the fullest.** They fill 73% of their seats, against 78% for routes in the middle. Cheap seats fill planes, but they bring in less money.

**Competition has a small effect.** Each extra rival goes with fares about 3% lower and planes slightly fuller, so the two partly cancel out.

**Most routes lose money on paper, but that is not a reason to cut them.** Only 193 of 1,027 cover a full share of every cost, including aircraft and head office. Cutting a route would not make those two go away. Counting only the costs that would stop, such as fuel, crew and landing fees, 880 routes bring in more than they cost. This is called a positive *contribution margin*.

I estimated costs in two ways, and the fare came out on top both times. The two methods disagree on how much distance and full planes matter, so I draw no firm conclusion there ([the numbers](#what-explains-the-difference-in-margins)).

## 3. New routes start near the bottom, and San Diego has the most of them

![Bar chart of the ten routes with the highest estimated margins and the ten with the lowest. The best are led by Anchorage–Deadhorse at +49%, the worst by Denver–San Diego at −83%.](outputs/charts/best_and_worst_routes.png)

Of the ranked routes, 37 are new, meaning they were barely flown, or not flown at all, a year earlier. Their typical margin is −32%, against −12% for established routes. New routes need time to find customers, so a low margin at this stage is not a reason to cut them. The latest launches are missing, because a route needs four quarters of flights to be ranked.

San Diego stands out. It has 10 of the 37 new routes, and two airlines are growing there at once:

| | Seats added in San Diego | Seats added everywhere | Margin in San Diego | Margin elsewhere |
|---|---:|---:|---:|---:|
| Southwest | +21% | +1% | −19% | −9% |
| Alaska | +21% | +4% | −18% | −7% |

New routes are only part of the reason. Without them, San Diego still does worse than the rest of the network (−18% against −8% for Southwest, −14% against −7% for Alaska), and both cost methods agree. For Alaska it looks deliberate: the airline calls San Diego its [fastest-growing hub](https://news.alaskaair.com/destinations/alaska-airlines-adds-13-new-routes/). The question is how long to accept lower margins there.

## 4. San Francisco: half of these airlines' flights ran late

![Line chart of the share of flights arriving 15 or more minutes late each month. San Francisco jumps above 40% twice: in early 2024, when a runway was closed, and from April 2026, when arrivals were cut.](outputs/charts/airport_delays.png)

From April to September 2026, 49% of Southwest, Alaska and Frontier flights to or from San Francisco arrived 15 or more minutes late, up from 31% a year earlier. Across all airlines it was 38%, up from 22%.

At the end of March the airport closed two runways for repaving, and the FAA banned side-by-side landings. Together these [cut arrivals from 54 to 36 an hour](https://wtop.com/national/2026/03/faa-reduces-sfo-arrivals-setting-up-delays-amid-runway-work-and-safety-concerns/). The share of delay minutes blamed on the air traffic system rose from 25% to 42%. Delays jumped the same way in early 2024, when [another runway was closed](https://airportimprovement.com/article/taxiway-reconstruction-project-improves-safety-at-san-francisco-intl/). The 2026 delays should ease, because the runways [were due back in late September](https://sfist.com/2026/09/17/sfo-runway-repaving-now-set-to-be-completed-early-normal-operations-to-resume/), with a limit of 48 arrivals an hour in clear weather.

Across their networks, Frontier runs late most often (28% of flights), then Southwest (25%, up from 20%) and Alaska (20%). Of their busier airports, New York LaGuardia cancels the most, at 4.3% of their flights.

I could not tell whether late routes earn less. They tend to be fuller (correlation +0.34). One cost method says they earn slightly less (−0.20), and the other shows almost no link (−0.02).

## 5. The drop in Canada–US flying came from Canadians, not Americans

![Two line charts for July to September of 2024, 2025 and 2026. Left: passengers on US airlines rise while Air Canada dips and WestJet falls. Right: US residents flying into Canada rise while Canadian residents flying home from the US fall.](outputs/charts/canada_us.png)

This section counts every airline, including Canadian ones. Comparing July to September each year, passengers fell 11% in 2025, then recovered 5% in 2026.

- **Who stopped flying:** Canadians. The number of Canadian residents flying home from the US fell 17%, then recovered 5%. The number of US residents flying into Canada rose 2%, then 7%.
- **Which airlines felt it:** US airlines grew in both years. Air Canada fell 19%, then recovered 16%. WestJet shrank 21%, then another 14%.
- **Vancouver:** airlines cut 9% of the seats in 2026 but lost only 2% of the passengers, so planes were 88% full.

The US and Canadian governments count this traffic separately, and their yearly totals agree within 1.6%. I don't estimate profit here, because there is no public data on Canadian airlines' costs or on cross-border fares.

## 6. Forecast: better than repeating last year, but not everywhere

![Line chart of the average forecast miss in seven quarters. My forecast misses by 8% to 10%, "same month last year" by 10% to 13%.](outputs/charts/forecast_test.png)

The easiest forecast is "the same as this month last year", and it is hard to beat. I tested it against three other methods on 170 busy routes. Each forecast used only the months before it. I picked the method using 2025, then scored it on 2026. The winner averages three guesses: last year, last year adjusted for recent growth, and *exponential smoothing* (a standard method that learns the trend and the yearly pattern).

| Average miss, Q1 2025 to Q3 2026 | My forecast | Same month last year |
|---|---:|---:|
| Southwest | 6.1% | 8.3% |
| Alaska | 8.1% | 9.8% |
| Canada–US, all airlines | 12.6% | 17.3% |
| Frontier | 14.8% | 19.9% |
| **All routes, 2026 only (the fair test)** | **8.3%** | **11.0%** |

It does not win everywhere: in 2026, repeating last year was still the better guess on 46 of the 170 routes.

![Eight small line charts with monthly passengers and the forecast for October to December 2026, each with a shaded likely range.](outputs/charts/forecast_routes.png)

| Forecast for October to December 2026 | Airline | Passengers | Same quarter last year | Usual miss | Miss repeating last year |
|---|---|---:|---:|---:|---:|
| Honolulu–Kahului | Alaska | 337,741 | 362,562 | 4% | 5% |
| Anchorage–Seattle | Alaska | 283,525 | 283,315 | 6% | 12% |
| Denver–Phoenix | Southwest | 243,478 | 244,362 | 5% | 10% |
| Dallas–Houston | Southwest | 201,347 | 204,190 | 5% | 8% |
| Orlando–Philadelphia | Frontier | 172,493 | 135,476 | 11% | 16% |
| Atlanta–Dallas | Frontier | 92,389 | 81,863 | 23% | 37% |
| Calgary–Los Angeles | All | 72,180 | 65,973 | 11% | 20% |
| Toronto–Newark | All | 60,439 | 63,905 | 20% | 38% |

Both miss columns cover all 7 quarters tested.

The forecast has two weak spots. It does not know the airlines' planned schedules, and it builds on November 2025, an unusual month because the [government shutdown forced flight cuts](https://www.npr.org/2025/11/16/g-s1-98067/faa-lifts-restrictions-flights). The real figures come out about three months after the quarter ends, and I will score this forecast then.

## How the estimates work

### Revenue

For each route and quarter:

1. Take the average fare from DB1C, the government's 40% sample of tickets. Leave out tax, and tickets bought with points. Split connecting fares between flights by distance.
2. Multiply by the number of passengers from T-100, the government's count of everyone who flew.
3. Scale all of an airline's routes by the same amount, so the total equals the ticket revenue in its accounts (Form 41).
4. Add bag and change fees, spread evenly across passengers.

### Costs

These also come from Form 41, where airlines report each type of cost as one total for all domestic flying. I share each total out across routes by what drives it:

| Cost | Shared out by |
|---|---|
| Fuel, pilots, maintenance, aircraft rent and depreciation | Hours flown, at the hourly cost of that aircraft type |
| Flight attendants | Hours flown × seats |
| Landing fees and aircraft servicing | Flights |
| Passenger handling, food | Passengers |
| Reservations, sales, advertising | Revenue |
| Administration and other overhead | Seat miles |

### Cross-check

I also costed every route with a much simpler rule: cost per seat mile falls with the square root of distance. The two methods rank Southwest's and Frontier's routes very similarly (rank correlation 0.89 for both), and Alaska's less so (0.66). I only list a route among the best or worst if both methods agree, and if it stays there when connecting fares are split a different way.

### Which routes are ranked

A route is ranked if it had at least 200 flights, 10,000 passengers and 300 surveyed paying passengers in the year, with flights in all 4 quarters. Ranked routes bring in 88% of the three airlines' ticket and fee revenue.

### What explains the difference in margins

These are the numbers behind section 2:

| Share of the difference explained by | Main cost method | Simpler cost method |
|---|---:|---:|
| Fare, compared with normal for the distance | 62% | 66% |
| Distance | 33% | 9% |
| Which airline it is | 8% | 5% |
| How full the planes are | −2% | 20% |
| Everything else | −1% | 0% |

The shares come from splitting log(revenue ÷ cost) into parts. Each share is that part's covariance with the total, so they add up to 100%, and a small negative share means that part pulled slightly the other way. The figures on rivals (fares 3.3% lower and planes 1.9 points fuller for each one) and on Spirit are regression coefficients with distance and airline held constant, and seat growth too for Spirit. Their 95% ranges are in [`results.json`](outputs/results.json).

### Reconciliation

This table includes the income and costs I don't put on any route, and ends at the totals each airline filed (12 months to September 2026, $ millions, rounded):

| | Southwest | Alaska | Frontier |
|---|---:|---:|---:|
| Tickets and fees on the routes analysed | 26,077 | 10,776 | 4,049 |
| Loyalty programs and other income | 4,406 | 312 | 219 |
| Regional partners and related services | 83 | 2,657 | 156 |
| Cargo, flights to Canada and the rest | 192 | 352 | 3 |
| **Reported domestic revenue** | **30,758** | **14,096** | **4,428** |
| Costs put on the routes analysed | 29,108 | 11,830 | 4,782 |
| Regional partners and related services | 219 | 2,004 | 0 |
| Charters, freighters and flights to Canada | 5 | 286 | 0 |
| Left over from using fleet-wide hourly costs | 76 | 96 | 43 |
| **Reported domestic operating cost** | **29,408** | **14,216** | **4,826** |

## Data checks

27 automated checks run on every refresh. They look for missing months, duplicates, impossible values, and sources that disagree with each other. A new problem stops the refresh. This time 15 checks passed and 12 found problems I had already looked into. These would have changed the results:

- Alaska's wide-body costs are split wrongly between its domestic and international books. Taken as filed, long Hawaii routes would look far worse than they are. Routes use the fleet-wide hourly cost of each aircraft type instead, and the leftover has its own line in the reconciliation table.
- Frontier mixed up the flying hours of three aircraft types, two quarters in a row. Taken as filed, the A320neo would look nearly four times as expensive to fly as it is. Hourly costs use the hours from T-100 instead.
- Palm Beach airport changed its code in the middle of the year. Every Palm Beach route would have been split into two part-year routes. Old codes are now matched to the current one, using the permanent id BTS gives each airport.
- Air Canada and Jazz each have a month missing from T-100. Second-quarter totals would show a fall in Canada–US travel that did not happen. The Canada section compares third quarters, where every airline is complete.

[All checks and what they found](docs/data_quality.md)

## Limits

- Nobody outside the airlines knows a route's true profit. Trust the ranking more than any single margin, and trust comparisons within one airline more than between airlines, because airlines book loyalty income differently.
- Loyalty and cargo income is left out, which makes all three airlines look worse than they are.
- Regional flights are left out, such as those SkyWest and Horizon fly for Alaska. Airlines report their cost as one payment, not by route.
- There is no single right way to split a connecting fare between flights. I dropped 108 routes (6% of revenue) whose margin moved more than 10 points when I split it differently.
- Fares only go back to July 2025, when the government started the 40% sample, so only one year-on-year comparison is possible so far.
- Alaska and Hawaiian count as one airline throughout, although they only started reporting together in 2026.
- Routes differ in many ways, so the findings on Spirit, delays and competition do not prove what caused what.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/). It installs Python and everything else.

```
uv run refresh --sample   # one quarter, about 0.7 GB to download, writes to outputs/sample
uv run refresh            # everything, about 9 GB to download the first time
uv run pytest             # tests, on synthetic data
```

`uv run refresh` downloads what is missing, loads it into DuckDB, runs the SQL, checks the data and tests that the findings still hold. Then it rewrites the report, charts, dashboard files and Excel model. After the first download this takes about a minute. Only summaries are kept, about 0.6 GB. To move the report forward a quarter, follow the steps at the top of `config/settings.toml`.

| Folder | What is in it |
|---|---|
| `sql/` | The calculations, run in number order: cleaning, traffic, revenue, costs, profit, competition, reliability, variance, Canada |
| `src/airline_routes/` | Downloaders, data checks, statistics, forecast, charts, report |
| `tests/` | Tests of the SQL, the checks and the report |
| `config/` | Settings and the list of known data problems |
| `docs/` | What the data checks found |
| `outputs/` | Charts, dashboard files, `results.json` and [an Excel model](outputs/excel/route_pnl_model.xlsx) of any single route, with a fuel price and load factor sensitivity table |

**Sources:** US Bureau of Transportation Statistics (T-100 traffic, DB1C tickets, On-Time Performance, Form 41 financials) and Statistics Canada (tables 23-10-0253 and 24-10-0053). In all, 307 million surveyed tickets and 26 million flight records.
