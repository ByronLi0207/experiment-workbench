"""Render the decision evidence and save the report bundle."""

from __future__ import annotations

import base64
import csv
import json
import math
import re
from html import escape
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
from unicodedata import normalize

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.pdfmetrics import getRegisteredFontNames, registerFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .analysis import NO_PREREGISTERED_PLAN, input_columns_note
from .statistics import SPARSE_PLANNING_WARNING

INK = "#142735"
MUTED = "#465b6b"
TEAL = "#116866"
ORANGE = "#af4e28"
PAPER = "#ffffff"
BORDER = "#d3dfdd"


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


def _score_prob(value: float, alpha: float) -> str:
    if value < 0.001 and alpha >= 0.001:
        return "<0.001"
    # Keep the displayed p-value on the correct side of the threshold.
    formats = (".3f", ".7g") if value >= 0.001 else (".7g",)
    for spec in formats:
        text = format(value, spec)
        rounded = float(text)
        if rounded == value or not min(value, rounded) <= alpha <= max(value, rounded):
            return text
    return str(value)


def _interval(row: dict) -> str:
    return f"{_delta(row.get('ci_lower'))} to {_delta(row.get('ci_upper'))}" if row.get("ci_lower") is not None else "Unavailable"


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
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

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


def _joint_metrics(result: dict) -> list[dict]:
    primary, revenue = result["primary"], result["revenue_guardrail"]

    def percent(value: Optional[float]) -> Optional[float]:
        return 100 * value if value is not None else None

    lower = primary["ci_lower"]
    return [
        {
            "metric": result["metric"], "arm_unit": "Percent",
            "difference_unit": "Percentage points",
            "control": percent(primary["control_rate"]), "treatment": percent(primary["treatment_rate"]),
            "effect": percent(primary["effect"]), "lower": percent(lower), "upper": percent(primary["ci_upper"]),
            "floor": 0, "status": "Unavailable" if lower is None else ("Pass" if lower > 0 else "Hold"),
        },
        {
            "metric": "Revenue guardrail", "arm_unit": revenue["unit"],
            "difference_unit": revenue["unit"],
            "control": revenue["control_mean"], "treatment": revenue["treatment_mean"], "effect": revenue["effect"],
            "lower": revenue["ci_lower"], "upper": revenue["ci_upper"],
            "floor": revenue["loss_floor"], "status": revenue["status"],
        },
    ]


def _joint_table(result: dict) -> list[list[str]]:
    def amount(value: Optional[float], spec: str = ".2f") -> str:
        if value is None:
            return "Unavailable"
        if abs(value) >= 1e6 and spec:
            spec = "+.4g" if spec.startswith("+") else ".4g"
        return f"{value:{spec}}"

    confidence = 100 * (1 - result["alpha"])
    rows = [[
        "Metric", "Control", "Treatment", "Difference",
        f"{confidence:g}% interval", "Lower bound must exceed", "Check",
    ]]
    for metric in _joint_metrics(result):
        lower, upper, floor = metric["lower"], metric["upper"], metric["floor"]
        boundary_format = ".2f"
        interval = "Unavailable"
        if lower is not None:
            if (lower > floor) != (float(amount(lower)) > float(amount(floor))):
                boundary_format = ""
            interval = f"{amount(lower, boundary_format)} to {amount(upper, boundary_format)}"
        rows.append([
            metric["metric"], amount(metric["control"]), amount(metric["treatment"]),
            amount(metric["effect"], "+.2f"), interval, amount(floor, boundary_format), metric["status"],
        ])
    return rows


def _joint_unit_note(result: dict) -> str:
    return (
        "Rates are in percent. Rate differences, intervals and thresholds are in percentage points. "
        f"Revenue is in {result['revenue_guardrail']['unit']}."
    )


def _joint_method_note(result: dict) -> str:
    note = "Differences are treatment minus control. The rate uses a Newcombe interval. Revenue uses a Welch interval."
    p_value = result["primary"]["p_value"]
    if p_value is not None:
        alpha = result["alpha"]
        note += f" Rate score p-value {_score_prob(p_value, alpha)} (two-sided alpha {alpha:g})."
    return note


def _batch_note(result: dict) -> Optional[str]:
    scope = result.get("batch_scope")
    note = (result["config"] or {}).get("batch_note")
    if scope and note:
        return f"{scope} {note}"
    return scope or note


def _write_metric_csv(result: dict, path: Path) -> None:
    experiment_id = result.get("experiment_id")
    headers = [
        "Experiment ID" if experiment_id is not None else "Experiment", "Metric", "Arm value unit", "Difference unit",
        "Control", "Treatment", "Difference", "Confidence level (%)", "Lower bound", "Upper bound",
        "Required lower bound", "Check", "Batch note", "Overall decision",
    ]
    rows = [
        [
            experiment_id if experiment_id is not None else result["experiment"],
            metric["metric"], metric["arm_unit"], metric["difference_unit"],
            metric["control"], metric["treatment"], metric["effect"], 100 * (1 - result["alpha"]),
            metric["lower"], metric["upper"], metric["floor"], metric["status"],
            _batch_note(result), result["decision"]["status"],
        ]
        for metric in _joint_metrics(result)
    ]
    columns = [index for index, cells in enumerate(zip(*rows)) if any(cell is not None for cell in cells)]
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([headers[index] for index in columns])
        writer.writerows([row[index] for index in columns] for row in rows)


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


def decision_heading(result: dict) -> str:
    status = result["decision"]["status"]
    if result["config"] is None and status != NO_PREREGISTERED_PLAN:
        status = f"{NO_PREREGISTERED_PLAN}. {status}"
    if result["assignment_audit"]["scope"] == "outcome_export":
        return f"Full assignment cohort unverified. {status}"
    return status


def _decision_detail(result: dict) -> str:
    detail = result["decision"]["detail"]
    primary = result["primary"]
    if result["config"] is None or "revenue_guardrail" in result or primary["p_value"] is None:
        return detail
    includes_zero = primary["ci_lower"] <= 0 <= primary["ci_upper"]
    crossed = primary["p_value"] <= result["alpha"]
    if crossed == includes_zero:
        relation = "includes" if includes_zero else "excludes"
        return f"{detail} The Newcombe interval {relation} zero."
    return detail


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
    if primary["inference_status"] == "exploratory":
        return [
            ("Observed treatment lift", lift),
            (f"Exploratory {100 * (1 - result['alpha']):g}% Newcombe interval", _interval(primary)),
            ("Exploratory two-sided score p-value", _prob(primary["p_value"])),
        ]
    if primary["p_value"] is None:
        label = "Observed lift (descriptive)" if primary["effect"] is not None else "Effect estimate"
        return [(label, lift), ("Fixed-sample inference", "Withheld")]
    alpha = result["alpha"]
    return [
        ("Observed treatment lift", lift),
        (f"{100 * (1 - alpha):g}% Newcombe interval", _interval(primary)),
        (f"Two-sided score p-value (alpha = {alpha})", _score_prob(primary["p_value"], alpha)),
    ]


def _design_note(result: dict) -> str:
    if result["archival"]:
        return "Subgroup and CUPED analyses are retrospective."
    if result["design"] == "randomized_pairs":
        return "Requires one fair treatment assignment per preformed pair, independent orientations, and complete outcomes revealed in prespecified order."
    if result["config"] is None:
        return "Exploratory estimates assume independent randomized units and one mature outcome per unit."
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
        elif "revenue_guardrail" in result:
            assigned = f"All {audit['assigned_total']:,} assigned units matched by ID and arm."
    elif scope == "archival_contrast":
        assigned = "This check covers the two groups shown here."
    elif result["config"] is None:
        assigned = "The full assignment cohort is unverified."
    else:
        assigned = "Allocation screen uses the outcome export only. The full assignment cohort is unverified."
    if srm["applicable"]:
        status = "The allocation check flagged a mismatch" if srm["flagged"] else "The allocation check found no sign of a mismatch"
        counts = f"{srm['n_control']:,} control and {srm['n_treatment']:,} treatment units"
        return f"{assigned} {status} among {counts}."
    if result["config"] is None:
        return f"{assigned} An allocation check requires a planned split."
    return f"{assigned} The allocation check is unavailable."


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
        note += f" {SPARSE_PLANNING_WARNING}"
    if result["design"] == "randomized_pairs":
        note += " This independent-arm calculation is a planning reference. Paired monitoring requires a design-specific power simulation."
    return note


def _independent_plan_note(result: dict) -> str:
    note = f"Planned treatment share {_rate(result['config']['treatment_share'])}. "
    if result["planned_total"] is not None:
        note += f"Planned outcome count {result['planned_total']:,}. "
    return note + _planning_note(result)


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
        if result["assignment_audit"]["status"] == "complete":
            return "The roster is reconciled. To monitor, wait for both outcomes in the first planned pair."
        return "The stopping decision requires a reconciled predeclared pair roster."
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
:root { color-scheme:light; --ink:#111; --muted:#555; --teal:#0645ad; --paper:#f2f2f2; --line:#ccc; }
* { box-sizing:border-box; }
body { margin:0; background:#fff; color:var(--ink); font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Helvetica Neue",Arial,sans-serif; }
main { max-width:1000px; margin:0 auto; padding:0 20px 48px; }
header { padding:12px 0 4px; }
header p { margin:0; color:var(--muted); }
header h1 { font-size:28px; line-height:1.25; margin:14px 0 4px; }
.meta { display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px 20px; font-size:.9rem; border-bottom:1px solid var(--line); padding-bottom:10px; }
.section { border-top:1px solid var(--line); margin-top:24px; padding-top:20px; }
header + .section { border-top:0; margin-top:8px; }
h2 { font-size:1.2rem; line-height:1.3; margin:0 0 10px; }
h3 { font-size:1rem; margin:16px 0 8px; }
p { margin:0 0 12px; }
p:last-child { margin-bottom:0; }
.decision.hold h2 { color:#8a4b00; }
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(178px,1fr)); gap:16px; margin:16px 0; }
.stat span { display:block; color:var(--muted); font-size:.85rem; }
.stat strong { display:block; font-size:1.4rem; line-height:1.25; }
.table-wrap { overflow-x:auto; }
table { border-collapse:collapse; width:100%; font-size:.9rem; font-variant-numeric:tabular-nums; }
th,td { border-bottom:1px solid #e2e2e2; padding:7px 10px; text-align:right; }
td { white-space:nowrap; }
tbody th { overflow-wrap:anywhere; }
th:first-child { text-align:left; }
thead th { font-weight:600; font-size:.85rem; background:var(--paper); border-bottom:1px solid #999; }
tbody th { font-weight:600; }
.grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 32px; }
figcaption,.note,footer { color:var(--muted); font-size:.9rem; }
summary { cursor:pointer; }
figure { margin:12px 0 18px; }
img { display:block; width:100%; height:auto; }
.chart-wrap { overflow-x:auto; }
.scroll-cue { display:none; color:var(--muted); font-size:.85rem; margin-top:5px; }
.table-wrap:focus-visible,.chart-wrap:focus-visible { outline:2px solid var(--teal); outline-offset:2px; }
figcaption { margin-top:8px; }
a { color:var(--teal); }
footer { padding:24px 0 0; overflow-wrap:anywhere; }
@media (max-width:690px) {
  main { padding:0 12px 40px; }
  .grid { grid-template-columns:1fr; }
  th,td { padding:7px 8px; }
  .table-wrap table { min-width:330px; }
  .table-wrap tbody th { min-width:110px; overflow-wrap:normal; }
  .chart-wrap img { min-width:610px; } .scroll-cue { display:block; }
}
@media print { main { padding:0; } thead th { print-color-adjust:exact; } .section { break-inside:avoid; } }
"""


def _embedded_chart(chart: Path, alt: str, caption: str) -> str:
    encoded = base64.b64encode(chart.read_bytes()).decode("ascii")
    return (
        '<figure><div class="chart-wrap" tabindex="0">'
        f'<img alt="{escape(alt, quote=True)}" src="data:image/png;base64,{encoded}"></div>'
        '<p class="scroll-cue">Scroll horizontally to see the full chart.</p>'
        f'<figcaption>{escape(caption)}</figcaption></figure>'
    )


def write_html(result: dict, path: Path, trace_chart: Optional[Path] = None) -> None:
    decision = result["decision"]
    header_label = "Historical experiment" if result["archival"] else "Experiment decision report"
    if result["config"] is None:
        header_label = "Exploratory report"
    disclosure = _disclosure_note(result)
    if _internal_trace(result):
        header_label = "Internal paired analysis"
        disclosure = INTERNAL_WARNING
    disclosure_html = f'<p class="note">{escape(disclosure)}</p>' if disclosure else ""
    batch_note = _batch_note(result)
    batch_html = f"<p>{escape(batch_note)}</p>" if batch_note else ""
    if "revenue_guardrail" in result:
        readout = (
            f'<p class="note">{escape(_joint_unit_note(result))}</p>'
            + _html_table(_joint_table(result))
            + f'<p class="note">{escape(_joint_method_note(result))}</p>'
        )
    else:
        cards = "".join(
            f'<div class="stat"><span>{escape(label)}</span><strong>{escape(value)}</strong></div>'
            for label, value in _evidence_cards(result)
        )
        readout = f'<div class="stats">{cards}</div>{_html_table(_observed_rows(result))}'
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

    allocation_details = ""
    srm = result["srm"]
    if srm["applicable"]:
        allocation_details = (
            '<details class="note"><summary>Allocation check details</summary>'
            f"<p>Exact binomial p-value {escape(_prob(srm['p_value']))} at a {_rate(srm['alpha'])} threshold.</p></details>"
        )

    adjustment = ""
    if result["cuped_status"]["status"] != "not_requested":
        adjustment = (
            '<section class="section"><h2>Did adjustment increase precision?</h2>'
            f'<p>{escape(_cuped_note(result))}</p></section>'
        )

    monitoring = ""
    if result["design"] == "randomized_pairs":
        monitoring = f'<section class="section"><h2>Paired monitoring</h2><p>{escape(_sequence_note(result))}</p></section>'
    trace = ""
    if trace_chart is not None:
        points = [["Completed pairs", "Discordant pairs", "Log e-value", "Anytime p"]]
        points.extend(
            [f"{item['pairs']:,}", f"{item['discordant_pairs']:,}", f"{item['log_e']:.3f}", _prob(item["anytime_p"])]
            for item in result["sequential"]["looks"]
        )
        trace = (
            '<section class="section"><h2>Monitoring trace</h2>'
            + _embedded_chart(trace_chart, "Paired log e-value across completed pairs", INTERNAL_WARNING)
            + _html_table(points) + "</section>"
        )

    planning = ""
    if not result["archival"] and result["planning"] is not None:
        if result["design"] == "independent":
            note = escape(_independent_plan_note(result))
            planning = f'<details class="section"><summary>Plan details</summary><p>{note}</p></details>'
        else:
            note = escape(_planning_note(result))
            planning = f'<section class="section"><h2>How many units for the next test?</h2><p>{note}</p></section>'

    source = result["provenance"]
    source_html = escape(_source_note(result))
    columns_note = input_columns_note(result.get("input_columns", {}))
    columns_html = f"<p>{escape(columns_note)}</p>" if columns_note else ""
    if "url" in source:
        source_html = f'<a href="{escape(source["url"], quote=True)}">{source_html}</a>'
    path.write_text(
        f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(result["experiment"])} | Experiment Workbench</title><style>{HTML_CSS}</style></head>
<body><main>
<header><div class="meta"><p>Experiment Workbench</p><p>{header_label}</p></div>
<h1>{escape(result["experiment"])}</h1><p>{escape(result["metric"])}</p>{batch_html}</header>
<section class="section decision {escape(decision["tone"])}"><h2>{escape(decision_heading(result))}</h2><p>{escape(_decision_detail(result))}</p>
{readout}{disclosure_html}</section>
<div class="grid"><section class="section"><h2>Allocation check</h2><p>{escape(_allocation_note(result))}</p>{allocation_details}</section>
{adjustment}</div>
{segments}
{monitoring}
{trace}
{planning}
<footer><p>{escape(_design_note(result))}</p>{columns_html}<p>Source: {source_html} · Workbench v{escape(result["software_version"])}</p></footer>
</main></body></html>
""", encoding="utf-8",
    )


def write_pdf(result: dict, path: Path) -> None:
    from reportlab.lib.pagesizes import letter

    title = result["experiment"]
    doc = SimpleDocTemplate(str(path), pagesize=letter, topMargin=43, bottomMargin=42, leftMargin=47,
                            rightMargin=47, title=f"{title} - executive summary", invariant=1)
    frame_padding = 6  # Default padding in the document frame.
    width = doc.width - 2 * frame_padding
    styles = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=7),
        "deck": ParagraphStyle("deck", fontName="Helvetica", fontSize=11, leading=15, spaceAfter=9),
        "section": ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=6),
        "body": ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=7),
        "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8.5, leading=11.5, spaceAfter=5),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, leading=11),
    }

    def paragraph(value: str, style: str = "body") -> Paragraph:
        value = normalize("NFC", value)
        paragraph_style = styles[style]
        cjk_font = None
        if re.search(r"[\u3040-\u30ff\uff66-\uff9f]", value):
            cjk_font = "HeiseiKakuGo-W5"
        elif any("\u4e00" <= char <= "\u9fff" for char in value):
            cjk_font = "STSong-Light"
        if cjk_font:
            if cjk_font not in getRegisteredFontNames():
                registerFont(UnicodeCIDFont(cjk_font))
            paragraph_style = ParagraphStyle(
                f"{style}-cjk", parent=paragraph_style, fontName=cjk_font, wordWrap="CJK",
            )
        markup = escape(value)
        cyrillic = r"([\u0400-\u052f]+)"
        if re.search(cyrillic, value):
            font = "DejaVuSans-Bold" if styles[style].fontName == "Helvetica-Bold" else "DejaVuSans"
            if font not in getRegisteredFontNames():
                # Use the bundled font without importing the optional chart renderer.
                font_path = distribution("matplotlib").locate_file(f"matplotlib/mpl-data/fonts/ttf/{font}.ttf")
                registerFont(TTFont(font, str(font_path)))
            markup = re.sub(cyrillic, rf'<font name="{font}">\1</font>', markup)
        return Paragraph(markup, paragraph_style)

    def table(rows: list[list[str]], proportions: tuple[float, ...]) -> Table:
        contents = [[paragraph(value, "cell") for value in row] for row in rows]
        widget = Table(contents, colWidths=[width * x for x in proportions], hAlign="LEFT")
        widget.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.lightgrey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        return widget

    def footer(canvas, document) -> None:
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(document.leftMargin + frame_padding, 20, f"Experiment summary · page {document.page}")

    story = [paragraph(title, "title"), paragraph(result["metric"], "deck")]
    batch_note = _batch_note(result)
    if batch_note:
        story += [paragraph(batch_note, "small")]
    story.extend([paragraph(decision_heading(result), "section"), paragraph(_decision_detail(result))])
    joint = "revenue_guardrail" in result
    if joint:
        story += [paragraph(_joint_unit_note(result), "small"),
                  table(_joint_table(result), (0.23, 0.09, 0.11, 0.11, 0.18, 0.18, 0.10)),
                  Spacer(1, 5), paragraph(_joint_method_note(result), "small")]
    else:
        story.extend(paragraph(f"{label} · {value}") for label, value in _evidence_cards(result))
        story += [table(_observed_rows(result), (0.46, 0.18, 0.18, 0.18))]
    if _internal_trace(result):
        story += [Spacer(1, 5), paragraph(INTERNAL_WARNING, "small")]
    elif _disclosure_note(result):
        story += [Spacer(1, 5), paragraph(_disclosure_note(result), "small")]
    story += [paragraph("Allocation check", "section"), paragraph(_allocation_note(result))]
    srm = result["srm"]
    if joint and srm["applicable"]:
        story += [paragraph(f"Exact binomial p-value {_prob(srm['p_value'])} at a {_rate(srm['alpha'])} threshold.", "small")]
    if result["cuped_status"]["status"] != "not_requested":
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
    if result["design"] == "randomized_pairs":
        story += [paragraph("Paired monitoring", "section"), paragraph(_sequence_note(result))]
    if not result["archival"] and result["planning"] is not None:
        if result["design"] == "independent":
            story += [paragraph("Plan details", "section"), paragraph(_independent_plan_note(result), "small")]
        else:
            story += [paragraph("How many units for the next test?", "section"), paragraph(_planning_note(result))]
    if result["archival"]:
        story += [paragraph("Decision scope", "section")]
        story += [paragraph("The observed lift concerns site visits in this trial. Review conversion, revenue, and rollout costs before using it to make a current decision.")]
    story += [paragraph(_design_note(result), "small")]
    columns_note = input_columns_note(result.get("input_columns", {}))
    if columns_note:
        story += [paragraph(columns_note, "small")]
    source = result["provenance"]
    if "url" in source:
        label = escape(_source_note(result))
        url = escape(source["url"], quote=True)
        story += [Paragraph(f'Source: <link href="{url}" underline="1">{label}</link>', styles["small"])]
    else:
        story += [paragraph(f"Source: {_source_note(result)}", "small")]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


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
        trace_chart = None
        if _internal_trace(result):
            trace_chart = stage / "paired-monitoring.png"
            _write_trace_chart(result["sequential"], trace_chart)
        write_html(result, stage / "index.html", trace_chart)
        write_pdf(result, stage / "executive-summary.pdf")
        (stage / "results.json").write_text(payload, encoding="utf-8")
        if "revenue_guardrail" in result:
            _write_metric_csv(result, stage / "metric-results.csv")
        try:
            stage.rename(output)
        except OSError as error:
            if destination_exists():
                raise ValueError("report output must be a fresh directory that does not exist") from error
            raise
