"""Tests for the directional statements in the report.

Numbers in the README update on refresh but sentences do not, so the refresh stops if the data no longer
supports one of them.
"""

from __future__ import annotations

A321NEO = "721"  # BTS aircraft type code
COST_METHODS = ("", "_top_down")  # suffixes of the margin fields


class StaleFinding(RuntimeError):
    """Raised when the data no longer supports a statement in the report."""


def frontier(variance: dict) -> dict[str, bool]:
    airlines = variance["airlines"]
    f9 = airlines["F9"]
    gains = [f9["volume"], f9["price"]]
    costs = [f9["capacity"], f9["fuel_price"], f9["aircraft_cost"], f9["other_cost"]]
    cost_growth = f9["cost_after"] - f9["cost_before"]
    revenue_growth = f9["revenue_after"] - f9["revenue_before"]
    loss_widened = f9["filed_result_after"] < f9["filed_result_before"] < 0
    spirit = variance["spirit_exit"]["extra_rise"].values()

    fell = variance["routes_fell"][0]
    loss_grew = fell["profit_after"] < fell["profit_before"] < 0
    seats = variance["fell_furthest_seats"]
    spirit_seats = sum(s["seats_before"] for s in seats if s["brand"] == "NK")
    seats_added = sum(s["seats_after"] - s["seats_before"] for s in seats if s["brand"] not in ("NK", "WN"))
    return {
        "Frontier's revenue changed more than any other airline's": variance["biggest_change"] == "F9",
        "Frontier's revenue rose and its filed domestic loss still widened": f9["revenue_growth"] > 0 and loss_widened,
        "Frontier's costs grew by more than its revenue": cost_growth > revenue_growth > 0,
        "Extra flying, fuel and aircraft were most of the added cost": -sum(costs[:3]) > 0.5 * cost_growth,
        "Higher prices were Frontier's biggest gain": max(gains) == f9["price"] and min(gains) > 0,
        "Every cost line reduced Frontier's profit": max(costs) < 0,
        "Extra flying was Frontier's biggest added cost": min(costs) == f9["capacity"],
        "Frontier's modelled costs match its filings within 1%": abs(variance["filing_gap"]["F9"]) < 0.01,
        "Frontier's extra flights were mostly on the A321neo": str(variance["fleet"]["code"]) == A321NEO,
        "Fuel prices rose at all three airlines": all(a["fuel_price_after"] > a["fuel_price_before"] for a in airlines.values()),
        "Fares rose at all three airlines": all(a["accounts_fare_after"] > a["accounts_fare_before"] for a in airlines.values()),
        "Fares rose more where Spirit used to fly, however routes are weighted": all(s["low"] > 0 for s in spirit),
        "Southwest Orlando-San Juan had the largest fall in profit": fell["route"] == "MCO-SJU" and loss_grew,
        "Other airlines added more seats there than Spirit left": seats_added > spirit_seats > 0,
    }


def profitability(routes: dict, drivers: dict, airlines: list[dict]) -> dict[str, bool]:
    main, simple = drivers["split"], drivers["split_top_down"]
    fifths = (drivers["fifths"], drivers["fifths_top_down"])
    rival, distance = drivers["one_more_rival"], drivers["double_distance"]
    agreement = {a["carrier"]: round(a["method_rank_correlation"], 2) for a in airlines}
    alaska_agrees_least = agreement["WN"] == agreement["F9"] > 0.85 > agreement["AS"]
    return {
        "The best fifth is emptier than the middle fifth": all(f[0]["load_factor"] < f[2]["load_factor"] for f in fifths),
        "Fare explains about two thirds of the difference": all(0.6 < s["fare_for_distance"] < 0.72 for s in (main, simple)),
        "The cost methods disagree on full planes": abs(main["load_factor"]) < 0.05 and 0.15 < simple["load_factor"] < 0.25,
        "The cost methods disagree on distance": distance["margin"]["high"] < 0 < distance["margin_top_down"]["high"],
        "One more rival goes with lower fares and fuller planes": rival["log_yield"]["high"] < 0 < rival["load_factor"]["low"],
        "The effect of rivals on margin depends on the method": rival["margin"]["high"] < 0 < rival["margin_top_down"]["high"],
        "The methods agree equally for Southwest and Frontier, less for Alaska": alaska_agrees_least,
        "Most routes do not cover every cost": routes["profitable"] < routes["ranked"] / 2,
        "Most routes cover their running costs": routes["covering"] > routes["ranked"] / 2,
    }


def new_routes(new: dict, routes: dict, cities: dict, san_diego: list[dict]) -> dict[str, bool]:
    first, second = new["airports"][:2]
    lowest_cities = [c["city"] for c in cities["below_average"][:3]]
    growing = [a for a in san_diego if a["carrier"] in ("AS", "WN")]
    pairs = [(a, method) for a in growing for method in COST_METHODS]
    return {
        "Most new routes rank in the worst fifth": new["share_in_worst_fifth"] > 0.5,
        "New routes do worse than established ones": new["median_margin"] < new["median_margin_established"],
        "The ten best routes are all short": max(x["distance"] for x in routes["best"]) <= 650,
        "Half or more of the ten worst routes are new": sum(x["is_new"] for x in routes["worst"]) >= 5,
        "San Diego has the most new routes": first["airport"] == "SAN" and first["routes"] > second["routes"],
        "San Diego is among the three cities furthest below average": "San Diego, CA" in lowest_cities,
        "Alaska and Southwest grew faster in San Diego": all(
            a["seat_growth_here"] > a["seat_growth_everywhere"] for a in growing
        ),
        "Both earn less in San Diego": all(a[f"margin_here{m}"] < a[f"margin_elsewhere{m}"] for a, m in pairs),
        "The gap remains without the new routes": all(
            a[f"established_margin_here{m}"] < a[f"established_margin_elsewhere{m}"] for a, m in pairs
        ),
    }


def reliability(results: dict) -> dict[str, bool]:
    rise, late = results["biggest_rise"][0], results["correlation"]["late_share"]
    now, before = (
        {a["carrier"]: a["late_share"] for a in results["airlines"] if a["period"] == period}
        for period in ("latest 12 months", "year before")
    )
    margin, simple_margin = late["margin"], late["margin_top_down"]
    return {
        "San Francisco is the least punctual airport": results["worst_airports"][0]["airport"] == "SFO",
        "San Francisco had the largest rise in late flights": rise["airport"] == "SFO",
        "About half of the three airlines' San Francisco flights ran late": 0.47 <= rise["late_after"] <= 0.53,
        "The air traffic system's share of delay rose": rise["airspace_share_after"] > rise["airspace_share_before"],
        "Landings were cut at the start of the comparison, in April 2026": results["rise_from"] == "2026-04",
        "Frontier runs late most often, then Southwest, then Alaska": now["F9"] > now["WN"] > now["AS"],
        "Southwest got less punctual": now["WN"] > before["WN"],
        "New York LaGuardia cancels the most": results["most_cancelled_airport"]["airport"] == "LGA",
        "Late routes are fuller": late["load_factor"]["low"] > 0,
        "Late routes earn less under the main cost method": margin["high"] < 0,
        "The simpler method shows no clear link": simple_margin["low"] < 0 < simple_margin["high"],
    }


def canada(results: dict) -> dict[str, bool]:
    first, second = results["before"], results["after"]
    total = {q: results["total"][q]["growth"] for q in (first, second)}
    growth = {q: {a["name"]: a["growth"] for a in results["airlines"][q]} for q in (first, second)}
    canadians, americans = results["border"]["canadians_returning"], results["border"]["americans_arriving"]
    vancouver = next(a for a in results["airports"][second] if a["name"] == "YVR")
    return {
        "Canada-US travel fell, then partly recovered": total[first] < 0 < total[second] and results["still_missing"] < 0,
        "Canadians flew less, then partly came back": canadians["first"] < 0 < canadians["second"],
        "Americans flew more in both years": min(americans.values()) > 0,
        "US airlines grew in both years": min(g["US airlines"] for g in growth.values()) > 0,
        "Air Canada fell, then recovered": growth[first]["Air Canada"] < 0 < growth[second]["Air Canada"],
        "WestJet shrank in both years": max(g["WestJet"] for g in growth.values()) < 0,
        "Vancouver lost far fewer passengers than seats": vancouver["seat_growth"] < 2 * vancouver["growth"] < 0,
        "T-100 and Statistics Canada agree within 2% each year": results["statcan_total_gap"] < 0.02,
        "The comparison uses July to September": second.endswith("Q3"),
    }


def forecast(results: dict) -> dict[str, bool]:
    chosen, baseline = (results["test_scores"][results[k]]["wape"] for k in ("chosen", "baseline"))
    coverage_gap = abs(results["range_coverage_test"] - results["range_coverage_target"])
    return {
        "The forecast beats the same month last year on the evaluation quarters": chosen < baseline,
        "It wins in every quarter tested": all(q["method"] < q["baseline"] for q in results["by_quarter"]),
        "It loses on some routes": results["routes_where_baseline_wins"] > 0,
        "The published ranges held up when tested": coverage_gap < 0.05,
        "The forecast builds on the shutdown month, November 2025": results["quarter"] == "2026Q4",
    }


def claims(r: dict) -> dict[str, bool]:
    """Return each statement in the report and whether the results support it."""
    return {
        **frontier(r["variance"]),
        **profitability(r["routes"], r["drivers"], r["airlines"]),
        **new_routes(r["new_routes"], r["routes"], r["cities"], r["focus_airport"]["airlines"]),
        **reliability(r["reliability"]),
        **canada(r["canada"]),
        **forecast(r["forecast"]),
    }


def verify(results: dict) -> int:
    checked = claims(results)
    broken = [text for text, holds in checked.items() if not holds]
    if broken:
        raise StaleFinding("the data no longer supports these findings; rewrite them:\n  - " + "\n  - ".join(broken))
    return len(checked)
