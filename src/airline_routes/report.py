"""Render README.md and docs/data_quality.md from outputs/results.json."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .config import RESULTS, ROOT, month_name

TEMPLATES = Path(__file__).parent / "templates"
PAGES = {"README.md.j2": ROOT / "README.md", "data_quality.md.j2": ROOT / "docs" / "data_quality.md"}
SIGNIFICANT_DIGITS = 9  # rounded so repeated runs produce identical files


def _minus(text: str) -> str:
    """Use a typographic minus sign, and drop the sign from values that round to zero."""
    return text.replace("-", "−" if text.strip("-+0.%") else "")


def _quarter(quarter: str) -> str:
    return f"Q{quarter[-1]} {quarter[:4]}"


def _quarter_months(quarter: str) -> str:
    first = 3 * int(quarter[-1]) - 2
    start, end = (month_name(f"{quarter[:4]}-{month:02d}").split()[0] for month in (first, first + 2))
    return f"{start} to {end} {quarter[:4]}"


FILTERS = {
    "count": lambda x: f"{x:,.0f}",
    "percent": lambda x, digits=0: _minus(f"{x:.{digits}%}"),
    "change": lambda x, digits=0: _minus(f"{x:+.{digits}%}"),
    "size": lambda x, digits=0: f"{abs(x):.{digits}%}",  # unsigned, for text such as "fell 11%"
    "points": lambda x, digits=1: _minus(f"{100 * x:.{digits}f}"),
    "millions": lambda x: ("−" if x < 0 else "") + f"${abs(x) / 1e6:,.0f}M",
    "millions_1": lambda x: ("−" if x < 0 else "") + f"${abs(x) / 1e6:,.1f}M",
    "money": lambda x: f"${x:,.2f}",
    "cents": lambda x: f"{100 * x:.1f}¢",
    "correlation": lambda x: _minus(f"{x:+.2f}"),
    "quarter": _quarter,
    "quarter_months": _quarter_months,
    "month": month_name,
}


def _plain(value):
    """Convert to JSON types and round floats."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, bool | np.bool_):
        return bool(value)
    if isinstance(value, int | np.integer):
        return int(value)
    if isinstance(value, float | np.floating):
        return None if np.isnan(value) else float(f"{value:.{SIGNIFICANT_DIGITS}g}")
    return value if value is None else str(value)


def save(results: dict, path: Path = RESULTS) -> dict:
    """Write the results and return them as stored, so charts and text use the same rounded values."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_plain(results), indent=1, ensure_ascii=False, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return json.loads(text)


def render(template: str, results: dict) -> str:
    environment = Environment(
        loader=FileSystemLoader(TEMPLATES),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    environment.filters.update(FILTERS)
    return environment.get_template(template).render(**results)


def write(results: dict) -> list[Path]:
    for template, path in PAGES.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(template, results), encoding="utf-8", newline="\n")
    return list(PAGES.values())
