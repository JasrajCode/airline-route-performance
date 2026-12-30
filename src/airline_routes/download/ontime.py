"""Download BTS on-time performance data and aggregate it by route and month."""

from __future__ import annotations

import json
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import duckdb
import requests

from ..config import INTERIM, RAW, SQL, Settings, months_between

URL = "https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{year}_{month}.zip"


def interim_path(month: str) -> Path:
    return INTERIM / "ontime" / f"ontime_{month}.parquet"


def _download(month: str, target: Path, attempts: int = 4) -> None:
    url = URL.format(year=month[:4], month=int(month[5:]))
    partial = target.with_suffix(".part")
    for attempt in range(1, attempts + 1):
        try:
            with requests.get(url, timeout=120, stream=True) as reply:
                reply.raise_for_status()
                with open(partial, "wb") as out:
                    shutil.copyfileobj(reply.raw, out, 1 << 20)
            with zipfile.ZipFile(partial) as archive:
                if archive.testzip() is not None:
                    raise zipfile.BadZipFile(url)
            partial.replace(target)
            return
        except (requests.RequestException, zipfile.BadZipFile, OSError):
            if attempt == attempts:
                raise
            time.sleep(10 * attempt)


def aggregate_month(csv_path: Path, target: Path, settings: Settings) -> dict:
    con = duckdb.connect(
        config={
            "memory_limit": settings.raw["resources"]["duckdb_memory"],
            "threads": settings.raw["resources"]["duckdb_threads"],
        }
    )
    partial = target.with_suffix(".part")
    query = (SQL / "ingest" / "ontime_month.sql").read_text(encoding="utf-8")
    con.execute(query.replace("{target}", partial.as_posix()), {"source": csv_path.as_posix()})
    rows, duplicates = con.execute(
        """SELECT count(*), count(*) - count(DISTINCT (FlightDate, Reporting_Airline, Flight_Number_Reporting_Airline,
                                                       Origin, Dest, CRSDepTime))
           FROM read_csv($source, header = true, all_varchar = true, null_padding = true)""",
        {"source": csv_path.as_posix()},
    ).fetchone()
    con.close()
    partial.replace(target)
    return {"rows": rows, "duplicate_flights": duplicates}


def ingest(settings: Settings, keep_raw: bool = False, log=print) -> None:
    (INTERIM / "ontime").mkdir(parents=True, exist_ok=True)
    (RAW / "ontime").mkdir(parents=True, exist_ok=True)
    one_at_a_time = Lock()

    def process(month: str) -> None:
        target, audit = interim_path(month), interim_path(month).with_suffix(".json")
        if target.exists() and audit.exists():
            return
        archive = RAW / "ontime" / f"{month}.zip"
        if not archive.exists():
            _download(month, archive)
        with one_at_a_time:
            with zipfile.ZipFile(archive) as z:
                member = next(m for m in z.namelist() if m.lower().endswith(".csv"))
                csv_path = archive.with_suffix(".csv")
                with z.open(member) as src, open(csv_path, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 22)
            facts = {"month": month, **aggregate_month(csv_path, target, settings)}
            csv_path.unlink()
        audit.write_text(json.dumps(facts, indent=1), encoding="utf-8")
        if not keep_raw:
            archive.unlink()
        log(f"  on-time {month}: {facts['rows']:,} flights")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(process, months_between(settings.history_start, settings.as_of)))
