-- Staging: rename, cast and clean each source.
--
-- Hawaiian merged into Alaska's filings in January 2026. Every table therefore carries two codes:
--   filing_carrier  the airline as it reported (HA until Dec 2025), used to compute cost rates
--   carrier         the airline as analysed (HA counted as AS in every period, a "pro forma" view),
--                   so the merger itself does not show up as growth

CREATE OR REPLACE MACRO reporting_group(code) AS CASE code WHEN 'HA' THEN 'AS' ELSE code END;
CREATE OR REPLACE MACRO quarter_label(d) AS year(d) || 'Q' || quarter(d);
CREATE OR REPLACE MACRO route_key(a, b) AS least(a, b) || '-' || greatest(a, b);

-- Form 41 and T-100 sometimes use different codes for the same aircraft. Hawaiian's freighters are
-- filed as A330-900 (339) and later A330-300 (687) while T-100 has them as A330-200 (696); its 787-9s
-- are filed as 787-10 (837). Without this mapping those costs would match no flights.
CREATE OR REPLACE MACRO aircraft_family(code) AS
    CASE WHEN code IN (339, 687, 696) THEN 696 WHEN code IN (837, 889) THEN 889 ELSE code END;

-- Airports can change code: Palm Beach went from PBI to DJT on August 1, 2026. Old codes are mapped to the
-- current one through the permanent BTS airport id, so a renamed airport keeps one set of routes.
CREATE OR REPLACE TABLE airport_code_change AS
SELECT DISTINCT old.airport AS old_code, latest.airport AS new_code, latest.airport_start_date::DATE AS changed_on
FROM raw.airport_coordinates old
JOIN raw.airport_coordinates latest ON latest.airport_id = old.airport_id AND latest.airport_is_latest = 1
WHERE old.airport <> latest.airport
  AND old.airport_thru_date >= getvariable('history_start')
  AND old.airport NOT IN (SELECT airport FROM raw.airport_coordinates WHERE airport_is_latest = 1);

SET VARIABLE airport_codes = (SELECT map(coalesce(list(old_code), []), coalesce(list(new_code), [])) FROM airport_code_change);
CREATE OR REPLACE MACRO current_code(code) AS coalesce(getvariable('airport_codes')[code], code);

-- T-100: one row per airline x airport pair x aircraft type x service class x month.
CREATE OR REPLACE TABLE stg_segment AS
WITH both_files AS (
    SELECT *, 'US' AS origin_country, 'US' AS dest_country FROM raw.t100_domestic
    UNION ALL BY NAME
    SELECT * FROM raw.t100_us_international
)
SELECT
    unique_carrier                              AS filing_carrier,
    reporting_group(unique_carrier)             AS carrier,
    region                                      AS entity,        -- Form 41 entity the flight belongs to
    make_date(year, month, 1)                   AS month,
    quarter_label(make_date(year, month, 1))    AS quarter,
    current_code(origin)                        AS origin,
    current_code(dest)                          AS dest,
    route_key(current_code(both_files.origin), current_code(both_files.dest)) AS route,
    origin_country = 'US' AND dest_country = 'US' AS is_domestic,
    class                                       AS service_class,  -- F = scheduled passenger service
    aircraft_family(aircraft_type::INT)         AS aircraft_family,
    aircraft_config                             AS cabin,          -- 1 passenger, 2 freighter, 3 mixed
    departures_scheduled,
    departures_performed                        AS departures,
    seats,
    passengers,
    distance,
    ramp_to_ramp / 60.0                         AS block_hours,
    air_time / 60.0                             AS air_hours,
    seats * distance                            AS asm,            -- available seat miles
    passengers * distance                       AS rpm             -- revenue passenger miles
FROM both_files
WHERE make_date(year, month, 1) BETWEEN getvariable('history_start') AND getvariable('as_of');

-- T-100 for Canada-US routes, all airlines including Canadian ones.
CREATE OR REPLACE TABLE stg_segment_canada AS
SELECT
    unique_carrier                              AS carrier,
    unique_carrier_name                         AS carrier_name,
    make_date(year, month, 1)                   AS month,
    CASE WHEN origin_country = 'CA' THEN origin ELSE dest END AS canadian_airport,
    current_code(CASE WHEN origin_country = 'CA' THEN dest ELSE origin END) AS us_airport,
    class                                       AS service_class,
    departures_performed                        AS departures,
    seats,
    passengers,
    distance
FROM raw.t100_canada
WHERE 'US' IN (origin_country, dest_country) AND 'CA' IN (origin_country, dest_country)
  AND make_date(year, month, 1) BETWEEN getvariable('history_start') AND getvariable('as_of');

CREATE OR REPLACE TABLE dim_airport AS
SELECT
    airport,
    display_airport_name                        AS airport_name,
    display_airport_city_name_full              AS city,
    city_market_id,
    display_city_market_name_full               AS city_market,
    airport_state_code                          AS state,
    airport_country_code_iso                    AS country,
    latitude,
    longitude
FROM raw.airport_coordinates
WHERE airport_is_latest = 1
QUALIFY row_number() OVER (PARTITION BY airport ORDER BY airport_is_closed, airport_start_date DESC) = 1;

-- Flown distance for every airport pair: T-100's own figure where the pair is flown nonstop,
-- otherwise the great-circle distance (needed to split fares on connecting trips).
CREATE OR REPLACE TABLE dim_distance AS
SELECT origin, dest, median(distance) AS miles
FROM stg_segment WHERE distance > 0 GROUP BY ALL;

CREATE OR REPLACE MACRO great_circle_miles(lat1, lon1, lat2, lon2) AS
    3958.8 * 2 * asin(sqrt(
        pow(sin(radians(lat2 - lat1) / 2), 2)
        + cos(radians(lat1)) * cos(radians(lat2)) * pow(sin(radians(lon2 - lon1) / 2), 2)));

-- DB1C: 40% sample of tickets, already summed by trip and month at download (sql/ingest).
-- Kept as a view to avoid storing the rows twice.
CREATE OR REPLACE VIEW stg_ticket AS
SELECT
    flight_month                                AS month,
    quarter_label(flight_month)                 AS quarter,
    CASE WHEN list_has_any(string_split(airports, ':'), map_keys(getvariable('airport_codes')))
         THEN list_transform(string_split(airports, ':'), lambda code: current_code(code))
         ELSE string_split(airports, ':') END   AS airports,
    string_split(op_carriers, ':')              AS op_carriers,
    string_split(mkt_carriers, ':')             AS mkt_carriers,
    has_via, fare_status, passengers, gross, tax, net, net_squared, passengers_late_booking
FROM raw.db1c
WHERE flight_month BETWEEN getvariable('fares_start') AND getvariable('as_of');

-- Form 41 P-1.2 (income statement). Filed in thousands of dollars; everything here is in dollars.
CREATE OR REPLACE TABLE stg_income AS
SELECT
    unique_carrier                              AS filing_carrier,
    reporting_group(unique_carrier)             AS carrier,
    region                                      AS entity,
    year || 'Q' || quarter                      AS quarter,
    1000 * coalesce(trans_rev_pax, 0)           AS ticket_revenue,
    1000 * coalesce(prop_bag, 0)                AS bag_fees,
    1000 * coalesce(res_cancel_fees, 0)         AS change_fees,
    1000 * coalesce(trans_revenue, 0)           AS regional_partner_revenue,
    1000 * coalesce(misc_op_rev, 0)             AS miscellaneous_revenue,
    1000 * op_revenues                          AS operating_revenue,
    1000 * coalesce(trans_expenses, 0)          AS regional_partner_expense,
    1000 * op_expenses                          AS operating_expense,
    1000 * op_profit_loss                       AS operating_profit
FROM raw.form41_p12;

-- Form 41 P-5.2 (aircraft operating costs by aircraft type).
CREATE OR REPLACE TABLE stg_aircraft_cost AS
SELECT
    unique_carrier                              AS filing_carrier,
    region                                      AS entity,
    year || 'Q' || quarter                      AS quarter,
    aircraft_type::INT                          AS aircraft_code,
    aircraft_family(aircraft_type::INT)         AS aircraft_family,
    aircraft_config                             AS cabin,
    1000 * coalesce(fuel_fly_ops, 0)            AS fuel,
    1000 * (coalesce(tot_fly_ops, 0) - coalesce(fuel_fly_ops, 0) - coalesce(rental_fly_ops, 0)) AS pilots_and_other_flying,
    1000 * (coalesce(tot_dir_maint, 0) + coalesce(ap_mt_burden, 0)) AS maintenance,
    1000 * (coalesce(tot_air_op_expenses, 0) - coalesce(tot_fly_ops, 0) - coalesce(tot_dir_maint, 0)
            - coalesce(ap_mt_burden, 0) + coalesce(rental_fly_ops, 0)) AS ownership,   -- rent, depreciation
    1000 * coalesce(tot_air_op_expenses, 0)     AS aircraft_cost,
    1000 * coalesce(air_fuels_issued, 0)        AS gallons,
    1000 * coalesce(total_air_hours, 0)         AS filed_air_hours
FROM raw.form41_p52;

-- Form 41 P-7 (operating costs by function).
CREATE OR REPLACE TABLE stg_functional_cost AS
SELECT
    unique_carrier                              AS filing_carrier,
    region                                      AS entity,
    year || 'Q' || quarter                      AS quarter,
    1000 * coalesce(air_op_expense, 0)          AS aircraft_cost,
    1000 * coalesce(fl_att_expense, 0)          AS flight_attendants,
    1000 * (coalesce(pax_svc_expense, 0) - coalesce(fl_att_expense, 0)) AS food_and_cabin,
    1000 * coalesce(air_svc_expense, 0)         AS landing_and_servicing,
    1000 * coalesce(traffic_expense, 0)         AS passenger_handling,
    1000 * coalesce(res_expense, 0)             AS reservations_and_sales,
    1000 * coalesce(ad_expense, 0)              AS advertising,
    1000 * (coalesce(admin_expense, 0) + coalesce(maint_depr, 0) + coalesce(depr_exp_maint, 0)
            + coalesce(amortization, 0))        AS overhead,
    1000 * coalesce(transport_exp, 0)           AS regional_partner_expense,
    1000 * coalesce(total_op_expense, 0)        AS operating_expense
FROM raw.form41_p7;

-- T-2 traffic summary, used only to cross-check T-100. Classes K, V and Z are subtotals of F, G, L
-- and P, so adding every row counts each flight three times. Z is the "all services" total.
CREATE OR REPLACE TABLE stg_t2 AS
SELECT
    unique_carrier                              AS filing_carrier,
    carrier_region                              AS entity,
    year || 'Q' || quarter                      AS quarter,
    sum(avl_seat_miles_320)                     AS asm,
    sum(rev_pax_miles_140)                      AS rpm,
    sum(rev_acrft_dep_perf_510)                 AS departures,
    sum(acrft_hrs_ramptoramp_630)               AS block_hours
FROM raw.t2_aircraft WHERE service_class = 'Z' GROUP BY ALL;

CREATE OR REPLACE TABLE stg_ontime AS
SELECT
    month,
    o.carrier                                   AS filing_carrier,
    reporting_group(o.carrier)                  AS carrier,
    current_code(o.origin)                      AS origin,
    current_code(o.dest)                        AS dest,
    route_key(current_code(o.origin), current_code(o.dest)) AS route,
    o.* EXCLUDE (month, carrier, origin, dest)
FROM raw.ontime o
WHERE month BETWEEN getvariable('history_start') AND getvariable('as_of');
