"""SQL models on the synthetic data, against hand-calculated values."""

import pytest

from .conftest import AIRCRAFT_COST, FUNCTIONAL_COST, REGIONAL, SCALE


def one(con, sql):
    return con.execute(sql).fetchone()


# Revenue


def test_connecting_fare_is_split_by_distance(toy):
    """$300 over 500 + 1,000 miles splits into $100 and $200, matching the nonstop fares."""
    fares = dict(
        toy.execute("SELECT route, survey_fare FROM revenue_base WHERE filing_carrier = 'WN' AND quarter = '2026Q3'").fetchall()
    )
    assert fares["AAA-BBB"] == pytest.approx(100)
    assert fares["BBB-CCC"] == pytest.approx(200)


def test_award_tickets_do_not_drag_the_average_fare_down(toy):
    award, fare = one(
        toy,
        """SELECT award_passengers / surveyed_passengers, survey_fare FROM revenue_base
                              WHERE filing_carrier = 'HA' AND quarter = '2025Q4'""",
    )
    assert award == pytest.approx(0.10)
    assert fare == pytest.approx(60)


def test_revenue_is_scaled_to_the_accounts(toy):
    scale = [row[0] for row in toy.execute("SELECT scale FROM revenue_scale").fetchall()]
    assert scale == pytest.approx([SCALE] * len(scale))
    gap = one(
        toy,
        """SELECT max(abs(route_ticket_revenue + route_fee_revenue - ticket_revenue - bag_fees - change_fees))
                      FROM reconciliation JOIN stg_income USING (filing_carrier, quarter)""",
    )
    assert gap[0] == pytest.approx(0, abs=1)


# Costs


def test_route_costs_add_up_to_reported_costs(toy):
    rows = toy.execute("SELECT route_cost, regional_partner_expense, reported_operating_expense FROM reconciliation").fetchall()
    expected = 1000 * (sum(AIRCRAFT_COST.values()) + sum(FUNCTIONAL_COST.values()))
    assert len(rows) == 12  # Southwest and Alaska for 5 quarters, Hawaiian for 2
    for route_cost, regional, reported in rows:
        assert route_cost == pytest.approx(expected)
        assert regional == 1000 * REGIONAL
        assert route_cost + regional == pytest.approx(reported)


def test_each_aircraft_type_keeps_its_own_hourly_cost(toy):
    """The second aircraft type in the synthetic accounts costs 1.5 times as much per hour."""
    rate = dict(
        toy.execute("""SELECT aircraft_family, fuel_per_hour FROM aircraft_rate
                               WHERE filing_carrier = 'WN' AND quarter = '2026Q3'""").fetchall()
    )
    assert rate[614] / rate[612] == pytest.approx(1.5)


def test_landing_costs_follow_departures_and_handling_follows_passengers(toy):
    rows = toy.execute("""SELECT route, departures, passengers, landing_and_servicing, passenger_handling
                          FROM route_cost WHERE filing_carrier = 'WN' AND quarter = '2026Q3' ORDER BY route""").fetchall()
    (_, dep_a, pax_a, land_a, handle_a), (_, dep_b, pax_b, land_b, handle_b) = rows
    assert land_a / land_b == pytest.approx(dep_a / dep_b)
    assert handle_a / handle_b == pytest.approx(pax_a / pax_b)
    assert land_a + land_b == pytest.approx(1000 * FUNCTIONAL_COST["AIR_SVC"])


def test_margins(toy):
    for revenue, variable, total, contribution, profit in toy.execute(
        "SELECT revenue, variable_cost, total_cost, contribution, profit FROM route_pnl"
    ).fetchall():
        assert contribution == pytest.approx(revenue - variable)
        assert profit == pytest.approx(revenue - total)
        assert variable < total


# Mergers, renamed airports and regional partners


def test_hawaiian_counts_as_alaska_in_every_period(toy):
    quarters = one(toy, "SELECT quarters FROM route_pnl WHERE carrier = 'AS' AND route = 'HHH-III'")[0]
    assert quarters == 4
    assert one(toy, "SELECT count(*) FROM route_pnl WHERE carrier = 'HA'")[0] == 0


def test_a_renamed_airport_stays_one_route(toy):
    rows = toy.execute("SELECT route, quarters FROM route_pnl WHERE route LIKE 'AAA-%' AND carrier = 'AS'").fetchall()
    assert rows == [("AAA-NEW", 4)]


def test_regional_partner_is_credited_to_the_airline_that_sells_the_seat(toy):
    """SkyWest operates for Delta here, so Southwest has one rival, not two."""
    hhi, rivals = one(toy, "SELECT hhi, rivals FROM route_competition WHERE route = 'AAA-BBB'")
    southwest = 14_000 / (14_000 + 1_400 + 2_800)
    assert rivals == 1
    assert hhi == pytest.approx(southwest**2 + (1 - southwest) ** 2, abs=1e-6)


# Decompositions


@pytest.mark.parametrize("table", ["airline_variance", "route_variance"])
def test_variance_effects_add_up_to_the_change_in_profit(toy, table):
    rows = toy.execute(f"""SELECT profit_after - profit_before, volume + price + capacity + fuel_price + aircraft_cost + other_cost
                           FROM {table}""").fetchall()
    assert rows
    for change, effects in rows:
        assert effects == pytest.approx(change, abs=0.01)


def test_canada_change_splits_into_seats_and_load_factor(toy):
    change, seats, load = one(
        toy,
        """SELECT passengers_after - passengers_before, seats_effect, load_factor_effect
                                      FROM canada_change WHERE name = 'Air Canada' AND quarter = '2026Q3'""",
    )
    assert seats + load == pytest.approx(change)
    assert seats < 0 < load  # fewer seats, fuller aircraft


def test_reliability_rates(toy):
    late, cancelled = one(
        toy, "SELECT late_share, cancelled_share FROM route_reliability WHERE carrier = 'WN' AND route = 'AAA-BBB'"
    )
    assert late == pytest.approx(0.20)
    assert cancelled == pytest.approx(2 / 102)
