"""Statistics Canada data used to cross-check Canada-US traffic.

23-10-0253: annual transborder passengers by Canadian airport
24-10-0053: monthly air arrivals by country of residence
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd
import requests

from ..config import RAW, Settings

API = "https://www150.statcan.gc.ca/t1/wds/rest"
AIRPORT_TABLE = 23100253
TRAVELLER_TABLE = 24100053
# Member IDs in the traveller table (geography 1 = Canada, traveller type 1 = all travellers).
TRAVELLERS = {5: "us_residents_entering_by_air", 44: "canadian_residents_returning_by_air"}


def airports_path(settings: Settings) -> Path:
    return RAW / "statcan" / f"airport_passengers_to_{settings.as_of}.csv"


def travellers_path(settings: Settings) -> Path:
    return RAW / "statcan" / f"air_travellers_to_{settings.as_of}.csv"


def fetch_airports(target: Path) -> None:
    link = requests.get(f"{API}/getFullTableDownloadCSV/{AIRPORT_TABLE}/en", timeout=60)
    link.raise_for_status()
    body = requests.get(link.json()["object"], timeout=120)
    body.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(body.content)) as archive:
        table = pd.read_csv(archive.open(f"{AIRPORT_TABLE}.csv"), dtype={"STATUS": str})
    table = table[table["Air passenger traffic"] == "Transborder sector"]
    # STATUS marks suppressed or unavailable figures.
    table = table.rename(columns={"REF_DATE": "year", "GEO": "airport", "VALUE": "passengers", "STATUS": "status"})
    _save(table[["year", "airport", "passengers", "status"]], target)


def fetch_travellers(target: Path, months: int = 120) -> None:
    wanted = [
        {"productId": TRAVELLER_TABLE, "coordinate": f"1.{member}.1.0.0.0.0.0.0.0", "latestN": months} for member in TRAVELLERS
    ]
    reply = requests.post(f"{API}/getDataFromCubePidCoordAndLatestNPeriods", json=wanted, timeout=120)
    reply.raise_for_status()
    rows = []
    for series in reply.json():
        if series["status"] != "SUCCESS":
            raise RuntimeError(f"Statistics Canada refused a series: {series}")
        name = TRAVELLERS[int(series["object"]["coordinate"].split(".")[1])]
        rows += [
            {"month": point["refPer"], "series": name, "travellers": point["value"]}
            for point in series["object"]["vectorDataPoint"]
        ]
    _save(pd.DataFrame(rows).sort_values(["series", "month"]), target)


def _save(table: pd.DataFrame, target: Path) -> None:
    if table.empty:
        raise RuntimeError(f"nothing to save in {target.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    table.to_csv(partial, index=False)
    partial.replace(target)


def ingest(settings: Settings, log=print) -> None:
    for path, fetch in ((airports_path(settings), fetch_airports), (travellers_path(settings), fetch_travellers)):
        if not path.exists():
            fetch(path)
            log(f"  Statistics Canada: {path.name}")
