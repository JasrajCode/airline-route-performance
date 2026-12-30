"""Published pages and report statements."""

import json

import pytest

from airline_routes import claims, report
from airline_routes.config import RESULTS


@pytest.fixture
def results():
    if not RESULTS.exists():
        pytest.skip("run `uv run refresh` first")
    return json.loads(RESULTS.read_text(encoding="utf-8"))


@pytest.mark.parametrize("template", report.PAGES)
def test_published_pages_match_the_results_file(results, template):
    """Fails if a page was edited by hand or results.json changed without a refresh."""
    assert report.PAGES[template].read_text(encoding="utf-8") == report.render(template, results)


def test_every_statement_holds_for_the_published_results(results):
    assert claims.verify(results) == len(claims.claims(results))


def test_a_statement_that_stops_being_true_stops_the_report(results):
    results["variance"]["airlines"]["F9"]["filed_result_after"] = 1e6  # a profit instead of a loss
    with pytest.raises(claims.StaleFinding, match="filed domestic loss still widened"):
        claims.verify(results)


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("percent", -0.116, "−12%"),
        ("percent", -0.0002, "0%"),
        ("change", 0.208, "+21%"),
        ("size", -0.112, "11%"),
        ("points", 0.0193, "1.9"),
        ("millions", -150_110_815, "−$150M"),
        ("cents", 0.2792, "27.9¢"),
        ("quarter", "2026Q3", "Q3 2026"),
        ("quarter_months", "2026Q4", "October to December 2026"),
    ],
)
def test_number_formats(name, value, expected):
    assert report.FILTERS[name](value) == expected
