"""README charts. The findings stated in the titles are verified in claims.py."""

from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.font_manager import get_font_names
from matplotlib.patches import PathPatch
from matplotlib.path import Path as Outline
from matplotlib.patheffects import withStroke
from matplotlib.ticker import FuncFormatter

from .analysis import fare_vs_normal
from .config import CARRIER_NAMES

BLUE, ORANGE, AQUA, RED = "#257de0", "#f47230", "#00b894", "#ec4647"
INK, MUTED, GRID, AXIS, QUIET = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#a9a9a9"
AIRLINE_COLOR = {"AS": BLUE, "WN": ORANGE, "F9": AQUA}
DPI = 200
PX = 72 / 96  # one screen pixel in points
ESTIMATE = "Margins are estimates: tickets and fees minus a full share of costs, {}."

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
installed = set(get_font_names())
plt.rcParams.update(
    {
        "font.family": [f for f in ("Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans") if f in installed],
        "font.size": 10,
        "text.color": INK,
        "axes.edgecolor": AXIS,
        "axes.linewidth": PX,
        "axes.labelcolor": MUTED,
        "axes.labelsize": 9.5,
        "axes.axisbelow": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": GRID,
        "grid.linewidth": PX,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "xtick.labelsize": 9.5,
        "ytick.labelsize": 9.5,
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "legend.frameon": False,
        "legend.fontsize": 9.5,
        "savefig.dpi": DPI,
        "figure.dpi": DPI,
    }
)
HALO = [withStroke(linewidth=3, foreground="white")]  # keeps labels readable over lines


def share(value: float, sign: bool = False) -> str:
    return (f"{value:+.0%}" if sign else f"{value:.0%}").replace("-", "−")


percent = FuncFormatter(lambda v, _: share(v))


def frame(
    width: float,
    height: float,
    title: str,
    subtitle: str,
    source: str,
    top: float,
    bottom: float,
    left: float,
    right: float = 0.97,
    **grid,
):
    """Create a figure with a title, subtitle and source line. Fixed margins keep rounded bar corners undistorted."""
    fig, axes = plt.subplots(figsize=(width, height), **grid)
    fig.subplots_adjust(top=top, bottom=bottom, left=left, right=right)
    fig.text(0.015, 1 - 0.12 / height, title, fontsize=14.5, fontweight="semibold", va="top")
    fig.text(0.015, 1 - 0.44 / height, subtitle, fontsize=10, color=MUTED, va="top", linespacing=1.4)
    fig.text(0.015, 0.09 / height, source, fontsize=8, color=MUTED, va="bottom")
    return fig, axes


def bar(ax, start: float, end: float, position: float, thickness: float, color: str, horizontal: bool) -> None:
    """Draw a bar with rounded corners at the data end. Axis limits must be set first."""
    (x0, y0), (x1, y1) = ax.transData.transform([(0, 0), (1, 1)])
    along, across = (x1 - x0, y1 - y0) if horizontal else (y1 - y0, x1 - x0)
    radius = 4 * DPI / 96
    r = min(radius / abs(along), abs(end - start)) * np.sign(end - start)
    q = min(radius / abs(across), thickness / 2)
    low, high = position - thickness / 2, position + thickness / 2
    points = [
        (start, low),
        (end - r, low),
        (end, low),
        (end, low + q),
        (end, high - q),
        (end, high),
        (end - r, high),
        (start, high),
        (start, low),
    ]
    codes = [
        Outline.MOVETO,
        Outline.LINETO,
        Outline.CURVE3,
        Outline.CURVE3,
        Outline.LINETO,
        Outline.CURVE3,
        Outline.CURVE3,
        Outline.LINETO,
        Outline.CLOSEPOLY,
    ]
    if not horizontal:
        points = [(b, a) for a, b in points]
    ax.add_patch(PathPatch(Outline(points, codes), facecolor=color, linewidth=0))


def save(fig, folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def millions(value: float) -> str:
    return f"{'−' if value < 0 else '+'}${abs(value) / 1e6:,.0f}M"


def frontier_bridge(r: dict, con, folder: Path) -> Path:
    v, change = r["variance"], r["variance"]["airlines"]["F9"]
    steps = [
        ("More\npassengers", "volume"),
        ("Higher\nprices", "price"),
        ("More\nflying", "capacity"),
        ("Fuel\nprice", "fuel_price"),
        ("Aircraft rent,\ndepreciation", "aircraft_cost"),
        ("Other\ncosts", "other_cost"),
    ]
    fig, ax = frame(
        9,
        4.9,
        f"Frontier took in {change['revenue_growth']:.0%} more revenue and still lost more",
        f"Domestic profit on tickets and fees, {v['before'][:4]} Q{v['before'][-1]} to {v['after'][:4]} Q{v['after'][-1]}. "
        "Blue adds to profit, red takes away.",
        "Source: BTS Form 41 and T-100. Costs match the airline's filings to within 1%. Loyalty and other income is not included.",
        top=0.83,
        bottom=0.17,
        left=0.08,
    )
    levels = np.cumsum([change["profit_before"]] + [change[key] for _, key in steps])
    ax.set_xlim(-0.6, len(steps) + 1.6)
    ax.set_ylim(min(levels.min(), change["profit_after"]) * 1.25, max(levels.max(), 0) * 1.22)
    width = 0.44
    bar(ax, 0, change["profit_before"], 0, width, QUIET, horizontal=False)
    bar(ax, 0, change["profit_after"], len(steps) + 1, width, QUIET, horizontal=False)
    for i, (_, key) in enumerate(steps, start=1):
        start, end = levels[i - 1], levels[i]
        bar(ax, start, end, i, width, BLUE if end > start else RED, horizontal=False)
        ax.plot([i - 1 + width / 2, i - width / 2], [start, start], color=AXIS, linewidth=PX)
        ax.annotate(
            millions(change[key]),
            (i, end),
            xytext=(0, 5 if end > start else -5),
            textcoords="offset points",
            ha="center",
            va="bottom" if end > start else "top",
            fontweight="semibold",
            path_effects=HALO,
        )
    ax.plot([len(steps) + width / 2, len(steps) + 1 - width / 2], [levels[-1]] * 2, color=AXIS, linewidth=PX)
    for x, key in ((0, "profit_before"), (len(steps) + 1, "profit_after")):
        ax.annotate(
            millions(change[key]),
            (x, change[key]),
            xytext=(0, -5),
            textcoords="offset points",
            ha="center",
            va="top",
            fontweight="semibold",
            path_effects=HALO,
        )
    ax.axhline(0, color=AXIS, linewidth=PX, zorder=0.6)
    ax.set_xticks(
        range(len(steps) + 2),
        [f"{v['before'][:4]} Q{v['before'][-1]}", *(s for s, _ in steps), f"{v['after'][:4]} Q{v['after'][-1]}"],
    )
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{'−' if y < 0 else ''}${abs(y) / 1e6:,.0f}M" if y else "$0"))
    ax.spines["bottom"].set_visible(False)
    return save(fig, folder, "frontier_bridge")


def route_drivers(r: dict, con, folder: Path) -> Path:
    d = con.execute("SELECT carrier, distance, yield, load_factor, margin FROM route_driver ORDER BY carrier, route").df()
    d["fare_vs_normal"] = fare_vs_normal(d)
    d = d.sample(frac=1, random_state=0)  # shuffled so no airline is drawn on top
    fig, axes = frame(
        9,
        5.0,
        "Profitable routes are not the fullest. They are the ones that earn more per mile",
        f"Each dot is one airline's route ({len(d):,} in all). The black line follows the middle of the dots.",
        "Source: BTS T-100, DB1C and Form 41. " + ESTIMATE.format(r["period"]["text"]),
        top=0.79,
        bottom=0.16,
        left=0.075,
        ncols=2,
        sharey=True,
    )
    fig.subplots_adjust(wspace=0.07)
    panels = [
        ("load_factor", "Share of seats filled", (0.37, 0.97), (0.4, 0.5, 0.6, 0.7, 0.8, 0.9)),
        (
            "fare_vs_normal",
            "Revenue per passenger mile, compared with normal for the distance",
            (-0.55, 1.2),
            (-0.4, 0, 0.4, 0.8),
        ),
    ]
    for ax, (column, name, limits, ticks) in zip(axes, panels, strict=True):
        ax.scatter(
            d[column], d["margin"], s=17, color=d["carrier"].map(AIRLINE_COLOR), alpha=0.6, linewidths=0.4, edgecolors="white"
        )
        middle = d.groupby(pd.qcut(d[column], 10), observed=True)[[column, "margin"]].median()
        ax.plot(middle[column], middle["margin"], color=INK, linewidth=2 * PX, solid_capstyle="round")
        ax.set(xlabel=name, xlim=limits, ylim=(-0.9, 0.55), xticks=ticks)
        ax.axhline(0, color=AXIS, linewidth=PX)
        ax.xaxis.set_major_formatter(
            percent if column == "load_factor" else FuncFormatter(lambda v, _: share(v, sign=True) if round(v, 2) else "normal")
        )
        ax.yaxis.set_major_formatter(percent)
        ax.spines["bottom"].set_visible(False)
    axes[0].set_ylabel("Estimated margin")
    handles = [
        plt.Line2D([], [], marker="o", linestyle="", markersize=6, color=color, label=CARRIER_NAMES[c])
        for c, color in AIRLINE_COLOR.items()
    ]
    fig.legend(
        handles=handles, loc="upper left", bbox_to_anchor=(0.005, 1 - 0.66 / 5.0), ncols=3, handletextpad=0.1, columnspacing=1.2
    )
    return save(fig, folder, "route_drivers")


def best_and_worst(r: dict, con, folder: Path) -> Path:
    best, worst = r["routes"]["best"], r["routes"]["worst"]
    rows = best + worst[::-1]
    longest = int(np.ceil(max(row["distance"] for row in best) / 50) * 50)
    fig, ax = frame(
        9,
        7.2,
        f"The 10 best routes are all under {longest} miles; {sum(row['is_new'] for row in worst)} of the 10 worst are new",
        "Estimated margin on tickets and fees. Bars use the main cost method, dots a much simpler one, to show\n"
        "how far the answer depends on the method. Only routes that every method puts in the same fifth are listed.",
        "Source: BTS T-100, DB1C and Form 41. " + ESTIMATE.format(r["period"]["text"]),
        top=0.85,
        bottom=0.075,
        left=0.335,
    )
    places = [i if i < len(best) else i + 0.9 for i in range(len(rows))]
    ax.set_xlim(-1.52, 0.64)
    ax.set_ylim(places[-1] + 0.6, -0.6)
    for y, row in zip(places, rows, strict=True):
        bar(ax, 0, row["margin"], y, 0.52, BLUE if row["margin"] > 0 else RED, horizontal=True)
        ax.plot(row["margin_top_down"], y, "o", markersize=6.5, color=INK, markeredgecolor="white", markeredgewidth=1.2, zorder=3)
        end = max(row["margin"], row["margin_top_down"]) if row["margin"] > 0 else min(row["margin"], row["margin_top_down"])
        ax.annotate(
            share(row["margin"], sign=True),
            (end, y),
            xytext=(8 if row["margin"] > 0 else -8, 0),
            textcoords="offset points",
            ha="left" if row["margin"] > 0 else "right",
            va="center",
        )
    names = [f"{row['label']} ({row['airline']}){'  · new' if row['is_new'] else ''}" for row in rows]
    ax.set_yticks(places, names, color=INK)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    ax.xaxis.set_major_formatter(percent)
    ax.axvline(0, color=AXIS, linewidth=PX)
    ax.spines["bottom"].set_visible(False)
    handles = [
        plt.Line2D([], [], marker="s", linestyle="", markersize=7, color=BLUE, label="Main method, profit"),
        plt.Line2D([], [], marker="s", linestyle="", markersize=7, color=RED, label="Main method, loss"),
        plt.Line2D([], [], marker="o", linestyle="", markersize=6, color=INK, label="Simpler method"),
    ]
    ax.legend(handles=handles, loc="lower right", handletextpad=0.2, borderaxespad=0.2)
    return save(fig, folder, "best_and_worst_routes")


def airport_delays(r: dict, con, folder: Path) -> Path:
    airport = r["reliability"]["biggest_rise"][0]["airport"]
    d = con.execute(f"""
        SELECT month, '{airport}' IN (origin, dest) AS here, sum(arrived_late) / sum(arrivals) AS late_share
        FROM stg_ontime WHERE carrier IN ('AS', 'WN', 'F9') GROUP BY ALL ORDER BY month""").df()
    wide = d.pivot(index="month", columns="here", values="late_share")
    fig, ax = frame(
        9,
        4.4,
        "Half of these airlines' San Francisco flights ran late after landings were cut",
        "Share of Alaska, Southwest and Frontier flights arriving 15 or more minutes late, by month",
        "Source: BTS on-time performance. Landing limit: Associated Press, March 31, 2026. Runway closure: Airport Improvement magazine.",
        top=0.84,
        bottom=0.12,
        left=0.065,
        right=0.86,
    )
    ax.plot(wide.index, wide[False], color=QUIET, linewidth=2 * PX, solid_capstyle="round")
    ax.plot(wide.index, wide[True], color=BLUE, linewidth=2 * PX, solid_capstyle="round")
    for column, name, color in ((True, "San Francisco", BLUE), (False, "All other airports", QUIET)):
        ax.plot(
            wide.index[-1],
            wide[column].iloc[-1],
            "o",
            color=color,
            markersize=6.5,
            markeredgecolor="white",
            markeredgewidth=1.4,
            clip_on=False,
            zorder=4,
        )
        ax.annotate(
            f"{name}\n{wide[column].iloc[-1]:.0%}",
            (wide.index[-1], wide[column].iloc[-1]),
            xytext=(9, 0),
            textcoords="offset points",
            va="center",
        )
    ax.axvspan(pd.Timestamp("2024-01-18"), pd.Timestamp("2024-06-21"), color="#f3f3f3", linewidth=0, zorder=0)
    ax.annotate("Runway 28L\nclosed", (pd.Timestamp("2024-04-03"), 0.60), ha="center", va="top", color=MUTED)
    limit = pd.Timestamp("2026-04-01")  # announced March 31
    ax.axvline(limit, color=MUTED, linewidth=1.5 * PX, dashes=(5, 3.5))
    ax.annotate(
        "FAA cuts arrivals from\n54 to 36 an hour",
        (limit, 0.60),
        xytext=(-7, 0),
        textcoords="offset points",
        ha="right",
        va="top",
        color=MUTED,
    )
    ax.set(ylim=(0, 0.62), xlim=(wide.index[0], wide.index[-1]))
    ax.yaxis.set_major_formatter(percent)
    ax.tick_params(axis="x", pad=7)
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    return save(fig, folder, "airport_delays")


def canada(r: dict, con, folder: Path) -> Path:
    c = r["canada"]
    quarters = [c["two_years_ago"], c["before"], c["after"]]
    d = (
        con.execute(f"""SELECT airline_group AS name, quarter, sum(passengers) AS n FROM canada_quarter
                        WHERE quarter IN {tuple(quarters)} GROUP BY ALL""")
        .df()
        .pivot(index="quarter", columns="name", values="n")
    )
    border = (
        con.execute(f"""SELECT quarter_label(month) AS quarter, sum(canadians_returning) AS "Canadian residents",
                                    sum(americans_arriving) AS "US residents" FROM canada_month
                             WHERE quarter_label(month) IN {tuple(quarters)} GROUP BY ALL ORDER BY quarter""")
        .df()
        .set_index("quarter")
    )
    fig, axes = frame(
        9,
        4.7,
        "The drop in Canada–US flying came from Canadians, not Americans",
        f"July to September each year, in millions. In brackets: change since {quarters[0][:4]}.",
        "Source: BTS T-100 (left), Statistics Canada table 24-10-0053 (right). Second quarters are not shown: Air Canada or Jazz has a month missing.",
        top=0.77,
        bottom=0.12,
        left=0.035,
        right=0.99,
        ncols=2,
    )
    fig.subplots_adjust(wspace=0.1)
    left = [("US airlines", BLUE), ("Air Canada", ORANGE), ("WestJet", AQUA)]
    right = [("US residents", BLUE), ("Canadian residents", ORANGE)]
    for ax, table, series, name in (
        (axes[0], d, left, "Passengers on Canada–US flights, both ways"),
        (axes[1], border, right, "People entering Canada by air from the US"),
    ):
        for column, color in series:
            y = table[column].loc[quarters] / 1e6
            ax.plot(
                range(3),
                y,
                color=color,
                linewidth=2 * PX,
                marker="o",
                markersize=6.5,
                markeredgecolor="white",
                markeredgewidth=1.4,
                solid_capstyle="round",
            )
            ax.annotate(
                f"{column}  {y.iloc[-1]:.1f} ({share(y.iloc[-1] / y.iloc[0] - 1, sign=True)})",
                (2, y.iloc[-1]),
                xytext=(9, 0),
                textcoords="offset points",
                va="center",
            )
        ax.set_title(name, loc="left", fontsize=10.5, fontweight="semibold", pad=10)
        ax.set_xticks(range(3), [q[:4] for q in quarters])
        ax.set(xlim=(-0.12, 4.0), ylim=(0, table[[c for c, _ in series]].max().max() / 1e6 * 1.12))
        ax.yaxis.set_visible(False)
        ax.grid(visible=False)
    return save(fig, folder, "canada_us")


def forecast_test(r: dict, con, folder: Path) -> Path:
    f = r["forecast"]
    d = pd.DataFrame(f["by_quarter"])
    split = len(f["choose_on"]) - 0.5
    fig, ax = frame(
        9,
        4.3,
        f"The forecast beat “same month last year” in all {len(d)} quarters tested",
        f"Average miss as a share of passengers, {f['routes_tested']} busy routes, each quarter forecast using only earlier months",
        "Source: BTS T-100. The miss is WAPE: total error divided by total passengers.",
        top=0.84,
        bottom=0.12,
        left=0.06,
        right=0.83,
    )
    for column, name, color in (("baseline", "Same month\nlast year", QUIET), ("method", "Chosen\nforecast", BLUE)):
        ax.plot(
            d.index,
            d[column],
            color=color,
            linewidth=2 * PX,
            marker="o",
            markersize=6.5,
            markeredgecolor="white",
            markeredgewidth=1.4,
            solid_capstyle="round",
        )
        ax.annotate(
            f"{name}\n{d[column].iloc[-1]:.1%}",
            (d.index[-1], d[column].iloc[-1]),
            xytext=(10, 0),
            textcoords="offset points",
            va="center",
        )
    ax.axvline(split, color=MUTED, linewidth=1.5 * PX, dashes=(5, 3.5))
    ax.annotate(
        "method chosen on these", (split, 0.004), xytext=(-8, 0), textcoords="offset points", ha="right", va="bottom", color=MUTED
    )
    ax.annotate(
        "then scored on these", (split, 0.004), xytext=(8, 0), textcoords="offset points", ha="left", va="bottom", color=MUTED
    )
    ax.set_xticks(d.index, [f"{q[:4]} Q{q[-1]}" for q in d["quarter"]])
    ax.set(ylim=(0, 0.145), xlim=(-0.25, len(d) - 0.9))
    ax.yaxis.set_major_formatter(percent)
    return save(fig, folder, "forecast_test")


def forecast_routes(r: dict, con, folder: Path) -> Path:
    f = r["forecast"]
    history = con.execute("SELECT market, route, month, passengers FROM forecast_input").df()
    fig, axes = frame(
        9,
        5.4,
        f"Passenger forecast, {f['quarter'][:4]} Q{f['quarter'][-1]}",
        "Thousands of passengers a month, both directions. Blue is the forecast; 8 in 10 past results fell inside the shaded range.",
        f"Source: BTS T-100 to {r['period']['end']}. BTS publishes the actual figures about three months after the quarter ends.",
        top=0.80,
        bottom=0.115,
        left=0.055,
        right=0.985,
        nrows=2,
        ncols=4,
    )
    fig.subplots_adjust(wspace=0.24, hspace=0.42)
    for ax, route in zip(axes.T.flat, f["routes"], strict=True):
        past = (
            history[(history["market"] == route["market"]) & (history["route"] == route["route"])].sort_values("month").iloc[-24:]
        )
        months = pd.to_datetime([m["month"] for m in route["months"]])
        value, low, high = (np.array([m[k] for m in route["months"]]) / 1e3 for k in ("forecast", "low", "high"))
        last_month, last_value = past["month"].iloc[-1], past["passengers"].iloc[-1] / 1e3
        ax.plot(past["month"], past["passengers"] / 1e3, color=MUTED, linewidth=2 * PX, solid_capstyle="round")
        ax.fill_between(months, low, high, color=BLUE, alpha=0.15, linewidth=0)
        ax.plot([last_month, *months], [last_value, *value], color=BLUE, linewidth=2 * PX, solid_capstyle="round")
        top = max(past["passengers"].max() / 1e3, high.max())
        ax.set(ylim=(0, top * 1.1), xlim=(past["month"].iloc[0], months[-1] + pd.Timedelta(days=12)))
        ax.set_title(f"{route['label']}\n", loc="left", fontsize=10.5, fontweight="semibold", pad=2)
        ax.text(
            0,
            1.03,
            f"{route['route']}, {route['market_name'] if route['market'] != 'Canada-US' else 'all airlines'}",
            transform=ax.transAxes,
            fontsize=9,
            color=MUTED,
        )
        ax.yaxis.set_major_locator(plt.MaxNLocator(4, integer=True))
        ax.xaxis.set_major_locator(mdates.YearLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    return save(fig, folder, "forecast_routes")


CHARTS = (frontier_bridge, route_drivers, best_and_worst, airport_delays, canada, forecast_test, forecast_routes)


def draw_all(results: dict, con, folder: Path) -> list[Path]:
    return [chart(results, con, folder) for chart in CHARTS]
