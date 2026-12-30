"""Export CSV files for the Tableau dashboard."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .analysis import fare_vs_normal, label
from .config import CARRIER_NAMES

ENDS = {"best": "Best fifth", "worst": "Worst fifth"}


def routes(con) -> pd.DataFrame:
    """One row per ranked route, with coordinates for both airports."""
    d = con.execute("""
        SELECT d.*, k.margin_rank, r.airport_a, r.airport_b, r.lat_a, r.lon_a, r.lat_b, r.lon_b
        FROM route_driver d JOIN route_ranking k USING (carrier, route) JOIN dim_route r USING (route)
        ORDER BY d.carrier, d.route""").df()
    return pd.DataFrame(
        {
            "Airline": d["carrier"].map(CARRIER_NAMES),
            "Route": d["route"],
            "Cities": [label(a, b) for a, b in zip(d["city_a"], d["city_b"], strict=True)],
            "City A": d["city_a"],
            "City B": d["city_b"],
            "Airport A": d["airport_a"],
            "Airport B": d["airport_b"],
            "Latitude A": d["lat_a"],
            "Longitude A": d["lon_a"],
            "Latitude B": d["lat_b"],
            "Longitude B": d["lon_b"],
            "Distance (miles)": d["distance"],
            "Flights": d["departures"],
            "Seats": d["seats"],
            "Passengers": d["passengers"],
            "Seat miles": d["asm"],
            "Passenger miles": d["rpm"],
            "Estimated revenue": d["revenue"].round(),
            "Estimated cost": d["total_cost"].round(),
            "Estimated profit": d["profit"].round(),
            "Estimated margin": d["margin"].round(4),
            "Contribution margin": d["contribution_margin"].round(4),
            "Margin, simpler cost method": d["margin_top_down"].round(4),
            "Margin rank": d["margin_rank"],
            "All methods agree": d["robust_group"].map(ENDS).fillna("Neither end"),
            "New route": d["is_new"].map({True: "New", False: "Established"}),
            "Load factor": d["load_factor"].round(4),
            "Revenue per passenger": d["revenue_per_passenger"].round(2),
            "Fare vs normal for the distance": fare_vs_normal(d).round(4),
            "Rivals": d["rivals"],
            "Late share": d["late_share"].round(4),
            "Cancelled share": d["cancelled_share"].round(4),
        }
    )


def profit_bridge(con) -> pd.DataFrame:
    """Change in profit by airline and step, with the starting position of each bar."""
    steps = [
        ("volume", "More or fewer passengers"),
        ("price", "Prices"),
        ("capacity", "More or less flying"),
        ("fuel_price", "Fuel price"),
        ("aircraft_cost", "Aircraft rent and depreciation"),
        ("other_cost", "Other costs"),
    ]
    rows = []
    for change in con.execute("SELECT * FROM airline_variance ORDER BY carrier").df().to_dict("records"):
        name, level = CARRIER_NAMES[change["carrier"]], change["profit_before"]
        rows.append((name, 0, "Year before", 0.0, level, "Total"))
        for order, (key, text) in enumerate(steps, start=1):
            rows.append((name, order, text, level, change[key], "Adds" if change[key] > 0 else "Takes away"))
            level += change[key]
        rows.append((name, len(steps) + 1, "Latest quarter", 0.0, change["profit_after"], "Total"))
    table = pd.DataFrame(rows, columns=["Airline", "Order", "Step", "Bar start", "Amount", "Type"])
    return table.round({"Bar start": 0, "Amount": 0})


def airport_delays(con) -> pd.DataFrame:
    """Monthly counts by airport. Rates are calculated in Tableau so that they aggregate correctly."""
    return con.execute("""
        WITH ends AS (SELECT origin AS airport, * EXCLUDE (origin, dest) FROM stg_ontime
                      UNION ALL SELECT dest, * EXCLUDE (origin, dest) FROM stg_ontime)
        SELECT e.month AS "Month", e.airport AS "Airport", any_value(a.city) AS "City", any_value(a.latitude) AS "Latitude",
               any_value(a.longitude) AS "Longitude", sum(flights) AS "Flights", sum(arrivals) AS "Arrivals",
               sum(arrived_late) AS "Late arrivals", sum(cancelled) AS "Cancelled flights"
        FROM ends e LEFT JOIN dim_airport a USING (airport)
        WHERE carrier IN ('AS', 'WN', 'F9') GROUP BY e.month, e.airport ORDER BY e.month, e.airport""").df()


def forecast(con, results: dict) -> pd.DataFrame:
    """Monthly actuals and forecasts in one table."""
    history = con.execute("SELECT market, route, month, passengers FROM forecast_input").df()
    parts = []
    for r in results["forecast"]["routes"]:
        past = history[(history["market"] == r["market"]) & (history["route"] == r["route"])].sort_values("month")
        ahead = pd.DataFrame(r["months"])
        shared = {"Airline": r["market_name"], "Route": r["route"], "Cities": r["label"]}
        parts.append(pd.DataFrame({**shared, "Month": past["month"], "Kind": "Actual", "Passengers": past["passengers"]}))
        parts.append(
            pd.DataFrame(
                {
                    **shared,
                    "Month": pd.to_datetime(ahead["month"]),
                    "Kind": "Forecast",
                    "Passengers": ahead["forecast"].round(),
                    "Low": ahead["low"].round(),
                    "High": ahead["high"].round(),
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def canada(con) -> pd.DataFrame:
    """Quarterly Canada-US traffic. Quarters with a missing Air Canada or Jazz filing are flagged."""
    return con.execute("""
        WITH gaps AS (
            SELECT DISTINCT quarter FROM (
                SELECT quarter_label(month) AS quarter, carrier FROM stg_segment_canada
                WHERE carrier IN ('AC', 'QK') AND service_class = 'F' GROUP BY ALL HAVING count(DISTINCT month) < 3)
        )
        SELECT make_date(left(c.quarter, 4)::INT, 3 * right(c.quarter, 1)::INT - 2, 1) AS "Quarter start", c.airline_group AS "Airline group",
               c.canadian_airport AS "Canadian airport", a.city AS "City", c.departures AS "Flights", c.seats AS "Seats", c.passengers AS "Passengers",
               CASE WHEN g.quarter IS NOT NULL AND c.airline_group = 'Air Canada' THEN 'A month is missing' ELSE 'Complete' END AS "Data"
        FROM canada_quarter c LEFT JOIN gaps g USING (quarter) LEFT JOIN dim_airport a ON a.airport = c.canadian_airport ORDER BY 1, 2, 3""").df()


def write_all(con, results: dict, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    tables = {
        "routes": routes(con),
        "profit_bridge": profit_bridge(con),
        "airport_delays": airport_delays(con),
        "forecast": forecast(con, results),
        "canada_us": canada(con),
    }
    for name, table in tables.items():
        table.to_csv(folder / f"{name}.csv", index=False, date_format="%Y-%m-%d", lineterminator="\n")
