"""Collect existing independent experiment readouts into a weekly report."""

from __future__ import annotations

import csv
import io
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from typing import Sequence

from .report import _joint_metrics
from .warehouse import parse_export_date


CSV_HEADERS = (
    "Experiment ID", "Snapshot date", "Metric", "Value unit", "Change unit",
    "Control units", "Treatment units", "Control", "Treatment", "Change", "Confidence (%)",
    "Lower bound", "Upper bound", "Required lower bound", "Metric check", "Assignment check", "Overall decision",
)


@dataclass(frozen=True)
class _Report:
    experiment_id: str
    snapshot: date
    path: Path
    version: str
    confidence: float
    control_units: int
    treatment_units: int
    assignment_check: str
    decision: str
    metrics: list[dict]


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(char) < 32 for char in value):
        raise ValueError(f"{field} must be nonempty text on one line")
    return value


def _number(value: object, field: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return value


def _count(value: object, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative count")
    return value


def _assignment_check(result: dict) -> str:
    audit, srm = result["assignment_audit"], result["srm"]
    status = audit["status"]
    if status == "unverified":
        label = "Archival contrast" if audit["scope"] == "archival_contrast" else "Full cohort unverified"
    else:
        label = {"complete": "IDs and arms matched", "incomplete": "Missing outcomes",
                 "inconsistent": "IDs or arms differ"}[status]
    if type(srm["applicable"]) is not bool or type(srm["flagged"]) is not bool:
        raise ValueError("allocation check flags must be true or false")
    if not srm["applicable"]:
        return f"{label} / allocation check unavailable"
    return f"{label} / allocation mismatch" if srm["flagged"] else label


def _read_report(experiment_id: str, snapshot: date, path: Path) -> _Report:
    try:
        result = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: JSON line {error.lineno}, column {error.colno}: {error.msg}. Use the original results.json.") from error
    except UnicodeError as error:
        raise ValueError(f"{path}: save the results.json file as UTF-8.") from error

    try:
        if result["schema_version"] not in (2, 3) or result["design"] != "independent":
            raise ValueError("expected an independent experiment report with schema version 2 or 3")
        primary = result["primary"]
        name = _text(result["metric"], "metric")
        alpha = _number(result["alpha"], "alpha")
        if not 0 < alpha < 1:
            raise ValueError("alpha must be between zero and one")
        for field in ("control_rate", "treatment_rate", "effect", "ci_lower", "ci_upper"):
            if primary[field] is not None and abs(_number(primary[field], f"primary.{field}")) > 1:
                raise ValueError(f"primary.{field} must be a fraction between -1 and 1")
        if "revenue_guardrail" in result:
            revenue = result["revenue_guardrail"]
            _text(revenue["unit"], "revenue_guardrail.unit")
            _number(revenue["loss_floor"], "revenue_guardrail.loss_floor")
            if revenue["status"] not in ("Pass", "Hold", "Unavailable"):
                raise ValueError("revenue_guardrail.status must be Pass, Hold or Unavailable")
            for field in ("control_mean", "treatment_mean", "effect", "ci_lower", "ci_upper"):
                if revenue[field] is not None:
                    _number(revenue[field], f"revenue_guardrail.{field}")
            metrics = _joint_metrics(result)
        else:
            metrics = [{
                "metric": name, "arm_unit": "Percent", "difference_unit": "Percentage points",
                "floor": None, "status": "See decision",
                **{key: None if primary[field] is None else 100 * primary[field]
                   for key, field in (("control", "control_rate"), ("treatment", "treatment_rate"),
                                      ("effect", "effect"), ("lower", "ci_lower"), ("upper", "ci_upper"))},
            }]
        return _Report(
            experiment_id, snapshot, path, _text(result["software_version"], "software_version"), 100 * (1 - alpha),
            _count(primary["n_control"], "primary.n_control"), _count(primary["n_treatment"], "primary.n_treatment"),
            _assignment_check(result), _text(result["decision"]["status"], "decision.status"), metrics,
        )
    except KeyError as error:
        raise ValueError(f"{path}: missing or invalid result field {error.args[0]!r}. Use the original results.json.") from error
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{path}: invalid report. {error}. Use the original results.json.") from error


def _csv_report(reports: list[_Report]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_HEADERS)
    for report in reports:
        for metric in report.metrics:
            spec = _bound_spec(metric["lower"], metric["floor"], ".10g")
            writer.writerow([
                report.experiment_id, report.snapshot.isoformat(), metric["metric"], metric["arm_unit"], metric["difference_unit"],
                report.control_units, report.treatment_units,
                *(_amount(metric[key], ".10g") for key in ("control", "treatment", "effect")), f"{report.confidence:.10g}",
                _amount(metric["lower"], spec), _amount(metric["upper"], spec),
                "Not used" if metric["floor"] is None else _amount(metric["floor"], spec),
                metric["status"], report.assignment_check, report.decision,
            ])
    return output.getvalue()


def _markdown_text(value: str) -> str:
    return escape(value, quote=False).translate({ord(char): f"&#{ord(char)};" for char in "|*_`[]\\"})


def _amount(value: float | None, spec: str = ".2f") -> str:
    if value is None:
        return "Unavailable"
    if abs(value) >= 1e6 and spec.endswith("f"):
        spec = "+.6g" if spec.startswith("+") else ".6g"
    return format(value, spec)


def _bound_spec(lower: float | None, floor: float | None, spec: str) -> str:
    if lower is not None and floor is not None and lower > floor:
        if float(_amount(lower, spec)) <= float(_amount(floor, spec)):
            return ""
    return spec


def _markdown_report(reports: list[_Report]) -> str:
    levels = {report.confidence for report in reports}
    currencies = {row["arm_unit"] for report in reports for row in report.metrics if row["arm_unit"] != "Percent"}
    versions = {report.version for report in reports}
    notes = [
        "# Weekly experiment report", "",
        "Rates are in percent. Rate changes and bounds are in percentage points. Changes are treatment minus control.",
    ]
    if len(currencies) == 1:
        notes.append(f"Revenue values, changes and bounds are in {_markdown_text(next(iter(currencies)))}.")
    if len(levels) == 1:
        notes.append(f"Intervals use {next(iter(levels)):.10g}% confidence.")
    if len(versions) == 1:
        notes.append(f"Source reports were generated with Workbench {_markdown_text(next(iter(versions)))}.")
    sources = []
    for report in reports:
        source = (Path(report.path.parent.name) / report.path.name) if report.path.is_absolute() else report.path
        version = f" (Workbench {report.version})" if len(versions) > 1 else ""
        sources.append(_markdown_text(f"{source.as_posix()}{version}"))
    notes.append(f"Sources include {', '.join(dict.fromkeys(sources))}.")
    rows = [
        "| Experiment ID | Snapshot date | Metric | Control (units) | Treatment (units) | Change (interval) | Checks | Overall decision |",
        "| --- | --- | --- | ---: | ---: | ---: | --- | --- |",
    ]
    for report in reports:
        for metric in report.metrics:
            name = metric["metric"]
            if len(currencies) > 1 and metric["arm_unit"] != "Percent":
                name += f" ({metric['arm_unit']})"
            lower, upper, floor = metric["lower"], metric["upper"], metric["floor"]
            spec = _bound_spec(lower, floor, ".2f")
            interval = "interval unavailable"
            if lower is not None and upper is not None:
                level = f"{report.confidence:.10g}% CI " if len(levels) > 1 else ""
                interval = f"{level}{_amount(lower, spec)} to {_amount(upper, spec)}"
            checks = report.assignment_check
            if floor is not None:
                checks = f"{metric['status']} (lower bound > {_amount(floor, spec)}). {checks}"
            cells = [
                report.experiment_id, report.snapshot.isoformat(), name,
                f"{_amount(metric['control'])} ({report.control_units:,})",
                f"{_amount(metric['treatment'])} ({report.treatment_units:,})",
                f"{_amount(metric['effect'], '+.2f')} ({interval})", checks, report.decision,
            ]
            rows.append("| " + " | ".join(_markdown_text(cell) for cell in cells) + " |")
    return "\n".join([*notes, "", *rows, ""])


def write_weekly_report(entries: Sequence[Sequence[str]], output: Path, format_name: str) -> tuple[Counter[str], int]:
    """Write one metric per row using the conclusions saved in results.json."""
    reports = []
    seen = set()
    for index, (experiment_id, raw_date, filename) in enumerate(entries, start=1):
        path = Path(filename)
        experiment_id = _text(experiment_id, f"--report {index} experiment ID")
        try:
            snapshot = parse_export_date(raw_date)
        except ValueError as error:
            raise ValueError(f"{path}: --report {index} snapshot date {raw_date!r}. Use YYYY-MM-DD or M/D/YYYY.") from error
        key = experiment_id, snapshot
        if key in seen:
            raise ValueError(f"{path}: duplicate report for {experiment_id} on {snapshot}. Keep one results.json per experiment and date.")
        seen.add(key)
        reports.append(_read_report(experiment_id, snapshot, path))

    markdown = format_name == "markdown"
    payload = _markdown_report(reports) if markdown else _csv_report(reports)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        file = output.open("x", encoding="utf-8" if markdown else "utf-8-sig", newline="")
    except FileExistsError as error:
        raise ValueError(f"{output} already exists. Choose a new path for --output.") from error
    try:
        with file:
            file.write(payload)
    except OSError:
        output.unlink(missing_ok=True)
        raise
    return Counter(report.decision for report in reports), sum(len(report.metrics) for report in reports)
