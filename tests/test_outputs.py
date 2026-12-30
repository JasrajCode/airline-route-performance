"""Statistics, Excel model and dashboard exports."""

import numpy as np
import openpyxl
import pandas as pd
import pytest

from airline_routes import excel_model, exports
from airline_routes.analysis import margin_split


def synthetic_routes(load_factor, extra_fare):
    """Routes with normal fares and unit costs for their distance, apart from the two arguments."""
    rng = np.random.default_rng(0)
    miles = rng.uniform(300, 2500, 200)
    asm = rng.uniform(1e6, 5e6, 200)
    rpm = asm * load_factor
    return pd.DataFrame(
        {
            "carrier": rng.choice(["AS", "WN"], 200),
            "distance": miles,
            "asm": asm,
            "rpm": rpm,
            "revenue": rpm * miles**-0.4 * extra_fare,
            "total_cost": asm * miles**-0.4,
        }
    )


def test_margin_split_adds_up_and_finds_the_cause():
    rng = np.random.default_rng(2)
    varied = rng.uniform(0.6, 0.9, 200)
    only_load = margin_split(synthetic_routes(load_factor=varied, extra_fare=1.0), "total_cost")
    only_fare = margin_split(synthetic_routes(load_factor=0.8, extra_fare=varied), "total_cost")
    for split in (only_load, only_fare):
        assert sum(split.values()) == pytest.approx(1)
    assert only_load["load_factor"] == pytest.approx(1, abs=0.05)
    assert only_fare["fare_for_distance"] == pytest.approx(1, abs=0.05)


def test_excel_model_matches_the_pipeline(toy, tmp_path):
    path = excel_model.build(toy, tmp_path / "model.xlsx", "test", "WN AAA-BBB")
    stored, formulas = (openpyxl.load_workbook(path, data_only=flag)["Route P&L"] for flag in (True, False))
    rows = {stored[f"A{row}"].value: row for row in range(1, stored.max_row + 1)}
    profit, margin = toy.execute("SELECT profit, margin FROM route_ranking WHERE carrier = 'WN' AND route = 'AAA-BBB'").fetchone()
    assert stored[f"B{rows['Profit after a full share of costs']}"].value == pytest.approx(profit)
    assert stored[f"B{rows['Margin']}"].value == pytest.approx(margin)
    assert stored["J12"].value == pytest.approx(margin)  # centre cell: no change in either input
    for row in formulas.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                assert stored[cell.coordinate].value is not None, cell.coordinate


def test_bridge_steps_join_up(toy):
    table = exports.profit_bridge(toy)
    for _, steps in table.groupby("Airline"):
        first, *middle, last = steps.sort_values("Order").to_dict("records")
        level = first["Amount"]
        for step in middle:
            assert step["Bar start"] == pytest.approx(level, abs=5)
            level += step["Amount"]
        assert level == pytest.approx(last["Amount"], abs=5)


def test_dashboard_routes_have_coordinates_for_both_ends(toy):
    table = exports.routes(toy)
    assert len(table) == toy.execute("SELECT count(*) FROM route_ranking").fetchone()[0]
    assert table[["Latitude A", "Longitude A", "Latitude B", "Longitude B"]].notna().all().all()


# Full warehouse


@pytest.mark.warehouse
def test_real_costs_tie_to_the_filings(real):
    worst, quarters = real.execute("SELECT max(abs(unexplained_cost)), count(*) FROM reconciliation").fetchone()
    assert quarters == 17
    assert worst < 5_000  # filings are rounded to $1,000


@pytest.mark.warehouse
def test_real_routes_are_unique_and_plausible(real):
    rows, distinct = real.execute("SELECT count(*), count(DISTINCT (carrier, route)) FROM route_ranking").fetchone()
    assert rows == distinct
    low, high = real.execute("SELECT min(margin), max(margin) FROM route_ranking").fetchone()
    assert -1.5 < low < high < 0.8
