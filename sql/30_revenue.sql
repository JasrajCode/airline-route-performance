-- Estimated revenue by route.
--
-- 1. Average fare per flight, from the 40% ticket survey (net of tax).
-- 2. x passengers on that flight, from T-100 (every passenger, not a sample).
-- 3. Scaled so each airline's total equals the ticket revenue it reported to the government.
-- 4. Bag and change fees, which the survey does not cover, spread evenly per passenger.

-- Connecting fares are split between flights by distance, the usual convention. Calculated once per distinct
-- airport sequence.
CREATE OR REPLACE TABLE trip_leg AS
WITH paths AS (
    SELECT DISTINCT airports FROM stg_ticket
    WHERE list_has_any(op_carriers, ['AS', 'HA', 'WN', 'F9']) AND len(op_carriers) = len(airports) - 1
), legs AS (
    SELECT airports, unnest(range(1, len(airports))) AS leg FROM paths
), measured AS (
    SELECT l.airports, l.leg, l.airports[l.leg] AS origin, l.airports[l.leg + 1] AS dest,
           coalesce(d.miles, great_circle_miles(a.latitude, a.longitude, b.latitude, b.longitude)) AS miles
    FROM legs l
    LEFT JOIN dim_distance d ON d.origin = l.airports[l.leg] AND d.dest = l.airports[l.leg + 1]
    LEFT JOIN dim_airport a ON a.airport = l.airports[l.leg]
    LEFT JOIN dim_airport b ON b.airport = l.airports[l.leg + 1]
)
SELECT *,
       miles / sum(miles) OVER (PARTITION BY airports)              AS distance_share,
       -- Sensitivity test: a square-root split, which gives short legs a larger share.
       sqrt(miles) / sum(sqrt(miles)) OVER (PARTITION BY airports)  AS root_distance_share
FROM measured;

CREATE OR REPLACE TABLE route_fare AS
SELECT
    t.op_carriers[l.leg]                                        AS filing_carrier,
    route_key(l.origin, l.dest)                                 AS route,
    t.quarter,
    sum(t.passengers)                                           AS surveyed_passengers,
    sum(t.passengers) FILTER (t.fare_status = 'paid')           AS paying_passengers,
    sum(t.passengers) FILTER (t.fare_status = 'tax_only')       AS award_passengers,
    sum(t.passengers) FILTER (len(t.op_carriers) > 1)           AS connecting_passengers,
    sum(t.passengers_late_booking) FILTER (t.fare_status = 'paid') AS late_booking_passengers,
    sum(t.net * l.distance_share) FILTER (t.fare_status = 'paid')      AS survey_revenue,
    sum(t.net * l.root_distance_share) FILTER (t.fare_status = 'paid') AS survey_revenue_root,
    sum(t.net_squared * l.distance_share ^ 2) FILTER (t.fare_status = 'paid') AS survey_revenue_squared
FROM stg_ticket t
JOIN trip_leg l ON l.airports = t.airports
WHERE t.op_carriers[l.leg] IN ('AS', 'HA', 'WN', 'F9')
  AND t.fare_status IN ('paid', 'tax_only')
  AND NOT t.has_via                       -- one-stop flights sold as one flight: no nonstop fare to read
GROUP BY ALL;

-- Every scheduled passenger flight in each airline's domestic books, including the few to Canada.
CREATE OR REPLACE TABLE revenue_base AS
SELECT
    s.filing_carrier, s.carrier, s.route, s.quarter, bool_and(s.is_domestic) AS is_domestic,
    sum(s.passengers) AS passengers, sum(s.rpm) AS rpm,
    -- Award tickets are excluded from the average. Their revenue is booked when points are redeemed and is
    -- already part of the reported total used for scaling.
    CASE WHEN any_value(f.paying_passengers) >= 30
         THEN any_value(f.survey_revenue / f.paying_passengers) END       AS survey_fare,
    CASE WHEN any_value(f.paying_passengers) >= 30
         THEN any_value(f.survey_revenue_root / f.paying_passengers) END  AS survey_fare_root,
    any_value(f.surveyed_passengers)     AS surveyed_passengers,
    any_value(f.paying_passengers)       AS paying_passengers,
    any_value(f.award_passengers)        AS award_passengers,
    any_value(f.connecting_passengers)   AS connecting_passengers,
    any_value(f.late_booking_passengers) AS late_booking_passengers,
    any_value(f.survey_revenue)          AS survey_revenue,
    any_value(f.survey_revenue_squared)  AS survey_revenue_squared
FROM stg_segment s
LEFT JOIN route_fare f USING (filing_carrier, route, quarter)
WHERE s.filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND s.entity = 'D' AND s.service_class = 'F'
  AND s.month >= getvariable('fares_start') AND s.passengers > 0
GROUP BY s.filing_carrier, s.carrier, s.route, s.quarter;

-- Ratio of reported to survey revenue by airline and quarter, per passenger-mile so that routes without a
-- usable fare do not distort it.
CREATE OR REPLACE TABLE revenue_scale AS
WITH survey AS (
    SELECT filing_carrier, quarter,
           sum(passengers) AS passengers, sum(rpm) AS rpm,
           sum(rpm) FILTER (survey_fare IS NOT NULL) AS rpm_with_fare,
           sum(survey_fare * passengers) AS survey_revenue,
           sum(survey_fare_root * passengers) AS survey_revenue_root,
           sum(surveyed_passengers) AS surveyed_passengers, sum(award_passengers) AS award_passengers
    FROM revenue_base GROUP BY ALL
)
SELECT
    s.*, i.ticket_revenue AS reported_ticket_revenue, i.bag_fees, i.change_fees,
    i.ticket_revenue / s.rpm                                              AS reported_yield,
    (i.ticket_revenue / s.rpm) / (s.survey_revenue / s.rpm_with_fare)     AS scale,
    (i.ticket_revenue / s.rpm) / (s.survey_revenue_root / s.rpm_with_fare) AS scale_root,
    (i.bag_fees + i.change_fees) / s.passengers                           AS fees_per_passenger
FROM survey s
JOIN stg_income i ON i.filing_carrier = s.filing_carrier AND i.quarter = s.quarter AND i.entity = 'D';

CREATE OR REPLACE TABLE route_revenue AS
SELECT
    b.filing_carrier, b.carrier, b.route, b.quarter, b.is_domestic, b.passengers, b.rpm,
    -- No usable fare (thin routes, flights to Canada): value the traffic at the airline's average yield.
    coalesce(b.survey_fare * b.passengers * k.scale, b.rpm * k.reported_yield)            AS ticket_revenue,
    coalesce(b.survey_fare_root * b.passengers * k.scale_root, b.rpm * k.reported_yield)  AS ticket_revenue_root,
    b.passengers * k.fees_per_passenger                                                   AS fee_revenue,
    b.survey_fare IS NOT NULL AS has_fare,
    b.surveyed_passengers, b.paying_passengers, b.award_passengers, b.connecting_passengers,
    b.late_booking_passengers, b.survey_revenue, b.survey_revenue_squared
FROM revenue_base b
JOIN revenue_scale k USING (filing_carrier, quarter);
