"""Each test corrupts one part of the synthetic data and expects the matching check to fail."""

import pandas as pd
import pytest

from airline_routes import checks

from .conftest import build


def failed_checks(con, settings) -> dict[str, list[str]]:
    results = checks.run(con, settings.check_params(), issues={})
    return {r.check.name: [key for key, _ in r.unexplained] for r in results if r.unexplained}


def test_clean_data_passes(toy, settings):
    found = failed_checks(toy, settings)
    # The synthetic data includes one airport rename.
    assert found == {"airport_code_changed": ["OLD to NEW"]}


def broken(tables, name, change):
    return {**tables, name: change(tables[name].copy())}


def _overfull(t):
    t.loc[t.index[0], "PASSENGERS"] = t.loc[t.index[0], "SEATS"] + 25
    return t


def _negative_distance(t):
    t.loc[(t.UNIQUE_CARRIER == "WN") & (t.YEAR == 2024) & (t.MONTH == 3) & (t.ORIGIN == "AAA"), "DISTANCE"] = -500
    return t


def _duplicate(t):
    return pd.concat([t, t.iloc[[5]]], ignore_index=True)


def _missing_month(t):
    return t[~((t.UNIQUE_CARRIER == "WN") & (t.YEAR == 2025) & (t.MONTH == 5))]


def _copied_month(t):
    april = t[(t.UNIQUE_CARRIER == "WN") & (t.YEAR == 2025) & (t.MONTH == 4)].assign(MONTH=5)
    return pd.concat([_missing_month(t), april], ignore_index=True)


def _blank(t):
    t.loc[t.index[3], "SEATS"] = None
    return t


def _air_time_above_block_time(t):
    t.loc[t.index[4], "AIR_TIME"] = t.loc[t.index[4], "RAMP_TO_RAMP"] + 10
    return t


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_overfull, "load_factor_over_100"),
        (_negative_distance, "negative_or_zero"),
        (_duplicate, "duplicate_segments"),
        (_missing_month, "airline_month_missing"),
        (_copied_month, "copied_month"),
        (_blank, "missing_values"),
        (_air_time_above_block_time, "block_below_air_time"),
    ],
)
def test_broken_traffic_is_caught(toy_tables, settings, change, expected):
    assert expected in failed_checks(build(broken(toy_tables, "t100_domestic", change)), settings)


def test_missing_source_month_is_caught(toy_tables, settings):
    incomplete = broken(toy_tables, "ontime", lambda t: t[pd.to_datetime(t.month) != "2024-06-01"])
    found = failed_checks(build(incomplete), settings)
    assert found["months_present"] == ["on-time 2024-06"]
    assert "ontime_vs_t100" in found


def test_accounts_that_disagree_are_caught(toy_tables, settings):
    def inflate(t):
        t.loc[t.index[-1], "OP_EXPENSES"] += 50  # $50,000 above the cost detail
        return t

    found = failed_checks(build(broken(toy_tables, "form41_p12", inflate)), settings)
    assert "expense_schedules_agree" in found
    assert "costs_tie_out" in found


def test_costs_without_flights_are_caught(toy_tables, settings):
    def mislabel(t):
        t.loc[(t.UNIQUE_CARRIER == "WN") & (t.YEAR == 2026) & (t.AIRCRAFT_TYPE == 614), "AIRCRAFT_TYPE"] = 999
        return t

    found = failed_checks(build(broken(toy_tables, "form41_p52", mislabel)), settings)
    assert any("999" in key for key in found["every_flight_has_a_cost"])


def test_a_listed_issue_is_explained_and_a_new_one_is_not(toy, settings):
    listed = {("airport_code_changed", "OLD to NEW"): "renamed"}
    status = {r.check.name: r.status for r in checks.run(toy, settings.check_params(), issues=listed)}
    assert status["airport_code_changed"] == "EXPLAINED"
    assert set(status.values()) == {"PASS", "EXPLAINED"}


def test_every_known_issue_names_a_real_check():
    names = {check.name for check in checks.CHECKS}
    assert {name for name, _ in checks.known_issues()} <= names
