-- One row per ranked route with the variables used in the driver and reliability analysis.
CREATE OR REPLACE TABLE route_driver AS
WITH year_before AS (
    SELECT carrier, route, sum(seats) AS seats
    FROM stg_segment
    WHERE is_domestic AND service_class = 'F'
      AND month BETWEEN getvariable('ttm_start') - INTERVAL 12 MONTH AND getvariable('ttm_start') - INTERVAL 1 MONTH
    GROUP BY ALL
)
SELECT
    k.carrier, k.route, k.city_a, k.city_b, k.city_pair, k.distance, k.touches_hawaii, k.within_hawaii,
    k.departures, k.seats, k.passengers, k.asm, k.rpm, k.revenue, k.total_cost, k.profit,
    k.margin, k.margin_top_down, k.margin_root_split, k.contribution_margin, k.margin_fifth, k.robust_group,
    k.load_factor, k.yield, k.rasm, k.casm, k.revenue_per_passenger,
    k.seats / k.departures AS seats_per_departure,
    k.connecting_share, k.late_booking_share, k.award_share,
    -- New: under 25% of the current seats in the previous 12 months.
    coalesce(b.seats, 0) < 0.25 * k.seats AS is_new,
    c.hhi, c.own_share, c.rivals, c.low_cost_rival_share, c.spirit_seat_share,
    o.flights AS ontime_flights, o.late_share, o.late_60_share, o.cancelled_share
FROM route_ranking k
JOIN route_competition c USING (carrier, route)
LEFT JOIN route_reliability o USING (carrier, route)
LEFT JOIN year_before b USING (carrier, route);
