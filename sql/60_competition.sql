-- Competition on each city pair over the trailing 12 months, nonstop flights only.
--
-- HHI (Herfindahl-Hirschman Index) is the sum of squared market shares, here on a 0-1 scale:
-- 1.0 means one airline has the route to itself, 0.5 is an even two-way split.

CREATE OR REPLACE TABLE city_pair_share AS
WITH traffic AS (
    SELECT r.city_pair, b.brand, sum(b.passengers) AS passengers, sum(b.seats) AS seats
    FROM route_brand_traffic b
    JOIN dim_route r USING (route)
    WHERE b.quarter BETWEEN quarter_label(getvariable('ttm_start')) AND quarter_label(getvariable('as_of'))
    GROUP BY ALL
)
SELECT *, passengers / sum(passengers) OVER (PARTITION BY city_pair) AS share FROM traffic;

CREATE OR REPLACE TABLE low_cost_rival (brand VARCHAR);
INSERT INTO low_cost_rival VALUES ('NK'), ('F9'), ('G4'), ('SY'), ('XP'), ('MX');  -- Spirit, Frontier,
                                                                    -- Allegiant, Sun Country, Avelo, Breeze

-- Spirit's share of seats a year earlier. It flew 49,172 scheduled domestic flights in Q3 2025 and none in
-- Q3 2026.
CREATE OR REPLACE TABLE spirit_exposure AS
SELECT r.city_pair,
       coalesce(sum(b.seats) FILTER (b.brand = 'NK'), 0) / sum(b.seats) AS spirit_seat_share
FROM route_brand_traffic b JOIN dim_route r USING (route)
WHERE b.quarter = getvariable('prior_year_quarter')
GROUP BY ALL;

CREATE OR REPLACE TABLE route_competition AS
SELECT
    p.carrier, p.route,
    sum(s.share ^ 2)                                                            AS hhi,
    sum(s.share) FILTER (s.brand = p.carrier)                                   AS own_share,
    count(*) FILTER (s.brand <> p.carrier AND s.share >= 0.05)                  AS rivals,
    coalesce(sum(s.share) FILTER (s.brand <> p.carrier
             AND s.brand IN (SELECT brand FROM low_cost_rival)), 0)             AS low_cost_rival_share,
    coalesce(any_value(x.spirit_seat_share), 0)                                 AS spirit_seat_share
FROM route_pnl p
JOIN city_pair_share s USING (city_pair)
LEFT JOIN spirit_exposure x USING (city_pair)
GROUP BY ALL;
