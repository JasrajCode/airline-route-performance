"""Download tables from BTS TranStats (T-100 traffic, Form 41 financials, airport coordinates).

TranStats has no API, so each table is requested through its ASP.NET download form.
"""

from __future__ import annotations

import html
import re
import string
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import requests

from ..config import RAW, Settings

BASE = "https://www.transtats.bts.gov"
_ALPHABET = string.ascii_uppercase + string.ascii_lowercase + string.digits


def encode(text: str) -> str:
    """Apply the 13-place rotation over A-Z, a-z and 0-9 that TranStats uses in its URLs."""
    rotated = _ALPHABET[13:] + _ALPHABET[:13]
    return text.translate(str.maketrans(_ALPHABET, rotated))


@dataclass(frozen=True)
class Table:
    name: str
    table_id: int
    database: str
    geography: str = "All"
    by_year: bool = True
    fields: tuple[str, ...] = ()  # empty selects all fields

    @property
    def url(self) -> str:
        return (
            f"{BASE}/DL_SelectFields.aspx?{encode('Table_ID')}={encode(str(self.table_id))}"
            f"&{encode('DB_Short_Name')}={requests.utils.quote(encode(self.database))}"
        )


_SEGMENT_FIELDS = (
    "DEPARTURES_SCHEDULED",
    "DEPARTURES_PERFORMED",
    "SEATS",
    "PASSENGERS",
    "FREIGHT",
    "MAIL",
    "DISTANCE",
    "RAMP_TO_RAMP",
    "AIR_TIME",
    "UNIQUE_CARRIER",
    "UNIQUE_CARRIER_NAME",
    "UNIQUE_CARRIER_ENTITY",
    "REGION",
    "CARRIER",
    "ORIGIN_AIRPORT_ID",
    "ORIGIN_CITY_MARKET_ID",
    "ORIGIN",
    "ORIGIN_CITY_NAME",
    "DEST_AIRPORT_ID",
    "DEST_CITY_MARKET_ID",
    "DEST",
    "DEST_CITY_NAME",
    "AIRCRAFT_GROUP",
    "AIRCRAFT_TYPE",
    "AIRCRAFT_CONFIG",
    "YEAR",
    "QUARTER",
    "MONTH",
    "CLASS",
)
_COUNTRY_FIELDS = ("ORIGIN_COUNTRY", "DEST_COUNTRY")

TABLES = [
    Table("t100_domestic", 259, "Air Carriers", fields=_SEGMENT_FIELDS),
    Table("t100_canada", 261, "Air Carriers", "Canada", fields=_SEGMENT_FIELDS + _COUNTRY_FIELDS),
    # Some international flying is reported in a carrier's domestic Form 41 entity, so these segments are
    # needed to allocate its costs.
    Table("t100_us_international", 307, "Air Carriers", fields=_SEGMENT_FIELDS + _COUNTRY_FIELDS),
    Table("form41_p12", 295, "Air Carrier Financial"),
    Table("form41_p52", 297, "Air Carrier Financial"),
    Table("form41_p7", 278, "Air Carrier Financial"),
    Table("form41_p12a", 294, "Air Carrier Financial"),
    Table("t2_aircraft", 254, "Air Carrier Summary"),
    Table("airport_coordinates", 288, "Aviation Support Tables", by_year=False),
]
LOOKUPS = ["L_AIRCRAFT_TYPE", "L_UNIQUE_CARRIERS"]


def _form_values(page: str, table: Table) -> dict[str, str]:
    """Return the hidden form state plus the checkboxes for the requested fields."""
    values = {}
    for tag in re.findall(r'<input[^>]*type="hidden"[^>]*>', page, flags=re.IGNORECASE):
        name = re.search(r'name="([^"]+)"', tag)
        value = re.search(r'value="([^"]*)"', tag)
        if name:
            values[name.group(1)] = html.unescape(value.group(1)) if value else ""
    boxes = re.findall(r'<input[^>]*type="checkbox"[^>]*name="([^"]+)"', page, flags=re.IGNORECASE)
    available = [b for b in boxes if re.fullmatch(r"[A-Z][A-Z0-9_]+", b)]
    missing = set(table.fields) - set(available)
    if missing:
        raise RuntimeError(f"{table.name}: TranStats no longer offers fields {sorted(missing)}")
    values.update({f: "on" for f in (table.fields or available)})
    return values


def fetch_table(table: Table, year: int | None, target: Path, attempts: int = 3) -> Path:
    """Download one table, or one year of it, to `target`."""
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, attempts + 1):
        try:
            with requests.Session() as session:
                page = session.get(table.url, timeout=120)
                page.raise_for_status()
                form = _form_values(page.text, table)
                form |= {"chkDownloadZip": "on", "btnDownload": "Download"}
                form |= {"cboGeography": table.geography}
                form |= {"cboYear": str(year), "cboPeriod": "All"} if year else {}
                reply = session.post(table.url, data=form, timeout=900)
                reply.raise_for_status()
            if not reply.content.startswith(b"PK"):
                raise RuntimeError(f"{table.name} {year}: expected a zip, got {reply.headers.get('Content-Type')}")
            partial = target.with_suffix(".part")
            partial.write_bytes(reply.content)
            with zipfile.ZipFile(partial) as archive:
                if archive.testzip() is not None:
                    raise RuntimeError(f"{table.name} {year}: damaged zip")
            partial.replace(target)
            return target
        except (requests.RequestException, RuntimeError, zipfile.BadZipFile):
            if attempt == attempts:
                raise
            time.sleep(5 * attempt)
    raise AssertionError("unreachable")


def fetch_lookup(name: str, target: Path) -> Path:
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"{BASE}/Download_Lookup.asp?{encode('Lookup')}={encode(name)}"
    reply = requests.get(url, timeout=120)
    reply.raise_for_status()
    if not reply.text.lstrip('"').startswith("Code"):
        raise RuntimeError(f"{name}: unexpected lookup reply")
    target.write_bytes(reply.content)
    return target


def raw_path(table: Table, year: int | None, settings: Settings) -> Path:
    """Current-year file names include the as_of month because those tables are still being updated."""
    folder = RAW / "transtats"
    if year is None:
        return folder / f"{table.name}.zip"
    suffix = f"_to_{settings.as_of}" if year == int(settings.as_of[:4]) else ""
    return folder / f"{table.name}_{year}{suffix}.zip"


def ingest(settings: Settings, log=print) -> None:
    """Fetch tables in parallel. The server builds each file on request, so most of the time is spent waiting."""

    def fetch(job: tuple[Table, int | None, Path]) -> None:
        table, year, target = job
        if not target.exists():
            fetch_table(table, year, target)
            log(f"  TranStats: {target.name}")

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, jobs(settings)))
    for name in LOOKUPS:
        fetch_lookup(name, RAW / "transtats" / f"{name}.csv")


def jobs(settings: Settings) -> list[tuple[Table, int | None, Path]]:
    plan = []
    for table in TABLES:
        for year in settings.years if table.by_year else [None]:
            plan.append((table, year, raw_path(table, year, settings)))
    return plan
