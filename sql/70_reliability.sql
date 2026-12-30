-- Reliability over the trailing 12 months. Late means arriving 15 or more minutes after schedule. Rates are
-- calculated from summed counts.

CREATE OR REPLACE TABLE route_reliability AS
SELECT
    carrier, route,
    sum(flights) AS flights,
    sum(arrived_late) / sum(arrivals)           AS late_share,
    sum(late_60) / sum(arrivals)                AS late_60_share,
    sum(cancelled) / sum(flights)               AS cancelled_share,
    sum(late_minutes) / sum(arrivals)           AS late_minutes_per_flight
FROM stg_ontime
WHERE month >= getvariable('ttm_start') AND carrier IN ('AS', 'WN', 'F9')
GROUP BY ALL;

CREATE OR REPLACE TABLE airport_reliability AS
WITH ends AS (
    SELECT origin AS airport, * EXCLUDE (origin, dest) FROM stg_ontime
    UNION ALL
    SELECT dest AS airport, * EXCLUDE (origin, dest) FROM stg_ontime
)
SELECT
    e.airport, any_value(a.city) AS city,
    sum(flights) AS flights,
    sum(arrived_late) / sum(arrivals)           AS late_share,
    sum(cancelled) / sum(flights)               AS cancelled_share
FROM ends e LEFT JOIN dim_airport a USING (airport)
WHERE month >= getvariable('ttm_start') AND carrier IN ('AS', 'WN', 'F9')
GROUP BY ALL;

CREATE OR REPLACE TABLE airline_reliability AS
SELECT
    carrier,
    CASE WHEN month >= getvariable('ttm_start') THEN 'latest 12 months' ELSE 'year before' END AS period,
    sum(flights) AS flights,
    sum(arrived_late) / sum(arrivals)           AS late_share,
    sum(cancelled) / sum(flights)               AS cancelled_share,
    sum(minutes_carrier)                        AS minutes_carrier,
    sum(minutes_late_aircraft)                  AS minutes_late_aircraft,
    sum(minutes_airspace)                       AS minutes_airspace,
    sum(minutes_weather)                        AS minutes_weather,
    sum(minutes_security)                       AS minutes_security
FROM stg_ontime
WHERE month >= getvariable('ttm_start') - INTERVAL 12 MONTH AND carrier IN ('AS', 'WN', 'F9')
GROUP BY ALL;
