"""Download and aggregation steps."""

import datetime as dt

import duckdb
import pandas as pd
import pytest

from airline_routes.config import load_settings, months_between, quarter_of
from airline_routes.download import db1c, ontime
from airline_routes.download.transtats import encode, jobs

from .conftest import SETTINGS


def test_transtats_url_encoding():
    """Expected values are taken from TranStats URLs."""
    assert encode("259") == "FIM"
    assert encode("Table_ID") == "gnoyr_VQ"
    assert encode("Air Carriers") == "Nv4 Pn44vr45"


def test_download_list_covers_every_year_once():
    paths = [path for _, _, path in jobs(SETTINGS)]
    assert len(paths) == len(set(paths))
    assert sum("t100_domestic" in path.name for path in paths) == len(SETTINGS.years)


def test_fare_links_cover_the_whole_window():
    assert set(load_settings().fare_months) <= set(db1c.manifest())


def test_month_arithmetic():
    assert months_between("2025-11", "2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert quarter_of("2026-09") == "2026Q3"
    assert (SETTINGS.ttm_start, SETTINGS.as_of) == ("2025-10", "2026-09")
    assert SETTINGS.prior_year_quarter == "2025Q3"
    assert SETTINGS.period == "12 months to September 2026"


def test_sample_is_one_quarter_priced_from_one_month():
    sample = SETTINGS.sample()
    assert (sample.history_start, sample.ttm_start, sample.fare_months) == ("2026-07", "2026-07", ["2026-09"])
    assert sample.period == "3 months to September 2026"
    assert SETTINGS.fare_months[0] == "2025-07"  # original settings unchanged


def ticket(gross, tax, miles=500.0, op="WN", via="Null", airports="AAA:BBB", window="2290"):
    return {
        "MktID": 0,
        "SchFlYear": 2026,
        "SchFlMonth": 9,
        "AirportGroup": airports,
        "OpCarrierGroup": op,
        "MktCarrierGroup": op,
        "SegmentViaGroup": via,
        "Passengers": 1.0,
        "MktAmount": gross,
        "MktTax": tax,
        "MilesTraveled": miles,
        "PurchaseWindowGroup": window,
        "OriginCountry": "US",
        "DestCountry": "US",
    }


def test_tickets_are_sorted_into_usable_and_unusable(tmp_path):
    rows = pd.DataFrame(
        [
            ticket(120.0, 20.0),
            ticket(220.0, 20.0, window="21AP"),  # paid, $100 and $200 net
            ticket(5.6, 5.6),  # award ticket, tax only
            ticket(9_000.0, 0.0),  # implausible fare per mile
            ticket(10.0, 30.0),  # tax exceeds fare
            ticket(None, None),  # missing fare
            ticket(300.0, 30.0, op="WN:--", airports="AAA:BBB:CCC"),  # includes a surface segment
        ]
    )
    rows["MktID"] = range(len(rows))
    source, target = tmp_path / "raw.parquet", tmp_path / "out.parquet"
    rows.to_parquet(source)
    facts = db1c.aggregate_month(source, target, SETTINGS)
    assert facts == {"rows": 7, "duplicate_market_ids": 0, "non_us_rows": 0, "rows_not_one_passenger": 0}
    out = duckdb.sql(
        f"SELECT fare_status, sum(passengers), sum(net), sum(passengers_late_booking) FROM '{target.as_posix()}' GROUP BY 1"
    ).fetchall()
    found = {status: (count, net, late) for status, count, net, late in out}
    assert found["paid"] == (2, 300.0, 1)
    assert {s: v[0] for s, v in found.items()} == {
        "paid": 2,
        "tax_only": 1,
        "implausible": 1,
        "negative": 1,
        "missing": 1,
        "surface": 1,
    }


def test_duplicate_tickets_are_counted(tmp_path):
    rows = pd.DataFrame([ticket(120.0, 20.0)] * 3)
    rows.to_parquet(tmp_path / "raw.parquet")
    assert db1c.aggregate_month(tmp_path / "raw.parquet", tmp_path / "out.parquet", SETTINGS)["duplicate_market_ids"] == 2


def test_ontime_flights_are_summed_not_averaged(tmp_path):
    base = {
        "FlightDate": "2026-09-01",
        "Reporting_Airline": "WN",
        "Flight_Number_Reporting_Airline": "1",
        "Tail_Number": "N1",
        "Origin": "AAA",
        "Dest": "BBB",
        "CRSDepTime": "0900",
        "Cancelled": "0.00",
        "CancellationCode": "",
        "Diverted": "0.00",
        "CRSElapsedTime": "90.00",
    }
    causes = ["CarrierDelay", "WeatherDelay", "NASDelay", "SecurityDelay", "LateAircraftDelay"]

    def flight(number, delay, **extra):
        late = max(delay, 0) if delay is not None else ""
        row = {
            **base,
            "Flight_Number_Reporting_Airline": str(number),
            "ArrDelay": "" if delay is None else str(delay),
            "ArrDelayMinutes": str(late),
            "ArrDel15": "" if delay is None else str(int(delay >= 15)),
            "ActualElapsedTime": "" if delay is None else "95",
        }
        return {**row, **{c: "" for c in causes}, **extra}

    rows = [
        flight(1, -5),
        flight(2, 14),
        flight(3, 75, CarrierDelay="75"),
        flight(4, None, Cancelled="1.00", CancellationCode="B"),
    ]
    path = tmp_path / "raw.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    assert ontime.aggregate_month(path, tmp_path / "out.parquet", SETTINGS) == {"rows": 4, "duplicate_flights": 0}
    row = duckdb.sql(f"SELECT * FROM '{(tmp_path / 'out.parquet').as_posix()}'").df().iloc[0]
    assert (row.flights, row.cancelled, row.cancelled_weather, row.arrivals) == (4, 1, 1, 3)
    assert (row.arrived_late, row.late_60, row.late_minutes, row.minutes_carrier) == (1, 1, 89, 75)
    assert pd.Timestamp(row.month).date() == dt.date(2026, 9, 1)


def test_as_of_must_end_a_quarter(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text('as_of = "2026-08"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="last month of a quarter"):
        load_settings(path)
