"""Fixtures: a small synthetic dataset that runs through the real SQL models.

All sources are generated from the same list of flights, so every data-quality check passes on it.
"""

from __future__ import annotations

import duckdb
import pandas as pd
import pytest

from airline_routes import warehouse
from airline_routes.config import WAREHOUSE, Settings, load_settings, month_index, months_between, quarter_of

# Fixed dates, so expected values do not depend on config/settings.toml.
SETTINGS = Settings(load_settings().raw | {"as_of": "2026-09", "window": {"history_start": "2023-01", "fares_start": "2025-07"}})
MONTHS = months_between(SETTINGS.history_start, SETTINGS.as_of)
FARE_MONTHS = months_between(SETTINGS.fares_start, SETTINGS.as_of)

# airline, origin, destination, miles, aircraft type, then per month and direction:
# departures, seats, passengers, block minutes per flight, air minutes per flight
ROUTES = [
    ("WN", "AAA", "BBB", 500, 612, 100, 17_500, 14_000, 90, 70),
    ("WN", "BBB", "CCC", 1000, 614, 60, 10_500, 9_450, 150, 130),
    ("DL", "AAA", "BBB", 500, 612, 10, 1_750, 1_400, 90, 70),
    ("OO", "AAA", "BBB", 500, 673, 50, 3_500, 2_800, 90, 70),  # regional partner of Delta
    ("HA", "HHH", "III", 100, 608, 100, 12_800, 9_600, 40, 25),  # reports as AS from 2026
    ("AS", "AAA", "OLD", 800, 888, 40, 7_120, 5_696, 140, 115),  # OLD is renamed NEW in August 2026
]
FARES = {("AAA", "BBB"): 100.0, ("BBB", "CCC"): 200.0, ("HHH", "III"): 60.0, ("AAA", "OLD"): 150.0}
CONNECTING = 1_000  # sampled passengers per month and direction, AAA-BBB-CCC at $300
SCALE = 1.05  # reported ticket revenue relative to the survey
RENAMED_ON, MERGED_ON = "2026-08", "2026-01"

# Form 41 costs per quarter, in thousands of dollars.
AIRCRAFT_COST = {"fuel": 3_000, "pilots": 2_000, "maintenance": 1_000, "ownership": 800}
FUNCTIONAL_COST = {"FL_ATT": 900, "FOOD": 100, "AIR_SVC": 700, "TRAFFIC": 1_100, "RES": 300, "AD": 200, "ADMIN": 600}
REGIONAL = 400


def _airline(code: str, month: str) -> str:
    return "AS" if code == "HA" and month >= MERGED_ON else code


def _airport(code: str, month: str) -> str:
    return "NEW" if code == "OLD" and month >= RENAMED_ON else code


def flights() -> pd.DataFrame:
    rows = []
    for month in MONTHS:
        # Growth keeps consecutive months from being identical.
        growth = 1 + (month_index(month) - month_index(MONTHS[0])) / 10_000
        for airline, a, b, miles, aircraft, departures, seats, passengers, block, air in ROUTES:
            for origin, dest in ((a, b), (b, a)):
                rows.append(
                    {
                        "UNIQUE_CARRIER": _airline(airline, month),
                        "REGION": "D",
                        "CLASS": "F",
                        "ORIGIN": _airport(origin, month),
                        "DEST": _airport(dest, month),
                        "DISTANCE": float(miles),
                        "AIRCRAFT_TYPE": aircraft,
                        "AIRCRAFT_CONFIG": 1,
                        "DEPARTURES_SCHEDULED": float(departures),
                        "DEPARTURES_PERFORMED": float(departures),
                        "SEATS": float(seats),
                        "PASSENGERS": round(passengers * growth, 1),
                        "RAMP_TO_RAMP": float(departures * block),
                        "AIR_TIME": float(departures * air),
                        "YEAR": int(month[:4]),
                        "MONTH": int(month[5:]),
                        "QUARTER": int(quarter_of(month)[-1]),
                    }
                )
    table = pd.DataFrame(rows)
    table["UNIQUE_CARRIER_ENTITY"] = table["CARRIER"] = table["UNIQUE_CARRIER_NAME"] = table["UNIQUE_CARRIER"]
    return table


def tickets(t100: pd.DataFrame) -> pd.DataFrame:
    """40% ticket sample, aggregated like the output of the download step."""
    rows = []

    def add(month, path, airline, brand, count, fare, status="paid"):
        tax = 10.0 * count
        net = fare * count
        rows.append(
            {
                "flight_month": f"{month}-01",
                "airports": ":".join(path),
                "op_carriers": ":".join([airline] * (len(path) - 1)),
                "mkt_carriers": ":".join([brand] * (len(path) - 1)),
                "has_via": False,
                "fare_status": status,
                "passengers": float(count),
                "gross": net + tax,
                "tax": tax,
                "net": net,
                "net_squared": fare * fare * count,
                "passengers_late_booking": 0.3 * count,
            }
        )

    for row in t100.itertuples():
        month = f"{row.YEAR}-{row.MONTH:02d}"
        if month not in FARE_MONTHS:
            continue
        pair = (row.ORIGIN, row.DEST) if (row.ORIGIN, row.DEST) in FARES else (row.DEST, row.ORIGIN)
        fare = FARES.get(tuple("OLD" if p == "NEW" else p for p in pair)) or FARES[("AAA", "OLD")]
        sampled = 0.4 * row.PASSENGERS
        if row.UNIQUE_CARRIER == "WN":
            sampled -= CONNECTING
        brand = "DL" if row.UNIQUE_CARRIER == "OO" else row.UNIQUE_CARRIER
        add(month, (row.ORIGIN, row.DEST), row.UNIQUE_CARRIER, brand, 0.9 * sampled, fare)
        add(month, (row.ORIGIN, row.DEST), row.UNIQUE_CARRIER, brand, 0.1 * sampled, 0.0, "tax_only")
    for month in FARE_MONTHS:
        add(month, ("AAA", "BBB", "CCC"), "WN", "WN", CONNECTING, 300.0)
        add(month, ("CCC", "BBB", "AAA"), "WN", "WN", CONNECTING, 300.0)
    table = pd.DataFrame(rows)
    table["flight_month"] = pd.to_datetime(table["flight_month"]).dt.date
    return table


def form41(t100: pd.DataFrame) -> dict[str, pd.DataFrame]:
    survey_fare = {pair: fare for pair, fare in FARES.items()}
    income, aircraft, functional, t2 = [], [], [], []
    for (airline, year, quarter), group in t100.groupby(["UNIQUE_CARRIER", "YEAR", "QUARTER"]):
        if airline not in ("WN", "AS", "HA"):
            continue
        revenue = 0.0
        for row in group.itertuples():
            pair = tuple("OLD" if p == "NEW" else p for p in (row.ORIGIN, row.DEST))
            revenue += row.PASSENGERS * survey_fare.get(pair, survey_fare.get(pair[::-1]))
        key = {"UNIQUE_CARRIER": airline, "REGION": "D", "YEAR": year, "QUARTER": quarter}
        ticket = revenue * SCALE / 1000
        types = group.groupby("AIRCRAFT_TYPE").agg(air=("AIR_TIME", "sum"), block=("RAMP_TO_RAMP", "sum"))
        for number, (code, hours) in enumerate(types.iterrows()):
            weight = (1 + 0.5 * number) * hours.block  # each additional type costs 50% more per hour
            aircraft.append({**key, "AIRCRAFT_TYPE": code, "AIRCRAFT_CONFIG": 1, "weight": weight, "air": hours.air / 60})
        rows = [r for r in aircraft if all(r[k] == v for k, v in key.items())]
        total = sum(r["weight"] for r in rows)
        for r in rows:
            share = r.pop("weight") / total
            fuel, pilots = AIRCRAFT_COST["fuel"] * share, AIRCRAFT_COST["pilots"] * share
            r |= {
                "FUEL_FLY_OPS": fuel,
                "RENTAL_FLY_OPS": 0.0,
                "TOT_FLY_OPS": fuel + pilots,
                "TOT_DIR_MAINT": AIRCRAFT_COST["maintenance"] * share,
                "AP_MT_BURDEN": 0.0,
                "TOT_AIR_OP_EXPENSES": sum(AIRCRAFT_COST.values()) * share,
                "AIR_FUELS_ISSUED": fuel / 2.5,
                "TOTAL_AIR_HOURS": r.pop("air") / 1000,
            }
        total_cost = sum(AIRCRAFT_COST.values()) + sum(FUNCTIONAL_COST.values()) + REGIONAL
        operating_revenue = ticket + 500 + 100 + 450 + 250 + 40
        income.append(
            {
                **key,
                "TRANS_REV_PAX": ticket,
                "PROP_BAG": 500.0,
                "RES_CANCEL_FEES": 100.0,
                "TRANS_REVENUE": 450.0,
                "MISC_OP_REV": 250.0,
                "OP_REVENUES": operating_revenue,
                "TRANS_EXPENSES": float(REGIONAL),
                "OP_EXPENSES": float(total_cost),
                "OP_PROFIT_LOSS": operating_revenue - total_cost,
            }
        )
        functional.append(
            {
                **key,
                "AIR_OP_EXPENSE": float(sum(AIRCRAFT_COST.values())),
                "FL_ATT_EXPENSE": float(FUNCTIONAL_COST["FL_ATT"]),
                "PAX_SVC_EXPENSE": float(FUNCTIONAL_COST["FL_ATT"] + FUNCTIONAL_COST["FOOD"]),
                "AIR_SVC_EXPENSE": float(FUNCTIONAL_COST["AIR_SVC"]),
                "TRAFFIC_EXPENSE": float(FUNCTIONAL_COST["TRAFFIC"]),
                "RES_EXPENSE": float(FUNCTIONAL_COST["RES"]),
                "AD_EXPENSE": float(FUNCTIONAL_COST["AD"]),
                "ADMIN_EXPENSE": float(FUNCTIONAL_COST["ADMIN"]),
                "MAINT_DEPR": 0.0,
                "DEPR_EXP_MAINT": 0.0,
                "AMORTIZATION": 0.0,
                "TRANSPORT_EXP": float(REGIONAL),
                "TOTAL_OP_EXPENSE": float(total_cost),
            }
        )
        for service_class in ("F", "K", "Z"):  # K and Z are subtotals, as in the source table
            t2.append(
                {
                    "UNIQUE_CARRIER": airline,
                    "CARRIER_REGION": "D",
                    "YEAR": year,
                    "QUARTER": quarter,
                    "SERVICE_CLASS": service_class,
                    "AVL_SEAT_MILES_320": (group.SEATS * group.DISTANCE).sum(),
                    "REV_PAX_MILES_140": (group.PASSENGERS * group.DISTANCE).sum(),
                    "REV_ACRFT_DEP_PERF_510": group.DEPARTURES_PERFORMED.sum(),
                    "ACRFT_HRS_RAMPTORAMP_630": group.RAMP_TO_RAMP.sum() / 60,
                }
            )
    fuel = pd.DataFrame(income)[["UNIQUE_CARRIER", "YEAR", "QUARTER"]].assign(TDOMT_COST=2.5, TDOMT_GALLONS=1.0)
    return {
        "form41_p12": pd.DataFrame(income),
        "form41_p52": pd.DataFrame(aircraft),
        "form41_p7": pd.DataFrame(functional),
        "t2_aircraft": pd.DataFrame(t2),
        "form41_p12a": fuel,
    }


def ontime(t100: pd.DataFrame) -> pd.DataFrame:
    flown = t100["DEPARTURES_PERFORMED"]
    late = (flown * 0.2).round()
    table = pd.DataFrame(
        {
            "month": pd.to_datetime({"year": t100.YEAR, "month": t100.MONTH, "day": 1}).dt.date,
            "carrier": t100.UNIQUE_CARRIER,
            "origin": t100.ORIGIN,
            "dest": t100.DEST,
            "flights": flown + 2,
            "cancelled": 2,
            "diverted": 0,
            "cancelled_carrier": 1,
            "cancelled_weather": 1,
            "cancelled_airspace": 0,
            "arrivals": flown,
            "arrived_late": late,
            "late_minutes": late * 40,
            "late_60": (late / 4).round(),
            "minutes_carrier": late * 10,
            "minutes_weather": late * 5,
            "minutes_airspace": late * 10,
            "minutes_security": 0.0,
            "minutes_late_aircraft": late * 15,
            "scheduled_minutes": t100.RAMP_TO_RAMP,
            "actual_minutes": t100.RAMP_TO_RAMP,
        }
    )
    return table


def canada() -> pd.DataFrame:
    rows = []
    for month in MONTHS:
        growth = 1 + (month_index(month) - month_index(MONTHS[0])) / 1000
        # Air Canada: 20% fewer seats and a higher load factor from July 2026.
        seats, filled = (40_000, 0.9) if month >= "2026-07" else (50_000, 0.8)
        for airline, name, s, load in (("AC", "Air Canada", seats, filled), ("UA", "United", 30_000, 0.8)):
            for origin, dest, oc, dc in (("YVR", "AAA", "CA", "US"), ("AAA", "YVR", "US", "CA")):
                rows.append(
                    {
                        "UNIQUE_CARRIER": airline,
                        "UNIQUE_CARRIER_NAME": name,
                        "ORIGIN": origin,
                        "DEST": dest,
                        "ORIGIN_COUNTRY": oc,
                        "DEST_COUNTRY": dc,
                        "YEAR": int(month[:4]),
                        "MONTH": int(month[5:]),
                        "QUARTER": int(quarter_of(month)[-1]),
                        "CLASS": "F",
                        "SEATS": float(s),
                        "PASSENGERS": s * load * growth,
                        "DEPARTURES_PERFORMED": s / 150,
                        "DISTANCE": 900.0,
                        "AIRCRAFT_TYPE": 612,
                        "RAMP_TO_RAMP": s / 150 * 150,
                    }
                )
    return pd.DataFrame(rows)


def airports() -> pd.DataFrame:
    places = {
        "AAA": (1, 40.0, -100.0, "TX"),
        "BBB": (2, 40.0, -90.0, "IL"),
        "CCC": (3, 40.0, -72.0, "NY"),
        "HHH": (4, 21.3, -157.9, "HI"),
        "III": (5, 20.9, -156.4, "HI"),
        "OLD": (6, 30.0, -95.0, "FL"),
        "NEW": (6, 30.0, -95.0, "FL"),
        "YVR": (7, 49.2, -123.2, "BC"),
    }
    rows = []
    for code, (number, lat, lon, state) in places.items():
        rows.append(
            {
                "AIRPORT": code,
                "AIRPORT_ID": number,
                "DISPLAY_AIRPORT_NAME": code,
                "DISPLAY_AIRPORT_CITY_NAME_FULL": f"City {number}, {state}",
                "CITY_MARKET_ID": number,
                "DISPLAY_CITY_MARKET_NAME_FULL": f"City {number}",
                "AIRPORT_STATE_CODE": state,
                "AIRPORT_COUNTRY_CODE_ISO": "CA" if code == "YVR" else "US",
                "LATITUDE": lat,
                "LONGITUDE": lon,
                "AIRPORT_START_DATE": pd.Timestamp("2026-08-01") if code == "NEW" else pd.Timestamp("1950-01-01"),
                "AIRPORT_THRU_DATE": pd.Timestamp("2026-07-31") if code == "OLD" else pd.NaT,
                "AIRPORT_IS_LATEST": 0 if code == "OLD" else 1,
                "AIRPORT_IS_CLOSED": 0,
            }
        )
    return pd.DataFrame(rows)


def raw_tables() -> dict[str, pd.DataFrame]:
    t100, border = flights(), canada()
    into_canada = border[border.DEST_COUNTRY == "CA"].groupby(["YEAR", "MONTH"], as_index=False).PASSENGERS.sum()
    yearly = border.groupby("YEAR", as_index=False).PASSENGERS.sum()
    audit = [
        {"source": s, "month": m, "rows": 1000, "duplicates": 0}
        for s, ms in (("db1c", FARE_MONTHS), ("ontime", MONTHS))
        for m in ms
    ]
    international = border[border.UNIQUE_CARRIER == "UA"].assign(
        REGION="L",
        DEPARTURES_SCHEDULED=1.0,
        AIR_TIME=lambda d: d.RAMP_TO_RAMP * 0.8,
        AIRCRAFT_CONFIG=1,
        UNIQUE_CARRIER_ENTITY="UA",
        CARRIER="UA",
    )
    return {
        "t100_domestic": t100,
        "t100_us_international": international,
        "t100_canada": border,
        "db1c": tickets(t100),
        "ontime": ontime(t100),
        "airport_coordinates": airports(),
        "ingest_audit": pd.DataFrame(audit),
        **form41(t100),
        "statcan_airport": pd.DataFrame(
            [
                {"year": y, "airport": a, "passengers": p, "status": None}
                for y, p in yearly.itertuples(index=False)
                for a in ("Canada", "Vancouver International, British Columbia")
            ]
        ),
        "statcan_traveller": pd.concat(
            [
                pd.DataFrame(
                    {
                        "month": [f"{y}-{m:02d}-01" for y, m in zip(into_canada.YEAR, into_canada.MONTH, strict=True)],
                        "series": series,
                        "travellers": into_canada.PASSENGERS / 2,
                    }
                )
                for series in ("canadian_residents_returning_by_air", "us_residents_entering_by_air")
            ]
        ),
    }


def build(tables: dict[str, pd.DataFrame]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE SCHEMA raw")
    for name, table in tables.items():
        con.register("incoming", table)
        con.execute(f"CREATE TABLE raw.{name} AS SELECT * FROM incoming")
        con.unregister("incoming")
    warehouse.run_models(con, SETTINGS, log=lambda _: None)
    return con


@pytest.fixture(scope="session")
def toy_tables() -> dict[str, pd.DataFrame]:
    return raw_tables()


@pytest.fixture(scope="session")
def toy(toy_tables) -> duckdb.DuckDBPyConnection:
    return build(toy_tables)


@pytest.fixture(scope="session")
def settings():
    return SETTINGS


@pytest.fixture(scope="session")
def real() -> duckdb.DuckDBPyConnection:
    """The full warehouse. Tests that use it are skipped if it has not been built."""
    if not WAREHOUSE.exists():
        pytest.skip("run `uv run refresh` first")
    return warehouse.connect(SETTINGS, WAREHOUSE, read_only=True)
