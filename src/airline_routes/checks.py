"""Data-quality checks.

Each check runs a query that returns exceptions as (key, detail). Exceptions listed in
config/known_issues.toml are reported as explained. Any other exception stops the refresh.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field

import duckdb

from .config import CONFIG

FOCUS = "('AS', 'WN', 'F9')"


@dataclass(frozen=True)
class Check:
    name: str
    group: str
    question: str
    tested: str  # query for the number of rows examined
    exceptions: str  # query returning (key, detail)
    full_data_only: bool = False  # skipped on sample runs


@dataclass
class Result:
    check: Check
    tested: int
    explained: list[tuple[str, str]] = field(default_factory=list)
    unexplained: list[tuple[str, str]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "FAIL" if self.unexplained else "EXPLAINED" if self.explained else "PASS"


CHECKS = [
    # Completeness
    Check(
        "months_present",
        "Completeness",
        "Does every monthly source cover every month?",
        "SELECT count(*) FROM (SELECT DISTINCT month FROM stg_segment)",
        """WITH expected AS (SELECT unnest(generate_series(DATE '{history_start}', DATE '{as_of}', INTERVAL 1 MONTH))::DATE AS month),
           got AS (SELECT 'T-100' AS source, month FROM stg_segment GROUP BY ALL
                   UNION ALL SELECT 'T-100 Canada', month FROM stg_segment_canada GROUP BY ALL
                   UNION ALL SELECT 'on-time', month FROM stg_ontime GROUP BY ALL
                   UNION ALL SELECT 'DB1C', (month || '-01')::DATE FROM raw.ingest_audit WHERE source = 'db1c')
           SELECT s.source || ' ' || strftime(e.month, '%Y-%m'), 'no rows'
           FROM expected e CROSS JOIN (SELECT DISTINCT source FROM got) s LEFT JOIN got g ON g.source = s.source AND g.month = e.month
           WHERE g.month IS NULL AND NOT (s.source = 'DB1C' AND e.month < DATE '{fares_start}')""",
    ),
    Check(
        "row_counts",
        "Completeness",
        "Is any month's row count more than 25% away from that source's typical month?",
        "SELECT count(*) FROM (SELECT DISTINCT month FROM stg_segment) ",
        """WITH counts AS (SELECT 'T-100' AS source, strftime(month, '%Y-%m') AS month, count(*) AS n FROM stg_segment GROUP BY ALL
                   UNION ALL SELECT source, month, rows FROM raw.ingest_audit),
           typical AS (SELECT source, median(n) AS usual FROM counts GROUP BY source)
           SELECT source || ' ' || month, format('{:,} rows against a typical {:,.0f}', n, usual)
           FROM counts JOIN typical USING (source) WHERE n NOT BETWEEN 0.75 * usual AND 1.25 * usual""",
    ),
    Check(
        "airline_month_missing",
        "Completeness",
        "Did any sizeable airline go missing for a month and then come back?",
        "SELECT count(*) FROM (SELECT DISTINCT filing_carrier, month FROM stg_segment UNION ALL SELECT DISTINCT carrier, month FROM stg_segment_canada)",
        """WITH months AS (
               SELECT 'domestic' AS file, filing_carrier AS airline, month, sum(passengers) AS passengers
               FROM stg_segment WHERE is_domestic AND service_class = 'F' GROUP BY ALL HAVING sum(passengers) > 0
               UNION ALL
               SELECT 'canada', carrier, month, sum(passengers) FROM stg_segment_canada
               WHERE service_class = 'F' GROUP BY ALL HAVING sum(passengers) > 0),
           gaps AS (SELECT *, lead(month) OVER w AS next_month, lead(passengers) OVER w AS next_passengers
                    FROM months WINDOW w AS (PARTITION BY file, airline ORDER BY month))
           SELECT file || ' ' || airline || ' ' || strftime(month + INTERVAL 1 MONTH, '%Y-%m'),
                  format('{:,.0f} passengers the month before, {:,.0f} when it returns', passengers, next_passengers)
           FROM gaps WHERE next_month > month + INTERVAL 1 MONTH AND least(passengers, next_passengers) > 20000""",
    ),
    Check(
        "airport_code_changed",
        "Completeness",
        "Did any airport change its code while it was being served?",
        "SELECT count(DISTINCT origin) FROM raw.t100_domestic",
        """SELECT old_code || ' to ' || new_code, format('{:,.0f} passengers under the old code', sum(t.passengers))
           FROM airport_code_change c JOIN raw.t100_domestic t ON c.old_code IN (t.origin, t.dest)
           WHERE make_date(t.year, t.month, 1) >= DATE '{history_start}' GROUP BY ALL HAVING sum(t.passengers) > 10000""",
    ),
    # Duplicates
    Check(
        "duplicate_segments",
        "Duplicates",
        "Does any T-100 row appear twice?",
        "SELECT count(*) FROM raw.t100_domestic",
        """SELECT unique_carrier || ' ' || origin || '-' || dest || ' ' || year || '-' || month, count(*) || ' copies'
           FROM raw.t100_domestic
           GROUP BY unique_carrier, unique_carrier_entity, carrier, origin, dest, aircraft_type, aircraft_config, class, year, month
           HAVING count(*) > 1""",
    ),
    Check(
        "duplicate_tickets_flights",
        "Duplicates",
        "Does any ticket or flight appear twice in the raw files?",
        "SELECT sum(rows) FROM raw.ingest_audit",
        "SELECT source || ' ' || month, duplicates || ' duplicates' FROM raw.ingest_audit WHERE duplicates > 0",
    ),
    Check(
        "copied_month",
        "Duplicates",
        "Did any airline file the same figures two months running?",
        "SELECT count(*) FROM (SELECT DISTINCT filing_carrier, month FROM stg_segment UNION ALL SELECT DISTINCT carrier, month FROM stg_segment_canada)",
        """WITH segments AS (
               SELECT 'domestic' AS file, unique_carrier AS airline, make_date(year, month, 1) AS month, passengers,
                      hash(origin, dest, aircraft_type, class, departures_performed, seats, passengers, ramp_to_ramp) AS h
               FROM raw.t100_domestic
               UNION ALL
               SELECT 'canada', unique_carrier, make_date(year, month, 1), passengers,
                      hash(origin, dest, aircraft_type, class, departures_performed, seats, passengers, ramp_to_ramp)
               FROM raw.t100_canada),
           prints AS (SELECT file, airline, month, count(*) AS n, bit_xor(h) AS fingerprint, sum(passengers) AS passengers
                      FROM segments GROUP BY ALL)
           SELECT a.file || ' ' || a.airline || ' ' || strftime(a.month, '%Y-%m'),
                  format('all {} rows identical to the month before ({:,.0f} passengers)', a.n, a.passengers)
           FROM prints a JOIN prints b ON b.file = a.file AND b.airline = a.airline AND b.month = a.month - INTERVAL 1 MONTH
                                      AND b.fingerprint = a.fingerprint AND b.n = a.n
           WHERE a.passengers > 10000""",
    ),
    # Missing and impossible values
    Check(
        "missing_values",
        "Impossible values",
        "Are any key T-100 fields blank?",
        "SELECT count(*) FROM stg_segment",
        """SELECT column_name, nulls || ' blank' FROM (
               UNPIVOT (SELECT count(*) - count(origin) AS origin, count(*) - count(dest) AS dest,
                               count(*) - count(seats) AS seats, count(*) - count(passengers) AS passengers,
                               count(*) - count(departures) AS departures, count(*) - count(distance) AS distance,
                               count(*) - count(block_hours) AS block_hours, count(*) - count(aircraft_family) AS aircraft_type
                        FROM stg_segment) ON COLUMNS(*) INTO NAME column_name VALUE nulls) WHERE nulls > 0""",
    ),
    Check(
        "load_factor_over_100",
        "Impossible values",
        "Does any focus-airline flight record carry more passengers than seats?",
        f"SELECT count(*) FROM stg_segment WHERE service_class = 'F' AND carrier IN {FOCUS}",
        f"""SELECT filing_carrier || ' ' || route || ' ' || strftime(month, '%Y-%m'),
                   format('{{:,.0f}} passengers on {{:,.0f}} seats', sum(passengers), sum(seats))
            FROM stg_segment WHERE service_class = 'F' AND carrier IN {FOCUS} AND passengers > seats GROUP BY ALL""",
    ),
    Check(
        "negative_or_zero",
        "Impossible values",
        "Any negative figure, zero distance or passengers without a flight (focus airlines)?",
        f"SELECT count(*) FROM stg_segment WHERE service_class = 'F' AND carrier IN {FOCUS}",
        f"""SELECT 'rows', count(*) || ' rows, ' || sum(passengers)::INT || ' passengers' FROM stg_segment
            WHERE service_class = 'F' AND carrier IN {FOCUS} AND origin <> dest
              AND (least(departures, seats, passengers, distance, block_hours, air_hours) < 0
                   OR distance = 0 OR (passengers > 0 AND departures = 0)) HAVING count(*) > 0""",
    ),
    Check(
        "block_below_air_time",
        "Impossible values",
        "Is time gate-to-gate ever shorter than time in the air?",
        "SELECT count(*) FROM stg_segment",
        """SELECT filing_carrier || ' ' || route || ' ' || strftime(month, '%Y-%m'), count(*) || ' rows'
           FROM stg_segment WHERE air_hours > block_hours GROUP BY ALL""",
    ),
    Check(
        "impossible_speed",
        "Impossible values",
        "Do more than 0.1% of focus-airline records imply an impossible speed (under 100 or over 650 mph)?",
        f"SELECT count(*) FROM stg_segment WHERE service_class = 'F' AND carrier IN {FOCUS} AND air_hours > 0 AND distance > 100",
        f"""WITH speed AS (SELECT distance * departures / air_hours AS mph FROM stg_segment
                          WHERE service_class = 'F' AND carrier IN {FOCUS} AND air_hours > 0 AND distance > 100)
            SELECT 'share', format('{{:.2f}}% of records', 100 * avg((mph NOT BETWEEN 100 AND 650)::INT)) FROM speed
            HAVING avg((mph NOT BETWEEN 100 AND 650)::INT) > 0.001""",
    ),
    Check(
        "tax_above_fare",
        "Impossible values",
        "Is tax ever larger than the ticket price it belongs to?",
        "SELECT sum(passengers)::BIGINT FROM raw.db1c",
        "SELECT 'tickets', sum(passengers)::BIGINT || ' tickets' FROM raw.db1c WHERE fare_status = 'negative' HAVING sum(passengers) > 0",
    ),
    Check(
        "unusable_fares",
        "Impossible values",
        "Are more than 1% of tickets unusable (blank or implausible fare)?",
        "SELECT sum(passengers)::BIGINT FROM raw.db1c",
        """SELECT 'share', format('{:.2f}% of tickets', 100 * sum(passengers) FILTER (fare_status IN ('missing', 'implausible')) / sum(passengers))
           FROM raw.db1c HAVING sum(passengers) FILTER (fare_status IN ('missing', 'implausible')) / sum(passengers) > 0.01""",
    ),
    # Reconciliation between sources
    Check(
        "t100_vs_t2",
        "Reconciliation",
        "T-100 flights vs the airlines' own T-2 summaries: within 0.5%?",
        "SELECT count(*) FROM stg_t2 WHERE entity = 'D' AND filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND quarter >= '{history_quarter}'",
        """WITH t100 AS (SELECT filing_carrier, quarter, sum(asm) AS asm, sum(rpm) AS rpm, sum(departures) AS departures, sum(block_hours) AS block_hours
                         FROM stg_segment WHERE entity = 'D' GROUP BY ALL)
           SELECT a.filing_carrier || ' ' || a.quarter, format('seat miles {:+.2f}%, block hours {:+.2f}%', 100 * (a.asm / b.asm - 1), 100 * (a.block_hours / b.block_hours - 1))
           FROM t100 a JOIN stg_t2 b USING (filing_carrier, quarter) WHERE b.entity = 'D' AND a.filing_carrier IN ('AS', 'HA', 'WN', 'F9')
             AND greatest(abs(a.asm / b.asm - 1), abs(a.rpm / b.rpm - 1), abs(a.departures / b.departures - 1), abs(a.block_hours / b.block_hours - 1)) > 0.005""",
    ),
    Check(
        "ontime_vs_t100",
        "Reconciliation",
        "Flights flown: on-time records vs T-100, within 1%?",
        f"SELECT count(*) FROM (SELECT DISTINCT carrier, year(month), quarter(month) FROM stg_ontime WHERE carrier IN {FOCUS})",
        f"""WITH ontime AS (SELECT carrier, year(month) || 'Q' || quarter(month) AS quarter, sum(flights - cancelled) AS flown
                            FROM stg_ontime WHERE carrier IN {FOCUS} GROUP BY ALL),
            t100 AS (SELECT carrier, quarter, sum(departures) AS departures FROM stg_segment
                     WHERE is_domestic AND service_class = 'F' GROUP BY ALL)
            SELECT carrier || ' ' || quarter, format('{{:+.1f}}%', 100 * (flown / departures - 1)) FROM ontime JOIN t100 USING (carrier, quarter)
            WHERE abs(flown / departures - 1) > 0.01""",
    ),
    Check(
        "tickets_vs_t100",
        "Reconciliation",
        "Surveyed passengers x 2.5 (a 40% sample) vs T-100: within 10%?",
        "SELECT count(*) FROM revenue_scale",
        """SELECT filing_carrier || ' ' || quarter, format('{:+.1f}%; award tickets are {:.1f}% of its sample', 100 * (surveyed_passengers * 2.5 / passengers - 1), 100 * award_passengers / surveyed_passengers)
           FROM revenue_scale WHERE abs(surveyed_passengers * 2.5 / passengers - 1) > 0.10""",
        full_data_only=True,
    ),
    Check(
        "survey_vs_reported_revenue",
        "Reconciliation",
        "Survey ticket revenue vs revenue in the airline's accounts: within 10%?",
        "SELECT count(*) FROM revenue_scale",
        """SELECT filing_carrier || ' ' || quarter, format('survey is {:+.1f}% against the accounts', 100 * (1 / scale - 1))
           FROM revenue_scale WHERE abs(1 / scale - 1) > 0.10""",
    ),
    Check(
        "expense_schedules_agree",
        "Reconciliation",
        "Do the three Form 41 cost schedules give the same totals (within filing rounding)?",
        "SELECT count(*) FROM stg_functional_cost WHERE entity = 'D' AND filing_carrier IN ('AS', 'HA', 'WN', 'F9')",
        """WITH aircraft AS (SELECT filing_carrier, entity, quarter, sum(aircraft_cost) AS cost FROM stg_aircraft_cost GROUP BY ALL)
           SELECT f.filing_carrier || ' ' || f.quarter, format('P-7 vs P-1.2 ${:,.0f}; P-5.2 vs P-7 ${:,.0f}', f.operating_expense - i.operating_expense, a.cost - f.aircraft_cost)
           FROM stg_functional_cost f JOIN stg_income i USING (filing_carrier, entity, quarter) JOIN aircraft a USING (filing_carrier, entity, quarter)
           WHERE f.entity = 'D' AND f.filing_carrier IN ('AS', 'HA', 'WN', 'F9')
             AND greatest(abs(f.operating_expense - i.operating_expense), abs(a.cost - f.aircraft_cost)) > 5000""",
    ),
    Check(
        "aircraft_hours_by_type",
        "Reconciliation",
        "Hours by aircraft type: cost schedule vs T-100, within 10% (types over 1,000 hours)?",
        "SELECT count(*) FROM aircraft_rate",
        """WITH cost AS (SELECT filing_carrier, quarter, aircraft_family, cabin, sum(filed_air_hours) AS filed FROM stg_aircraft_cost GROUP BY ALL),
           flown AS (SELECT filing_carrier, quarter, aircraft_family, cabin, sum(air_hours) AS flown FROM stg_segment GROUP BY ALL)
           SELECT filing_carrier || ' ' || quarter || ' type ' || aircraft_family || CASE WHEN cabin = 2 THEN ' freighter' ELSE '' END,
                  format('{:,.0f} hours filed, {:,.0f} flown', filed, flown)
           FROM cost JOIN flown USING (filing_carrier, quarter, aircraft_family, cabin)
           WHERE filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND quarter >= '{fares_quarter}' AND flown > 1000 AND abs(filed / flown - 1) > 0.10""",
    ),
    Check(
        "fuel_burn_by_books",
        "Reconciliation",
        "Does each aircraft type burn a similar amount of fuel per hour in the domestic books as fleet-wide (within 25%)?",
        "SELECT count(*) FROM aircraft_rate",
        """WITH burn AS (
               SELECT c.filing_carrier, c.quarter, c.aircraft_family, sum(c.gallons) FILTER (c.entity = 'D') AS domestic_gallons, sum(c.gallons) AS gallons
               FROM stg_aircraft_cost c WHERE c.cabin = 1 GROUP BY ALL),
           hours AS (
               SELECT filing_carrier, quarter, aircraft_family, sum(air_hours) FILTER (entity = 'D') AS domestic_hours, sum(air_hours) AS hours
               FROM stg_segment WHERE cabin = 1 GROUP BY ALL)
           SELECT filing_carrier || ' ' || quarter || ' type ' || aircraft_family,
                  format('{:,.0f} gallons an hour in domestic books, {:,.0f} fleet-wide', domestic_gallons / domestic_hours, gallons / hours)
           FROM burn JOIN hours USING (filing_carrier, quarter, aircraft_family)
           WHERE filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND quarter >= '{fares_quarter}' AND domestic_hours > 500
             AND abs((domestic_gallons / domestic_hours) / (gallons / hours) - 1) > 0.25""",
    ),
    Check(
        "one_cost_for_every_type",
        "Reconciliation",
        "Does any airline report the same hourly cost for every aircraft type?",
        "SELECT count(*) FROM (SELECT DISTINCT filing_carrier, quarter FROM aircraft_rate)",
        """WITH hourly AS (SELECT filing_carrier, quarter, aircraft_code, sum(aircraft_cost) / sum(filed_air_hours) AS rate, sum(filed_air_hours) AS hours
                           FROM stg_aircraft_cost WHERE entity = 'D' AND filed_air_hours > 1000 GROUP BY ALL)
           SELECT filing_carrier || ' ' || quarter, format('{} types between ${:,.0f} and ${:,.0f} an hour', count(*), min(rate), max(rate))
           FROM hourly WHERE filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND quarter >= '{fares_quarter}'
           GROUP BY filing_carrier, quarter HAVING count(*) > 2 AND max(rate) / min(rate) < 1.15""",
    ),
    Check(
        "fuel_price_two_schedules",
        "Reconciliation",
        "Fuel price per gallon: monthly fuel report vs aircraft cost schedule, within 2%?",
        "SELECT count(*) FROM revenue_scale",
        """WITH monthly AS (SELECT unique_carrier AS filing_carrier, year || 'Q' || quarter AS quarter, sum(tdomt_cost) / sum(tdomt_gallons) AS price
                            FROM raw.form41_p12a WHERE tdomt_gallons > 0 GROUP BY ALL),
           by_type AS (SELECT filing_carrier, quarter, sum(fuel) / sum(gallons) AS price FROM stg_aircraft_cost WHERE entity = 'D' AND gallons > 0 GROUP BY ALL)
           SELECT filing_carrier || ' ' || quarter, format('${:.2f} in the fuel report, ${:.2f} in the cost schedule', m.price, t.price)
           FROM monthly m JOIN by_type t USING (filing_carrier, quarter)
           WHERE filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND quarter >= '{fares_quarter}' AND abs(m.price / t.price - 1) > 0.02""",
    ),
    Check(
        "canada_vs_statcan",
        "Reconciliation",
        "Canada–US passengers by airport and year: T-100 vs Statistics Canada, within 3%?",
        "SELECT count(*) FROM canada_airport_check",
        """SELECT airport || ' ' || year, format('{:+.1f}%', 100 * difference) FROM canada_airport_check WHERE abs(difference) > 0.03""",
    ),
    # Model totals
    Check(
        "costs_tie_out",
        "Model",
        "Do route costs plus the named leftovers equal each airline's reported cost?",
        "SELECT count(*) FROM reconciliation",
        "SELECT filing_carrier || ' ' || quarter, format('${:,.0f} unexplained', unexplained_cost) FROM reconciliation WHERE abs(unexplained_cost) > 5000",
    ),
    Check(
        "revenue_ties_out",
        "Model",
        "Does route revenue plus the named leftovers equal reported revenue?",
        "SELECT count(*) FROM reconciliation",
        "SELECT filing_carrier || ' ' || quarter, format('${:,.0f} unexplained', unexplained_revenue) FROM reconciliation WHERE abs(unexplained_revenue) > 5000",
    ),
    Check(
        "every_flight_has_a_cost",
        "Model",
        "Is any flying left without an aircraft cost rate, or any aircraft cost left without flights?",
        "SELECT count(*) FROM aircraft_rate",
        """SELECT filing_carrier || ' ' || quarter || ' type ' || aircraft_family, format('{:,.0f} hours with no cost', block_hours)
           FROM aircraft_rate WHERE quarter >= '{fares_quarter}' AND aircraft_cost IS NULL AND block_hours > 100
           UNION ALL
           SELECT c.filing_carrier || ' ' || c.quarter || ' type ' || c.aircraft_family, format('${:,.0f} with no flights', sum(c.aircraft_cost))
           FROM stg_aircraft_cost c LEFT JOIN aircraft_rate r USING (filing_carrier, quarter, aircraft_family, cabin)
           WHERE c.filing_carrier IN ('AS', 'HA', 'WN', 'F9') AND c.quarter >= '{fares_quarter}' AND r.block_hours IS NULL
           GROUP BY c.filing_carrier, c.quarter, c.aircraft_family HAVING abs(sum(c.aircraft_cost)) > 100000""",
    ),
]


def read_issues() -> list[dict]:
    with open(CONFIG / "known_issues.toml", "rb") as fh:
        return tomllib.load(fh)["issue"]


def known_issues() -> dict[tuple[str, str], str]:
    return {(issue["check"], key): issue["cause"] for issue in read_issues() for key in issue["keys"]}


def run(con: duckdb.DuckDBPyConnection, params: dict, issues: dict | None = None, sample: bool = False) -> list[Result]:
    issues = known_issues() if issues is None else issues
    results = []
    for check in CHECKS:
        if sample and check.full_data_only:
            continue
        tested = con.execute(_fill(check.tested, params)).fetchone()[0] or 0
        result = Result(check, int(tested))
        for key, detail in con.execute(_fill(check.exceptions, params)).fetchall():
            bucket = result.explained if (check.name, key) in issues else result.unexplained
            bucket.append((key, detail))
        results.append(result)
    return results


def _fill(sql: str, params: dict) -> str:
    """Fill named placeholders. str.format would also match DuckDB format() patterns such as {:,.0f}."""
    for name, value in params.items():
        sql = sql.replace("{" + name + "}", str(value))
    return sql


def summary(results: list[Result]) -> dict:
    """Build the data-quality section of the results: all checks, then the known issues found in this run."""
    found = {(r.check.name, key): detail for r in results for key, detail in r.explained}
    issues = []
    for issue in read_issues():
        exceptions = [{"key": k, "detail": found[issue["check"], k]} for k in issue["keys"] if (issue["check"], k) in found]
        if exceptions:
            issues.append({"highlight": False} | issue | {"exceptions": exceptions})
    return {
        "checks": [
            {
                "name": r.check.name,
                "group": r.check.group,
                "question": r.check.question,
                "tested": r.tested,
                "status": r.status,
                "exceptions": len(r.explained) + len(r.unexplained),
            }
            for r in results
        ],
        "total": len(results),
        "passed": sum(r.status == "PASS" for r in results),
        "explained": sum(r.status == "EXPLAINED" for r in results),
        "exceptions": len(found),
        "issues": issues,
    }
