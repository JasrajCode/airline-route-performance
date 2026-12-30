"""Refresh the report: download new data, rebuild the tables, run the checks and write the outputs.

Outputs are written only after the data checks and the report statements pass.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import duckdb

from . import analysis, charts, checks, claims, excel_model, exports, forecast, report, warehouse
from .config import CHARTS, EXCEL, INTERIM, OUTPUTS, ROOT, TABLEAU, WAREHOUSE, Settings, load_settings
from .download import db1c, ontime, statcan, transtats


def main() -> None:
    parser = argparse.ArgumentParser(prog="refresh", description=__doc__.split("\n")[0])
    parser.add_argument("--sample", action="store_true", help="run on one quarter and write to outputs/sample")
    parser.add_argument("--keep-raw", action="store_true", help="keep the large monthly downloads after they are summarised")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    started, settings = time.time(), load_settings()
    if options.sample:
        run_sample(settings.sample(), options.keep_raw)
    else:
        run(settings, options.keep_raw)
    print(f"Done in {time.time() - started:.0f} seconds.")


def build_warehouse(settings: Settings, path: Path, keep_raw: bool) -> duckdb.DuckDBPyConnection:
    print("Downloading missing files")
    transtats.ingest(settings)
    statcan.ingest(settings)
    ontime.ingest(settings, keep_raw)
    db1c.ingest(settings, keep_raw)
    INTERIM.mkdir(parents=True, exist_ok=True)
    con = warehouse.connect(settings, path)
    print("Loading into DuckDB and running the SQL models")
    warehouse.load_raw(con, settings)
    warehouse.run_models(con, settings)
    return con


def check_data(con, settings: Settings, sample: bool = False) -> dict:
    print("Running data checks")
    results = checks.run(con, settings.check_params(), sample=sample)
    new = [f"  {r.check.name}: {key} ({detail})" for r in results for key, detail in r.unexplained]
    summary = checks.summary(results)
    print(
        f"  {summary['total']} checks: {summary['passed']} passed, {summary['explained']} with only known issues, {len(new)} new problems"
    )
    if new:
        raise SystemExit("Unexplained data problems. Fix them or add them to config/known_issues.toml:\n" + "\n".join(new))
    return summary


def run(settings: Settings, keep_raw: bool) -> None:
    con = build_warehouse(settings, WAREHOUSE, keep_raw)
    quality = check_data(con, settings)
    print("Analysing and forecasting")
    results = analysis.run(con, settings) | {
        "quality": quality,
        "rules": settings.raw["routes"],
        "dashboard": settings.raw["dashboard"],
    }
    results["forecast"] = forecast.run(con, settings)
    print(f"  {claims.verify(results)} report statements verified")
    print("Writing the report, charts, Tableau files and Excel model")
    results = report.save(results)
    charts.draw_all(results, con, CHARTS)
    exports.write_all(con, results, TABLEAU)
    fell = results["variance"]["routes_fell"][0]
    excel_model.build(con, EXCEL / "route_pnl_model.xlsx", settings.period, f"{fell['carrier']} {fell['route']}")
    for path in report.write(results):
        print(f"  {path.relative_to(ROOT)}")


def run_sample(settings: Settings, keep_raw: bool) -> None:
    con = build_warehouse(settings, WAREHOUSE.with_name("sample.duckdb"), keep_raw)
    check_data(con, settings, sample=True)
    folder = OUTPUTS / "sample"
    folder.mkdir(parents=True, exist_ok=True)
    routes = exports.routes(con).drop(columns="New route").sort_values("Margin rank")
    routes.to_csv(folder / "routes.csv", index=False)
    best = con.execute("SELECT carrier || ' ' || route FROM route_ranking WHERE margin_rank = 1").fetchone()[0]
    excel_model.build(con, folder / "route_pnl_model.xlsx", settings.period, best)
    shown = routes[["Airline", "Cities", "Estimated margin", "Load factor", "Revenue per passenger"]]
    print(f"\nSample only: {settings.period}, priced from one month of tickets. The report uses a full year.\n")
    for title, part in (("Highest estimated margins", shown.head(5)), ("Lowest estimated margins", shown.tail(5))):
        print(f"{title}\n{part.to_string(index=False)}\n")
    print(f"All {len(routes)} routes: {folder.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
