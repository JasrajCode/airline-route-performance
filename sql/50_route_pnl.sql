-- Route profit and loss: estimates, one row per airline x route x quarter.
--
-- Two margins are calculated:
--   contribution      revenue minus the costs that stop if the route is dropped
--   fully allocated   also minus aircraft ownership, advertising and overhead

CREATE OR REPLACE TABLE route_pnl_quarter AS
SELECT
    c.carrier, c.route, c.quarter,
    sum(c.departures) AS departures, sum(c.seats) AS seats, sum(c.passengers) AS passengers,
    sum(c.asm) AS asm, sum(c.rpm) AS rpm, sum(c.block_hours) AS block_hours, sum(c.gallons) AS gallons,
    sum(v.ticket_revenue) AS ticket_revenue, sum(v.fee_revenue) AS fee_revenue,
    sum(v.ticket_revenue + v.fee_revenue) AS revenue,
    sum(v.ticket_revenue_root + v.fee_revenue) AS revenue_root,
    sum(c.fuel) AS fuel, sum(c.pilots) AS pilots, sum(c.maintenance) AS maintenance,
    sum(c.flight_attendants) AS flight_attendants, sum(c.landing_and_servicing) AS landing_and_servicing,
    sum(c.passenger_handling) AS passenger_handling, sum(c.food_and_cabin) AS food_and_cabin,
    sum(c.reservations_and_sales) AS reservations_and_sales,
    sum(c.ownership) AS ownership, sum(c.advertising) AS advertising, sum(c.overhead) AS overhead,
    sum(c.fuel + c.pilots + c.maintenance + c.flight_attendants + c.landing_and_servicing
        + c.passenger_handling + c.food_and_cabin + c.reservations_and_sales) AS variable_cost,
    sum(c.fuel + c.pilots + c.maintenance + c.flight_attendants + c.landing_and_servicing
        + c.passenger_handling + c.food_and_cabin + c.reservations_and_sales
        + c.ownership + c.advertising + c.overhead) AS total_cost,
    bool_and(v.has_fare) AS has_fare,
    sum(v.surveyed_passengers) AS surveyed_passengers, sum(v.paying_passengers) AS paying_passengers,
    sum(v.award_passengers) AS award_passengers, sum(v.connecting_passengers) AS connecting_passengers,
    sum(v.late_booking_passengers) AS late_booking_passengers,
    sum(v.survey_revenue) AS survey_revenue, sum(v.survey_revenue_squared) AS survey_revenue_squared
FROM route_cost c
JOIN route_revenue v
  ON v.filing_carrier = c.filing_carrier AND v.route = c.route AND v.quarter = c.quarter AND v.is_domestic
WHERE c.is_route_flying
GROUP BY ALL;

CREATE OR REPLACE TABLE route_pnl AS
WITH window_total AS (
    SELECT
        carrier, route, count(*) AS quarters,
        sum(COLUMNS(* EXCLUDE (carrier, route, quarter, has_fare))),
        bool_and(has_fare) AS has_fare
    FROM route_pnl_quarter
    WHERE quarter BETWEEN quarter_label(getvariable('ttm_start')) AND quarter_label(getvariable('as_of'))
    GROUP BY carrier, route
), top_down AS (
    -- Cross-check: cost per seat mile falls with the square root of distance, scaled to the same airline
    -- total.
    SELECT carrier, route,
           asm / sqrt(asm / seats) * sum(total_cost) OVER (PARTITION BY carrier)
               / sum(asm / sqrt(asm / seats)) OVER (PARTITION BY carrier) AS total_cost_top_down
    FROM window_total
)
SELECT
    w.*, t.total_cost_top_down,
    r.distance, r.city_a, r.city_b, r.city_pair, r.touches_hawaii, r.within_hawaii,
    w.passengers / w.seats                              AS load_factor,
    w.revenue / w.rpm                                   AS yield,
    w.revenue / w.asm                                   AS rasm,
    w.total_cost / w.asm                                AS casm,
    w.revenue / w.passengers                            AS revenue_per_passenger,
    w.revenue - w.variable_cost                         AS contribution,
    (w.revenue - w.variable_cost) / w.revenue           AS contribution_margin,
    w.revenue - w.total_cost                            AS profit,
    (w.revenue - w.total_cost) / w.revenue              AS margin,
    (w.revenue - t.total_cost_top_down) / w.revenue     AS margin_top_down,
    (w.revenue_root - w.total_cost) / w.revenue_root    AS margin_root_split,
    w.connecting_passengers / w.surveyed_passengers     AS connecting_share,
    w.award_passengers / w.surveyed_passengers          AS award_share,
    w.late_booking_passengers / w.paying_passengers     AS late_booking_share,
    -- Half-width of the 95% sampling interval on the average fare, relative to the fare.
    1.96 * sqrt(greatest(w.survey_revenue_squared / w.paying_passengers
                         - (w.survey_revenue / w.paying_passengers) ^ 2, 0) / w.paying_passengers)
         / (w.survey_revenue / w.paying_passengers)     AS fare_sampling_error,
    w.departures >= getvariable('min_departures')
        AND w.passengers >= getvariable('min_passengers')
        AND w.quarters >= getvariable('min_quarters')
        AND w.paying_passengers >= getvariable('min_fare_sample')
        AND w.has_fare                                  AS is_big_enough,
    is_big_enough
        AND abs(margin - margin_root_split) <= getvariable('max_split_sensitivity') AS is_ranked
FROM window_total w
JOIN top_down t USING (carrier, route)
JOIN dim_route r USING (route);

CREATE OR REPLACE TABLE route_ranking AS
SELECT *,
       row_number() OVER (ORDER BY margin DESC)            AS margin_rank,
       ntile(5) OVER (ORDER BY margin DESC)                AS margin_fifth,
       ntile(5) OVER (ORDER BY margin_top_down DESC)       AS margin_fifth_top_down,
       ntile(5) OVER (ORDER BY margin_root_split DESC)     AS margin_fifth_root_split,
       -- Set only when all three methods place the route in the same fifth.
       CASE WHEN margin_fifth = 1 AND margin_fifth_top_down = 1 AND margin_fifth_root_split = 1 THEN 'best'
            WHEN margin_fifth = 5 AND margin_fifth_top_down = 5 AND margin_fifth_root_split = 5 THEN 'worst'
       END                                                 AS robust_group
FROM route_pnl WHERE is_ranked;

-- Reconciles the route estimates to the airline's filed totals. Unallocated amounts are separate columns.
CREATE OR REPLACE TABLE reconciliation AS
WITH allocated AS (
    SELECT filing_carrier, quarter,
           sum(cost) FILTER (is_route_flying) AS route_cost,
           sum(cost) FILTER (NOT is_route_flying) AS other_flying_cost,
           sum(aircraft_cost) AS aircraft_cost
    FROM (SELECT *, fuel + pilots + maintenance + ownership AS aircraft_cost,
                 fuel + pilots + maintenance + ownership + flight_attendants + landing_and_servicing
                 + passenger_handling + food_and_cabin + reservations_and_sales + advertising + overhead AS cost
          FROM route_cost)
    GROUP BY ALL
), revenue AS (
    SELECT filing_carrier, quarter,
           sum(ticket_revenue) FILTER (is_domestic) AS route_ticket_revenue,
           sum(fee_revenue) FILTER (is_domestic) AS route_fee_revenue,
           sum(ticket_revenue + fee_revenue) FILTER (NOT is_domestic) AS canada_revenue
    FROM route_revenue GROUP BY ALL
)
SELECT
    i.filing_carrier, i.carrier, i.quarter,
    v.route_ticket_revenue, v.route_fee_revenue, coalesce(v.canada_revenue, 0) AS canada_revenue,
    i.regional_partner_revenue,
    i.miscellaneous_revenue,
    i.operating_revenue - i.ticket_revenue - i.bag_fees - i.change_fees - i.regional_partner_revenue
        - i.miscellaneous_revenue                                   AS cargo_and_other_revenue,
    i.operating_revenue                                             AS reported_operating_revenue,
    a.route_cost,
    coalesce(a.other_flying_cost, 0)                                AS other_flying_cost,
    c.aircraft_cost - a.aircraft_cost                               AS entity_split_difference,
    i.regional_partner_expense,
    i.operating_expense                                             AS reported_operating_expense,
    i.operating_expense - (a.route_cost + coalesce(a.other_flying_cost, 0)
        + (c.aircraft_cost - a.aircraft_cost) + i.regional_partner_expense) AS unexplained_cost,
    i.operating_revenue - (v.route_ticket_revenue + v.route_fee_revenue + coalesce(v.canada_revenue, 0)
        + i.regional_partner_revenue + i.miscellaneous_revenue
        + (i.operating_revenue - i.ticket_revenue - i.bag_fees - i.change_fees - i.regional_partner_revenue
           - i.miscellaneous_revenue))                              AS unexplained_revenue
FROM stg_income i
JOIN allocated a USING (filing_carrier, quarter)
JOIN revenue v USING (filing_carrier, quarter)
JOIN stg_functional_cost c ON c.filing_carrier = i.filing_carrier AND c.quarter = i.quarter AND c.entity = 'D'
WHERE i.entity = 'D';
