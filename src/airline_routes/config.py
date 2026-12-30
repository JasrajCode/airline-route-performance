"""Project paths, settings and date helpers."""

from __future__ import annotations

import calendar
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
SQL = ROOT / "sql"
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
OUTPUTS = ROOT / "outputs"
CHARTS = OUTPUTS / "charts"
TABLEAU = OUTPUTS / "tableau"
EXCEL = OUTPUTS / "excel"
RESULTS = OUTPUTS / "results.json"

CARRIER_NAMES = {"AS": "Alaska", "WN": "Southwest", "F9": "Frontier"}


def month_index(month: str) -> int:
    """Convert 'YYYY-MM' to a running month number."""
    year, mon = month.split("-")
    return int(year) * 12 + int(mon) - 1


def month_from_index(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def months_between(start: str, end: str) -> list[str]:
    return [month_from_index(i) for i in range(month_index(start), month_index(end) + 1)]


def month_name(month: str) -> str:
    return f"{calendar.month_name[int(month[5:])]} {month[:4]}"


def quarter_of(month: str) -> str:
    year, mon = month.split("-")
    return f"{year}Q{(int(mon) - 1) // 3 + 1}"


@dataclass(frozen=True)
class Settings:
    raw: dict

    @property
    def as_of(self) -> str:
        return self.raw["as_of"]

    @property
    def history_start(self) -> str:
        return self.raw["window"]["history_start"]

    @property
    def fares_start(self) -> str:
        return self.raw["window"]["fares_start"]

    @property
    def years(self) -> list[int]:
        return list(range(int(self.history_start[:4]), int(self.as_of[:4]) + 1))

    @property
    def fare_months(self) -> list[str]:
        return self.raw["window"].get("fare_months") or months_between(self.fares_start, self.as_of)

    @property
    def ttm_start(self) -> str:
        """First month of the trailing 12 months, or of the available history if shorter."""
        return max(month_from_index(month_index(self.as_of) - 11), self.history_start)

    @property
    def period(self) -> str:
        months = len(months_between(self.ttm_start, self.as_of))
        return f"{months} months to {month_name(self.as_of)}"

    @property
    def current_quarter(self) -> str:
        return quarter_of(self.as_of)

    @property
    def prior_year_quarter(self) -> str:
        return quarter_of(month_from_index(month_index(self.as_of) - 12))

    def sample(self) -> Settings:
        """Settings for a sample run: the latest quarter, priced from its last month of tickets."""
        first = month_from_index(month_index(self.as_of) - 2)
        window = {"history_start": first, "fares_start": first, "fare_months": [self.as_of]}
        limits = {"min_departures": 50, "min_passengers": 2500, "min_quarters": 1, "min_fare_sample": 100}
        return Settings({**self.raw, "window": window, "routes": {**self.raw["routes"], **limits}})

    def check_params(self) -> dict[str, str]:
        """Parameters for the data-quality queries."""
        return {
            "as_of": f"{self.as_of}-01",
            "history_start": f"{self.history_start}-01",
            "fares_start": f"{self.fare_months[0]}-01",
            "history_quarter": quarter_of(self.history_start),
            "fares_quarter": quarter_of(self.fares_start),
        }

    def sql_params(self) -> dict[str, str]:
        """Parameters read by the SQL models through getvariable()."""
        return {
            "as_of": f"{self.as_of}-01",
            "history_start": f"{self.history_start}-01",
            "fares_start": f"{self.fares_start}-01",
            "ttm_start": f"{self.ttm_start}-01",
            "current_quarter": self.current_quarter,
            "prior_year_quarter": self.prior_year_quarter,
            "min_departures": self.raw["routes"]["min_departures"],
            "min_passengers": self.raw["routes"]["min_passengers"],
            "min_quarters": self.raw["routes"]["min_quarters"],
            "min_fare_sample": self.raw["routes"]["min_fare_sample"],
            "max_split_sensitivity": self.raw["routes"]["max_split_sensitivity"],
            "forecast_pool_year": int(self.raw["forecast"]["choose_on"][0][:4]) - 1,
            "forecast_routes": self.raw["forecast"]["routes_per_airline"],
            "forecast_canada_routes": self.raw["forecast"]["canada_routes"],
        }


def load_settings(path: Path = CONFIG / "settings.toml") -> Settings:
    with open(path, "rb") as fh:
        settings = Settings(tomllib.load(fh))
    if int(settings.as_of[5:]) % 3 != 0:
        raise ValueError("as_of must be the last month of a quarter: Form 41 costs are quarterly")
    return settings
