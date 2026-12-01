"""Render the same decision evidence as standalone HTML, PDF, and JSON."""

from __future__ import annotations

import base64
import json
import math
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = "#142735"
MUTED = "#465b6b"
TEAL = "#116866"
ORANGE = "#af4e28"
BLUE = "#3b5e98"
PURPLE = "#73549b"
PAPER = "#f3f7f6"
BORDER = "#d3dfdd"

METHOD_COLORS = {
    "fixed_paired": BLUE,
    "paired_peeking": ORANGE,
    "alpha_spent_paired": PURPLE,
    "anytime_valid": TEAL,
}
METHOD_LABELS = {
    "fixed_horizon": "Planned pooled z",
    "naive_peeking": "Repeated pooled z",
    "fixed_paired": "Planned exact paired",
    "paired_peeking": "Repeated exact paired",
    "alpha_spent_paired": "Equal-spend exact paired",
    "anytime_valid": "Anytime-valid e-test",
}


def _rate(value: Optional[float]) -> str:
    return f"{value:.2%}" if value is not None else "Unavailable"


def _delta(value: Optional[float], *, signed: bool = False) -> str:
    if value is None:
        return "Unavailable"
    amount = f"{100 * value:+.2f}" if signed else f"{100 * value:.2f}"
    return f"{amount} pp"


def _prob(value: Optional[float]) -> str:
    if value is None:
        return "Unavailable"
    return "<0.001" if value < 0.001 else f"{value:.3f}"


def _interval(row: dict) -> str:
    return f"{_delta(row.get('ci_lower'))} to {_delta(row.get('ci_upper'))}" if row.get("ci_lower") is not None else "Unavailable"


def _write_chart(benchmark: dict, path: Path) -> None:
    figure = Figure(figsize=(10.8, 3.85), dpi=170, facecolor=PAPER)
    FigureCanvasAgg(figure)
    replay_axis, power_axis = figure.subplots(1, 2)
    replay = benchmark["scenarios"][1]
    replay_methods = {method["method"]: method for method in replay["results"]}
    horizon = benchmark["looks"][-1]
    high = max(
        max(point for point in replay_methods[method]["rates_by_look"] if point is not None)
        for method in METHOD_COLORS
    )
    _style_axis(replay_axis, "Hillstrom null replay", "Completed pairs", "False-positive rate")
    replay_axis.axhline(benchmark["alpha"], color=MUTED, linestyle=(0, (3, 3)), linewidth=1.1)
    replay_axis.set_xlim(0, horizon * 1.06)
    replay_axis.set_ylim(0, max(high * 1.16, benchmark["alpha"] * 1.4))
    for method_id, color in METHOD_COLORS.items():
        method = replay_methods[method_id]
        label = METHOD_LABELS[method_id]
        if method_id == "fixed_paired":
            replay_axis.scatter([horizon], [method["rate"]], color=color, s=40, zorder=4, label=label)
        else:
            replay_axis.plot(benchmark["looks"], method["rates_by_look"], color=color, linewidth=2.4, label=label)
            replay_axis.scatter([horizon], [method["rate"]], color=color, s=20, zorder=4)

    grid = benchmark["alternative_grid"]
    lifts = [100 * scenario["absolute_lift"] for scenario in grid]
    powers = [{method["method"]: method["rate"] for method in scenario["results"]} for scenario in grid]
    _style_axis(power_axis, "Detection under simulated lift", "True lift (percentage points)", "Detection by horizon")
    power_axis.set_xticks(lifts, labels=[f"+{lift:g}" for lift in lifts])
    power_axis.set_ylim(0, 1.04)
    for method_id in ("fixed_paired", "alpha_spent_paired", "anytime_valid"):
        power_axis.plot(lifts, [point[method_id] for point in powers], color=METHOD_COLORS[method_id],
                        marker="o", markersize=4.5, linewidth=2.4)
    for axis in (replay_axis, power_axis):
        axis.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
    handles, labels = replay_axis.get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.51, 0.025),
                  ncol=4, fontsize=8.5, frameon=False, labelcolor=INK)
    figure.subplots_adjust(left=0.108, right=0.97, bottom=0.24, top=0.86, wspace=0.39)
    figure.savefig(path, dpi=170, facecolor=PAPER, metadata={"Software": "Experiment Workbench"})


def _style_axis(axis, title: str, xlabel: str, ylabel: str) -> None:
    axis.set_facecolor(PAPER)
    axis.set_title(title, loc="left", color=INK, fontsize=12, fontweight="bold", pad=12)
    axis.set_xlabel(xlabel, color=MUTED, fontsize=10, labelpad=8)
    axis.set_ylabel(ylabel, color=MUTED, fontsize=10, labelpad=10)
    axis.grid(axis="y", color=BORDER, linewidth=0.8)
    axis.set_axisbelow(True)
    axis.tick_params(colors=MUTED, labelsize=9, length=0, pad=5)
    for spine in axis.spines.values():
        spine.set_visible(False)


def _write_trace_chart(sequence: dict, path: Path) -> None:
    figure = Figure(figsize=(10.8, 3.85), dpi=150, facecolor=PAPER)
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    _style_axis(axis, "Paired monitoring", "Completed pairs", "Log evidence")
    axis.plot([look["pairs"] for look in sequence["looks"]],
              [look["log_e"] for look in sequence["looks"]], color=TEAL,
              linewidth=2.2, label="Paired log e-value")
    axis.axhline(math.log(sequence["threshold"]), color=ORANGE, linestyle=(0, (5, 3)), label="Decision threshold")
    if sequence["first_crossing"] is not None:
        crossing = sequence["first_crossing"]
        axis.axvline(crossing, color=MUTED, linestyle=(0, (3, 3)), label=f"First crossing at pair {crossing:,}")
    axis.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK)
    figure.subplots_adjust(left=0.10, right=0.96, bottom=0.20, top=0.84)
    figure.savefig(path, dpi=150, facecolor=PAPER, metadata={"Software": "Experiment Workbench"})


def _observed_rows(result: dict) -> list[list[str]]:
    observation = result["primary"]
    rows = [["Arm", "Observed units", "Events", "Observed rate"]]
    for arm in ("control", "treatment"):
        count = observation[f"successes_{arm}"]
        rows.append([
            result[f"{arm}_label"], f"{observation[f'n_{arm}']:,}",
            "Withheld" if count is None else f"{count:,}", _rate(observation[f"{arm}_rate"]),
        ])
    return rows


def _segment_rows(result: dict) -> list[list[str]]:
    segments = result.get("segments")
    rows = [["Segment", "Control / treatment", "Lift", "Pointwise interval", "Holm p"]]
    if segments is None:
        return rows
    for item in segments["effects"]:
        rows.append([
            str(item["segment"]),
            f"{item['n_control']:,} / {item['n_treatment']:,}",
            _delta(item.get("effect"), signed=True),
            _interval(item),
            _prob(item.get("p_holm")),
        ])
    return rows


def _interaction_rows(result: dict) -> list[list[str]]:
    rows = [["Segment vs reference", "Difference in lift", "Pointwise interval", "Holm p"]]
    if result["segments"] is not None:
        for item in result["segments"]["interactions"]:
            rows.append([
                str(item["segment"]), _delta(item.get("effect"), signed=True),
                _interval(item), _prob(item.get("p_holm")),
            ])
    return rows


def _benchmark_rows(benchmark: dict) -> list[list[str]]:
    rows = [["Null scenario", "Decision rule", "False positives", "Rate", "95% Monte Carlo CI"]]
    for scenario in benchmark["scenarios"]:
        for method in scenario["results"]:
            rows.append([
                scenario["label"],
                METHOD_LABELS[method["method"]],
                f"{method['rejections']:,} / {method['replications']:,}",
                _rate(method["rate"]),
                f"{_rate(method['ci_low'])} to {_rate(method['ci_high'])}",
            ])
    return rows


def _detection_rows(benchmark: dict) -> list[list[str]]:
    rows = [["Decision rule", "Detections", "Power", "95% Monte Carlo CI", "Median pairs at detection"]]
    for method in benchmark["alternative"]["results"]:
        median = method["median_pairs_to_rejection"]
        rows.append([
            METHOD_LABELS[method["method"]],
            f"{method['rejections']:,} / {method['replications']:,}",
            _rate(method["rate"]),
            f"{_rate(method['ci_low'])} to {_rate(method['ci_high'])}",
            f"{median:,g}" if median is not None else "Unavailable",
        ])
    return rows


def _benchmark_summary(benchmark: dict) -> list[list[str]]:
    simulation, replay = [{r["method"]: r for r in scenario["results"]} for scenario in benchmark["scenarios"]]
    detection = {r["method"]: r for r in benchmark["alternative"]["results"]}
    rows = [["Decision rule", "Simulated false alarms", "Replay false alarms", "Simulated power", "Median pairs at detection"]]
    for method in METHOD_COLORS:
        median = detection[method]["median_pairs_to_rejection"]
        rows.append([
            METHOD_LABELS[method],
            _rate(simulation[method]["rate"]), _rate(replay[method]["rate"]), _rate(detection[method]["rate"]),
            f"{median:,g}" if median is not None else "Unavailable",
        ])
    return rows


def _evidence_cards(result: dict) -> list[tuple[str, str]]:
    primary = result["primary"]
    lift = _delta(primary["effect"], signed=True)
    sequence = result["sequential"]
    if sequence is not None:
        cards = [
            ("Observed lift (descriptive)", lift),
            ("Completed pairs", f"{sequence['n_pairs']:,}"),
        ]
        if sequence["trace_included"]:
            return [*cards, ("Anytime p-value", _prob(sequence["final"]["anytime_p"]))]
        status = {True: "Crossed", False: "Pending", None: "Withheld"}[sequence["crossed"]]
        return [*cards, ("Monitoring threshold", status)]
    if result["design"] == "randomized_pairs":
        return [("Observed lift (descriptive)", lift), ("Sequential evidence", "Withheld")]
    if primary["p_value"] is None:
        label = "Observed lift (descriptive)" if primary["effect"] is not None else "Effect estimate"
        return [(label, lift), ("Fixed-sample inference", "Withheld")]
    return [
        ("Observed treatment lift", lift),
        (f"{100 * (1 - result['alpha']):g}% fixed-sample interval", _interval(primary)),
        ("Fixed-sample p-value", _prob(primary["p_value"])),
    ]


def _design_note(result: dict) -> str:
    if result["archival"]:
        return "Historical snapshot. The original file has no assignment chronology. Subgroup and CUPED analyses are retrospective."
    if result["design"] == "randomized_pairs":
        return "Requires one fair treatment assignment per preformed pair, independent orientations, and complete outcomes revealed in prespecified order."
    return "Assumes independent randomized units, one mature outcome per unit, and a fixed sample plan recorded before inspecting outcomes."


def _allocation_note(result: dict) -> str:
    srm = result["srm"]
    audit = result["assignment_audit"]
    scope = audit["scope"]
    if scope == "paired_prefix":
        return "The completed pair structure was checked against the outcome export. Supply the predeclared roster to reconcile assignments and order."
    if scope == "paired_roster":
        if audit["status"] == "complete":
            return (
                f"Roster reconciliation matched all {audit['reconciled_pairs']:,} completed pairs by unit, arm, and order. "
                f"{audit['pending_pairs']:,} planned pairs are pending."
            )
        return "The completed prefix could not be reconciled with the roster. Review unit IDs, arm assignments, and predeclared order."
    if scope == "assignment_ledger":
        assigned = f"Assignment ledger covers {audit['assigned_total']:,} units."
        if audit["missing_outcomes"] or audit["unexpected_outcomes"] or audit["arm_mismatches"]:
            assigned += (
                f" {audit['missing_outcomes']:,} missing outcomes "
                f"(control {audit['missing_control']:,}, treatment {audit['missing_treatment']:,}), "
                f"{audit['unexpected_outcomes']:,} unexpected IDs and {audit['arm_mismatches']:,} arm mismatches."
            )
    elif scope == "archival_contrast":
        assigned = "Allocation screen covers only the retained archival contrast."
    else:
        assigned = "Allocation screen uses the outcome export only. The full assignment cohort is unverified."
    if srm["applicable"]:
        status = "Flagged" if srm["flagged"] else "Clear at the configured threshold"
        return (
            f"{assigned} {status}. Exact binomial SRM p = {_prob(srm['p_value'])} at {_rate(srm['alpha'])}. "
            f"Audit counted {srm['n_control']:,} control and {srm['n_treatment']:,} treatment units."
        )
    return f"{assigned} The binomial SRM check is unavailable."


def _cuped_note(result: dict) -> str:
    cuped = result["cuped"]
    status = result["cuped_status"]
    if cuped is None or cuped.get("outcomes_suppressed"):
        return status["detail"]
    raw = cuped["raw"]
    adjusted = cuped["adjusted"]
    reduction = cuped["variance_reduction"]
    if reduction is None:
        variance = "The change in estimated variance is unavailable."
    else:
        direction = "fell" if reduction >= 0 else "rose"
        variance = f"Estimated sampling variance {direction} by {abs(reduction):.2%}."
    if cuped["pilot_status"] != "ok":
        variance += " The pilot covariate has no within-arm variation."
    interval = f" (interval {_interval(adjusted)})" if adjusted["ci_lower"] is not None else ""
    detail = f" {status['detail']}" if status["status"] != "available" else ""
    return (
        f"Pilot {cuped['pilot_n']:,} units, evaluation {cuped['analysis_n']:,} units. "
        f"On the same evaluation cohort, unadjusted lift {_delta(raw['effect'], signed=True)} "
        f"and adjusted lift {_delta(adjusted['effect'], signed=True)}{interval}. {variance}{detail}"
    )


def _planning_note(result: dict) -> str:
    plan = result["planning"]
    note = (
        f"With baseline {_rate(plan['baseline_rate'])}, minimum detectable lift {_delta(plan['absolute_lift'])}, "
        f"and {_rate(plan['alpha'])} two-sided alpha, plan for {plan['total_sample']:,} total "
        f"({plan['n_control']:,} control and {plan['n_treatment']:,} treatment) for "
        f"{_rate(plan['target_power'])} target power."
    )
    note += f" Smallest expected arm-by-outcome cell: {plan['min_expected_cell']:.3g}."
    if plan["sparse"]:
        note += " Sparse planning cells make the normal approximation unreliable. Consider exact or simulation-based planning."
    if result["design"] == "randomized_pairs":
        note += " This independent-arm calculation is a planning reference. Paired monitoring requires a design-specific power simulation."
    return note


def _benchmark_note(benchmark: dict) -> str:
    return (
        f"Two null scenarios, {benchmark['replications']:,} replications each, "
        f"{len(benchmark['looks']):,} looks through {benchmark['pairs']:,} pairs. "
        f"The dashed line marks the {_rate(benchmark['alpha'])} nominal threshold. "
        "The historical replay freezes outcomes from the original control arm and reassigns labels "
        "within artificial pairs. The pooled z comparator assumes independent arms."
    )


def _alternative_note(benchmark: dict) -> str:
    alternative = benchmark["alternative"]
    return (
        f"The alternative simulation uses independent Bernoulli outcomes within each pair "
        f"with {_rate(alternative['baseline'])} control and {_rate(alternative['treatment_rate'])} treatment rates in the table. "
        f"The equal-spend exact test uses {_rate(benchmark['alpha_per_look'])} at each scheduled look. "
        "Median detection time counts pairs among detecting runs only. Repeated unadjusted tests can inflate false alarms."
    )


def _segment_note(result: dict) -> str:
    segments = result["segments"]
    notes = []
    if segments["suppressed_count"]:
        notes.append("Some segment rows and related contrasts were withheld to limit disclosure.")
    if segments.get("reference_status") == "absent":
        notes.append("The configured reference segment is absent. Its contrasts are unavailable.")
    return " ".join(notes)


def _sequence_note(result: dict) -> str:
    sequence = result["sequential"]
    if sequence is None:
        if result["design"] == "randomized_pairs":
            return "The stopping decision requires a reconciled predeclared pair roster."
        return "The report has no live sequential evidence. The benchmark illustrates a separately randomized monitoring design." if result["archival"] else "The independent-arm design uses its declared fixed horizon."
    if sequence["outcomes_suppressed"]:
        return "Small paired outcome cells limit which monitoring results this report can share."
    final = sequence["final"]
    if not sequence["trace_included"]:
        return (
            f"{sequence['n_pairs']:,} completed pairs, {final['discordant_pairs']:,} discordant. "
            f"Final log e-value {final['log_e']:.3f}. The shareable report summarizes threshold status across the completed prefix."
        )
    return (
        f"{sequence['n_pairs']:,} completed pairs, {final['discordant_pairs']:,} discordant. "
        f"Final log e-value {final['log_e']:.3f}, decision threshold {math.log(sequence['threshold']):.3f} on the log scale, "
        f"and running anytime p-value {_prob(final['anytime_p'])}."
    )


def _source_note(result: dict) -> str:
    return result["provenance"]["label"]


def _disclosure_note(result: dict) -> str:
    if result["primary"]["outcomes_suppressed"]:
        return "Small outcome cells and their derived rates were withheld to limit disclosure."
    return ""


def _internal_trace(result: dict) -> bool:
    return bool(result["sequential"] and result["sequential"]["trace_included"])


INTERNAL_WARNING = "Internal report. The ordered evidence can reveal individual outcomes."


def _html_table(rows: list[list[str]]) -> str:
    header, *body = rows
    rendered = "".join(f'<th scope="col">{escape(column)}</th>' for column in header)
    entries = []
    for row in body:
        cells = f'<th scope="row">{escape(row[0])}</th>'
        cells += "".join(f'<td>{escape(value)}</td>' for value in row[1:])
        entries.append(f"<tr>{cells}</tr>")
    return f'<div class="table-wrap" tabindex="0"><table><thead><tr>{rendered}</tr></thead><tbody>{"".join(entries)}</tbody></table></div>'


HTML_CSS = """
:root { color-scheme:light; --ink:#142735; --muted:#465b6b; --teal:#116866; --paper:#f3f7f6; --line:#d3dfdd; }
* { box-sizing:border-box; }
body { margin:0; background:var(--paper); color:var(--ink); font:16px/1.55 system-ui,sans-serif; }
main { max-width:1120px; margin:0 auto; padding:40px 24px 64px; }
header { background:#142735; color:#fff; border-radius:20px; padding:36px 40px 40px; }
header p { margin:0; color:#cbdddb; }
header h1 { font-size:clamp(30px,5vw,58px); letter-spacing:-.045em; line-height:1.07; margin:12px 0; }
.meta { display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px 20px; font-size:.82rem; }
.section { background:#fff; border:1px solid var(--line); border-radius:16px; margin-top:18px; padding:25px 28px; }
h2 { font-size:1.35rem; letter-spacing:-.025em; line-height:1.2; margin:0 0 12px; }
h3 { font-size:1.04rem; margin:18px 0 8px; }
p { margin:0 0 12px; }
p:last-child { margin-bottom:0; }
.decision { border-left:5px solid var(--teal); }
.decision.hold { border-left-color:#af4e28; }
.decision h2 { color:var(--teal); }
.decision.hold h2 { color:#8f351b; }
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(178px,1fr)); gap:10px; margin:18px 0; }
.stat { padding:13px 15px; border-radius:10px; background:var(--paper); }
.stat span { display:block; color:var(--muted); font-size:.83rem; }
.stat strong { display:block; font-size:clamp(19px,2.8vw,25px); line-height:1.25; margin-top:3px; }
.table-wrap { overflow-x:auto; }
table { border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; }
th,td { border-bottom:1px solid var(--line); padding:9px 12px; text-align:right; }
td { white-space:nowrap; }
tbody th { overflow-wrap:anywhere; }
th:first-child { text-align:left; }
thead th { color:var(--muted); font-weight:600; font-size:.82rem; background:var(--paper); }
tbody th { font-weight:600; }
.grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:18px; }
figcaption,.note,footer { color:var(--muted); font-size:.9rem; }
figure { margin:12px 0 18px; }
img { display:block; width:100%; height:auto; border-radius:10px; }
.chart-wrap { overflow-x:auto; }
.scroll-cue { display:none; color:var(--muted); font-size:.82rem; margin-top:5px; }
.table-wrap:focus-visible,.chart-wrap:focus-visible { outline:2px solid var(--teal); outline-offset:2px; }
figcaption { margin-top:8px; }
a { color:var(--teal); text-underline-offset:.15em; }
footer { padding:24px 4px 0; overflow-wrap:anywhere; }
@media (max-width:690px) {
  main { padding:14px 12px 40px; } header { padding:26px 20px; }
  .grid { grid-template-columns:1fr; } .grid .section + .section { margin-top:0; }
  .section { padding:20px 16px; } th,td { padding:8px; }
  .table-wrap table { min-width:330px; }
  .table-wrap tbody th { min-width:110px; overflow-wrap:normal; }
  .chart-wrap img { min-width:610px; } .scroll-cue { display:block; }
}
@media print { main { padding:0; } header,.stat,thead th { print-color-adjust:exact; } .section { break-inside:avoid; } }
"""


def _embedded_chart(chart: Path, alt: str, caption: str) -> str:
    encoded = base64.b64encode(chart.read_bytes()).decode("ascii")
    return (
        '<figure><div class="chart-wrap" tabindex="0">'
        f'<img alt="{escape(alt, quote=True)}" src="data:image/png;base64,{encoded}"></div>'
        '<p class="scroll-cue">Scroll horizontally to see the full chart.</p>'
        f'<figcaption>{escape(caption)}</figcaption></figure>'
    )


def write_html(result: dict, path: Path, chart: Optional[Path], trace_chart: Optional[Path] = None) -> None:
    decision = result["decision"]
    header_label = "Historical experiment" if result["archival"] else "Experiment decision report"
    disclosure = _disclosure_note(result)
    if _internal_trace(result):
        header_label = "Internal paired analysis"
        disclosure = INTERNAL_WARNING
    disclosure_html = f'<p class="note">{escape(disclosure)}</p>' if disclosure else ""
    cards = "".join(
        f'<div class="stat"><span>{escape(label)}</span><strong>{escape(value)}</strong></div>'
        for label, value in _evidence_cards(result)
    )
    segments = ""
    if result["segments"] is not None:
        reference = result["segments"]["reference"]
        segments = '<section class="section"><h2>Did lift vary by segment?</h2>'
        rows = _segment_rows(result)
        if len(rows) > 1:
            segments += (
                '<p>Within-segment tests and lift-vs-reference interaction tests use separate Holm adjustments. '
                'The lift intervals are unadjusted. Treat these comparisons as exploratory.</p>' + _html_table(rows)
            )
        interactions = _interaction_rows(result)
        if len(interactions) > 1:
            segments += f"<h3>Interaction contrasts against {escape(str(reference))}</h3>" + _html_table(interactions)
        note = _segment_note(result)
        if note:
            segments += f'<p class="note">{escape(note)}</p>'
        segments += "</section>"

    benchmark = ""
    if chart is not None:
        data = result["benchmark"]
        benchmark = (
            '<section class="section"><h2>What happens when teams keep peeking?</h2>'
            + _embedded_chart(
                chart, "False-positive rates in the Hillstrom replay and detection rates across three simulated lifts",
                _benchmark_note(data),
            )
            + _html_table(_benchmark_rows(data))
            + '<h3>How often did the rules detect a simulated lift?</h3>'
            + f'<p>{escape(_alternative_note(data))}</p>'
            + _html_table(_detection_rows(data)) + "</section>"
        )
    elif trace_chart is not None:
        points = [["Completed pairs", "Discordant pairs", "Log e-value", "Anytime p"]]
        points.extend(
            [f"{item['pairs']:,}", f"{item['discordant_pairs']:,}", f"{item['log_e']:.3f}", _prob(item["anytime_p"])]
            for item in result["sequential"]["looks"]
        )
        benchmark = (
            '<section class="section"><h2>Monitoring trace</h2>'
            + _embedded_chart(trace_chart, "Paired log e-value across completed pairs", INTERNAL_WARNING)
            + _html_table(points) + "</section>"
        )

    source = result["provenance"]
    source_html = escape(_source_note(result))
    if "url" in source:
        source_html = f'<a href="{escape(source["url"], quote=True)}">{source_html}</a>'
    path.write_text(
        f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(result["experiment"])} | Experiment Workbench</title><style>{HTML_CSS}</style></head>
<body><main>
<header><div class="meta"><p>Experiment Workbench</p><p>{header_label}</p></div>
<h1>{escape(result["experiment"])}</h1><p>{escape(result["metric"])}</p></header>
<section class="section decision {escape(decision["tone"])}"><h2>{escape(decision["status"])}</h2><p>{escape(decision["detail"])}</p>
<div class="stats">{cards}</div>{_html_table(_observed_rows(result))}{disclosure_html}</section>
<div class="grid"><section class="section"><h2>Can we trust the allocation?</h2><p>{escape(_allocation_note(result))}</p></section>
<section class="section"><h2>Did adjustment increase precision?</h2><p>{escape(_cuped_note(result))}</p></section></div>
{segments}
{benchmark}
<div class="grid"><section class="section"><h2>Can we stop early?</h2><p>{escape(_sequence_note(result))}</p></section>
<section class="section"><h2>How many units for the next test?</h2><p>{escape(_planning_note(result))}</p></section></div>
<footer><p>{escape(_design_note(result))}</p><p>Source: {source_html} · Workbench v{escape(result["software_version"])}</p></footer>
</main></body></html>
""", encoding="utf-8",
    )


def write_pdf(result: dict, path: Path, chart: Optional[Path]) -> None:
    from reportlab.lib.pagesizes import letter

    title = result["experiment"]
    doc = SimpleDocTemplate(str(path), pagesize=letter, topMargin=43, bottomMargin=42, leftMargin=47,
                            rightMargin=47, title=f"{title} - executive summary", author="ByronLi0207", invariant=1)
    width = letter[0] - 94
    styles = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=29, leading=32, textColor=INK, spaceAfter=9),
        "deck": ParagraphStyle("deck", fontName="Helvetica", fontSize=11, leading=15, textColor=MUTED, spaceAfter=17),
        "section": ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=14, leading=17, textColor=INK, spaceBefore=11, spaceAfter=6),
        "body": ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14, textColor=INK, spaceAfter=7),
        "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8.5, leading=11.5, textColor=MUTED, spaceAfter=5),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, leading=11, textColor=INK),
        "card": ParagraphStyle("card", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=TEAL, alignment=TA_CENTER),
        "card_label": ParagraphStyle("card_label", fontName="Helvetica", fontSize=8.5, leading=11, textColor=MUTED, alignment=TA_CENTER),
    }

    def paragraph(value: str, style: str = "body") -> Paragraph:
        return Paragraph(escape(value), styles[style])

    def table(rows: list[list[str]], proportions: tuple[float, ...]) -> Table:
        contents = [[paragraph(value, "cell") for value in row] for row in rows]
        widget = Table(contents, colWidths=[width * x for x in proportions], hAlign="LEFT")
        widget.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PAPER)),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        return widget

    def frame(canvas, document) -> None:
        canvas.setFillColor(colors.HexColor(TEAL))
        canvas.rect(0, letter[1] - 6, letter[0], 6, fill=1, stroke=0)
        canvas.setStrokeColor(colors.HexColor(BORDER))
        canvas.line(47, 33, letter[0] - 47, 33)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(47, 20, "EXPERIMENT WORKBENCH / EXECUTIVE SUMMARY")
        canvas.drawRightString(letter[0] - 47, 20, f"{document.page:02d}")

    story = [paragraph(title, "title"), paragraph(result["metric"], "deck")]
    decision = result["decision"]
    story.extend([paragraph(decision["status"], "section"), paragraph(decision["detail"])])
    cards = _evidence_cards(result)
    card = Table([[paragraph(value, "card") for _, value in cards],
                  [paragraph(label, "card_label") for label, _ in cards]], colWidths=[width / len(cards)] * len(cards))
    card.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(PAPER)),
                              ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, 1), (-1, 1), 9),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [Spacer(1, 7), card, Spacer(1, 11), table(_observed_rows(result), (0.46, 0.18, 0.18, 0.18))]
    if _internal_trace(result):
        story += [Spacer(1, 5), paragraph(INTERNAL_WARNING, "small")]
    elif _disclosure_note(result):
        story += [Spacer(1, 5), paragraph(_disclosure_note(result), "small")]
    story += [paragraph("Allocation integrity", "section"), paragraph(_allocation_note(result))]
    story += [paragraph("Variance reduction", "section"), paragraph(_cuped_note(result))]
    rows = _segment_rows(result)
    if result["segments"] is not None:
        story += [paragraph("Exploratory segment effects", "section")]
        if len(rows) > 1:
            display = [[row[0][:38] + ("..." if len(row[0]) > 38 else ""), *row[1:]] for row in rows[:5]]
            story += [table(display, (0.25, 0.22, 0.12, 0.29, 0.12)), Spacer(1, 5)]
            story += [paragraph("Holm adjustment covers the within-segment family. The HTML report has the complete shareable results.", "small")]
        note = _segment_note(result)
        if note:
            story += [paragraph(note, "small")]
    story += [paragraph(_design_note(result), "small"), PageBreak()]
    story += [paragraph("Monitoring and next test", "title")]
    if chart is not None:
        benchmark = result["benchmark"]
        story += [paragraph("False alarms and detection", "section"),
                  paragraph(_benchmark_note(benchmark), "small"),
                  Image(str(chart), width=width, height=width * 3.85 / 10.8),
                  Spacer(1, 6), table(_benchmark_summary(benchmark), (0.25, 0.18, 0.17, 0.17, 0.23)),
                  Spacer(1, 6), paragraph(_alternative_note(benchmark), "small"),
                  paragraph("The HTML report includes Monte Carlo intervals and the pooled z comparison.", "small")]
    else:
        story += [paragraph("Stopping rule", "section"), paragraph(_sequence_note(result))]
    story += [paragraph("Sample-size planning", "section"), paragraph(_planning_note(result))]
    if result["archival"]:
        story += [paragraph("Decision scope", "section")]
        story += [paragraph("The observed lift concerns site visits in this trial. Review conversion, revenue, and rollout costs before using it to make a current decision.")]
    source = result["provenance"]
    if "url" in source:
        label = escape(_source_note(result))
        url = escape(source["url"], quote=True)
        story += [Paragraph(f'Source: <link href="{url}" color="{TEAL}">{label}</link>', styles["small"])]
    else:
        story += [paragraph(f"Source: {_source_note(result)}", "small")]
    doc.build(story, onFirstPage=frame, onLaterPages=frame)


def write_reports(result: dict, output: Path) -> None:
    """Publish a fully rendered bundle into a fresh directory on the same filesystem."""
    def destination_exists() -> bool:
        return output.exists() or output.is_symlink()

    if destination_exists():
        raise ValueError("report output must be a fresh directory that does not exist")
    payload = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".report-", dir=output.parent) as temporary:
        stage = Path(temporary) / "bundle"
        stage.mkdir()
        chart = None
        trace_chart = None
        if result.get("benchmark") is not None:
            chart = stage / "false-positive-rates.png"
            _write_chart(result["benchmark"], chart)
        if _internal_trace(result):
            trace_chart = stage / "paired-monitoring.png"
            _write_trace_chart(result["sequential"], trace_chart)
        write_html(result, stage / "index.html", chart, trace_chart)
        write_pdf(result, stage / "executive-summary.pdf", chart)
        (stage / "results.json").write_text(payload, encoding="utf-8")
        try:
            stage.rename(output)
        except OSError as error:
            if destination_exists():
                raise ValueError("report output must be a fresh directory that does not exist") from error
            raise
