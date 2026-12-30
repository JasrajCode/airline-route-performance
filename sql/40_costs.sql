-- Estimated cost by route.
--
-- Airlines report costs for the whole domestic network. Each cost line is allocated to routes by its driver:
--
--   cost line                                  allocated by
--   fuel, pilots, maintenance, ownership       hours flown, at that aircraft type's hourly cost
--   flight attendants                          hours flown x seats (crew size follows seats)
--   landing fees, aircraft servicing           departures
--   passenger handling, food                   passengers
--   reservations and sales, advertising        revenue
--   administration, ground property            available seat miles
--   regional partner contracts                 excluded, along with the flights they cover

-- Hourly cost by aircraft type across the airline's whole network. Domestic-only figures are not usable for
-- Alaska in 2026: they imply over 7,000 gallons an hour for domestic 787s and under 1,000 for international
-- ones (see docs/data_quality.md).
CREATE OR REPLACE TABLE aircraft_rate AS
WITH cost AS (
    SELECT filing_carrier, quarter, aircraft_family, cabin,
           sum(fuel) AS fuel, sum(pilots_and_other_flying) AS pilots, sum(maintenance) AS maintenance,
           sum(ownership) AS ownership, sum(aircraft_cost) AS aircraft_cost, sum(gallons) AS gallons
    FROM stg_aircraft_cost GROUP BY ALL
), hours AS (
    SELECT filing_carrier, quarter, aircraft_family, cabin, sum(block_hours) AS block_hours
    FROM stg_segment GROUP BY ALL
)
SELECT filing_carrier, quarter, aircraft_family, cabin, block_hours, aircraft_cost,
       fuel / block_hours AS fuel_per_hour, pilots / block_hours AS pilots_per_hour,
       maintenance / block_hours AS maintenance_per_hour, ownership / block_hours AS ownership_per_hour,
       gallons / block_hours AS gallons_per_hour
FROM hours LEFT JOIN cost USING (filing_carrier, quarter, aircraft_family, cabin)
WHERE filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND block_hours > 0;

-- All flights in the domestic entity, including freighters and charters, which share the same costs.
CREATE OR REPLACE TABLE flight_base AS
SELECT
    s.filing_carrier, s.carrier, s.route, s.quarter, s.service_class, s.aircraft_family, s.cabin,
    s.is_domestic AND s.service_class = 'F' AS is_route_flying,
    sum(s.departures) AS departures, sum(s.seats) AS seats, sum(s.passengers) AS passengers,
    sum(s.asm) AS asm, sum(s.rpm) AS rpm, sum(s.block_hours) AS block_hours,
    sum(s.seats * s.block_hours / nullif(s.departures, 0)) AS seat_hours
FROM stg_segment s
WHERE s.filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND s.entity = 'D'
  AND s.month >= getvariable('fares_start')
GROUP BY ALL;

CREATE OR REPLACE TABLE functional_rate AS
WITH base AS (
    SELECT filing_carrier, quarter, sum(departures) AS departures, sum(passengers) AS passengers,
           sum(asm) AS asm, sum(seat_hours) AS seat_hours
    FROM flight_base GROUP BY ALL
), revenue AS (
    SELECT filing_carrier, quarter, sum(ticket_revenue + fee_revenue) AS revenue FROM route_revenue GROUP BY ALL
)
SELECT
    c.filing_carrier, c.quarter,
    c.flight_attendants / b.seat_hours          AS attendants_per_seat_hour,
    c.landing_and_servicing / b.departures      AS servicing_per_departure,
    c.passenger_handling / b.passengers         AS handling_per_passenger,
    c.food_and_cabin / b.passengers             AS food_per_passenger,
    c.reservations_and_sales / r.revenue        AS sales_per_revenue_dollar,
    c.advertising / r.revenue                   AS advertising_per_revenue_dollar,
    c.overhead / b.asm                          AS overhead_per_asm
FROM stg_functional_cost c
JOIN base b USING (filing_carrier, quarter)
JOIN revenue r USING (filing_carrier, quarter)
WHERE c.entity = 'D';

CREATE OR REPLACE TABLE route_cost AS
WITH flying AS (
    SELECT
        f.filing_carrier, f.carrier, f.route, f.quarter, f.is_route_flying,
        sum(f.departures) AS departures, sum(f.seats) AS seats, sum(f.passengers) AS passengers,
        sum(f.asm) AS asm, sum(f.rpm) AS rpm, sum(f.block_hours) AS block_hours,
        sum(f.block_hours * a.fuel_per_hour)        AS fuel,
        sum(f.block_hours * a.gallons_per_hour)     AS gallons,
        sum(f.block_hours * a.pilots_per_hour)      AS pilots,
        sum(f.block_hours * a.maintenance_per_hour) AS maintenance,
        sum(f.block_hours * a.ownership_per_hour)   AS ownership,
        sum(f.seat_hours * r.attendants_per_seat_hour)  AS flight_attendants,
        sum(f.departures * r.servicing_per_departure)   AS landing_and_servicing,
        sum(f.passengers * r.handling_per_passenger)    AS passenger_handling,
        sum(f.passengers * r.food_per_passenger)        AS food_and_cabin,
        sum(f.asm * r.overhead_per_asm)                 AS overhead
    FROM flight_base f
    LEFT JOIN aircraft_rate a USING (filing_carrier, quarter, aircraft_family, cabin)
    JOIN functional_rate r USING (filing_carrier, quarter)
    GROUP BY ALL
)
SELECT
    f.*,
    CASE WHEN v.route IS NULL THEN 0 ELSE (v.ticket_revenue + v.fee_revenue) * r.sales_per_revenue_dollar END
                                                AS reservations_and_sales,
    CASE WHEN v.route IS NULL THEN 0 ELSE (v.ticket_revenue + v.fee_revenue) * r.advertising_per_revenue_dollar END
                                                AS advertising
FROM flying f
JOIN functional_rate r USING (filing_carrier, quarter)
-- Revenue exists only for scheduled passenger service. Canada routes sit in the same books but are
-- not "route flying" here, so they are matched on their own flag.
LEFT JOIN route_revenue v
  ON v.filing_carrier = f.filing_carrier AND v.route = f.route AND v.quarter = f.quarter
 AND f.is_route_flying = v.is_domestic;
