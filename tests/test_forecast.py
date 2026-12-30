"""Forecast backtest: no look-ahead, baseline definition and error measures."""

import numpy as np
import pandas as pd
import pytest

from airline_routes import forecast

MONTHS = pd.date_range("2023-01-01", "2026-09-01", freq="MS")


@pytest.fixture
def traffic():
    """Two routes with seasonality, growth and noise."""
    rng = np.random.default_rng(1)
    season = 1 + 0.2 * np.sin(np.arange(len(MONTHS)) * 2 * np.pi / 12)
    growth = np.linspace(1, 1.3, len(MONTHS))
    columns = pd.MultiIndex.from_tuples([("WN", "AAA-BBB"), ("AS", "AAA-CCC")], names=["market", "route"])
    values = np.column_stack([size * season * growth * rng.normal(1, 0.03, len(MONTHS)) for size in (50_000, 9_000)])
    return pd.DataFrame(values, index=MONTHS, columns=columns)


def test_changing_the_future_does_not_change_the_forecast(traffic):
    rewritten = traffic.copy()
    rewritten.loc["2026-01-01":] *= 7
    before, after = (forecast.backtest(table, ["2026Q1"]) for table in (traffic, rewritten))
    pd.testing.assert_series_equal(before["forecast"], after["forecast"])
    assert not np.allclose(before["actual"], after["actual"])


def test_changing_the_past_does_change_the_forecast(traffic):
    rewritten = traffic.copy()
    rewritten.loc["2025-01-01":"2025-12-01"] *= 2
    before, after = (forecast.backtest(table, ["2026Q1"]) for table in (traffic, rewritten))
    assert not np.allclose(before["forecast"], after["forecast"])


def test_the_baseline_is_the_same_month_a_year_earlier(traffic):
    rows = forecast.backtest(traffic, ["2026Q2"])
    baseline = rows[(rows["method"] == forecast.BASELINE) & (rows["route"] == "AAA-BBB")]
    expected = traffic[("WN", "AAA-BBB")].loc["2025-04-01":"2025-06-01"]
    assert baseline["forecast"].to_list() == pytest.approx(expected.to_list())


def test_the_method_is_chosen_before_it_is_scored(settings):
    config = settings.raw["forecast"]
    assert max(config["choose_on"]) < min(config["score_on"])


def test_error_measures_by_hand():
    rows = pd.DataFrame({"actual": [100.0, 300.0], "forecast": [110.0, 270.0], "naive_error": [20.0, 20.0]})
    assert forecast.wape(rows) == pytest.approx(40 / 400)
    assert forecast.mase(rows) == pytest.approx((10 / 20 + 30 / 20) / 2)
