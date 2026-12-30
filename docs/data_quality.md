# What the data checks found

Written by `uv run refresh`. 27 checks ran on data up to September 2026: 15 passed and 12 found 42 exceptions between them, all listed below with their cause. Where I could not find the cause, it says so. Any exception that is not on this list stops the refresh.

Airline codes: AS Alaska, HA Hawaiian, WN Southwest, F9 Frontier, AC Air Canada, QK Jazz (flies for Air Canada).

## The checks

| Group | Question | Looked at | Result |
|---|---|---:|---|
| Completeness | Does every monthly source cover every month? | 45 | Passed |
| Completeness | Is any month's row count more than 25% away from that source's typical month? | 45 | Passed |
| Completeness | Did any sizeable airline go missing for a month and then come back? | 7,209 | Known issue (3) |
| Completeness | Did any airport change its code while it was being served? | 1,651 | Known issue (1) |
| Duplicates | Does any T-100 row appear twice? | 1,660,163 | Passed |
| Duplicates | Does any ticket or flight appear twice in the raw files? | 332,872,794 | Passed |
| Duplicates | Did any airline file the same figures two months running? | 7,209 | Known issue (1) |
| Impossible values | Are any key T-100 fields blank? | 1,883,112 | Passed |
| Impossible values | Does any focus-airline flight record carry more passengers than seats? | 361,905 | Known issue (1) |
| Impossible values | Any negative figure, zero distance or passengers without a flight (focus airlines)? | 361,905 | Passed |
| Impossible values | Is time gate-to-gate ever shorter than time in the air? | 1,883,112 | Known issue (1) |
| Impossible values | Do more than 0.1% of focus-airline records imply an impossible speed (under 100 or over 650 mph)? | 358,785 | Passed |
| Impossible values | Is tax ever larger than the ticket price it belongs to? | 306,645,217 | Passed |
| Impossible values | Are more than 1% of tickets unusable (blank or implausible fare)? | 306,645,217 | Passed |
| Reconciliation | T-100 flights vs the airlines' own T-2 summaries: within 0.5%? | 57 | Passed |
| Reconciliation | Flights flown: on-time records vs T-100, within 1%? | 45 | Passed |
| Reconciliation | Surveyed passengers x 2.5 (a 40% sample) vs T-100: within 10%? | 17 | Known issue (6) |
| Reconciliation | Survey ticket revenue vs revenue in the airline's accounts: within 10%? | 17 | Known issue (2) |
| Reconciliation | Do the three Form 41 cost schedules give the same totals (within filing rounding)? | 57 | Passed |
| Reconciliation | Hours by aircraft type: cost schedule vs T-100, within 10% (types over 1,000 hours)? | 286 | Known issue (7) |
| Reconciliation | Does each aircraft type burn a similar amount of fuel per hour in the domestic books as fleet-wide (within 25%)? | 286 | Known issue (5) |
| Reconciliation | Does any airline report the same hourly cost for every aircraft type? | 57 | Known issue (2) |
| Reconciliation | Fuel price per gallon: monthly fuel report vs aircraft cost schedule, within 2%? | 17 | Known issue (12) |
| Reconciliation | Canada–US passengers by airport and year: T-100 vs Statistics Canada, within 3%? | 24 | Known issue (1) |
| Model | Do route costs plus the named leftovers equal each airline's reported cost? | 17 | Passed |
| Model | Does route revenue plus the named leftovers equal reported revenue? | 17 | Passed |
| Model | Is any flying left without an aircraft cost rate, or any aircraft cost left without flights? | 286 | Passed |

## What they found

### 1. Alaska's wide-body costs are split wrongly between its domestic and international books

**Cause.** Alaska's 787s (type 889) appear to burn far more fuel per hour on domestic flights than the same aircraft does fleet-wide, and more each quarter, which is not physically possible. The fleet-wide figure is in line with American and United, so the total is right and only the split between the two sets of books is off. Hawaiian filed its A330s (type 696) the same way before the merger.

**Effect.** Taken as filed, long Hawaii routes would look far worse than they are. Routes use the fleet-wide hourly cost of each aircraft type instead, and the leftover has its own line in the reconciliation table.

| Where | What the check saw |
|---|---|
| AS 2026Q1 type 889 | 3,381 gallons an hour in domestic books, 1,793 fleet-wide |
| AS 2026Q2 type 889 | 5,926 gallons an hour in domestic books, 2,158 fleet-wide |
| AS 2026Q3 type 889 | 7,666 gallons an hour in domestic books, 1,855 fleet-wide |
| HA 2025Q3 type 696 | 3,013 gallons an hour in domestic books, 1,969 fleet-wide |
| HA 2025Q4 type 696 | 2,841 gallons an hour in domestic books, 1,905 fleet-wide |

### 2. Frontier mixed up the flying hours of three aircraft types, two quarters in a row

**Cause.** In Q4 2025 and Q1 2026 the hours filed for the A321 (699), A321neo (721) and A320neo (722) match T-100 closely once they are rotated one place: each type carries another type's hours. The dollar costs sit on the right types.

**Effect.** Taken as filed, the A320neo would look nearly four times as expensive to fly as it is. Hourly costs use the hours from T-100 instead.

| Where | What the check saw |
|---|---|
| F9 2025Q4 type 699 | 39,350 hours filed, 12,741 flown |
| F9 2025Q4 type 721 | 50,550 hours filed, 39,957 flown |
| F9 2025Q4 type 722 | 12,890 hours filed, 49,360 flown |
| F9 2026Q1 type 699 | 44,580 hours filed, 11,900 flown |
| F9 2026Q1 type 722 | 12,000 hours filed, 47,162 flown |

### 3. Freighter hours differ slightly between two sources

**Cause.** The A330 freighters Alaska inherited from Hawaiian are just outside the 10% tolerance. Cause not established.

**Effect.** None on passenger routes: freighters carry their own costs and are not ranked.

| Where | What the check saw |
|---|---|
| AS 2026Q3 type 696 freighter | 5,100 hours filed, 5,764 flown |
| HA 2025Q4 type 696 freighter | 5,590 hours filed, 5,061 flown |

### 4. Hawaiian reported almost the same hourly cost for every aircraft type

**Cause.** Its last two filings before joining Alaska's give a small 717 and a wide-body A330 nearly the same cost per hour. That implies very different fuel prices per gallon for different aircraft in the same quarter, so costs were probably spread evenly by hour and not measured by type.

**Effect.** Understates wide-body costs in one of the four quarters behind the ranking, and in the base quarter of the year-on-year comparison. Routes Hawaiian flew in 2025 are therefore left out of the route-level variance examples.

| Where | What the check saw |
|---|---|
| HA 2025Q3 | 5 types between $7,961 and $8,925 an hour |
| HA 2025Q4 | 5 types between $8,338 and $8,351 an hour |

### 5. Palm Beach airport changed its code in the middle of the year

**Cause.** Palm Beach International (PBI) became Donald J. Trump International (DJT) on August 1, 2026, in every BTS file at once.

**Effect.** Every Palm Beach route would have been split into two part-year routes. Old codes are now matched to the current one, using the permanent id BTS gives each airport.

| Where | What the check saw |
|---|---|
| PBI to DJT | 29,418,307 passengers under the old code |

### 6. Air Canada and Jazz each have a month missing from T-100

**Cause.** There are no Air Canada rows for June 2026 and no Jazz rows for June 2025. Statistics Canada's border counts rise in both months, so the gap is in the filings.

**Effect.** Second-quarter totals would show a fall in Canada–US travel that did not happen. The Canada section compares third quarters, where every airline is complete.

| Where | What the check saw |
|---|---|
| canada AC 2026-06 | 498,010 passengers the month before, 520,150 when it returns |
| canada QK 2025-06 | 237,824 passengers the month before, 260,377 when it returns |

### 7. Southern Airways Express has a month missing

**Cause.** A small commuter airline with no rows for September 2025.

**Effect.** None: September 2025 is before the 12 months used for the ranking.

| Where | What the check saw |
|---|---|
| domestic 9X 2025-09 | 25,294 passengers the month before, 25,443 when it returns |

### 8. Jazz's May 2025 figures are a copy of April

**Cause.** Every row is identical to the month before, down to the passenger.

**Effect.** Another reason the Canada section avoids second quarters.

| Where | What the check saw |
|---|---|
| canada QK 2025-05 | all 132 rows identical to the month before (237,824 passengers) |

### 9. Montreal is just outside tolerance against Statistics Canada in 2025

**Cause.** Mostly Jazz's missing June. With that month included, the gap would be within tolerance.

**Effect.** None on third-quarter comparisons.

| Where | What the check saw |
|---|---|
| YUL 2025 | -3.1% |

### 10. Alaska's ticket sample is smaller than its traffic

**Cause.** Award tickets are almost absent from Alaska's sample but common in those of the other large airlines, so Alaska appears to leave them out. The public survey also excludes trips that connect to an international flight.

**Effect.** Little: average fares come from paying passengers only, and passenger counts come from T-100.

| Where | What the check saw |
|---|---|
| AS 2025Q3 | -18.8%; award tickets are 0.8% of its sample |
| AS 2025Q4 | -16.3%; award tickets are 0.6% of its sample |
| AS 2026Q1 | -17.1%; award tickets are 0.6% of its sample |
| AS 2026Q2 | -15.8%; award tickets are 0.8% of its sample |
| AS 2026Q3 | -16.3%; award tickets are 1.1% of its sample |
| HA 2025Q4 | -11.2%; award tickets are 5.2% of its sample |

### 11. Two quarters where survey fares run more than 10% above the accounts

**Cause.** Frontier in Q3 2025 and Southwest in Q2 2026. Cause not established. Every other airline-quarter is within 10%.

**Effect.** Route revenue is scaled to the accounts, which moves all of an airline's routes together and leaves the ranking within the airline unchanged. It does affect how fast Frontier's fares appear to have risen, so the report quotes both sources.

| Where | What the check saw |
|---|---|
| F9 2025Q3 | survey is +16.6% against the accounts |
| WN 2026Q2 | survey is +11.0% against the accounts |

### 12. Alaska and Frontier give different fuel prices in two different filings

**Cause.** The monthly fuel report (P-12a) and the quarterly aircraft cost schedule (P-5.2) agree almost exactly for Southwest but not for Alaska, Hawaiian or Frontier. Cause not established; differences in which fees and hedging results count as fuel are the likely reason.

**Effect.** Costs use P-5.2, because it is the one that adds up to the airline's published total. The fuel price rise is large in both.

| Where | What the check saw |
|---|---|
| AS 2025Q3 | $2.56 in the fuel report, $2.42 in the cost schedule |
| AS 2025Q4 | $2.61 in the fuel report, $2.46 in the cost schedule |
| AS 2026Q1 | $3.25 in the fuel report, $2.76 in the cost schedule |
| AS 2026Q2 | $4.89 in the fuel report, $4.27 in the cost schedule |
| AS 2026Q3 | $4.21 in the fuel report, $3.78 in the cost schedule |
| HA 2025Q3 | $3.21 in the fuel report, $1.74 in the cost schedule |
| HA 2025Q4 | $3.38 in the fuel report, $1.83 in the cost schedule |
| F9 2025Q3 | $2.20 in the fuel report, $2.40 in the cost schedule |
| F9 2025Q4 | $2.22 in the fuel report, $2.38 in the cost schedule |
| F9 2026Q1 | $2.56 in the fuel report, $2.76 in the cost schedule |
| F9 2026Q2 | $3.83 in the fuel report, $4.05 in the cost schedule |
| F9 2026Q3 | $3.62 in the fuel report, $3.82 in the cost schedule |

### 13. One flight record with one passenger more than it had seats

**Cause.** Cause not established. The record is off by one passenger.

**Effect.** None: 2023 is not used in the route profit estimates.

| Where | What the check saw |
|---|---|
| F9 ATL-SAT 2023-01 | 181 passengers on 180 seats |

### 14. Two charter records with more time in the air than gate to gate

**Cause.** Cause not established. Both rows are from a small Alaskan charter operator.

**Effect.** None: not one of the three airlines and not scheduled service.

| Where | What the check saw |
|---|---|
| Q5 FAI-TKJ 2024-11 | 2 rows |

