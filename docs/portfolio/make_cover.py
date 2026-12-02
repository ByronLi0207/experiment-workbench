"""Plot the archived false-positive replay for the portfolio cover."""

import json
from pathlib import Path

from figure_style import COLORS, SANS, finish, new_figure, style_axes
from matplotlib.ticker import MultipleLocator, PercentFormatter


SOURCE = Path("deliverables/sample-results.json")
PORTFOLIO = Path(__file__).resolve().parent


def main():
    source = PORTFOLIO.parents[1] / SOURCE
    benchmark = json.loads(source.read_text(encoding="utf-8"))["benchmark"]
    replay = next(result for result in benchmark["scenarios"] if result["id"] == "real_replay")
    by_method = {result["method"]: result for result in replay["results"]}
    repeated = by_method["paired_peeking"]
    planned = by_method["fixed_paired"]
    last_check = len(benchmark["looks"])
    checks = range(1, last_check + 1)

    fig, ax = new_figure(
        f"False positives reached {repeated['rate']:.2%} with {last_check} checks, "
        f"versus {planned['rate']:.2%} with one final check.",
        f"Share of {repeated['replications']:,} replays of archived no-email outcomes "
        f"at a nominal {benchmark['alpha']:.0%} threshold",
        title_chars=52,
    )
    style_axes(ax, grid_axis="y")
    ax.plot(
        checks, repeated["rates_by_look"], color=COLORS["main"], linewidth=2,
        marker="o", markersize=5, markevery=[last_check - 1],
    )
    ax.annotate(
        f"{repeated['rate']:.2%}  Repeated checks",
        xy=(last_check, repeated["rate"]),
        xytext=(8, 0),
        textcoords="offset points",
        va="center",
        fontsize=10.5,
        family=SANS,
        color=COLORS["main"],
    )

    planned_rate = planned["rate"]
    ax.axhline(planned_rate, color=COLORS["muted"], linewidth=1, linestyle=(0, (5, 3)))
    ax.annotate(
        f"{planned_rate:.2%}  Reference rate from one planned final check",
        xy=(last_check, planned_rate),
        xytext=(0, -7),
        textcoords="offset points",
        ha="right",
        va="top",
        fontsize=10.5,
        family=SANS,
        color=COLORS["ink"],
    )

    ax.set_xlim(0.5, last_check * 1.4)
    ax.set_ylim(bottom=0)
    ticks = sorted({1, last_check, *range(5, last_check, 5)})
    ax.set_xticks(ticks, [str(tick) if tick != last_check else f"{tick} checks" for tick in ticks])
    ax.yaxis.set_major_locator(MultipleLocator(0.05))
    ax.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))

    finish(
        fig,
        note="Treatment labels were randomized within artificial pairs of archived outcomes.",
        source=SOURCE.as_posix(),
        credit="ByronLi0207/experiment-workbench",
        path=PORTFOLIO / "cover.png",
    )


if __name__ == "__main__":
    main()
