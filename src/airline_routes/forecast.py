"""Backtest passenger forecasts and produce the next quarter.

Each method only receives months before the forecast period. The method is selected on the choose_on quarters
and evaluated on the score_on quarters in config/settings.toml.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from .analysis import label
from .config import CARRIER_NAMES, Settings, month_from_index, month_index

HORIZON = 3  # months in a quarter
MARKETS = ["AS", "WN", "F9", "Canada-US"]
BASELINE = "Same month last year"
RANGE = (0.10, 0.90)  # quantiles of the published range


def last_year(past: np.ndarray) -> np.ndarray:
    return past[-12 : -12 + HORIZON]


def last_year_with_growth(past: np.ndarray) -> np.ndarray:
    """Same months last year, scaled by growth over the latest three months."""
    return last_year(past) * past[-3:].sum() / past[-15:-12].sum()


def holt_winters(past: np.ndarray) -> np.ndarray:
    """Exponential smoothing with a damped trend and yearly seasonality, fitted on logs to keep forecasts positive."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        fit = ExponentialSmoothing(
            np.log(past),
            trend="add",
            damped_trend=True,
            seasonal="add",
            seasonal_periods=12,
            initialization_method="heuristic",
        ).fit(use_brute=False)
    return np.exp(fit.forecast(HORIZON))


def forecasts(past: np.ndarray) -> dict[str, np.ndarray]:
    """Return each method's forecast for the three months after `past`."""
    three = {
        BASELINE: last_year(past),
        "Last year x recent growth": last_year_with_growth(past),
        "Holt-Winters": holt_winters(past),
    }
    return {**three, "Average of the three": np.mean(list(three.values()), axis=0)}


def quarter_start(quarter: str) -> pd.Timestamp:
    return pd.Timestamp(year=int(quarter[:4]), month=3 * int(quarter[-1]) - 2, day=1)


def backtest(table: pd.DataFrame, quarters: list[str]) -> pd.DataFrame:
    """Forecast each quarter from the months before it. Returns one row per route, month and method."""
    rows = []
    for quarter in quarters:
        start = table.index.get_loc(quarter_start(quarter))
        for market, route in table.columns:
            series = table[(market, route)].to_numpy(float)
            past, actual = series[:start], series[start : start + HORIZON]
            # MASE denominator: in-sample error of the seasonal naive forecast.
            naive_error = np.abs(past[12:] - past[:-12]).mean()
            for method, values in forecasts(past).items():
                for step, value in enumerate(values):
                    rows.append((market, route, quarter, table.index[start + step], method, actual[step], value, naive_error))
    return pd.DataFrame(rows, columns=["market", "route", "quarter", "month", "method", "actual", "forecast", "naive_error"])


def wape(rows: pd.DataFrame) -> float:
    """Weighted absolute percentage error: total absolute error divided by total passengers."""
    return float((rows["forecast"] - rows["actual"]).abs().sum() / rows["actual"].sum())


def mase(rows: pd.DataFrame) -> float:
    """Mean absolute scaled error, relative to the in-sample error of the seasonal naive forecast."""
    return float(((rows["forecast"] - rows["actual"]).abs() / rows["naive_error"]).mean())


def score(rows: pd.DataFrame) -> dict[str, dict]:
    return {
        method: {
            "wape": wape(group),
            "mase": mase(group),
            "bias": float(group["forecast"].sum() / group["actual"].sum() - 1),
        }
        for method, group in rows.groupby("method")
    }


def error_range(rows: pd.DataFrame) -> pd.DataFrame:
    """Quantiles of actual / forecast by market."""
    ratio = (rows["actual"] / rows["forecast"]).groupby(rows["market"])
    return pd.DataFrame({"low": ratio.quantile(RANGE[0]), "high": ratio.quantile(RANGE[1])})


def coverage(ranges: pd.DataFrame, rows: pd.DataFrame) -> float:
    joined = rows.join(ranges, on="market")
    ratio = joined["actual"] / joined["forecast"]
    return float(ratio.between(joined["low"], joined["high"]).mean())


def pick_routes(table: pd.DataFrame) -> list[tuple[str, str]]:
    """Select two routes per market: the busiest, and the one of the ten busiest with the largest annual change."""
    latest, before = table.iloc[-12:].sum(), table.iloc[-24:-12].sum()
    chosen = []
    for market in MARKETS:
        busiest = latest[market].nlargest(10).index
        change = (latest[market] - before[market]).abs()[busiest]
        chosen += [(market, busiest[0]), (market, change.drop(busiest[0]).idxmax())]
    return chosen


def run(con, settings: Settings) -> dict:
    """Backtest every method, then forecast the next quarter with the selected one."""
    config = settings.raw["forecast"]
    table = (
        con.execute("SELECT market, route, month, passengers FROM forecast_input")
        .df()
        .pivot(index="month", columns=["market", "route"], values="passengers")
        .sort_index()
        .sort_index(axis=1)
    )
    tested = backtest(table, config["choose_on"] + config["score_on"])
    choosing, scoring = (tested[tested["quarter"].isin(config[k])] for k in ("choose_on", "score_on"))
    choice_scores = score(choosing)
    chosen = min(choice_scores, key=lambda method: choice_scores[method]["wape"])

    best = tested[tested["method"] == chosen]
    ranges = error_range(best)
    range_test = coverage(error_range(choosing[choosing["method"] == chosen]), scoring[scoring["method"] == chosen])

    def compare(by: list[str], rows: pd.DataFrame = tested) -> pd.DataFrame:
        return pd.DataFrame(
            {
                name: rows[rows["method"] == method].groupby(by).apply(wape, include_groups=False)
                for name, method in (("method", chosen), ("baseline", BASELINE))
            }
        )

    by_route = compare(["market", "route"])
    unseen = compare(["market", "route"], scoring)  # evaluation quarters only
    first = month_index(settings.as_of) + 1
    months = [pd.Timestamp(f"{month_from_index(first + step)}-01") for step in range(HORIZON)]
    published = []
    for market, route in pick_routes(table):
        past = table[(market, route)].to_numpy(float)
        low, high = ranges.loc[market]
        for month, value, year_ago in zip(months, forecasts(past)[chosen], last_year(past), strict=True):
            published.append(
                {
                    "market": market,
                    "route": route,
                    "month": month,
                    "forecast": value,
                    "low": value * low,
                    "high": value * high,
                    "same_month_last_year": year_ago,
                }
            )
    new = pd.DataFrame(published)

    city = dict(con.execute("SELECT airport, city FROM dim_airport").fetchall())
    routes = []
    for (market, route), rows in new.groupby(["market", "route"], sort=False):
        error = by_route.loc[(market, route)]
        routes.append(
            {
                "market": market,
                "market_name": CARRIER_NAMES.get(market, market),
                "route": route,
                "label": label(*(city[airport] for airport in route.split("-"))),
                "months": [
                    {
                        "month": f"{r.month:%Y-%m}",
                        "forecast": r.forecast,
                        "low": r.low,
                        "high": r.high,
                        "same_month_last_year": r.same_month_last_year,
                    }
                    for r in rows.itertuples()
                ],
                "quarter_forecast": float(rows["forecast"].sum()),
                "quarter_last_year": float(rows["same_month_last_year"].sum()),
                "wape": float(error["method"]),
                "baseline_wape": float(error["baseline"]),
            }
        )

    return {
        "quarter": f"{months[0].year}Q{(months[0].month - 1) // 3 + 1}",
        "chosen": chosen,
        "baseline": BASELINE,
        "choose_on": config["choose_on"],
        "score_on": config["score_on"],
        "routes_tested": table.shape[1],
        "forecasts_tested": len(best),
        "choice_scores": choice_scores,
        "test_scores": score(scoring),
        "by_quarter": compare(["quarter"]).reset_index().to_dict("records"),
        "by_market": compare(["market"]).reset_index().to_dict("records"),
        "routes_where_baseline_wins": int((unseen["baseline"] < unseen["method"]).sum()),
        "range_coverage_target": RANGE[1] - RANGE[0],
        "range_coverage_test": range_test,
        "ranges": ranges.reset_index().to_dict("records"),
        "routes": routes,
    }
