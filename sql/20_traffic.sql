-- Traffic by airline, route and quarter, including competitors.

CREATE OR REPLACE TABLE dim_route AS
WITH pairs AS (
    SELECT route, min(least(origin, dest)) AS airport_a, max(greatest(origin, dest)) AS airport_b,
           median(distance) AS distance
    FROM stg_segment WHERE distance > 0 GROUP BY route
)
SELECT
    p.route, p.airport_a, p.airport_b, p.distance,
    a.city AS city_a, b.city AS city_b,
    a.latitude AS lat_a, a.longitude AS lon_a, b.latitude AS lat_b, b.longitude AS lon_b,
    -- Competition is defined by city, so Midway and O'Hare are one market.
    least(a.city_market_id, b.city_market_id) || '-' || greatest(a.city_market_id, b.city_market_id) AS city_pair,
    -- Hawaii routes differ in flight length, aircraft type and demand pattern.
    'HI' IN (a.state, b.state) AS touches_hawaii,
    a.state = 'HI' AND b.state = 'HI' AS within_hawaii
FROM pairs p
LEFT JOIN dim_airport a ON a.airport = p.airport_a
LEFT JOIN dim_airport b ON b.airport = p.airport_b;

-- Scheduled domestic passenger flights by airline, route and quarter (both directions together).
CREATE OR REPLACE TABLE route_traffic AS
SELECT
    carrier, filing_carrier, route, quarter,
    sum(departures) AS departures, sum(seats) AS seats, sum(passengers) AS passengers,
    sum(block_hours) AS block_hours, sum(asm) AS asm, sum(rpm) AS rpm
FROM stg_segment
WHERE is_domestic AND service_class = 'F' AND entity = 'D'
GROUP BY ALL
HAVING sum(departures) > 0;

-- Competition is measured by the airline that sells the seat. SkyWest, Republic and other regional
-- airlines fly for several brands at once, so their T-100 passengers are split between brands using
-- the ticket sample. An airline that sells most of its own seats keeps all of its passengers.
CREATE OR REPLACE TABLE ticket_leg_brand AS
WITH legs AS (
    SELECT quarter, passengers,
           unnest(op_carriers) AS op_carrier,
           unnest(mkt_carriers) AS brand,
           unnest(airports[1:len(airports) - 1]) AS origin,
           unnest(airports[2:]) AS dest
    FROM stg_ticket
    WHERE NOT has_via AND fare_status <> 'surface'
      AND len(op_carriers) = len(airports) - 1 AND len(mkt_carriers) = len(airports) - 1
)
SELECT quarter, op_carrier, reporting_group(brand) AS brand, route_key(origin, dest) AS route,
       sum(passengers) AS passengers
FROM legs GROUP BY ALL;

CREATE OR REPLACE TABLE brand_split AS
WITH own AS (
    SELECT op_carrier,
           sum(passengers) FILTER (reporting_group(op_carrier) = brand) / sum(passengers) AS own_share
    FROM ticket_leg_brand GROUP BY op_carrier
)
SELECT op_carrier, route, quarter, brand,
       passengers / sum(passengers) OVER (PARTITION BY op_carrier, route, quarter) AS share
FROM ticket_leg_brand JOIN own USING (op_carrier)      -- already one row per brand
WHERE coalesce(own_share, 0) < 0.5;

CREATE OR REPLACE TABLE route_brand_traffic AS
SELECT
    t.quarter, t.route,
    coalesce(s.brand, t.carrier) AS brand,
    sum(t.passengers * coalesce(s.share, 1)) AS passengers,
    sum(t.seats * coalesce(s.share, 1)) AS seats
FROM (SELECT quarter, route, filing_carrier, carrier, sum(passengers) AS passengers, sum(seats) AS seats
      FROM stg_segment WHERE is_domestic AND service_class = 'F' GROUP BY ALL) t
LEFT JOIN brand_split s ON s.op_carrier = t.filing_carrier AND s.route = t.route AND s.quarter = t.quarter
WHERE t.passengers > 0
  -- Regional passengers cannot be credited to a brand without tickets, so quarters before the ticket
  -- data are left out. Including them makes brands appear to grow when the ticket data starts.
  AND t.quarter >= quarter_label(getvariable('fares_start'))
GROUP BY ALL;
