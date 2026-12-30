-- Monthly passengers on the routes used to test and make the forecast.
--
-- Routes are selected by traffic in the year before the first test quarter. Selecting on current traffic
-- would favour routes that grew during the test.

CREATE OR REPLACE TABLE forecast_input AS
WITH monthly AS (
    SELECT carrier AS market, route, month, sum(passengers) AS passengers, false AS has_gap
    FROM stg_segment
    WHERE carrier IN ('AS', 'WN', 'F9') AND is_domestic AND service_class = 'F'
    GROUP BY ALL
    UNION ALL
    -- Canada-US routes include all airlines. Routes served by Air Canada or Jazz are excluded because each
    -- has a month missing from T-100.
    SELECT 'Canada-US', canadian_airport || '-' || us_airport, month, sum(passengers),
           bool_or(carrier IN ('AC', 'QK', 'RV') AND year(month) >= getvariable('forecast_pool_year'))
    FROM stg_segment_canada
    WHERE service_class = 'F'
    GROUP BY ALL
), route AS (
    SELECT market, route,
           sum(passengers) FILTER (year(month) = getvariable('forecast_pool_year')) AS pool_year_passengers
    FROM monthly
    GROUP BY market, route
    HAVING NOT bool_or(has_gap)
       AND count(*) = datediff('month', getvariable('history_start'), getvariable('as_of')) + 1
), pool AS (
    SELECT *, row_number() OVER (PARTITION BY market ORDER BY pool_year_passengers DESC) AS size_rank
    FROM route
)
SELECT m.market, m.route, p.size_rank, m.month, m.passengers
FROM monthly m JOIN pool p USING (market, route)
WHERE p.size_rank <= CASE WHEN market = 'Canada-US' THEN getvariable('forecast_canada_routes')
                          ELSE getvariable('forecast_routes') END;
