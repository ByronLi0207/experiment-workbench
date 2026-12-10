"""Analyze a numeric outcome from a completed independent A/B experiment."""

from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from statistics import stdev
from typing import Iterator, Optional, TextIO

import numpy as np
from scipy import stats

from .analysis import (
    AssignmentRows, _assignment_diagnostics, _assignment_hold, _assignment_row, _csv_error,
    load_assignment_csv, write_reconciliation,
)

_NUMBER = re.compile(
    r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]*)?"
    r"|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
)


def _csv_rows(path: Path, handle: TextIO) -> Iterator[tuple[int, list[str]]]:
    reader = csv.reader(handle, strict=True, skipinitialspace=True)
    while True:
        line = reader.line_num + 1
        try:
            row = next(reader, None)
        except csv.Error as error:
            raise ValueError(f"{path.name}: CSV line {line}: {error}. Check delimiters and closing quotes.") from error
        if row is None:
            return
        if row and (len(row) > 1 or row[0].strip()):
            yield line, row


def _metric_value(text: str, path: Path, line: int, column: str) -> float:
    if not text:
        raise _csv_error(
            path, line, column, "missing metric value. Restore the value from the source export."
        )
    if _NUMBER.fullmatch(text):
        value = float(text.replace(",", ""))
        if math.isfinite(value):
            return value
    raise _csv_error(
        path, line, column, "expected a finite number "
        '(quote US thousands separators, e.g. "1,250.00")'
    )


def _load_arms(
    path: Path, metric: str, *, track_assignments: bool,
    duplicates: Optional[dict[str, ValueError]],
) -> tuple[list[float], list[float], Optional[AssignmentRows]]:
    by_arm: tuple[list[float], list[float]] = ([], [])
    seen: set[str] = set()
    unit_ids, treatments = [], []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = _csv_rows(path, handle)
        header_line, header = next(rows, (1, []))
        names = [name.strip().casefold() for name in header]
        columns = {}
        for index, name in enumerate(names):
            if not name:
                raise _csv_error(path, header_line, str(index + 1), "name the column or remove it")
            if name in columns:
                raise _csv_error(path, header_line, name, "duplicate header. Give each column a unique name.")
            columns[name] = index
        for name in ("unit_id", "arm", metric):
            if name not in columns:
                raise _csv_error(path, header_line, name, "required header is missing. Add the column to the export.")

        for line, row in rows:
            if len(row) < len(names):
                raise _csv_error(path, line, names[len(row)], "missing field. Include a cell for every header.")
            if len(row) > len(names):
                raise _csv_error(
                    path, line, str(len(names) + 1), "unexpected field. Enclose values containing commas in quotes."
                )
            assignment = {name: row[columns[name]] for name in ("unit_id", "arm")}
            unit_id, arm = _assignment_row(assignment, path, line, seen, duplicates)
            by_arm[arm].append(_metric_value(row[columns[metric]].strip(), path, line, metric))
            if track_assignments:
                unit_ids.append(unit_id)
                treatments.append(arm)
    observed = None
    if track_assignments:
        observed = AssignmentRows(np.asarray(unit_ids, dtype=str), np.asarray(treatments, dtype=np.int8))
    return by_arm[0], by_arm[1], observed


def _exact_mean(values: list[float]) -> Fraction:
    # Group by denominator to keep the calculation exact without a Fraction per row.
    numerators: dict[int, int] = defaultdict(int)
    for value in values:
        numerator, denominator = value.as_integer_ratio()
        numerators[denominator] += numerator
    total = sum(Fraction(numerator, denominator) for denominator, numerator in numerators.items())
    return total / len(values)


def _standard_error(values: list[float]) -> float:
    # Power-of-two scaling keeps the variance representable on Python 3.9.
    _, exponent = math.frexp(max(map(abs, values)))
    scaled = (math.ldexp(value, -exponent) for value in values)
    return math.ldexp(stdev(scaled) / math.sqrt(len(values)), exponent)


def analyze_continuous(
    path: Path, metric_column: str = "outcome", alpha: float = .05, *,
    assignments: Optional[Path] = None, treatment_share: float = .5,
    reconciliation_output: Optional[Path] = None,
) -> dict:
    """Return the absolute difference in means and two-sided Welch inference."""
    metric = metric_column.strip().casefold()
    if not metric or metric in {"unit_id", "arm"}:
        raise ValueError("metric column must be distinct from unit_id and arm and cannot be blank")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between 0 and 1")
    if not 0 < treatment_share < 1:
        raise ValueError("treatment-share must be strictly between 0 and 1")
    if reconciliation_output is not None and assignments is None:
        raise ValueError("--reconciliation-output requires --assignments")
    tail = alpha / 2
    if tail == 0:
        raise ValueError("alpha is too small for a two-sided Welch test. Use a larger alpha.")
    outcome_duplicates = {} if reconciliation_output is not None else None
    control, treatment, observed = _load_arms(
        path, metric, track_assignments=assignments is not None, duplicates=outcome_duplicates,
    )
    n_control, n_treatment = len(control), len(treatment)
    audit_fields = {}
    if assignments is not None:
        assignment_duplicates = {} if reconciliation_output is not None else None
        ledger, _ = load_assignment_csv(assignments, duplicates=assignment_duplicates)
        if reconciliation_output is not None:
            write_reconciliation(
                reconciliation_output, observed, ledger,
                outcome_duplicates=outcome_duplicates, assignment_duplicates=assignment_duplicates,
            )
        audit, srm = _assignment_diagnostics(observed, ledger, treatment_share=treatment_share)
        for arm in ("control", "treatment"):
            assigned = srm[f"n_{arm}"]
            audit[f"coverage_{arm}"] = (assigned - audit[f"missing_{arm}"]) / assigned if assigned else None
        audit_fields = {"assignment_audit": audit, "srm": srm}
        hold = _assignment_hold(srm, audit)
        if hold is not None:
            return {
                "metric_column": metric, "n_control": n_control, "n_treatment": n_treatment, "alpha": alpha,
                "effect": None, "ci_lower": None, "ci_upper": None, "p_value": None,
                "decision": hold, **audit_fields,
            }
    if min(n_control, n_treatment) < 2:
        raise ValueError(
            "Welch inference requires at least two rows per arm "
            f"(control: {n_control}, treatment: {n_treatment})"
        )
    control_mean, treatment_mean = _exact_mean(control), _exact_mean(treatment)
    try:
        effect = float(treatment_mean - control_mean)
        control_se = _standard_error(control)
        treatment_se = _standard_error(treatment)
    except OverflowError as error:
        raise ValueError("metric values exceed the supported numeric range. Rescale the metric.") from error
    standard_error = math.hypot(control_se, treatment_se)
    if standard_error == 0:
        raise ValueError("Welch inference requires within-arm variation in at least one arm")
    if not math.isfinite(standard_error):
        raise ValueError("combined standard error exceeds the supported numeric range. Rescale the metric.")

    # Normalize the variance terms before squaring to avoid overflow.
    control_weight = (control_se / standard_error) ** 2
    treatment_weight = (treatment_se / standard_error) ** 2
    degrees = 1 / (control_weight**2 / (n_control - 1) + treatment_weight**2 / (n_treatment - 1))
    margin = float(stats.t.isf(tail, degrees)) * standard_error
    ci_lower, ci_upper = effect - margin, effect + margin
    p_value = float(2 * stats.t.sf(abs(effect / standard_error), degrees))
    if not all(math.isfinite(value) for value in (effect, ci_lower, ci_upper, p_value)):
        raise ValueError("Welch inference exceeds the supported numeric range. Rescale the metric or use a larger alpha.")
    return {
        "metric_column": metric,
        "n_control": n_control,
        "n_treatment": n_treatment,
        "control_mean": float(control_mean),
        "treatment_mean": float(treatment_mean),
        "effect": effect,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "p_value": p_value,
        "alpha": alpha,
        **audit_fields,
    }
