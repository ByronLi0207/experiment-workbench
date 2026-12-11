"""Analyze a numeric outcome from a completed independent A/B experiment."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from statistics import stdev
from sys import float_info
from typing import Optional

import numpy as np
from scipy import stats

from .analysis import (
    AssignmentRows, CsvColumns, _ArmLabels, _assignment_diagnostics, _assignment_hold, _assignment_row,
    _check_csv_width, _csv_error, _csv_header, _csv_records, _select_csv_columns, load_assignment_csv,
    write_reconciliation,
)

_NUMBER = re.compile(
    r"[+-]?(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]*)?"
    r"|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
)
_SWAP_SEPARATORS = str.maketrans(".,", ",.")
_DURATION_HMS = re.compile(r"([0-9]{2}):([0-5][0-9]):([0-5][0-9])")


def _metric_value(
    text: str, path: Path, line: int, column: str, number_format: Optional[str], *,
    suggest_number_format: bool = True, allow_percentage: bool = True,
) -> float | Fraction:
    if not text:
        raise _csv_error(
            path, line, column, "missing metric value. Restore the value from the source export."
        )
    if number_format == "duration-hms":
        duration = _DURATION_HMS.fullmatch(text)
        if duration is None:
            raise _csv_error(
                path, line, column,
                "expected an elapsed duration as HH:MM:SS with minutes and seconds from 00 through 59.",
            )
        hours, minutes, seconds = map(int, duration.groups())
        return float(hours * 3600 + minutes * 60 + seconds)
    decimal_comma = number_format == "decimal-comma"
    normalized = text.translate(_SWAP_SEPARATORS) if decimal_comma else text
    currency = normalized.startswith(("$", "+$", "-$"))
    percentage = allow_percentage and not currency and normalized.endswith("%")
    if normalized.startswith("(") and normalized.endswith(")"):
        normalized = "-" + normalized[1:-1].strip().removeprefix("$")
    elif currency:
        normalized = normalized.replace("$", "", 1)
    elif percentage:
        normalized = normalized[:-1].rstrip()
    # In decimal-comma mode an existing comma already represents a grouping period.
    if decimal_comma and "," not in normalized:
        grouping_spaces = [space for space in ("\u00a0", "\u202f") if space in normalized]
        if len(grouping_spaces) == 1:
            normalized = normalized.replace(grouping_spaces[0], ",")
    if _NUMBER.fullmatch(normalized):
        try:
            amount = Decimal(normalized.replace(",", ""))
            sign, digits, exponent = amount.as_tuple()
            if percentage:
                amount = Decimal((sign, digits, exponent - 2))
        except InvalidOperation:
            pass
        else:
            value = float(amount)
            if math.isfinite(value) and (value != 0 or amount.is_zero()):
                # Preserve source digits where nearby inputs can round to the same float.
                if len(digits) > float_info.dig or abs(value) >= 2**53:
                    return Fraction(amount)
                return value
        raise _csv_error(
            path, line, column,
            "metric value is outside the supported numeric range. Rescale the metric to a different unit.",
        )
    message = (
        "expected a finite number. For thousands separators, use 1 to 3 digits with "
        "no leading zero in the first group and exactly three digits in each later group. "
    )
    if decimal_comma:
        message += 'Use a decimal comma and quote values with commas, as in "1.250,00".'
        message += " Group with periods, no-break spaces, or narrow no-break spaces. Use one kind per value."
    else:
        message += 'Use a decimal point and quote values with commas, as in "1,250.00".'
        if suggest_number_format:
            message += " For exports with decimal commas, use --number-format decimal-comma."
    raise _csv_error(path, line, column, message)


def _load_arms(
    path: Path, metric: str, *, number_format: Optional[str], track_assignments: bool,
    duplicates: Optional[dict[str, ValueError]], options: Optional[CsvColumns],
    used_columns: dict[str, str], labels: Optional[_ArmLabels],
) -> tuple[list[float | Fraction], list[float | Fraction], Optional[AssignmentRows]]:
    by_arm: tuple[list[float | Fraction], list[float | Fraction]] = ([], [])
    seen: set[str] = set()
    unit_ids, treatments = [], []
    with path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as handle:
        rows = _csv_records(path, handle, quote_hint="Check delimiters and closing quotes.")
        header_line, cells = next(rows, (1, []))
        header = _csv_header(path, header_line, cells, allow_blank=False)
        names = list(header.columns)
        indexes = {name: index for index, name in enumerate(names)}
        if options is None:
            for name in ("unit_id", "arm"):
                if name not in indexes:
                    raise _csv_error(path, header_line, name, "required header is missing. Add the column to the export.")
            if metric not in indexes:
                raise _csv_error(
                    path, header_line, metric,
                    "required metric header is missing. Use --metric-column to select a numeric column in the export.",
                )
            selected = None
            assignment_names = ("unit_id", "arm")
        else:
            selected = _select_csv_columns(path, header, options, numeric_outcome=True)
            used_columns.update(selected)
            metric = selected["outcome"]
            assignment_names = (selected["unit_id"].casefold(), selected["arm"].casefold())
        assignment_indexes = [indexes[name] for name in assignment_names]
        metric_index = indexes[metric.casefold()]

        for line, row in rows:
            _check_csv_width(path, line, row, names)
            assignment = {name: row[index] for name, index in zip(assignment_names, assignment_indexes)}
            unit_id, arm = _assignment_row(assignment, path, line, seen, duplicates, columns=selected, labels=labels)
            by_arm[arm].append(_metric_value(row[metric_index].strip(), path, line, metric, number_format))
            if track_assignments:
                unit_ids.append(unit_id)
                treatments.append(arm)
        if labels is not None:
            labels.check_control(path, selected["arm"])
    observed = None
    if track_assignments:
        observed = AssignmentRows(np.asarray(unit_ids, dtype=str), np.asarray(treatments, dtype=np.int8))
    return by_arm[0], by_arm[1], observed


def _exact_mean(values: list[float | Fraction]) -> Fraction:
    # Group by denominator to keep the calculation exact without a Fraction per row.
    numerators: dict[int, int] = defaultdict(int)
    for value in values:
        numerator, denominator = value.as_integer_ratio()
        numerators[denominator] += numerator
    total = sum(Fraction(numerator, denominator) for denominator, numerator in numerators.items())
    return total / len(values)


def _standard_error(values: list[float | Fraction]) -> float:
    # Power-of-two scaling keeps the variance representable on Python 3.9.
    _, exponent = math.frexp(max(map(abs, values)))
    if any(isinstance(value, Fraction) for value in values):
        # Subtract the offset before converting to floats so that small differences survive.
        center = Fraction(values[0])
        scale = Fraction(2) ** -exponent
        scaled = (float((Fraction(value) - center) * scale) for value in values)
    else:
        scaled = (math.ldexp(value, -exponent) for value in values)
    return math.ldexp(stdev(scaled) / math.sqrt(len(values)), exponent)


def analyze_continuous(
    path: Path, metric_column: Optional[str] = None, alpha: float = .05, *,
    assignments: Optional[Path] = None, treatment_share: float = .5,
    reconciliation_output: Optional[Path] = None, number_format: Optional[str] = None,
    columns: Optional[CsvColumns] = None,
) -> dict:
    """Return the absolute difference in means and two-sided Welch inference."""
    metric = "outcome" if metric_column is None else metric_column.strip().casefold()
    if columns is None:
        if not metric or metric in {"unit_id", "arm"}:
            raise ValueError("metric column must be distinct from unit_id and arm and cannot be blank")
    elif metric_column is not None:
        if columns.outcome_column is not None:
            raise ValueError("supply a single outcome column")
        columns = replace(columns, outcome_column=metric_column)
    if number_format not in {None, "decimal-point", "decimal-comma", "duration-hms"}:
        raise ValueError("number-format must be decimal-point, decimal-comma, or duration-hms")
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
    input_columns: dict[str, str] = {}
    labels = None
    if columns is not None:
        labels = _ArmLabels("control" if columns.control_label is None else columns.control_label)
    control, treatment, observed = _load_arms(
        path, metric, number_format=number_format, track_assignments=assignments is not None,
        duplicates=outcome_duplicates, options=columns, used_columns=input_columns, labels=labels,
    )
    input_fields = {}
    if columns is not None:
        metric = input_columns["outcome"].casefold()
        input_fields = {"input_columns": input_columns, "input_labels": labels.source}
    if number_format == "duration-hms":
        input_fields["metric_unit"] = "seconds"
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
                "decision": hold, **audit_fields, **input_fields,
            }
    return {**_welch_result(control, treatment, metric, alpha), **audit_fields, **input_fields}


def _welch_result(
    control: list[float | Fraction], treatment: list[float | Fraction], metric: str, alpha: float,
) -> dict:
    n_control, n_treatment = len(control), len(treatment)
    tail = alpha / 2
    if tail == 0:
        raise ValueError("alpha is too small for a two-sided Welch test. Use a larger alpha.")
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
    }
