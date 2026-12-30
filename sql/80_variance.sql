-- What changed between the same quarter in two years, split into price, volume and cost.
--
--   volume      passengers gained or lost, at last year's revenue per passenger
--   price       change in revenue per passenger, on this year's passengers
--   capacity    seat miles added or removed, at last year's cost per seat mile
--   fuel price  change in the price of a gallon, on the gallons used this year
--   aircraft    change in rent and depreciation per seat mile
--   other cost  everything else that changed the cost of a seat mile
--
-- The six effects sum to the change in profit.

CREATE OR REPLACE TABLE airline_quarter AS
SELECT carrier, quarter,
       sum(COLUMNS(* EXCLUDE (carrier, route, quarter, has_fare)))
FROM route_pnl_quarter GROUP BY carrier, quarter;

-- p passengers (or passenger miles), r revenue, a seat miles, c total cost, f fuel cost, g gallons,
-- o ownership cost; 0 is the earlier quarter, 1 the later one.
CREATE OR REPLACE MACRO effects(p0, p1, r0, r1, a0, a1, c0, c1, f0, f1, g0, g1, o0, o1) AS {
    'volume':        (p1 - p0) * r0 / p0,
    'price':         (r1 / p1 - r0 / p0) * p1,
    'capacity':      -(a1 - a0) * c0 / a0,
    'fuel_price':    -(f1 / g1 - f0 / g0) * g1,
    'aircraft_cost': -(o1 / a1 - o0 / a0) * a1,
    'other_cost':    -((c1 / a1 - c0 / a0) * a1 - (f1 / g1 - f0 / g0) * g1 - (o1 / a1 - o0 / a0) * a1)
};

-- Airline level, on passenger miles instead of passengers so a shift to longer routes is not
-- mistaken for a price rise.
CREATE OR REPLACE TABLE airline_variance AS
WITH pair AS (
    SELECT n.carrier, o AS before, n AS after
    FROM airline_quarter n JOIN airline_quarter o USING (carrier)
    WHERE n.quarter = getvariable('current_quarter') AND o.quarter = getvariable('prior_year_quarter')
)
SELECT
    carrier,
    before.revenue AS revenue_before, after.revenue AS revenue_after,
    before.total_cost AS cost_before, after.total_cost AS cost_after,
    before.revenue - before.total_cost AS profit_before,
    after.revenue - after.total_cost   AS profit_after,
    before.passengers AS passengers_before, after.passengers AS passengers_after,
    before.rpm AS rpm_before, after.rpm AS rpm_after,
    before.asm AS asm_before, after.asm AS asm_after,
    before.fuel / before.gallons AS fuel_price_before, after.fuel / after.gallons AS fuel_price_after,
    before.gallons AS gallons_before, after.gallons AS gallons_after,
    unnest(effects(before.rpm, after.rpm, before.revenue, after.revenue, before.asm, after.asm,
                   before.total_cost, after.total_cost, before.fuel, after.fuel,
                   before.gallons, after.gallons, before.ownership, after.ownership))
FROM pair;

CREATE OR REPLACE TABLE route_variance AS
WITH pair AS (
    SELECT n.carrier, n.route, o AS before, n AS after
    FROM route_pnl_quarter n JOIN route_pnl_quarter o USING (carrier, route)
    WHERE n.quarter = getvariable('current_quarter') AND o.quarter = getvariable('prior_year_quarter')
      AND n.has_fare AND o.has_fare
)
SELECT
    p.carrier, p.route, r.distance, r.city_a, r.city_b,
    before.revenue AS revenue_before, after.revenue AS revenue_after,
    before.total_cost AS cost_before, after.total_cost AS cost_after,
    before.revenue - before.total_cost AS profit_before,
    after.revenue - after.total_cost   AS profit_after,
    before.passengers AS passengers_before, after.passengers AS passengers_after,
    before.departures AS departures_before, after.departures AS departures_after,
    before.seats AS seats_before, after.seats AS seats_after,
    before.revenue / before.passengers AS revenue_per_passenger_before,
    after.revenue / after.passengers   AS revenue_per_passenger_after,
    before.total_cost / before.asm AS casm_before, after.total_cost / after.asm AS casm_after,
    before.fuel / before.gallons AS fuel_price_before, after.fuel / after.gallons AS fuel_price_after,
    before.paying_passengers AS sample_before, after.paying_passengers AS sample_after,
    coalesce(x.spirit_seat_share, 0) AS spirit_seat_share,
    -- Hawaiian's 2025 filings show nearly the same hourly cost for every aircraft type, so its routes are
    -- flagged for exclusion from route-level comparisons.
    h.route IS NOT NULL AS flown_by_hawaiian_before,
    unnest(effects(before.passengers, after.passengers, before.revenue, after.revenue, before.asm, after.asm,
                   before.total_cost, after.total_cost, before.fuel, after.fuel,
                   before.gallons, after.gallons, before.ownership, after.ownership))
FROM pair p
JOIN dim_route r USING (route)
LEFT JOIN spirit_exposure x USING (city_pair)
LEFT JOIN (SELECT DISTINCT carrier, route FROM route_traffic
           WHERE filing_carrier = 'HA' AND quarter = getvariable('prior_year_quarter')) h
       ON h.carrier = p.carrier AND h.route = p.route;
