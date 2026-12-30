"""Download the DB1C fare survey and aggregate it by month.

Each monthly zip holds the same data as .asc, .csv and .parquet. Only the Parquet member is downloaded, using
HTTP range requests, which is about a third of the archive.

The page listing the links blocks automated requests, so they are maintained in config/db1c_manifest.csv:
https://www.bts.gov/topics/airlines-and-airports/origin-and-destination-survey-data-market
"""

from __future__ import annotations

import csv
import io
import json
import struct
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import duckdb
import requests

from ..config import CONFIG, INTERIM, RAW, SQL, Settings

_CHUNK = 1 << 22


class _RemoteFile(io.RawIOBase):
    """Seekable file object backed by HTTP range requests, used to read a remote zip's index."""

    def __init__(self, session: requests.Session, url: str):
        self._session, self._url, self._pos = session, url, 0
        head = session.head(url, timeout=60)
        head.raise_for_status()
        self._size = int(head.headers["Content-Length"])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._pos = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence] + offset
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = self._size - self._pos
        if size == 0 or self._pos >= self._size:
            return b""
        data = _get_range(self._session, self._url, self._pos, self._pos + size - 1).content
        self._pos += len(data)
        return data


def _get_range(session: requests.Session, url: str, first: int, last: int, stream: bool = False):
    reply = session.get(url, headers={"Range": f"bytes={first}-{last}"}, timeout=120, stream=stream)
    reply.raise_for_status()
    if reply.status_code != 206:
        raise RuntimeError("the server ignored the byte range")
    return reply


def fetch_parquet(url: str, target: Path, attempts: int = 4) -> None:
    """Download and decompress the Parquet member of a remote zip and verify its CRC."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    for attempt in range(1, attempts + 1):
        try:
            with requests.Session() as session:
                members = zipfile.ZipFile(_RemoteFile(session, url)).infolist()
                member = next(m for m in members if m.filename.endswith(".parquet"))
                # Local file header: 30 bytes, then the name and extra fields, then the data.
                header = _get_range(session, url, member.header_offset, member.header_offset + 29).content
                name_len, extra_len = struct.unpack("<HH", header[26:30])
                first = member.header_offset + 30 + name_len + extra_len
                reply = _get_range(session, url, first, first + member.compress_size - 1, stream=True)
                unzip, crc = zlib.decompressobj(-zlib.MAX_WBITS), 0
                with open(partial, "wb") as out:
                    for chunk in reply.iter_content(_CHUNK):
                        data = unzip.decompress(chunk)
                        crc = zlib.crc32(data, crc)
                        out.write(data)
                    data = unzip.flush()
                    crc = zlib.crc32(data, crc)
                    out.write(data)
            if crc != member.CRC:
                raise RuntimeError(f"{member.filename}: checksum does not match")
            partial.replace(target)
            return
        except (requests.RequestException, RuntimeError, zlib.error):
            if attempt == attempts:
                raise
            time.sleep(10 * attempt)


def aggregate_month(source: Path, target: Path, settings: Settings) -> dict:
    """Aggregate one month of tickets and return audit counts from the raw rows."""
    con = duckdb.connect(
        config={
            "memory_limit": settings.raw["resources"]["duckdb_memory"],
            "threads": settings.raw["resources"]["duckdb_threads"],
        }
    )
    partial = target.with_suffix(".part")
    fares = settings.raw["fares"]
    con.execute(
        (SQL / "ingest" / "db1c_month.sql").read_text(encoding="utf-8").replace("{target}", partial.as_posix()),
        {
            "source": source.as_posix(),
            "min_paid_fare": fares["min_paid_fare"],
            "max_net_fare": fares["max_net_fare"],
            "max_yield": fares["max_yield_per_mile"],
        },
    )
    rows, duplicates, foreign, multi = con.execute(
        """SELECT count(*), count(*) - count(DISTINCT MktID),
                  count(*) FILTER (OriginCountry <> 'US' OR DestCountry <> 'US'),
                  count(*) FILTER (Passengers <> 1)
           FROM read_parquet($source)""",
        {"source": source.as_posix()},
    ).fetchone()
    con.close()
    partial.replace(target)
    return {"rows": rows, "duplicate_market_ids": duplicates, "non_us_rows": foreign, "rows_not_one_passenger": multi}


def manifest() -> dict[str, str]:
    with open(CONFIG / "db1c_manifest.csv", newline="", encoding="utf-8") as fh:
        return {row["month"]: row["url"] for row in csv.DictReader(fh)}


def interim_path(month: str) -> Path:
    return INTERIM / "db1c" / f"fares_{month}.parquet"


def ingest(settings: Settings, keep_raw: bool = False, log=print) -> None:
    """Download months in parallel and aggregate them one at a time to limit memory use."""
    links = manifest()
    wanted = settings.fare_months
    missing = [m for m in wanted if m not in links]
    if missing:
        raise SystemExit(f"config/db1c_manifest.csv has no link for {', '.join(missing)}")
    (INTERIM / "db1c").mkdir(parents=True, exist_ok=True)
    one_at_a_time = Lock()

    def process(month: str) -> None:
        target, audit = interim_path(month), interim_path(month).with_suffix(".json")
        if target.exists() and audit.exists():
            return
        started = time.time()
        raw = RAW / "db1c" / f"market_{month}.parquet"
        if not raw.exists():
            fetch_parquet(links[month], raw)
        with one_at_a_time:
            facts = {"month": month, "file": links[month].rsplit("/", 1)[-1]}
            facts |= aggregate_month(raw, target, settings)
        audit.write_text(json.dumps(facts, indent=1), encoding="utf-8")
        if not keep_raw:
            raw.unlink()
        log(f"  DB1C {month}: {facts['rows']:,} tickets in {time.time() - started:.0f}s")

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(process, wanted))
