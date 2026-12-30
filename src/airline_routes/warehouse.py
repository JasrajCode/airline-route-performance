"""Load the raw files into DuckDB and run the SQL models."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

import duckdb

from .config import INTERIM, RAW, SQL, Settings, months_between
from .download import db1c, ontime, statcan, transtats

LOOKUP_TABLES = {"L_AIRCRAFT_TYPE": "aircraft_type", "L_UNIQUE_CARRIERS": "unique_carrier"}


def connect(settings: Settings, path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    resources = settings.raw["resources"]
    con = duckdb.connect(
        str(path),
        read_only=read_only,
        config={
            "memory_limit": resources["duckdb_memory"],
            "threads": resources["duckdb_threads"],
        },
    )
    con.execute("SET preserve_insertion_order = false")
    return con


def load_raw(con: duckdb.DuckDBPyConnection, settings: Settings) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    groups: dict[str, list[Path]] = {}
    for table, _, path in transtats.jobs(settings):
        groups.setdefault(table.name, []).append(path)
    with tempfile.TemporaryDirectory(dir=INTERIM) as folder:
        for name, paths in groups.items():
            files = [_unzip_csv(p, Path(folder)) for p in paths]
            con.execute(
                f"CREATE OR REPLACE TABLE raw.{name} AS SELECT * FROM "
                f"read_csv({files!r}, header = true, union_by_name = true, sample_size = -1)"
            )
    for lookup, name in LOOKUP_TABLES.items():
        con.execute(
            f"CREATE OR REPLACE TABLE raw.{name} AS SELECT * FROM read_csv(?, header = true, all_varchar = true)",
            [(RAW / "transtats" / f"{lookup}.csv").as_posix()],
        )
    fares = [db1c.interim_path(m) for m in settings.fare_months]
    flights = [ontime.interim_path(m) for m in months_between(settings.history_start, settings.as_of)]
    # The fare files stay in Parquet behind a view to avoid storing them twice.
    con.execute(f"CREATE OR REPLACE VIEW raw.db1c AS SELECT * FROM read_parquet({[p.as_posix() for p in fares]!r})")
    con.execute(f"CREATE OR REPLACE TABLE raw.ontime AS SELECT * FROM read_parquet({[p.as_posix() for p in flights]!r})")
    con.execute("CREATE OR REPLACE TABLE raw.ingest_audit (source VARCHAR, month VARCHAR, rows BIGINT, duplicates BIGINT)")
    for source, paths, key in (("db1c", fares, "duplicate_market_ids"), ("ontime", flights, "duplicate_flights")):
        for path in paths:
            facts = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
            con.execute("INSERT INTO raw.ingest_audit VALUES (?, ?, ?, ?)", [source, facts["month"], facts["rows"], facts[key]])
    for name, path in (
        ("statcan_airport", statcan.airports_path(settings)),
        ("statcan_traveller", statcan.travellers_path(settings)),
    ):
        con.execute(f"CREATE OR REPLACE TABLE raw.{name} AS SELECT * FROM read_csv(?, header = true)", [path.as_posix()])


def _unzip_csv(archive: Path, folder: Path) -> str:
    with zipfile.ZipFile(archive) as z:
        member = next(m for m in z.namelist() if m.lower().endswith(".csv") and "documentation" not in m.lower())
        target = folder / f"{archive.stem}.csv"
        with z.open(member) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
    return target.as_posix()


def run_models(con: duckdb.DuckDBPyConnection, settings: Settings, log=print) -> None:
    """Drop all models and rebuild them from the raw tables."""
    for kind, source in (("VIEW", "duckdb_views()"), ("TABLE", "duckdb_tables()")):
        for (name,) in con.execute(
            f"SELECT {kind.lower()}_name FROM {source} WHERE schema_name = 'main' AND NOT internal"
        ).fetchall():
            con.execute(f'DROP {kind} main."{name}"')
    for name, value in settings.sql_params().items():
        kind = "DATE" if isinstance(value, str) and len(value) == 10 else ""
        con.execute(f"SET VARIABLE {name} = {kind} {value!r}")
    for path in sorted(SQL.glob("[0-9]*.sql")):
        started = time.time()
        try:
            con.execute(path.read_text(encoding="utf-8"))
        except duckdb.Error as error:
            raise RuntimeError(f"{path.name} failed: {error}") from error
        log(f"  {path.name} ({time.time() - started:.1f}s)")
