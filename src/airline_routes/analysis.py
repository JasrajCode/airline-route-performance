"""Comparisons, regressions and correlations behind the report.

Values are returned unrounded; report.py rounds them when it writes outputs/results.json.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from .config import CARRIER_NAMES, Settings, month_from_index, month_index, month_name

MIN_FLIGHTS_ROUTE = 500  # for the least punctual routes, about 1.4 flights a day
MIN_FLIGHTS_AIRPORT = 3000
MIN_ROUTES_CITY = 15
FOCUS_AIRPORT = "SAN"  # most common airport among the lowest-ranked routes
MIN_PASSENGERS_VARIANCE = 30_000  # per quarter, for the biggest-mover lists


def records(frame: pd.DataFrame) -> list[dict]:
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def one(con, sql: str) -> dict:
    return records(con.execute(sql).df())[0]


def many(con, sql: str) -> list[dict]:
    return records(con.execute(sql).df())


def label(city_a: str, city_b: str) -> str:
    """Return 'Orlando–San Juan' for 'Orlando, FL' and 'San Juan, PR'."""
    return "–".join(city.split(",")[0].split("/")[0] for city in (city_a, city_b))


def with_labels(rows: list[dict]) -> list[dict]:
    return [{**r, "airline": CARRIER_NAMES[r["carrier"]], "label": label(r["city_a"], r["city_b"])} for r in rows]


# Route profitability


def airlines(con) -> list[dict]:
    rows = many(
        con,
        """
        WITH ranked AS (
            SELECT carrier, count(*) AS ranked_routes, sum((margin > 0)::INT) AS profitable_routes,
                   sum((contribution_margin > 0)::INT) AS covering_routes,
                   corr(rank_bottom_up, rank_top_down) AS method_rank_correlation
            FROM (SELECT *, rank() OVER (PARTITION BY carrier ORDER BY margin) AS rank_bottom_up,
                            rank() OVER (PARTITION BY carrier ORDER BY margin_top_down) AS rank_top_down
                  FROM route_ranking)
            GROUP BY carrier
        ), filed AS (
            SELECT carrier, sum(reported_operating_revenue) AS reported_revenue,
                   sum(reported_operating_expense) AS reported_expense,
                   sum(miscellaneous_revenue) AS miscellaneous_revenue,
                   sum(entity_split_difference) AS entity_split_difference
            FROM reconciliation
            WHERE quarter BETWEEN quarter_label(getvariable('ttm_start')) AND quarter_label(getvariable('as_of'))
            GROUP BY carrier
        )
        SELECT p.carrier, sum(passengers) AS passengers, sum(departures) AS departures, sum(asm) AS asm,
               sum(passengers) / sum(seats) AS load_factor, sum(asm) / sum(seats) AS seat_stage_length,
               sum(revenue) AS revenue, sum(variable_cost) AS variable_cost, sum(total_cost) AS total_cost,
               1 - sum(total_cost) / sum(revenue) AS margin, 1 - sum(variable_cost) / sum(revenue) AS contribution_margin,
               sum(revenue) / sum(rpm) AS yield, sum(revenue) / sum(asm) AS rasm, sum(total_cost) / sum(asm) AS casm,
               sum(total_cost - fuel) / sum(asm) AS casm_ex_fuel, sum(revenue) / sum(passengers) AS revenue_per_passenger,
               any_value(COLUMNS(r.* EXCLUDE (carrier))), any_value(COLUMNS(f.* EXCLUDE (carrier)))
        FROM route_pnl p JOIN ranked r USING (carrier) JOIN filed f USING (carrier)
        GROUP BY p.carrier ORDER BY revenue DESC""",
    )
    return [{"name": CARRIER_NAMES[r["carrier"]], **r} for r in rows]


def reconciliation(con) -> list[dict]:
    """Tie the route estimates to each airline's filed totals, with unallocated amounts as separate lines."""
    rows = many(
        con,
        """
        SELECT carrier, sum(route_ticket_revenue + route_fee_revenue) AS route_revenue, sum(miscellaneous_revenue) AS loyalty_and_other,
               sum(regional_partner_revenue) AS regional_revenue, sum(canada_revenue + cargo_and_other_revenue) AS other_revenue,
               sum(reported_operating_revenue) AS reported_revenue, sum(route_cost) AS route_cost,
               sum(regional_partner_expense) AS regional_cost, sum(other_flying_cost) AS other_flying_cost,
               sum(entity_split_difference) AS split_difference, sum(reported_operating_expense) AS reported_cost,
               round(max(abs(unexplained_cost))) AS largest_unexplained_cost
        FROM reconciliation
        WHERE quarter BETWEEN quarter_label(getvariable('ttm_start')) AND quarter_label(getvariable('as_of'))
        GROUP BY carrier ORDER BY route_revenue DESC""",
    )
    return [{**r, "name": CARRIER_NAMES[r["carrier"]]} for r in rows]


def routes(con) -> dict:
    columns = """carrier, route, city_a, city_b, distance, margin, margin_top_down, profit, revenue, load_factor,
                 yield, revenue_per_passenger, passengers, departures, rivals, is_new"""
    facts = one(
        con,
        """
        SELECT count(*) AS ranked, sum((margin > 0)::INT) AS profitable, sum((contribution_margin > 0)::INT) AS covering,
               sum((margin_top_down > 0)::INT) AS profitable_top_down,
               sum((robust_group = 'best')::INT) AS robust_best, sum((robust_group = 'worst')::INT) AS robust_worst,
               median(fare_sampling_error) AS fare_error_median, quantile_cont(fare_sampling_error, 0.95) AS fare_error_p95
        FROM route_ranking""",
    )
    dropped = one(
        con,
        """
        SELECT count(*) FILTER (is_big_enough AND NOT is_ranked) AS dropped_by_split_rule,
               sum(revenue) FILTER (is_big_enough AND NOT is_ranked) / sum(revenue) AS dropped_revenue_share,
               sum(revenue) FILTER (is_ranked) / sum(revenue) AS ranked_revenue_share
        FROM route_pnl""",
    )
    # Only routes that all three methods place in the same fifth.
    ends = {
        name: with_labels(
            many(con, f"SELECT {columns} FROM route_driver WHERE robust_group = '{name}' ORDER BY margin {order} LIMIT 10")
        )
        for name, order in (("best", "DESC"), ("worst", "ASC"))
    }
    return {**facts, **dropped, **ends}


def city_gaps(con) -> dict[str, list[dict]]:
    """Return the cities furthest below and above their airline's average margin.

    The gap is estimated profit minus the profit at the airline's average margin. Airlines are compared with
    themselves because they book loyalty income differently. Each route counts towards both of its cities.
    """
    cities = many(
        con,
        f"""
        WITH gap AS (
            SELECT city_a, city_b, revenue, profit,
                   profit - revenue * sum(profit) OVER w / sum(revenue) OVER w AS gap,
                   revenue - total_cost_top_down
                       - revenue * sum(revenue - total_cost_top_down) OVER w / sum(revenue) OVER w AS gap_top_down
            FROM route_ranking WINDOW w AS (PARTITION BY carrier)
        ), ends AS (SELECT city_a AS city, * FROM gap UNION ALL SELECT city_b, * FROM gap)
        SELECT city, count(*) AS routes, sum(profit) / sum(revenue) AS margin, sum(gap) AS gap, sum(gap_top_down) AS gap_top_down
        FROM ends GROUP BY city HAVING count(*) >= {MIN_ROUTES_CITY}
           AND sign(sum(gap)) = sign(sum(gap_top_down))        -- both cost methods must agree on the direction
        ORDER BY gap""",
    )
    return {"below_average": cities[:5], "above_average": cities[::-1][:5]}


def city_focus(con, airport: str) -> list[dict]:
    """Compare seat growth and margins at one airport with the rest of each airline's network."""
    rows = many(
        con,
        f"""
        WITH seats AS (
            SELECT carrier, '{airport}' IN (origin, dest) AS here, month >= getvariable('ttm_start') AS is_after, sum(seats) AS seats
            FROM stg_segment
            WHERE carrier IN ('AS', 'WN', 'F9') AND is_domestic AND service_class = 'F'
              AND month >= getvariable('ttm_start') - INTERVAL 12 MONTH
            GROUP BY ALL
        ), growth AS (
            SELECT carrier,
                   sum(seats) FILTER (here AND is_after) / sum(seats) FILTER (here AND NOT is_after) - 1 AS seat_growth_here,
                   sum(seats) FILTER (is_after) / sum(seats) FILTER (NOT is_after) - 1 AS seat_growth_everywhere
            FROM seats GROUP BY carrier
        ), margins AS (
            SELECT carrier,
                   count(*) FILTER (here) AS routes_here, sum(is_new::INT) FILTER (here) AS new_routes_here,
                   sum(profit) FILTER (here) AS profit_here,
                   sum(profit) FILTER (here) / sum(revenue) FILTER (here) AS margin_here,
                   sum(profit) FILTER (NOT here) / sum(revenue) FILTER (NOT here) AS margin_elsewhere,
                   sum(revenue * margin_top_down) FILTER (here) / sum(revenue) FILTER (here) AS margin_here_top_down,
                   sum(revenue * margin_top_down) FILTER (NOT here) / sum(revenue) FILTER (NOT here) AS margin_elsewhere_top_down,
                   -- Same comparison without new routes.
                   sum(profit) FILTER (here AND NOT is_new) / sum(revenue) FILTER (here AND NOT is_new) AS established_margin_here,
                   sum(profit) FILTER (NOT here AND NOT is_new) / sum(revenue) FILTER (NOT here AND NOT is_new) AS established_margin_elsewhere,
                   sum(revenue * margin_top_down) FILTER (here AND NOT is_new) / sum(revenue) FILTER (here AND NOT is_new)
                       AS established_margin_here_top_down,
                   sum(revenue * margin_top_down) FILTER (NOT here AND NOT is_new) / sum(revenue) FILTER (NOT here AND NOT is_new)
                       AS established_margin_elsewhere_top_down
            FROM (SELECT *, '{airport}' IN (split_part(route, '-', 1), split_part(route, '-', 2)) AS here FROM route_driver)
            GROUP BY carrier
        )
        SELECT * FROM growth JOIN margins USING (carrier) ORDER BY routes_here DESC""",
    )
    return [{**r, "airline": CARRIER_NAMES[r["carrier"]]} for r in rows]


def new_routes(con) -> dict:
    airports = many(
        con,
        """
        SELECT airport, count(*) AS routes FROM (SELECT unnest(string_split(route, '-')) AS airport FROM route_driver WHERE is_new)
        GROUP BY airport ORDER BY routes DESC, airport LIMIT 5""",
    )
    return {"airports": airports} | one(
        con,
        """
        SELECT sum(is_new::INT) AS routes, median(margin) FILTER (is_new) AS median_margin,
               median(margin) FILTER (NOT is_new) AS median_margin_established,
               avg((margin_fifth = 5)::INT) FILTER (is_new) AS share_in_worst_fifth,
               avg((margin_fifth = 1)::INT) FILTER (is_new) AS share_in_best_fifth
        FROM route_driver""",
    )


def fifths(con, margin: str) -> list[dict]:
    """Split routes into five equal groups by margin. Rates are calculated from totals."""
    return many(
        con,
        f"""
        SELECT fifth, count(*) AS routes, 1 - sum(cost) / sum(revenue) AS margin,
               sum(passengers) / sum(seats) AS load_factor, sum(revenue) / sum(rpm) AS yield,
               sum(revenue) / sum(passengers) AS revenue_per_passenger, median(distance) AS median_distance,
               avg(hhi) AS hhi, avg(rivals) AS rivals, sum(late_share * ontime_flights) / sum(ontime_flights) AS late_share
        FROM (SELECT *, revenue * (1 - {margin}) AS cost, ntile(5) OVER (ORDER BY {margin} DESC) AS fifth FROM route_driver)
        GROUP BY fifth ORDER BY fifth""",
    )


def fare_vs_normal(d: pd.DataFrame) -> pd.Series:
    """Return each route's yield relative to its airline's fitted yield at that distance (0.10 = 10% above)."""
    data = pd.DataFrame({"carrier": d["carrier"], "miles": np.log(d["distance"]), "fare": np.log(d["yield"])})
    return np.exp(smf.ols("fare ~ C(carrier) + miles", data).fit().resid) - 1


def margin_split(d: pd.DataFrame, cost: str) -> dict[str, float]:
    """Decompose the variance of route margins into shares that sum to 1.

    log(revenue / cost) = log(yield) + log(load factor) - log(unit cost). Yield and unit cost both fall with
    distance, so each is split into a fitted component for airline and distance, and a residual. A share is the
    component's covariance with the total, divided by the total's variance.
    """
    data = pd.DataFrame(
        {
            "carrier": d["carrier"],
            "miles": np.log(d["distance"]),
            "fare": np.log(d["revenue"] / d["rpm"]),
            "unit_cost": np.log(d[cost] / d["asm"]),
            "load": np.log(d["rpm"] / d["asm"]),
        }
    )
    fare = smf.ols("fare ~ C(carrier) + miles", data).fit()
    unit = smf.ols("unit_cost ~ C(carrier) + miles", data).fit()
    distance = (fare.params["miles"] - unit.params["miles"]) * data["miles"]
    parts = {
        "fare_for_distance": fare.resid,
        "distance": distance,
        "airline": fare.fittedvalues - unit.fittedvalues - distance,
        "load_factor": data["load"],
        "unit_cost": -unit.resid,
    }
    total = data["fare"] + data["load"] - data["unit_cost"]
    return {name: float(np.cov(part, total)[0, 1] / total.var()) for name, part in parts.items()}


def effect(d: pd.DataFrame, outcome: str, term: str, others: str) -> dict[str, float]:
    """Return one OLS coefficient with its 95% confidence interval, clustered by city pair."""
    groups = pd.factorize(d["city_pair"])[0]
    fit = smf.ols(f"{outcome} ~ {term} + {others}", d).fit(cov_type="cluster", cov_kwds={"groups": groups})
    low, high = fit.conf_int().loc[term]
    return {"effect": float(fit.params[term]), "low": float(low), "high": float(high), "p": float(fit.pvalues[term])}


def drivers(con) -> dict:
    d = con.execute("SELECT * FROM route_driver ORDER BY carrier, route").df()
    d["total_cost_top_down"] = d["revenue"] * (1 - d["margin_top_down"])
    d["log2_distance"], d["log_yield"] = np.log2(d["distance"]), np.log(d["yield"])
    controls = "log2_distance + C(carrier)"
    bands = many(
        con,
        """
        SELECT CASE WHEN load_factor >= 0.85 THEN 'over 85% full' WHEN load_factor < 0.65 THEN 'under 65% full'
                    ELSE 'between' END AS band, count(*) AS routes, median(margin) AS median_margin,
               median(margin_top_down) AS median_margin_top_down
        FROM route_driver GROUP BY band ORDER BY band""",
    )
    return {
        "fifths": fifths(con, "margin"),
        "fifths_top_down": fifths(con, "margin_top_down"),
        "split": margin_split(d, "total_cost"),
        "split_top_down": margin_split(d, "total_cost_top_down"),
        "load_factor_bands": bands,
        "one_more_rival": {
            name: effect(d, name, "rivals", controls) for name in ("log_yield", "load_factor", "margin", "margin_top_down")
        },
        "double_distance": {
            name: effect(d, name, "log2_distance", "rivals + C(carrier)") for name in ("margin", "margin_top_down")
        },
    }


# Variance


def spirit_exit(con) -> dict:
    """Estimate the extra fare increase on routes Spirit served. Association only, not a causal estimate."""
    d = con.execute("""
        SELECT carrier, passengers_before, distance, 100 * ln(revenue_per_passenger_after / revenue_per_passenger_before) AS fare_rise,
               100 * ln(seats_after / seats_before) AS seat_growth, (spirit_seat_share >= 0.05)::INT AS had_spirit
        FROM route_variance
        WHERE NOT flown_by_hawaiian_before AND least(passengers_before, passengers_after) >= 5000
          AND least(sample_before, sample_after) >= 300 ORDER BY carrier, route""").df()
    d["log_distance"] = np.log(d["distance"])
    formula = "fare_rise ~ had_spirit + log_distance + seat_growth + C(carrier)"
    fits = {
        "unweighted": smf.ols(formula, d).fit(cov_type="HC3"),
        "weighted_by_passengers": smf.wls(formula, d, weights=d["passengers_before"]).fit(cov_type="HC3"),
    }
    medians = (np.exp(d.groupby(["carrier", "had_spirit"])["fare_rise"].median() / 100) - 1).unstack()
    return {
        "routes": len(d),
        "routes_with_spirit": int(d["had_spirit"].sum()),
        "extra_rise": {
            name: {
                "effect": float(f.params["had_spirit"]) / 100,
                "low": float(f.conf_int().loc["had_spirit", 0]) / 100,
                "high": float(f.conf_int().loc["had_spirit", 1]) / 100,
            }
            for name, f in fits.items()
        },
        "median_rise": {c: {"with_spirit": float(row[1]), "without_spirit": float(row[0])} for c, row in medians.iterrows()},
    }


def variance(con, settings: Settings) -> dict:
    airline = {r["carrier"]: r for r in many(con, "SELECT * FROM airline_variance ORDER BY carrier")}
    for row in airline.values():
        row["revenue_growth"] = row["revenue_after"] / row["revenue_before"] - 1
        row["asm_growth"] = row["asm_after"] / row["asm_before"] - 1
    filed = many(
        con,
        f"""
        SELECT carrier, quarter, sum(reported_operating_revenue - reported_operating_expense) AS operating_result
        FROM reconciliation WHERE quarter IN ('{settings.prior_year_quarter}', '{settings.current_quarter}')
        GROUP BY ALL ORDER BY quarter""",
    )
    for row in filed:
        when = "before" if row["quarter"] == settings.prior_year_quarter else "after"
        airline[row["carrier"]][f"filed_result_{when}"] = row["operating_result"]
    filing_gap = dict(
        con.execute(f"""
        SELECT carrier, max(abs(entity_split_difference / reported_operating_expense)) FROM reconciliation
        WHERE quarter IN ('{settings.prior_year_quarter}', '{settings.current_quarter}') GROUP BY carrier ORDER BY carrier""").fetchall()
    )
    # Average fare from the airline's accounts and from the ticket survey.
    fares = many(
        con,
        f"""
        WITH survey AS (
            SELECT carrier, quarter, sum(survey_fare * passengers) / sum(passengers) FILTER (survey_fare IS NOT NULL) AS survey
            FROM revenue_base GROUP BY ALL
        ), accounts AS (
            SELECT carrier, quarter, sum(reported_ticket_revenue) / sum(passengers) AS accounts
            FROM revenue_scale JOIN (SELECT DISTINCT filing_carrier, carrier FROM revenue_base) USING (filing_carrier) GROUP BY ALL
        )
        SELECT carrier, quarter, survey, accounts FROM survey JOIN accounts USING (carrier, quarter)
        WHERE quarter IN ('{settings.prior_year_quarter}', '{settings.current_quarter}') ORDER BY quarter""",
    )
    for row in fares:
        when = "before" if row["quarter"] == settings.prior_year_quarter else "after"
        airline[row["carrier"]] |= {f"{source}_fare_{when}": row[source] for source in ("survey", "accounts")}
    moved = f"""SELECT * FROM route_variance WHERE NOT flown_by_hawaiian_before
                AND least(passengers_before, passengers_after) >= {MIN_PASSENGERS_VARIANCE}
                ORDER BY profit_after - profit_before"""
    fell, rose = (with_labels(many(con, f"{moved} {order} LIMIT 5")) for order in ("ASC", "DESC"))
    # Aircraft type with the largest increase in Frontier flights.
    fleet = one(
        con,
        f"""
        SELECT aircraft_family AS code, coalesce(sum(departures) FILTER (quarter = '{settings.prior_year_quarter}'), 0) AS flights_before,
               coalesce(sum(departures) FILTER (quarter = '{settings.current_quarter}'), 0) AS flights_after
        FROM stg_segment
        WHERE carrier = 'F9' AND is_domestic AND service_class = 'F' AND quarter IN ('{settings.prior_year_quarter}', '{settings.current_quarter}')
        GROUP BY code ORDER BY flights_after - flights_before DESC LIMIT 1""",
    )
    fleet["growth"] = fleet["flights_after"] / fleet["flights_before"] - 1
    # Seats by airline on the route with the largest fall in profit.
    seats = many(
        con,
        f"""
        SELECT brand, coalesce(sum(seats) FILTER (quarter = '{settings.prior_year_quarter}'), 0) AS seats_before,
               coalesce(sum(seats) FILTER (quarter = '{settings.current_quarter}'), 0) AS seats_after
        FROM route_brand_traffic WHERE route = '{fell[0]["route"]}' GROUP BY brand
        HAVING greatest(seats_before, seats_after) > 5000 ORDER BY seats_before DESC""",
    )
    return {
        "before": settings.prior_year_quarter,
        "after": settings.current_quarter,
        "airlines": airline,
        "filing_gap": filing_gap,
        "biggest_change": max(airline, key=lambda c: abs(airline[c]["revenue_growth"])),
        "routes_fell": fell,
        "routes_rose": rose,
        "fell_furthest_seats": seats,
        "fleet": fleet,
        "spirit_exit": spirit_exit(con),
    }


# Reliability


def partial_correlation(d: pd.DataFrame, x: str, y: str, controls: str = "C(carrier)") -> dict[str, float]:
    """Correlation after removing airline effects, with a bootstrapped 95% interval."""
    a, b = (smf.ols(f"{name} ~ {controls}", d).fit().resid.to_numpy() for name in (x, y))
    draws = np.random.default_rng(0).integers(0, len(a), (2000, len(a)))
    samples = [np.corrcoef(a[i], b[i])[0, 1] for i in draws]
    low, high = np.percentile(samples, [2.5, 97.5])
    return {"r": float(np.corrcoef(a, b)[0, 1]), "low": float(low), "high": float(high)}


def reliability(con, settings: Settings) -> dict:
    d = con.execute("SELECT * FROM route_driver WHERE ontime_flights >= 200 ORDER BY carrier, route").df()
    by_airline = many(
        con,
        """
        SELECT * EXCLUDE (minutes_carrier, minutes_late_aircraft, minutes_airspace, minutes_weather, minutes_security),
               minutes_carrier / total AS cause_airline, minutes_late_aircraft / total AS cause_late_aircraft,
               minutes_airspace / total AS cause_airspace, minutes_weather / total AS cause_weather
        FROM (SELECT *, minutes_carrier + minutes_late_aircraft + minutes_airspace + minutes_weather + minutes_security AS total
              FROM airline_reliability) ORDER BY carrier, period DESC""",
    )
    airports = many(con, f"SELECT * FROM airport_reliability WHERE flights >= {MIN_FLIGHTS_AIRPORT} ORDER BY late_share DESC")
    worst_routes = many(
        con,
        f"""
        SELECT carrier, route, city_a, city_b, ontime_flights, late_share, cancelled_share, margin, load_factor
        FROM route_driver WHERE ontime_flights >= {MIN_FLIGHTS_ROUTE} ORDER BY late_share DESC LIMIT 10""",
    )

    # Largest increases in late arrivals: latest six months against the same months a year earlier.
    end = month_index(settings.as_of)
    start, year_ago_start, year_ago_end = (month_from_index(end - k) for k in (5, 17, 12))
    change = many(
        con,
        f"""
        WITH ends AS (SELECT origin AS airport, * EXCLUDE (origin, dest) FROM stg_ontime
                      UNION ALL SELECT dest, * EXCLUDE (origin, dest) FROM stg_ontime),
        both_years AS (
            SELECT airport, carrier IN ('AS', 'WN', 'F9') AS is_focus, month >= DATE '{start}-01' AS is_after,
                   sum(arrivals) AS arrivals, sum(arrived_late) AS late, sum(flights) AS flights, sum(minutes_airspace) AS airspace,
                   sum(minutes_carrier + minutes_late_aircraft + minutes_airspace + minutes_weather + minutes_security) AS minutes
            FROM ends WHERE month >= DATE '{start}-01' OR month BETWEEN DATE '{year_ago_start}-01' AND DATE '{year_ago_end}-01'
            GROUP BY ALL
        )
        SELECT airport,
               sum(late) FILTER (is_focus AND NOT is_after) / sum(arrivals) FILTER (is_focus AND NOT is_after) AS late_before,
               sum(late) FILTER (is_focus AND is_after) / sum(arrivals) FILTER (is_focus AND is_after) AS late_after,
               sum(late) FILTER (NOT is_after) / sum(arrivals) FILTER (NOT is_after) AS all_airlines_late_before,
               sum(late) FILTER (is_after) / sum(arrivals) FILTER (is_after) AS all_airlines_late_after,
               sum(airspace) FILTER (NOT is_after) / sum(minutes) FILTER (NOT is_after) AS airspace_share_before,
               sum(airspace) FILTER (is_after) / sum(minutes) FILTER (is_after) AS airspace_share_after
        FROM both_years GROUP BY airport
        HAVING sum(flights) FILTER (is_focus AND is_after) >= {MIN_FLIGHTS_AIRPORT}
           AND sum(flights) FILTER (is_focus AND NOT is_after) >= {MIN_FLIGHTS_AIRPORT}
        ORDER BY late_after - late_before DESC LIMIT 5""",
    )
    return {
        "airlines": by_airline,
        "worst_airports": airports[:10],
        "best_airports": airports[::-1][:5],
        "most_cancelled_airport": max(airports, key=lambda a: a["cancelled_share"]),
        "worst_routes": with_labels(worst_routes),
        "biggest_rise": change,
        "rise_from": start,
        "routes_compared": len(d),
        "correlation": {
            x: {y: partial_correlation(d, x, y) for y in ("margin", "margin_top_down", "load_factor")}
            for x in ("late_share", "cancelled_share")
        },
    }


# Canada-US


def canada(con, settings: Settings) -> dict:
    after, before = settings.current_quarter, settings.prior_year_quarter
    rows = con.execute(f"SELECT * FROM canada_change WHERE quarter IN ('{before}', '{after}')").df()
    rows["growth"] = rows["passengers_after"] / rows["passengers_before"] - 1
    rows["seat_growth"] = rows["seats_after"] / rows["seats_before"] - 1

    def cut(name: str) -> dict[str, list[dict]]:
        part = rows[rows["cut"] == name].sort_values("passengers_before", ascending=False)
        return {q: records(g.drop(columns=["cut", "quarter"])) for q, g in part.groupby("quarter")}

    busiest = [r["name"] for r in cut("airport")[after][:6]]
    airports = {q: [r for r in group if r["name"] in busiest] for q, group in cut("airport").items()}
    check = many(con, "SELECT * FROM canada_airport_check ORDER BY year, airport")
    border = (
        con.execute("""SELECT quarter_label(month) AS quarter, sum(canadians_returning) AS canadians_returning,
                                   sum(americans_arriving) AS americans_arriving
                            FROM canada_month GROUP BY quarter""")
        .df()
        .set_index("quarter")
    )
    two_years_ago = f"{int(before[:4]) - 1}{before[4:]}"
    total = {q: r[0] for q, r in cut("total").items()}
    return {
        "before": before,
        "after": after,
        "two_years_ago": two_years_ago,
        "total": total,
        "still_missing": total[after]["passengers_after"] / total[before]["passengers_before"] - 1,
        "border": {
            who: {
                "first": float(border.loc[before, who] / border.loc[two_years_ago, who] - 1),
                "second": float(border.loc[after, who] / border.loc[before, who] - 1),
            }
            for who in border.columns
        },
        "airlines": cut("airline"),
        "airports": airports,
        "statcan_check": check,
        "statcan_total_gap": max(abs(r["difference"]) for r in check if r["airport"] == "ALL"),
    }


def period(con, settings: Settings) -> dict:
    counts = one(
        con,
        """
        SELECT (SELECT sum(rows) FROM raw.ingest_audit WHERE source = 'db1c') AS tickets,
               (SELECT sum(rows) FROM raw.ingest_audit WHERE source = 'ontime') AS flights,
               (SELECT count(*) FROM raw.t100_domestic) AS t100_rows""",
    )
    return {
        "text": settings.period,
        "start": month_name(settings.ttm_start),
        "end": month_name(settings.as_of),
        "history_start": month_name(settings.history_start),
        "fares_start": month_name(settings.fares_start),
        **counts,
    }


def run(con, settings: Settings) -> dict:
    return {
        "period": period(con, settings),
        "airlines": airlines(con),
        "reconciliation": reconciliation(con),
        "routes": routes(con),
        "new_routes": new_routes(con),
        "cities": city_gaps(con),
        "focus_airport": {"airport": FOCUS_AIRPORT, "airlines": city_focus(con, FOCUS_AIRPORT)},
        "drivers": drivers(con),
        "variance": variance(con, settings),
        "reliability": reliability(con, settings),
        "canada": canada(con, settings),
    }
