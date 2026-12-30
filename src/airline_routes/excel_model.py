"""Excel profit and loss model for a single route.

The workbook uses live formulas. Results are stored with each formula so that values also appear in file
previews and Protected View.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

from .analysis import label
from .config import CARRIER_NAMES

# Cost lines by driver
PER_FLIGHT = {
    "pilots": "Pilots",
    "maintenance": "Maintenance",
    "flight_attendants": "Flight attendants",
    "landing_and_servicing": "Landing and aircraft servicing",
}
PER_PASSENGER = {"passenger_handling": "Passenger handling", "food_and_cabin": "Food and cabin supplies"}
FIXED = {"ownership": "Aircraft rent and depreciation", "advertising": "Advertising", "overhead": "Overhead"}

DATA_COLUMNS = [
    *("key", "airline", "route", "cities", "distance", "departures", "seats", "passengers", "revenue", "gallons", "fuel"),
    *PER_FLIGHT,
    *PER_PASSENGER,
    "reservations_and_sales",
    *FIXED,
    "profit",
]
TEXT_COLUMNS = 4  # leading text columns
FUEL_STEPS = [-0.3, -0.2, -0.1, 0.0, 0.1, 0.2, 0.3]
LOAD_STEPS = [0.09, 0.06, 0.03, 0.0, -0.03, -0.06, -0.09]

SHEET, DATA = "Route P&L", "Route data"
FIRST = 5  # first data row on the Route data sheet
TOP = 14  # heading row of the statement
GRID_ROW, GRID_COLUMN = 9, 6  # top left cell of the sensitivity grid (G9)

GREEN, BLUE, YELLOW, GREY, RULE, MUTED = "#008000", "#0000FF", "#FFFF00", "#F0F0F0", "#C2C2C2", "#666666"
NUMBERS = {
    "money": "$#,##0;($#,##0);-",
    "cents": '0.00"¢"',
    "count": "#,##0",
    "rate": "0.0%;(0.0%);0.0%",
    "fare": "$#,##0.00",
    "points": "+0.0%;-0.0%;0.0%",
}

NOTES = {
    "These are estimates": (
        "Airlines do not publish route profits. Revenue comes from a 40% sample of tickets, scaled to what the airline "
        "reported. Costs are the airline's reported domestic costs, shared across routes."
    ),
    "What is left out": (
        "Loyalty program and cargo income, because neither can be tied to a route. Every margin here is on tickets and fees only."
    ),
    "How costs respond": (
        "Fuel moves with the fuel price. Handling and food move with passengers. Reservations and sales move with "
        "revenue. Crew, maintenance and landing costs belong to the flight, so they do not change when a plane is "
        "fuller. Rent, advertising and overhead stay fixed."
    ),
    "What it does not do": (
        "It does not guess how demand reacts: raising fares in the model does not lose any passengers. Change the load "
        "factor yourself to test that."
    ),
    "Contribution margin": (
        "Revenue minus the costs that would disappear if the route were dropped, as a share of revenue. Positive means "
        "the route helps pay for the rest of the airline."
    ),
    "Margin": "Revenue minus a full share of all costs, including aircraft and overhead, as a share of revenue.",
    "RASM and CASM": (
        "Revenue and cost per available seat mile: one seat flown one mile. Dividing by seat miles lets you compare "
        "routes of different size and length."
    ),
    "Break-even load factor": (
        "The share of seats that must be filled, at this fare and cost, for the margin to be zero. Above 100% means the "
        "route cannot break even at this fare."
    ),
    "Colours": "Blue text: a number you can change. Yellow: start here. Black: formula. Green: pulled from the Route data sheet.",
}


@dataclass
class Line:
    """One row of the statement. Formulas refer to other rows as {name}."""

    text: str
    base: str
    what_if: str
    number: str = "money"
    total: bool = False


def route_data(con) -> pd.DataFrame:
    d = con.execute("SELECT * FROM route_ranking ORDER BY carrier, route").df()
    d["key"], d["airline"] = d["carrier"] + " " + d["route"], d["carrier"].map(CARRIER_NAMES)
    d["cities"] = [label(a, b) for a, b in zip(d["city_a"], d["city_b"], strict=True)]
    return d[DATA_COLUMNS].round(2)  # rounded so repeated runs produce identical files


def statement_values(route: pd.Series) -> dict[str, float]:
    """Calculate the statement in Python, for the values stored with each formula."""
    v = {name: float(route[name]) for name in DATA_COLUMNS[TEXT_COLUMNS:]}
    v |= {"load": v["passengers"] / v["seats"], "fare": v["revenue"] / v["passengers"], "price": v["fuel"] / v["gallons"]}
    v["variable"] = v["fuel"] + sum(v[c] for c in (*PER_FLIGHT, *PER_PASSENGER)) + v["reservations_and_sales"]
    v["contribution"] = v["revenue"] - v["variable"]
    v["profit"] = v["contribution"] - sum(v[c] for c in FIXED)
    v |= {"contribution_margin": v["contribution"] / v["revenue"], "margin": v["profit"] / v["revenue"]}
    seat_miles = v["seats"] * v["distance"]
    v |= {"rasm": 100 * v["revenue"] / seat_miles, "casm": 100 * (v["revenue"] - v["profit"]) / seat_miles}
    set_by_flight = v["fuel"] + sum(v[c] for c in (*PER_FLIGHT, *FIXED))
    kept = v["revenue"] - v["reservations_and_sales"] - sum(v[c] for c in PER_PASSENGER)
    v["break_even"] = set_by_flight / (kept / v["passengers"]) / v["seats"]
    return v


class RouteModel:
    """Builds the workbook."""

    def __init__(self, con, path: Path, period: str, route: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.period, self.data = period, route_data(con)
        self.position = int(self.data.index[self.data["key"] == route][0])
        self.chosen = self.data.loc[self.position]
        self.values = statement_values(self.chosen)
        self.last = FIRST + len(self.data) - 1
        self.book = xlsxwriter.Workbook(str(path))
        # A fixed creation date keeps the file identical between runs.
        self.book.set_properties({"title": "Route profit and loss model", "created": datetime(2026, 1, 1)})
        self.book.formats[0].set_font_name("Arial")
        self.book.formats[0].set_font_size(10)
        self.model, self.source, self.notes = (self.book.add_worksheet(name) for name in (SHEET, DATA, "Notes"))
        self.rows: dict[str, int] = {}

    def style(self, number: str | None = None, **extra):
        shown = {"num_format": NUMBERS[number]} if number else {}
        return self.book.add_format({"font_name": "Arial", "font_size": 10, "valign": "vcenter", **shown, **extra})

    def header(self, **extra):
        return self.style(bold=True, bg_color=GREY, bottom=1, bottom_color=RULE, **extra)

    def write(self) -> None:
        self.write_data()
        self.write_inputs()
        self.write_statement()
        self.write_sensitivity()
        self.write_notes()
        self.model.set_landscape()
        self.model.fit_to_pages(1, 1)
        self.model.activate()
        self.book.close()

    def write_data(self) -> None:
        sheet = self.source
        sheet.write("A1", "Route data", self.style(bold=True, font_size=14))
        about = "one row per airline and route. Written by the pipeline from BTS T-100, DB1C and Form 41; see the README for the method."
        sheet.write("A2", f"Estimates for {self.period}, {about}", self.style(font_color=MUTED))
        for column, name in enumerate(DATA_COLUMNS):
            is_text = column < TEXT_COLUMNS
            title = self.header() if is_text else self.header(align="right")
            sheet.write(FIRST - 2, column, name.replace("_", " ").capitalize(), title)
            sheet.write_column(FIRST - 1, column, self.data[name], self.style(None if is_text else "count"))
        for columns, width in (("A:A", 14), ("B:C", 11), ("D:D", 30), (f"E:{xl_col_to_name(len(DATA_COLUMNS) - 1)}", 14)):
            sheet.set_column(columns, width)
        sheet.freeze_panes(FIRST - 1, 1)
        sheet.autofilter(FIRST - 2, 0, self.last - 1, len(DATA_COLUMNS) - 1)

    def lookup(self, column: str) -> str:
        letter = xl_col_to_name(DATA_COLUMNS.index(column))
        return f"INDEX('{DATA}'!${letter}${FIRST}:${letter}${self.last},$B$5)"

    def write_inputs(self) -> None:
        sheet, keys = self.model, f"'{DATA}'!$A${FIRST}:$A${self.last}"
        sheet.hide_gridlines(2)
        for columns, width in (("A:A", 36), ("B:D", 15), ("E:E", 3), ("F:F", 13), ("G:M", 9.5)):
            sheet.set_column(columns, width)
        sheet.write("A1", "Route profit and loss model", self.style(bold=True, font_size=14))
        about = "Pick a route in the yellow box, then change the blue what-if numbers. Everything else recalculates."
        sheet.write("A2", about, self.style(font_color=MUTED))
        sheet.write("A4", "Route", self.style(bold=True))
        sheet.write("B4", self.chosen["key"], self.style(font_color=BLUE, bg_color=YELLOW, bold=True))
        hint = {"input_title": "Pick a route", "input_message": "AS Alaska, WN Southwest, F9 Frontier"}
        sheet.data_validation("B4", {"validate": "list", "source": f"={keys}", **hint})
        linked = {"font_color": GREEN, "align": "right"}
        sheet.write("A5", "Row in the data sheet")
        sheet.write_formula("B5", f"=MATCH(B4,{keys},0)", self.style("count", **linked), self.position + 1)
        sheet.write("A6", "Cities")
        sheet.write_formula("B6", "=" + self.lookup("cities"), self.style(**linked), self.chosen["cities"])
        sheet.write("A7", "Distance in miles")
        sheet.write_formula("B7", "=" + self.lookup("distance"), self.style("count", **linked), self.chosen["distance"])
        for column in "ABCD":
            sheet.write(f"{column}9", "What if" if column == "A" else None, self.header())
        levers = {
            "fuel_change": "Fuel price changes by",
            "load_change": "Load factor changes by (points)",
            "fare_change": "Average fare changes by",
        }
        for row, (name, text) in enumerate(levers.items(), start=10):
            sheet.write(f"A{row}", text)
            sheet.write(f"B{row}", 0, self.style("points", font_color=BLUE, bg_color=YELLOW))
            self.book.define_name(name, f"='{SHEET}'!$B${row}")

    def lines(self) -> dict[str, Line | None]:
        look = self.lookup
        fixed_sum = "SUM(X{ownership}:X{overhead})"
        break_even = (
            "(X{fuel}+SUM(X{pilots}:X{landing_and_servicing})+"
            + fixed_sum
            + ")/(X{seats}*(X{fare}*(1-X{reservations_and_sales}/X{revenue})"
            "-SUM(X{passenger_handling}:X{food_and_cabin})/X{passengers}))"
        )

        def both(formula: str) -> tuple[str, str]:
            """Return the formula for the estimate (column B) and the what-if case (column C)."""
            return formula.replace("X", "B"), formula.replace("X", "C")

        sales = "reservations_and_sales"
        return {
            "departures": Line("Flights, both directions", look("departures"), "B{departures}", "count"),
            "seats": Line("Seats", look("seats"), "B{seats}", "count"),
            "load": Line(
                "Load factor (share of seats filled)", look("passengers") + "/B{seats}", "MIN(1,B{load}+load_change)", "rate"
            ),
            "passengers": Line("Passengers", *both("X{seats}*X{load}"), "count"),
            "fare": Line(
                "Revenue per passenger, with fees", look("revenue") + "/B{passengers}", "B{fare}*(1+fare_change)", "fare"
            ),
            "gallons": Line("Gallons of fuel", look("gallons"), "B{gallons}", "count"),
            "price": Line("Fuel price per gallon", look("fuel") + "/B{gallons}", "B{price}*(1+fuel_change)", "fare"),
            "gap_1": None,
            "revenue": Line("Revenue", *both("X{passengers}*X{fare}"), total=True),
            "fuel": Line("Fuel", *both("X{gallons}*X{price}")),
            **{c: Line(text, look(c), f"B{{{c}}}") for c, text in PER_FLIGHT.items()},
            **{c: Line(text, look(c), f"B{{{c}}}/B{{passengers}}*C{{passengers}}") for c, text in PER_PASSENGER.items()},
            sales: Line("Reservations and sales", look(sales), f"B{{{sales}}}/B{{revenue}}*C{{revenue}}"),
            "variable": Line("Costs that stop if the flights stop", *both("SUM(X{fuel}:X{" + sales + "})"), total=True),
            "contribution": Line("Contribution", *both("X{revenue}-X{variable}"), total=True),
            "contribution_margin": Line("Contribution margin", *both("X{contribution}/X{revenue}"), "rate"),
            **{c: Line(text, look(c), f"B{{{c}}}") for c, text in FIXED.items()},
            "profit": Line("Profit after a full share of costs", *both("X{contribution}-" + fixed_sum), total=True),
            "margin": Line("Margin", *both("X{profit}/X{revenue}"), "rate", total=True),
            "gap_2": None,
            "rasm": Line("Revenue per seat mile (RASM)", *both("100*X{revenue}/(X{seats}*$B$7)"), "cents"),
            "casm": Line("Cost per seat mile (CASM)", *both("100*(X{revenue}-X{profit})/(X{seats}*$B$7)"), "cents"),
            "break_even": Line("Load factor needed to break even", *both(break_even), "rate"),
        }

    def write_statement(self) -> None:
        sheet, lines = self.model, self.lines()
        for column, text in zip("ABCD", (self.period, "Estimate", "What if", "Change"), strict=True):
            sheet.write(f"{column}{TOP}", text, self.header() if column == "A" else self.header(align="right"))
        self.rows = {name: TOP + 1 + i for i, name in enumerate(lines)}
        for name, line in lines.items():
            if line is None:
                continue
            row, look = self.rows[name], {"bold": True, "top": 1, "top_color": RULE} if line.total else {}
            linked = {"font_color": GREEN} if "INDEX(" in line.base else {}
            sheet.write(f"A{row}", line.text, self.style(**look))
            sheet.write_formula(
                f"B{row}", "=" + line.base.format(**self.rows), self.style(line.number, **look, **linked), self.values[name]
            )
            sheet.write_formula(
                f"C{row}", "=" + line.what_if.format(**self.rows), self.style(line.number, **look), self.values[name]
            )
            change = "points" if line.number == "rate" else line.number
            sheet.write_formula(f"D{row}", f"=C{row}-B{row}", self.style(change, **look), 0)
        row = self.rows["break_even"] + 2
        sheet.write(f"A{row}", "Check: matches the pipeline's estimate", self.style(font_color=MUTED))
        matches = f'=IF(ABS(B{self.rows["profit"]}-{self.lookup("profit")})<1,"OK","DIFFERENT")'
        sheet.write_formula(f"B{row}", matches, self.style(font_color=GREEN, align="right"), "OK")

    def grid_formula(self, load_cell: str, fuel_cell: str) -> str:
        """Margin for one combination of load factor and fuel price changes."""
        at = {name: f"$B${row}" for name, row in self.rows.items()}
        carried = f"{at['seats']}*MIN(1,{at['load']}+{load_cell})"
        by_flight = f"SUM({at['pilots']}:{at['landing_and_servicing']})+SUM({at['ownership']}:{at['overhead']})"
        by_passenger = f"SUM({at['passenger_handling']}:{at['food_and_cabin']})/{at['passengers']}"
        cost = f"{at['fuel']}*(1+{fuel_cell})+{by_flight}+{carried}*{by_passenger}"
        return f"=1-({cost})/({carried}*{at['fare']}*(1+fare_change))-{at['reservations_and_sales']}/{at['revenue']}"

    def grid_value(self, load: float, fuel: float) -> float:
        v = self.values
        carried = v["seats"] * min(1, v["load"] + load)
        by_passenger = sum(v[c] for c in PER_PASSENGER) / v["passengers"]
        cost = v["fuel"] * (1 + fuel) + sum(v[c] for c in (*PER_FLIGHT, *FIXED)) + carried * by_passenger
        return 1 - cost / (carried * v["fare"]) - v["reservations_and_sales"] / v["revenue"]

    def write_grid(self, first_row: int) -> None:
        """Write the sensitivity grid. Fuel price changes are read from row 8."""
        axis, cell = self.axis_style(), self.style("rate", align="center")
        for j, load in enumerate(LOAD_STEPS):
            self.model.write(f"F{first_row + j}", load, axis)
            for i, fuel in enumerate(FUEL_STEPS):
                letter = xl_col_to_name(GRID_COLUMN + i)
                formula = self.grid_formula(f"$F{first_row + j}", f"{letter}$8")
                self.model.write_formula(f"{letter}{first_row + j}", formula, cell, self.grid_value(load, fuel))

    def axis_style(self):
        return self.style("points", bold=True, font_color=BLUE, bg_color=GREY, align="center")

    def write_sensitivity(self) -> None:
        sheet, muted = self.model, self.style(font_color=MUTED)
        sheet.write("F4", "Margin if fuel price and load factor change together", self.style(bold=True))
        about = "Across: change in fuel price. Down: change in load factor, in points. Uses the average fare set in B12."
        sheet.write("F5", about, muted)
        sheet.write("F7", "Per gallon", self.style(font_color=MUTED, align="right"))
        corner = self.style("rate", bold=True, bottom=1, right=1, border_color=RULE, align="center")
        sheet.write_formula("F8", f"=C{self.rows['margin']}", corner, self.values["margin"])
        price, axis = self.style("fare", font_color=MUTED, align="center"), self.axis_style()
        for i, fuel in enumerate(FUEL_STEPS):
            letter = xl_col_to_name(GRID_COLUMN + i)
            sheet.write(f"{letter}8", fuel, axis)
            sheet.write_formula(f"{letter}7", f"=$B${self.rows['price']}*(1+{letter}8)", price, self.values["price"] * (1 + fuel))
        self.write_grid(GRID_ROW)
        scale = {
            "min_color": "#F5A3A3",
            "min_value": -0.5,
            "mid_color": "#FFFFFF",
            "mid_value": 0,
            "max_color": "#9DC8F7",
            "max_value": 0.5,
        }
        kinds = {f"{end}_type": "num" for end in ("min", "mid", "max")}
        sheet.conditional_format("G9:M15", {"type": "3_color_scale", **scale, **kinds})
        sheet.write("F17", "How to read it: the middle cell is today's estimate. Red loses money, blue makes money.", muted)

    def write_notes(self) -> None:
        sheet = self.notes
        sheet.hide_gridlines(2)
        sheet.set_column("A:A", 30)
        sheet.set_column("B:B", 100)
        sheet.write("A1", "Notes", self.style(bold=True, font_size=14))
        for row, (name, text) in enumerate(NOTES.items(), start=3):
            sheet.write(f"A{row}", name, self.style(bold=True, valign="top"))
            sheet.write(f"B{row}", text, self.style(text_wrap=True, valign="top"))


def build(con, path: Path, period: str, route: str) -> Path:
    """Write the model to `path`. `route` is the route selected on open, e.g. 'WN MCO-SJU'."""
    RouteModel(con, path, period, route).write()
    return path
