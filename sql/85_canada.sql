-- Canada-US routes: passengers, seats and load factor for every airline, Canadian ones included.
-- Traffic only: fares, on-time records and Canadian airline costs are not public.

CREATE OR REPLACE TABLE canada_group AS
SELECT DISTINCT carrier,
    CASE
        WHEN carrier IN ('AC', 'QK', 'RV') THEN 'Air Canada'            -- with Jazz and Rouge
        WHEN carrier IN ('WS', 'WO', 'WG') THEN 'WestJet'               -- with Swoop and Sunwing, since merged
        WHEN carrier IN ('PD', 'P3')       THEN 'Porter'
        WHEN carrier IN ('07Q', 'TS', 'Y9') THEN 'Other Canadian'       -- Flair, Air Transat, Lynx
        WHEN carrier IN (SELECT DISTINCT unique_carrier FROM raw.t100_us_international) THEN 'US airlines'
        ELSE 'Other foreign'
    END AS airline_group
FROM stg_segment_canada;

CREATE OR REPLACE TABLE canada_quarter AS
SELECT
    g.airline_group, s.canadian_airport, quarter_label(s.month) AS quarter,
    sum(s.departures) AS departures, sum(s.seats) AS seats, sum(s.passengers) AS passengers
FROM stg_segment_canada s JOIN canada_group g USING (carrier)
WHERE s.service_class = 'F'
GROUP BY ALL;

-- T-100 has no Air Canada data for June 2026 and no Jazz data for June 2025, and Jazz's May 2025 repeats April.
-- All three gaps are in Q2, so year-on-year comparisons use Q3.
CREATE OR REPLACE TABLE canada_change AS
WITH totals AS (
    SELECT 'airline' AS cut, airline_group AS name, quarter, sum(seats) AS seats, sum(passengers) AS passengers
    FROM canada_quarter GROUP BY ALL
    UNION ALL
    SELECT 'airport', canadian_airport, quarter, sum(seats), sum(passengers) FROM canada_quarter GROUP BY ALL
    UNION ALL
    SELECT 'total', 'All Canada-US', quarter, sum(seats), sum(passengers) FROM canada_quarter GROUP BY ALL
), year_ago AS (
    SELECT n.cut, n.name, n.quarter, o.seats AS seats_before, n.seats AS seats_after,
           o.passengers AS passengers_before, n.passengers AS passengers_after
    FROM totals n
    JOIN totals o ON o.cut = n.cut AND o.name = n.name
     AND o.quarter = (left(n.quarter, 4)::INT - 1) || right(n.quarter, 2)
)
SELECT *,
    passengers_before / seats_before AS load_factor_before,
    passengers_after / seats_after   AS load_factor_after,
    -- Change in passengers split into a seats effect and a load factor effect.
    (seats_after - seats_before) * passengers_before / seats_before                    AS seats_effect,
    (passengers_after / seats_after - passengers_before / seats_before) * seats_after  AS load_factor_effect
FROM year_ago
WHERE seats_before > 0 AND seats_after > 0;

CREATE OR REPLACE TABLE canada_month AS
WITH t100 AS (
    SELECT month, sum(passengers) AS passengers, sum(seats) AS seats
    FROM stg_segment_canada WHERE service_class = 'F' GROUP BY month
), border AS (
    -- Border counts do not depend on airline filings.
    SELECT month::DATE AS month,
           sum(travellers) FILTER (series = 'canadian_residents_returning_by_air') AS canadians_returning,
           sum(travellers) FILTER (series = 'us_residents_entering_by_air') AS americans_arriving
    FROM raw.statcan_traveller GROUP BY ALL
)
SELECT t.*, b.canadians_returning, b.americans_arriving
FROM t100 t LEFT JOIN border b USING (month);

-- T-100 passengers against Statistics Canada's airport counts. Totals should be close for direct flights.
CREATE OR REPLACE TABLE canada_airport_check AS
WITH names (airport, statcan_name) AS (VALUES
    ('ALL', 'Canada'),
    ('YYZ', 'Toronto/Lester B Pearson International, Ontario'),
    ('YVR', 'Vancouver International, British Columbia'),
    ('YUL', 'Montréal/Pierre Elliott Trudeau International, Quebec'),
    ('YYC', 'Calgary International, Alberta'),
    ('YEG', 'Edmonton International, Alberta'),
    ('YOW', 'Ottawa/Macdonald-Cartier International, Ontario'),
    ('YWG', 'Winnipeg/James Armstrong Richardson International, Manitoba')
), t100 AS (
    SELECT coalesce(canadian_airport, 'ALL') AS airport, year(month) AS year, sum(passengers) AS passengers
    FROM stg_segment_canada
    GROUP BY GROUPING SETS ((canadian_airport, year(month)), (year(month)))
)
SELECT n.airport, s.year, t.passengers AS t100_passengers, s.passengers AS statcan_passengers,
       t.passengers / s.passengers - 1 AS difference
FROM names n
JOIN raw.statcan_airport s ON s.airport = n.statcan_name
JOIN t100 t ON t.airport = n.airport AND t.year = s.year
WHERE s.passengers IS NOT NULL;
