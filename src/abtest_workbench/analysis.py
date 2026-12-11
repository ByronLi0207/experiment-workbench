"""Validate one-row-per-unit exports and compose an experiment analysis."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Iterable, Iterator, Optional, TextIO
from unicodedata import category, normalize

import numpy as np

from . import __version__
from .sequential import sequential_test
from .statistics import (
    InsufficientCupedSample,
    UnstableCupedAdjustment,
    _count_summary,
    cuped_effect,
    fixed_effect,
    plan_sample_size,
    segment_effects,
    srm_test,
)

OUTCOME_DISCLOSURE_MINIMUM = 5
MIN_PLANNED_TOTAL = 4
FIXED_HORIZON_UNAVAILABLE = "Fixed-horizon decision unavailable"
NO_PREREGISTERED_PLAN = "No pre-registered plan"
_GROUPED_COVARIATE = re.compile(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]*)?")
_INVALID_UTF8 = re.compile(r"[\udc80-\udcff]")
_BINARY_EXPORT_VALUES = {
    "0": 0, "false": 0, "no": 0, "fail": 0, "0%": 0,
    "1": 1, "true": 1, "yes": 1, "pass": 1, "100%": 1,
}


def input_columns_note(columns: dict[str, str]) -> str:
    if not any(columns.get(role, role).casefold() != role for role in ("unit_id", "arm", "outcome", "pair_order")):
        return ""
    selected = ", ".join(f"{role}={header!r}" for role, header in columns.items())
    return f"CSV columns used: {selected}."


@dataclass(frozen=True)
class RevenueGuardrail:
    metric_column: str
    loss_floor: float
    currency: str = "USD"

    def __post_init__(self) -> None:
        column = self.metric_column
        if not isinstance(column, str) or not column.strip() or column.strip().casefold() in {
            "unit_id", "arm", "outcome", "covariate", "segment", "pair_order",
        }:
            raise ValueError("metric_column must name a separate column with revenue per assigned user")
        floor = self.loss_floor
        if type(floor) not in (int, float) or not -sys.float_info.max <= floor <= 0:
            raise ValueError("loss_floor must be a finite number at or below 0 in the report currency")
        currency = self.currency.strip() if isinstance(self.currency, str) else ""
        if re.fullmatch(r"[A-Za-z]{3}", currency) is None:
            raise ValueError("currency must be a three-letter code such as USD or CAD")
        object.__setattr__(self, "currency", currency.upper())


@dataclass(frozen=True)
class ReportConfig:
    experiment: str
    metric: str
    baseline_rate: float
    absolute_lift: float
    treatment_share: float = 0.5
    target_power: float = 0.8
    alpha: float = 0.05
    srm_alpha: float = 0.01
    planned_total: Optional[int] = None
    pilot_share: Optional[float] = None
    min_segment_arm: int = 100
    segment_reference: Optional[str] = None
    design: str = "independent"
    batch_note: Optional[str] = None
    revenue_guardrail: Optional[RevenueGuardrail] = None

    def __post_init__(self) -> None:
        for field in ("experiment", "metric"):
            label = getattr(self, field)
            if not isinstance(label, str) or not label.strip() or len(label) > 100:
                raise ValueError(f"{field} must be a nonempty string of at most 100 characters")
        for field in ("baseline_rate", "treatment_share", "target_power", "alpha", "srm_alpha"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1:
                raise ValueError(f"{field} must be strictly between 0 and 1")
        lift = self.absolute_lift
        if isinstance(lift, bool) or not isinstance(lift, (int, float)) or not 0 < lift < 1 - self.baseline_rate:
            raise ValueError("absolute_lift must be positive and keep the alternative rate below 1")
        if self.pilot_share is not None:
            value = self.pilot_share
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1:
                raise ValueError("pilot_share must be strictly between 0 and 1")
        for field, minimum in (("planned_total", MIN_PLANNED_TOTAL), ("min_segment_arm", 2)):
            value = getattr(self, field)
            if field == "planned_total" and value is None:
                continue
            if type(value) is not int or value < minimum:
                raise ValueError(f"{field} must be an integer of at least {minimum}")
        if self.segment_reference is not None and (
            not isinstance(self.segment_reference, str) or not self.segment_reference.strip()
        ):
            raise ValueError("segment_reference must be a nonempty string")
        if self.design not in ("independent", "randomized_pairs"):
            raise ValueError("design must be 'independent' or 'randomized_pairs'")
        if self.batch_note is not None and (
            not isinstance(self.batch_note, str) or not self.batch_note.strip()
            or len(self.batch_note) > 240 or not self.batch_note.isprintable()
        ):
            raise ValueError("batch_note must be one nonempty line of at most 240 printable characters")
        if self.revenue_guardrail is not None and self.design != "independent":
            raise ValueError("revenue_guardrail requires the independent design")
        if self.design == "randomized_pairs":
            if self.treatment_share != 0.5:
                raise ValueError("randomized_pairs requires treatment_share = 0.5")
            unsupported = (
                ("planned_total", None), ("pilot_share", None), ("segment_reference", None),
                ("min_segment_arm", 100), ("srm_alpha", .01),
            )
            for name, default in unsupported:
                if getattr(self, name) != default:
                    raise ValueError(f"randomized_pairs does not support {name}")


@dataclass(frozen=True)
class ExperimentRows:
    unit_id: np.ndarray
    treatment: np.ndarray
    outcome: np.ndarray
    covariate: Optional[np.ndarray] = None
    segment: Optional[np.ndarray] = None
    pair_order: Optional[np.ndarray] = None
    pair_source_lines: Optional[np.ndarray] = None
    revenue: Optional[list[float | Fraction]] = None
    pair_order_column: str = "pair_order"


@dataclass(frozen=True)
class AssignmentRows:
    unit_id: np.ndarray
    treatment: np.ndarray


@dataclass(frozen=True)
class PairedRosterRows(AssignmentRows):
    pair_order: np.ndarray


def read_config(path: Path) -> ReportConfig:
    """Load an explicit analysis plan, rejecting unknown keys and duplicate names."""
    def unique_object(pairs: list) -> dict:
        fields: dict = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError(f"duplicate config key: {key}")
            fields[key] = value
        return fields

    help_message = "Run plan --config-output PATH and pass that file to analyze --config."
    try:
        values = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"{path.name} has invalid JSON at line {error.lineno}, column {error.colno}. {help_message}"
        ) from error
    if not isinstance(values, dict):
        raise ValueError("config must be a JSON object")
    if {"achieved_power", "baseline_rate", "total_sample"}.issubset(values):
        raise ValueError(f"{path.name} is a sample-size summary. {help_message}")
    guardrail = values.get("revenue_guardrail")
    if guardrail is not None:
        if not isinstance(guardrail, dict):
            raise ValueError(f"{path.name}: revenue_guardrail must be an object with metric_column and loss_floor")
        try:
            values["revenue_guardrail"] = RevenueGuardrail(**guardrail)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{path.name}: invalid revenue_guardrail: {error}") from error
    try:
        return ReportConfig(**values)
    except TypeError as error:
        raise ValueError(f"invalid report config: {error}") from error
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from error


def _csv_error(path: Path, line: int, column: str, message: str) -> ValueError:
    return ValueError(f"{path.name}: CSV line {line}, column {column}: {message}")


def _csv_records(
    path: Path, handle: TextIO, *, quote_hint: str, delimiter: str = ",",
) -> Iterator[tuple[int, list[str]]]:
    def checked_lines() -> Iterator[str]:
        # The decoder marks invalid bytes so we can locate them even in a quoted multiline record.
        for line, text in enumerate(handle, start=1):
            invalid = _INVALID_UTF8.search(text)
            if invalid is not None:
                raise _csv_error(path, line, str(invalid.start() + 1), "invalid UTF-8 byte. Save the CSV as UTF-8.")
            yield text

    reader = csv.reader(checked_lines(), delimiter=delimiter, strict=True, skipinitialspace=True)
    while True:
        line = reader.line_num + 1
        try:
            row = next(reader, None)
        except csv.Error as error:
            raise ValueError(f"{path.name}: CSV line {line}: {error}. {quote_hint}") from error
        if row is None:
            return
        if row and (len(row) > 1 or row[0].strip()):
            yield line, row


def _check_csv_width(path: Path, line: int, row: list[str], names: list[str], *, delimiter: str = ",") -> None:
    if len(row) < len(names):
        column = names[len(row)] or str(len(row) + 1)
        raise _csv_error(path, line, column, "missing field. Include a cell for every header.")
    if len(row) > len(names):
        separator = "commas" if delimiter == "," else repr(delimiter)
        raise _csv_error(
            path, line, str(len(names) + 1), f"unexpected field. Enclose values containing {separator} in quotes.",
        )


@dataclass(frozen=True)
class CsvColumns:
    """Optional overrides for a standalone outcome export."""

    unit_column: Optional[str] = None
    arm_column: Optional[str] = None
    outcome_column: Optional[str] = None
    control_label: Optional[str] = None


@dataclass(frozen=True)
class _CsvHeader:
    line: int
    columns: dict[str, str]


def _csv_header(path: Path, line: int, header: list[str], *, allow_blank: bool = True) -> _CsvHeader:
    columns = {}
    for index, original in enumerate(header, start=1):
        name = original.strip().casefold()
        if not name and not allow_blank:
            raise _csv_error(path, line, str(index), "name the column or remove it")
        if name in columns:
            raise _csv_error(path, line, name or str(index), "duplicate header. Give each column a unique name.")
        columns[name] = original.strip()
    return _CsvHeader(line, columns)


def _select_csv_columns(
    path: Path, header: _CsvHeader, options: CsvColumns, *, numeric_outcome: bool = False,
) -> dict[str, str]:
    roles = (
        ("unit_id", "--unit-column", options.unit_column, {"unitid", "userid"}),
        ("arm", "--arm-column", options.arm_column, {"arm", "variant"}),
        ("outcome", "--outcome-column", options.outcome_column,
         {"outcome"} if numeric_outcome else {"outcome", "converted", "conversion", "isconverted"}),
    )
    selected = {}
    missing = []
    columns = header.columns
    if len(columns) == 1 and ";" in next(iter(columns)):
        raise _csv_error(path, header.line, "1", "expected comma-separated headers. Save as a comma-delimited CSV.")
    for role, flag, override, aliases in roles:
        name = role if override is None else override.strip().casefold()
        if name and name in columns:
            selected[role] = columns[name]
            continue
        if override is not None:
            raise _csv_error(path, header.line, override, f"{flag} must name a header in the export")
        matches = [original for name, original in columns.items() if re.sub(r"[\s_-]+", "", name) in aliases]
        if len(matches) == 1:
            selected[role] = matches[0]
        elif matches:
            names = ", ".join(repr(match) for match in matches)
            raise ValueError(f"{path.name}: CSV line {header.line}: Ambiguous headers for {role} ({names}). Use {flag}.")
        elif numeric_outcome:
            advice = (
                "required metric header is missing. Use --metric-column or --outcome-column to select a numeric column."
                if role == "outcome" else f"required header is missing. Use {flag} or add the column to the export."
            )
            raise _csv_error(path, header.line, role, advice)
        else:
            missing.append(role)
    if missing:
        found = ", ".join(repr(name) for name in columns.values() if name) or "none"
        raise ValueError(
            f"{path.name}: CSV line {header.line}: Missing required headers ({', '.join(sorted(missing))}). "
            "Rename the corresponding columns or use --unit-column, --arm-column and --outcome-column. "
            f"Found headers: {found}."
        )
    mapped_roles = {}
    for role, flag, _, _ in roles:
        source = selected[role]
        if source in mapped_roles:
            other_role, other_flag = mapped_roles[source]
            raise _csv_error(
                path, header.line, source, f"selected for both {other_role} and {role}. "
                f"Choose separate headers with {other_flag} and {flag}.",
            )
        mapped_roles[source] = (role, flag)
    return selected


def _is_arm_label(text: str) -> bool:
    return bool(text) and all(char.isprintable() or category(char) == "Zs" for char in text)


@dataclass
class _ArmLabels:
    control: str
    treatment: Optional[str] = None
    source: dict[str, str] = field(default_factory=dict, init=False)
    explicit_labels: dict[str, str] = field(default_factory=dict, init=False)
    first_treatment_line: Optional[int] = field(default=None, init=False)

    def __post_init__(self) -> None:
        label = self.control.strip()
        if not _is_arm_label(label):
            flag = "--control-label" if self.treatment is None else "--assignment-control-label"
            raise ValueError(f"{flag} must be a nonempty label on one line")
        control = normalize("NFC", label)
        self.control = control.casefold()
        if self.treatment is not None:
            label = self.treatment.strip()
            if not _is_arm_label(label):
                raise ValueError("--assignment-treatment-label must be a nonempty label on one line")
            treatment = normalize("NFC", label)
            if treatment.casefold() == self.control:
                raise ValueError("Choose distinct --assignment-control-label and --assignment-treatment-label values")
            self.explicit_labels = {self.control: control, treatment.casefold(): treatment}

    def classify(self, label: str, path: Path, line: int, column: str) -> int:
        if not _is_arm_label(label):
            raise _csv_error(path, line, column, "restore a nonempty, single-line arm label from the source export")
        normalized = normalize("NFC", label)
        name = normalized.casefold()
        if self.explicit_labels and name not in self.explicit_labels:
            raise _csv_error(
                path, line, column, "expected --assignment-control-label or --assignment-treatment-label",
            )
        arm = "control" if name == self.control else "treatment"
        first = self.explicit_labels.get(name, self.source.get(arm, label))
        if first != label:
            first_normalized = normalize("NFC", first)
            if first_normalized.casefold() != name:
                raise _csv_error(
                    path, line, column,
                    "more than one non-control arm. Check --control-label and select a two-arm export.",
                )
            # Whole-label folding can erase a difference such as sharp S versus two letters.
            if first_normalized.lower() != normalized.lower() and (
                [char.casefold() for char in first_normalized] != [char.casefold() for char in normalized]
            ):
                advice = (
                    "Use the source spelling in the assignment label options."
                    if self.explicit_labels else "Give each arm a distinct label in the export."
                )
                raise _csv_error(
                    path, line, column, f"arm labels {first!r} and {label!r} have the same case-insensitive spelling. "
                    f"{advice}",
                )
        self.source.setdefault(arm, label)
        if arm == "treatment" and self.first_treatment_line is None:
            self.first_treatment_line = line
        return int(arm == "treatment")

    def check_control(self, path: Path, column: str) -> None:
        line = self.first_treatment_line
        if line is None or "control" in self.source:
            return
        if self.control == "control" and self.source["treatment"].casefold() == "treatment":
            return
        raise _csv_error(
            path, line, column,
            "no matching control label. Use --control-label to identify the control arm in the export.",
        )


def _input_csv(
    path: Path, required: set[str], *, excluded: Optional[str] = None,
    missing_header_help: str = "Rename the corresponding columns or add them to the export.",
    delimiter: str = ",", quote_hint: str = "Check quoted fields.",
) -> tuple[bytes, _CsvHeader, Iterator[tuple[int, dict[str, str]]]]:
    payload = path.read_bytes()
    source_text = payload.decode("utf-8-sig", errors="surrogateescape")
    has_nul = "\x00" in source_text
    # Older CSV readers reject NUL before we can name its column. The decoder never emits this surrogate.
    if has_nul:
        source_text = source_text.replace("\x00", "\udc00")
    source = _csv_records(path, io.StringIO(source_text, newline=""), quote_hint=quote_hint, delimiter=delimiter)
    if has_nul:
        source = ((line, [cell.replace("\udc00", "\x00") for cell in row]) for line, row in source)
    header_line, cells = next(source, (1, []))
    header = _csv_header(path, header_line, cells)
    names = list(header.columns)
    missing = required - header.columns.keys()
    if missing:
        missing_names = ", ".join(sorted(missing))
        found_names = ", ".join(repr(name) for name in header.columns.values() if name) or "none"
        raise ValueError(
            f"{path.name}: CSV line {header_line}: Missing required headers ({missing_names}). "
            f"{missing_header_help} Found headers: {found_names}."
        )
    if excluded is not None and excluded in header.columns:
        raise _csv_error(path, header_line, excluded, f"paired roster must exclude the {excluded} column")

    def rows() -> Iterator[tuple[int, dict[str, str]]]:
        for line, row in source:
            _check_csv_width(path, line, row, names, delimiter=delimiter)
            yield line, dict(zip(names, row))

    return payload, header, rows()


def _assignment_row(
    row: dict, path: Path, line: int, seen_ids: set[str],
    duplicates: Optional[dict[str, ValueError]] = None, *, columns: Optional[dict[str, str]] = None,
    labels: Optional[_ArmLabels] = None,
) -> tuple[str, int]:
    unit_column, arm_column = ("unit_id", "arm") if columns is None else (columns["unit_id"], columns["arm"])
    unit_id, arm = row[unit_column.casefold()].strip(), row[arm_column.casefold()].strip()
    if not unit_id:
        raise _csv_error(path, line, unit_column, "enter the randomized unit's ID")
    if "\x00" in unit_id:
        raise _csv_error(path, line, unit_column, "NUL byte in ID. Restore the ID from the source export.")
    if unit_id in seen_ids:
        error = _csv_error(path, line, unit_column, "duplicate unit_id. Keep one row per randomized unit.")
        if duplicates is None:
            raise error
        duplicates.setdefault(unit_id, error)
    if labels is not None:
        assigned = labels.classify(arm, path, line, arm_column)
    else:
        arm = arm.casefold()
        if arm not in ("control", "treatment"):
            raise _csv_error(path, line, arm_column, "enter control or treatment")
        assigned = int(arm == "treatment")
    seen_ids.add(unit_id)
    return unit_id, assigned


def load_assignment_csv(
    path: Path, *, duplicates: Optional[dict[str, ValueError]] = None,
    unit_column: Optional[str] = None, arm_column: Optional[str] = None,
    control_label: Optional[str] = None, treatment_label: Optional[str] = None,
) -> tuple[AssignmentRows, str]:
    """Return unique assigned units before outcome filtering and a source digest."""
    if (control_label is None) != (treatment_label is None):
        raise ValueError("Use --assignment-control-label and --assignment-treatment-label together")
    labels = None if control_label is None else _ArmLabels(control_label, treatment_label)
    columns = {"unit_id": "unit_id", "arm": "arm"}
    if unit_column is None and arm_column is None:
        payload, _, rows = _input_csv(path, set(columns.values()))
    else:
        for role, override, flag in (
            ("unit_id", unit_column, "--assignment-unit-column"),
            ("arm", arm_column, "--assignment-arm-column"),
        ):
            if override is not None:
                column = override.strip().casefold()
                if not column:
                    raise ValueError(f"{flag} must name a nonempty header in the assignment export")
                columns[role] = column
        if columns["unit_id"] == columns["arm"]:
            raise ValueError("Choose separate assignment headers with --assignment-unit-column and --assignment-arm-column")
        payload, header, rows = _input_csv(
            path, set(columns.values()),
            missing_header_help="Use --assignment-unit-column and --assignment-arm-column to select existing headers.",
        )
        columns = {role: header.columns[name] for role, name in columns.items()}
    seen_ids: set[str] = set()
    unit_ids, assignments = [], []
    for line, row in rows:
        unit_id, arm = _assignment_row(row, path, line, seen_ids, duplicates, columns=columns, labels=labels)
        unit_ids.append(unit_id)
        assignments.append(arm)
    if not unit_ids:
        raise ValueError("assignment ledger must include at least one randomized unit")
    return AssignmentRows(np.asarray(unit_ids, dtype=str), np.asarray(assignments, dtype=np.int8)), hashlib.sha256(payload).hexdigest()


def _pair_order(value: str, path: Path, line: int, column: str = "pair_order") -> int:
    try:
        if "_" in value:
            raise ValueError
        order = int(value)
    except ValueError as error:
        raise _csv_error(path, line, column, "enter a positive integer") from error
    if not 1 <= order <= np.iinfo(np.int64).max:
        raise _csv_error(path, line, column, "enter a positive integer that fits in a signed 64-bit value")
    return order


def load_paired_roster_csv(
    path: Path, *, duplicates: Optional[dict[str, ValueError]] = None,
    unit_column: Optional[str] = None, arm_column: Optional[str] = None, order_column: Optional[str] = None,
) -> tuple[PairedRosterRows, str]:
    """Read the predeclared unit ID, arm and order fields without any outcomes."""
    fields = {}
    for role, flag, override in (
        ("unit_id", "--pair-roster-unit-column", unit_column),
        ("arm", "--pair-roster-arm-column", arm_column),
        ("pair_order", "--pair-roster-order-column", order_column),
    ):
        name = role if override is None else override.strip().casefold()
        if not name:
            raise ValueError(f"{flag} must name a nonempty header in the pair roster")
        fields[role] = name
    if len(set(fields.values())) != len(fields):
        raise ValueError("Choose separate unit, arm and order headers in the pair roster")
    payload, header, rows = _input_csv(
        path, set(fields.values()), excluded="outcome",
        missing_header_help="Use --pair-roster-unit-column, --pair-roster-arm-column and "
        "--pair-roster-order-column to select existing headers.",
    )
    columns = {role: header.columns[name] for role, name in fields.items()}
    seen_ids: set[str] = set()
    unit_ids, treatments, pair_orders = [], [], []
    for line, row in rows:
        unit_id, treatment = _assignment_row(row, path, line, seen_ids, duplicates, columns=columns)
        unit_ids.append(unit_id)
        treatments.append(treatment)
        pair_orders.append(_pair_order(row[fields["pair_order"]], path, line, columns["pair_order"]))
    if not unit_ids:
        raise ValueError("paired roster must include at least one pair")
    roster = PairedRosterRows(
        np.asarray(unit_ids, dtype=str), np.asarray(treatments, dtype=np.int8),
        np.asarray(pair_orders, dtype=np.int64),
    )
    return roster, hashlib.sha256(payload).hexdigest()


def _covariate_value(text: str, path: Path, line: int) -> float:
    text = text.strip()
    if "," in text and _GROUPED_COVARIATE.fullmatch(text):
        text = text.replace(",", "")
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise _csv_error(
            path, line, "covariate",
            'enter a finite number using "." for decimals. Quote any thousands separators, as in "1,250.00".',
        )
    return value


def load_experiment_csv(
    path: Path, *, duplicates: Optional[dict[str, ValueError]] = None, revenue_column: Optional[str] = None,
    columns: Optional[CsvColumns] = None, used_columns: Optional[dict[str, str]] = None,
    used_labels: Optional[dict[str, str]] = None, allow_pair_order: bool = True,
    pair_order_column: Optional[str] = None,
) -> tuple[ExperimentRows, str]:
    """Return a normalized export and its SHA-256 digest without disclosing unit data."""
    roles = ("unit_id", "arm", "outcome")
    required = set(roles) if columns is None else set()
    if revenue_column is not None:
        from .continuous import _metric_value

        revenue_column = revenue_column.strip().casefold()
        required.add(revenue_column)
    payload, header, rows = _input_csv(path, required)
    selected = None if columns is None else _select_csv_columns(path, header, columns)
    labels = None
    if columns is not None:
        labels = _ArmLabels("control" if columns.control_label is None else columns.control_label)
    outcome_column = "outcome" if selected is None else selected["outcome"]
    outcome_key = outcome_column.casefold()
    fields = header.columns.keys()
    if selected is not None:
        selected_keys = {name.casefold() for name in selected.values()}
        if revenue_column in selected_keys:
            raise _csv_error(path, header.line, revenue_column, "map the revenue guardrail to a separate column")
        fields = fields - selected_keys
    pair_key = "pair_order" if "pair_order" in fields else None
    pair_name = "pair_order"
    if pair_order_column is not None:
        pair_key = pair_order_column.strip().casefold()
        if not pair_key or pair_key not in header.columns:
            raise _csv_error(path, header.line, pair_order_column, "--pair-order-column must name a header in the export")
        pair_name = header.columns[pair_key]
        if pair_key not in fields or pair_key == revenue_column:
            raise _csv_error(path, header.line, pair_name, "map the pair order to a separate column")
        fields = fields - {pair_key}
    if not allow_pair_order and pair_key is not None:
        raise _csv_error(
            path, header.line, header.columns[pair_key],
            "supply --config with a randomized_pairs plan for paired data. Remove this column for independent data.",
        )
    if used_columns is not None:
        used_columns.update(selected if selected is not None else {role: header.columns[role] for role in roles})
        used_columns.update({
            role: header.columns[role] for role in ("covariate", "segment") if role in fields
        })
        if pair_key is not None:
            used_columns["pair_order"] = header.columns[pair_key]
        if revenue_column is not None:
            used_columns["revenue_guardrail"] = header.columns[revenue_column]
    unit_ids: list[str] = []
    seen_ids: set[str] = set()
    assignments: list[int] = []
    outcomes: list[int] = []
    covariates: list[float] = []
    segments: list[str] = []
    pair_orders: list[int] = []
    pair_source_lines: list[int] = []
    revenue: list[float | Fraction] = []
    for line, row in rows:
        unit_id, arm = _assignment_row(row, path, line, seen_ids, duplicates, columns=selected, labels=labels)
        outcome = row[outcome_key].strip().casefold()
        if columns is None:
            if outcome not in ("0", "1"):
                raise _csv_error(path, line, outcome_column, "enter 0 or 1")
            converted = int(outcome)
        else:
            try:
                converted = _BINARY_EXPORT_VALUES[outcome]
            except KeyError:
                raise _csv_error(
                    path, line, outcome_column, "enter 0 or 1, TRUE/FALSE, yes/no, pass/fail, or 0%/100%",
                ) from None
        unit_ids.append(unit_id)
        assignments.append(arm)
        outcomes.append(converted)
        if revenue_column is not None:
            revenue.append(_metric_value(
                row[revenue_column].strip(), path, line, revenue_column, None,
                suggest_number_format=False, allow_percentage=False,
            ))
        if "covariate" in fields:
            covariates.append(_covariate_value(row["covariate"], path, line))
        if "segment" in fields:
            segment = row["segment"].strip()
            if not segment or len(segment) > 100:
                raise _csv_error(path, line, "segment", "enter a category of 1 to 100 characters")
            segments.append(segment)
        if pair_key is not None:
            pair_orders.append(_pair_order(row[pair_key], path, line, pair_name))
            pair_source_lines.append(line)
    if labels is not None:
        labels.check_control(path, selected["arm"])
        if used_labels is not None:
            used_labels.update(labels.source)
    return (
        ExperimentRows(
            np.asarray(unit_ids, dtype=str),
            np.asarray(assignments, dtype=np.int8),
            np.asarray(outcomes, dtype=np.int8),
            np.asarray(covariates) if "covariate" in fields else None,
            np.asarray(segments, dtype=str) if "segment" in fields else None,
            np.asarray(pair_orders, dtype=np.int64) if pair_key is not None else None,
            np.asarray(pair_source_lines, dtype=np.int64) if pair_key is not None else None,
            revenue=revenue if revenue_column is not None else None,
            pair_order_column=pair_name,
        ),
        hashlib.sha256(payload).hexdigest(),
    )


def _paired_indices(
    treatment: np.ndarray, pair_order: Optional[np.ndarray], source_lines: Optional[np.ndarray] = None,
    *, column: str = "pair_order",
) -> tuple[np.ndarray, np.ndarray]:
    if pair_order is None:
        raise ValueError("randomized_pairs requires the CSV pair_order column")
    if treatment.ndim != 1 or treatment.shape != pair_order.shape or not np.isin(treatment, (0, 1)).all():
        raise ValueError("paired data needs one assignment and a pair order per unit")
    control_index = np.flatnonzero(treatment == 0)
    treatment_index = np.flatnonzero(treatment == 1)
    # Keep equal orders in input order so a duplicate points to the later row.
    control_index = control_index[np.argsort(pair_order[control_index], kind="stable")]
    treatment_index = treatment_index[np.argsort(pair_order[treatment_index], kind="stable")]

    def location(index: int) -> str:
        return f"CSV line {source_lines[index]}, column {column!r}" if source_lines is not None else column

    for arm, indices in (("control", control_index), ("treatment", treatment_index)):
        orders = pair_order[indices]
        mismatches = np.flatnonzero(orders != np.arange(1, len(orders) + 1))
        if not len(mismatches):
            continue
        position = mismatches[0]
        current = orders[position]
        prefix = location(indices[position])
        if position and orders[position - 1] == current:
            raise ValueError(
                f"{prefix}: duplicate {arm} outcome for pair_order {current}. Keep one outcome per arm per pair."
            )
        raise ValueError(
            f"{prefix}: missing {arm} outcome for pair_order {position + 1} before pair_order {current}. "
            "Restore the missing outcome or export only the consecutive completed pairs from pair_order 1."
        )
    if len(control_index) != len(treatment_index):
        if len(control_index) > len(treatment_index):
            index, missing = control_index[len(treatment_index)], "treatment"
        else:
            index, missing = treatment_index[len(control_index)], "control"
        raise ValueError(
            f"{location(index)}: pair_order {pair_order[index]} has no {missing} outcome. "
            "Include both outcomes or export only the preceding completed pairs."
        )
    return control_index, treatment_index


@dataclass(frozen=True)
class _AssignmentComparison:
    assigned: dict[str, int]
    observed: dict[str, int]
    missing: set[str]
    unexpected: set[str]
    arm_mismatches: set[str]
    order_mismatches: set[str]

    def counts(self) -> dict:
        missing_treatment = sum(int(self.assigned[unit]) for unit in self.missing)
        return {
            "missing_outcomes": len(self.missing),
            "missing_control": len(self.missing) - missing_treatment,
            "missing_treatment": missing_treatment,
            "unexpected_outcomes": len(self.unexpected),
            "arm_mismatches": len(self.arm_mismatches),
        }


def _compare_assignments(
    rows: ExperimentRows | AssignmentRows, assignments: AssignmentRows,
) -> _AssignmentComparison:
    assigned = dict(zip(assignments.unit_id, assignments.treatment))
    observed = dict(zip(rows.unit_id, rows.treatment))
    matched = assigned.keys() & observed.keys()
    required = assigned.keys()
    order_mismatches = set()
    if isinstance(assignments, PairedRosterRows) and isinstance(rows, ExperimentRows) and rows.pair_order is not None:
        through = max(rows.pair_order, default=0)
        required = {unit for unit, order in zip(assignments.unit_id, assignments.pair_order) if order <= through}
        assigned_orders = dict(zip(assignments.unit_id, assignments.pair_order))
        observed_orders = dict(zip(rows.unit_id, rows.pair_order))
        order_mismatches = {unit for unit in matched if assigned_orders[unit] != observed_orders[unit]}
    return _AssignmentComparison(
        assigned, observed, required - observed.keys(), observed.keys() - assigned.keys(),
        {unit for unit in matched if assigned[unit] != observed[unit]}, order_mismatches,
    )


def _duplicate_arms(
    rows: ExperimentRows | AssignmentRows, duplicates: dict[str, ValueError],
) -> dict[str, set[int]]:
    arms: dict[str, set[int]] = {unit: set() for unit in duplicates}
    if arms:
        for unit, arm in zip(rows.unit_id, rows.treatment):
            if unit in arms:
                arms[unit].add(arm)
    return arms


_RECONCILIATION_COLUMNS = ("unit_id", "issue", "assigned_arm", "observed_arm")


def _reconciliation_rows(
    rows: ExperimentRows | AssignmentRows, assignments: AssignmentRows,
    *, outcome_duplicates: dict[str, ValueError] | None = None,
    assignment_duplicates: dict[str, ValueError] | None = None,
) -> Iterator[tuple[str, str, str, str]]:
    comparison = _compare_assignments(rows, assignments)
    assigned_duplicates = _duplicate_arms(assignments, assignment_duplicates or {})
    observed_duplicates = _duplicate_arms(rows, outcome_duplicates or {})
    duplicates = assigned_duplicates.keys() | observed_duplicates.keys()
    missing, unexpected = comparison.missing, comparison.unexpected
    arm_mismatches = comparison.arm_mismatches - duplicates
    order_mismatches = comparison.order_mismatches - duplicates
    problem_ids = missing | unexpected | arm_mismatches | order_mismatches | duplicates
    issue_groups = (
        ("missing_outcome", missing), ("unexpected_outcome", unexpected),
        ("arm_mismatch", arm_mismatches), ("pair_order_mismatch", order_mismatches),
        ("duplicate_assignment", assigned_duplicates), ("duplicate_outcome", observed_duplicates),
    )

    def arm_names(values: set[int]) -> str:
        return "|".join(("control", "treatment")[arm] for arm in sorted(values))

    for unit in sorted(problem_ids):
        assigned_arm, observed_arm = comparison.assigned.get(unit), comparison.observed.get(unit)
        assigned = assigned_duplicates.get(unit, set() if assigned_arm is None else {assigned_arm})
        observed = observed_duplicates.get(unit, set() if observed_arm is None else {observed_arm})
        issues = [issue for issue, affected in issue_groups if unit in affected]
        if unit in duplicates and assigned and observed and assigned.isdisjoint(observed):
            issues.append("arm_mismatch")
        yield unit, "|".join(issues), arm_names(assigned), arm_names(observed)


def _existing_reconciliation(path: Path) -> ValueError:
    return ValueError(f"{path} already exists. Choose a new path for --reconciliation-output.")


def _write_reconciliation_csv(
    path: Path, columns: Iterable[str], rows: Iterable[Iterable[str]], *, encoding: str = "utf-8",
) -> None:
    def private_file(name: str, flags: int) -> int:
        return os.open(name, flags, 0o600)

    try:
        handle = open(path, "x", encoding=encoding, newline="", opener=private_file)
    except FileExistsError as error:
        raise _existing_reconciliation(path) from error
    try:
        with handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(rows)
    except (OSError, csv.Error):
        path.unlink(missing_ok=True)
        raise


def write_reconciliation(
    path: Path, rows: ExperimentRows | AssignmentRows, assignments: AssignmentRows,
    *, outcome_duplicates: dict[str, ValueError], assignment_duplicates: dict[str, ValueError],
) -> bool:
    """Write any per-unit differences to a new private file, then report any duplicate input error."""
    if os.path.lexists(path):
        raise _existing_reconciliation(path)
    differences = list(_reconciliation_rows(
        rows, assignments, outcome_duplicates=outcome_duplicates, assignment_duplicates=assignment_duplicates,
    ))
    if not differences:
        return False
    _write_reconciliation_csv(path, _RECONCILIATION_COLUMNS, differences)
    errors = outcome_duplicates or assignment_duplicates
    if errors:
        error = next(iter(errors.values()))
        raise ValueError(f"{error} Reconciliation differences saved to {path}.") from error
    return True


def _paired_roster_audit(rows: ExperimentRows, roster: Optional[PairedRosterRows], n_pairs: int, audit: dict) -> dict:
    audit.update(roster_pairs=None, reconciled_pairs=None, pending_pairs=None, order_mismatches=None)
    if roster is None:
        return audit
    audit.update(scope="paired_roster", assigned_total=len(roster.unit_id), status="invalid")
    if (
        not len(roster.unit_id) or len(roster.unit_id) != len(roster.treatment)
        or len(set(roster.unit_id)) != len(roster.unit_id)
    ):
        return audit
    try:
        c_index, _ = _paired_indices(roster.treatment, roster.pair_order)
    except ValueError:
        return audit
    comparison = _compare_assignments(rows, roster)
    complete = len(comparison.observed) == 2 * n_pairs and not (
        comparison.missing or comparison.unexpected or comparison.arm_mismatches or comparison.order_mismatches
    )
    audit.update(
        status="complete" if complete else "inconsistent",
        roster_pairs=len(c_index),
        reconciled_pairs=n_pairs if complete else None,
        pending_pairs=len(c_index) - n_pairs if complete else None,
        order_mismatches=len(comparison.order_mismatches),
        **comparison.counts(),
    )
    return audit


def _pilot_mask(unit_ids: np.ndarray, share: float) -> np.ndarray:
    # An outcome-independent ranking gives an exact pilot size and survives row reordering.
    order = sorted(
        range(len(unit_ids)),
        key=lambda index: hashlib.sha256(str(unit_ids[index]).encode("utf-8")).digest(),
    )
    pilot = np.zeros(len(unit_ids), dtype=bool)
    pilot[order[: math.floor(len(unit_ids) * share)]] = True
    return pilot


def _assignment_diagnostics(
    rows: ExperimentRows | AssignmentRows, assignments: Optional[AssignmentRows],
    *, treatment_share: Optional[float], srm_alpha: float = .01, archival: bool = False, paired: bool = False,
) -> tuple[dict, dict]:
    scope = "archival_contrast" if archival else "outcome_export"
    audit = {
        "scope": scope,
        "status": "unverified",
        "assigned_total": None,
        "missing_outcomes": None,
        "missing_control": None,
        "missing_treatment": None,
        "unexpected_outcomes": None,
        "arm_mismatches": None,
    }
    assignment = rows.treatment
    if paired:
        audit["scope"] = "paired_prefix"
        return audit, {
            "scope": "paired_prefix", "applicable": False, "flagged": False,
            "n_control": int((assignment == 0).sum()), "n_treatment": int((assignment == 1).sum()),
            "expected_control": None, "expected_treatment": None, "p_value": None,
        }
    if assignments is not None:
        scope = "assignment_ledger"
        assignment = assignments.treatment
        comparison = _compare_assignments(rows, assignments)
        if len(comparison.assigned) != len(assignments.unit_id) or len(assignment) != len(assignments.unit_id):
            raise ValueError("assignments must contain one arm for each unique unit ID")
        status = "complete"
        if comparison.missing:
            status = "incomplete"
        if comparison.unexpected or comparison.arm_mismatches:
            status = "inconsistent"
        audit = {
            "scope": scope,
            "status": status,
            "assigned_total": len(comparison.assigned),
            **comparison.counts(),
        }
    if assignment.size and treatment_share is not None:
        srm = srm_test(assignment, treatment_share=treatment_share, alpha=srm_alpha)
        return audit, {**srm, "applicable": True, "scope": scope}
    return audit, {
        "scope": scope, "applicable": False, "flagged": False,
        "n_control": int((assignment == 0).sum()), "n_treatment": int((assignment == 1).sum()),
        "expected_control": None, "expected_treatment": None, "p_value": None,
    }


def _descriptive_primary(rows: ExperimentRows, alpha: float) -> dict:
    control, treatment = rows.outcome[rows.treatment == 0], rows.outcome[rows.treatment == 1]
    summary = _count_summary(control, treatment)
    effect = None
    if control.size and treatment.size:
        effect = summary["treatment_rate"] - summary["control_rate"]
    return {
        **summary,
        "effect": effect, "alpha": alpha, "standard_error": None, "ci_lower": None,
        "ci_upper": None, "p_value": None, "inference_status": "descriptive_only",
    }


def _outcome_cells(summary: dict) -> tuple[int, int, int, int]:
    control, treatment = summary["successes_control"], summary["successes_treatment"]
    return control, summary["n_control"] - control, treatment, summary["n_treatment"] - treatment


def _mask_outcomes(summary: dict) -> None:
    for key in (
        "successes_control", "successes_treatment", "control_rate", "treatment_rate",
        "control_score", "treatment_score", "effect", "standard_error", "ci_lower", "ci_upper",
        "p_value", "degrees_of_freedom",
    ):
        if key in summary:
            summary[key] = None


def _release_primary(primary: dict, internal_pairs: bool) -> None:
    primary["outcomes_suppressed"] = False
    if internal_pairs:
        return
    cells = _outcome_cells(primary)
    populated_cells = []
    for index, arm in enumerate(("control", "treatment")):
        if primary[f"n_{arm}"]:
            populated_cells.extend(cells[2 * index : 2 * index + 2])
        else:
            primary[f"successes_{arm}"] = None
    if populated_cells and min(populated_cells) < OUTCOME_DISCLOSURE_MINIMUM:
        _mask_outcomes(primary)
        primary["outcomes_suppressed"] = True


def _assignment_hold(srm: dict, audit: dict) -> Optional[dict]:
    if audit["status"] == "inconsistent":
        return {
            "status": "Hold for assignment reconciliation",
            "detail": "Resolve outcome records with unexpected unit IDs or inconsistent arms before estimating effects.",
            "tone": "hold",
        }
    if srm["applicable"] and srm["flagged"]:
        return {
            "status": "Hold for assignment audit",
            "detail": "The allocation check flagged a mismatch. Reconcile eligibility, assignment and logging before using effects.",
            "tone": "hold",
        }
    if audit["status"] == "incomplete":
        return {
            "status": "Hold for incomplete outcomes",
            "detail": "Reconcile randomized units without an observed outcome before using effects.",
            "tone": "hold",
        }
    return None


def _independent_hold(
    config: Optional[ReportConfig], primary: dict, srm: dict, audit: dict, archival: bool,
) -> Optional[dict]:
    assignment_hold = _assignment_hold(srm, audit)
    if assignment_hold is not None:
        return assignment_hold
    if primary["effect"] is None:
        return {
            "status": "Hold for missing outcome arm",
            "detail": "The export needs matured outcomes in both arms to estimate lift.",
            "tone": "hold",
        }
    observed_total = primary["n_control"] + primary["n_treatment"]
    if config is not None and not archival and config.planned_total != observed_total:
        planned_total = config.planned_total
        detail = "Interpret fixed-sample inference at the predeclared total. The export and plan must agree."
        if planned_total is not None:
            detail = (
                f"The CSV contains {observed_total:,} outcomes, and the plan calls for {planned_total:,}. "
                "Check that the export contains one mature outcome per unit in the planned cohort."
            )
        return {
            "status": FIXED_HORIZON_UNAVAILABLE,
            "detail": detail,
            "tone": "hold",
        }
    if primary["sparse"]:
        return {
            "status": "Hold for sparse outcomes",
            "detail": "The normal-approximation test has sparse observed cells. Review a suitable exact analysis.",
            "tone": "hold",
        }
    return None


def _independent_decision(config: ReportConfig, primary: dict, archival: bool) -> dict:
    if archival:
        detail = (
            "The archive supports a fixed-sample comparison. Without an assignment timeline, it cannot show when the test could have stopped."
        )
        if primary["p_value"] <= config.alpha:
            direction = "higher" if primary["effect"] > 0 else "lower"
            detail = f"The observed treatment rate was {direction}. {detail}"
        return {"status": "Retrospective evidence", "detail": detail, "tone": "neutral"}
    if primary["p_value"] <= config.alpha:
        direction = "higher" if primary["effect"] > 0 else "lower"
        return {
            "status": f"Evidence of a {direction} rate",
            "detail": "The planned fixed-horizon test crossed its threshold. Review lift, guardrails and rollout costs.",
            "tone": "signal",
        }
    return {
        "status": "Inconclusive at the planned horizon",
        "detail": "The primary test did not detect a difference at the configured threshold. Review the interval before acting.",
        "tone": "neutral",
    }


def _revenue_readout(rows: ExperimentRows, config: ReportConfig, primary: dict, decision: dict) -> tuple[dict, dict]:
    from .continuous import _welch_result

    guardrail = config.revenue_guardrail
    metric = guardrail.metric_column.strip()
    revenue = {
        "metric_column": metric,
        "unit": f"{guardrail.currency} per assigned user",
        "loss_floor": guardrail.loss_floor,
        "interval_method": "Welch",
        "status": "Unavailable",
        "detail": "The revenue interval is withheld because primary inference is unavailable.",
        **dict.fromkeys(("control_mean", "treatment_mean", "effect", "ci_lower", "ci_upper", "p_value")),
    }
    if primary["ci_lower"] is None:
        return revenue, decision

    control, treatment = [], []
    for arm, value in zip(rows.treatment, rows.revenue):
        (treatment if arm else control).append(value)
    try:
        revenue.update(_welch_result(control, treatment, metric, config.alpha))
    except ValueError as error:
        revenue["detail"] = str(error).rstrip(".") + "."
    else:
        passed = revenue["ci_lower"] > guardrail.loss_floor
        revenue["status"] = "Pass" if passed else "Hold"
        revenue["detail"] = (
            "The revenue interval lower bound is above the loss floor." if passed
            else "The revenue interval lower bound did not clear the loss floor."
        )

    primary_passed = primary["ci_lower"] > 0
    if primary_passed and revenue["status"] == "Pass":
        return revenue, {
            "status": "Rollout criteria met",
            "detail": "The primary interval lower bound is above zero and the revenue guardrail passed.",
            "tone": "signal",
        }
    reasons = []
    if not primary_passed:
        reasons.append(f"The lower bound for {config.metric} did not clear zero.")
    if revenue["status"] != "Pass":
        reasons.append(revenue["detail"])
    return revenue, {"status": "Hold rollout", "detail": " ".join(reasons), "tone": "hold"}


def _paired_decision(sequence: Optional[dict], audit: dict) -> dict:
    if sequence is None:
        details = {
            "unverified": "Supply the predeclared pair roster to reconcile IDs, assignments and order before interpreting sequential evidence.",
            "invalid": "The roster needs consecutive pair orders with exactly one control and one treatment per pair.",
            "inconsistent": "The outcome export does not match the completed prefix of the roster. Reconcile IDs, arms and order.",
            "complete": "The roster has been validated. No completed pair has a mature outcome for both units.",
        }
        return {
            "status": "Paired monitoring decision unavailable",
            "detail": details[audit["status"]],
            "tone": "hold",
        }
    if sequence["outcomes_suppressed"]:
        return {
            "status": "Paired evidence withheld",
            "detail": "The shareable results withhold the monitoring decision and linked statistics because a paired outcome cell is small.",
            "tone": "hold",
        }
    crossing = sequence["first_crossing"]
    if sequence["crossed"]:
        detail = "Evidence against the sharp no-effect null crossed the configured sequential threshold."
        if crossing is not None:
            detail = f"Evidence against the sharp no-effect null first crossed the threshold at {crossing:,} completed pairs."
        return {
            "status": "Sequential threshold crossed",
            "detail": detail,
            "tone": "signal",
        }
    return {
        "status": "Sequential threshold pending",
        "detail": "Follow the predeclared monitoring rule and review operational guardrails.",
        "tone": "neutral",
    }


def _paired_summary(control: np.ndarray, treatment: np.ndarray, alpha: float, internal_trace: bool) -> dict:
    paired_counts = np.bincount(2 * control + treatment, minlength=4)
    if not internal_trace and paired_counts.min() < OUTCOME_DISCLOSURE_MINIMUM:
        threshold = 1 / alpha
        if not math.isfinite(threshold):
            raise ValueError("alpha is too small to represent the sequential threshold")
        return {
            "alpha": alpha, "threshold": threshold, "n_pairs": len(control),
            "looks": [], "first_crossing": None, "crossed": None,
            "trace_included": False, "final": None, "outcomes_suppressed": True,
        }
    return {**sequential_test(control, treatment, alpha, include_trace=internal_trace), "outcomes_suppressed": False}


def _cuped_result(rows: ExperimentRows, config: Optional[ReportConfig], held: bool) -> tuple[Optional[dict], dict]:
    if config is None or config.pilot_share is None:
        return None, {"status": "not_requested", "detail": "CUPED was omitted from this analysis plan."}
    if held:
        return None, {"status": "withheld", "detail": "CUPED inference is withheld during an analysis hold."}
    if rows.covariate is None:
        return None, {"status": "unavailable", "detail": "CUPED requires a pre-assignment covariate column."}
    pilot = _pilot_mask(rows.unit_id, config.pilot_share)
    try:
        cuped = cuped_effect(rows.outcome, rows.treatment, rows.covariate, pilot, alpha=config.alpha)
    except (InsufficientCupedSample, UnstableCupedAdjustment) as error:
        return None, {"status": "unavailable", "detail": str(error)}
    pilot_counts = _count_summary(rows.outcome[pilot & (rows.treatment == 0)], rows.outcome[pilot & (rows.treatment == 1)])
    sparse_holdout = cuped["holdout_status"] == "sparse_holdout"
    sparse_pilot = min(_outcome_cells(pilot_counts)) < OUTCOME_DISCLOSURE_MINIMUM
    cuped["outcomes_suppressed"] = sparse_holdout or sparse_pilot
    if cuped["outcomes_suppressed"]:
        for estimate in (cuped["raw"], cuped["adjusted"]):
            _mask_outcomes(estimate)
        for key in ("raw_variance", "adjusted_variance", "variance_reduction", "theta"):
            cuped[key] = None
    if sparse_holdout:
        return cuped, {
            "status": "descriptive_only",
            "detail": "The evaluation cohort has a sparse arm-by-outcome cell. Nominal CUPED tests and intervals are unavailable. Shareable results also withhold linked outcome statistics.",
        }
    if sparse_pilot:
        return cuped, {
            "status": "withheld",
            "detail": "Shareable results withhold linked CUPED statistics so a small pilot outcome cell cannot be recovered from full-cohort and evaluation results.",
        }
    detail = "The pilot-fitted adjustment uses a disjoint evaluation cohort."
    if cuped["holdout_status"] == "zero_adjusted_variance":
        return cuped, {
            "status": "descriptive_only",
            "detail": "The adjusted scores have zero within-arm variance. The adjusted point estimate is available without a test or interval.",
        }
    return cuped, {"status": "available", "detail": detail}


def _segment_result(rows: ExperimentRows, config: ReportConfig) -> dict:
    summary = segment_effects(
        rows.outcome, rows.treatment, rows.segment, alpha=config.alpha,
        min_per_arm=config.min_segment_arm, reference=config.segment_reference,
    )

    suppressed, eligible = [], []
    for row in summary["effects"]:
        group = suppressed if min(_outcome_cells(row)) < OUTCOME_DISCLOSURE_MINIMUM else eligible
        group.append(row)
    withheld_totals = [sum(cell) for cell in zip(*(_outcome_cells(row) for row in suppressed))]
    if suppressed and eligible and (len(suppressed) == 1 or min(withheld_totals) < OUTCOME_DISCLOSURE_MINIMUM):
        # Keep a withheld cell from being recoverable by subtracting published
        # groups from the primary totals. Choose the complement by group size.
        suppressed.append(min(eligible, key=lambda row: (row["n_control"] + row["n_treatment"], row["segment"])))
    hidden_labels = {row["segment"] for row in suppressed}
    reference = summary["reference"]
    visible_interactions = [
        row for row in summary["interactions"]
        if row["segment"] not in hidden_labels and reference not in hidden_labels
    ]
    return {
        **summary,
        "reference": None if reference in hidden_labels else reference,
        "reference_status": "suppressed" if reference in hidden_labels else summary["reference_status"],
        "effects": [row for row in summary["effects"] if row["segment"] not in hidden_labels],
        "interactions": visible_interactions,
        "suppressed_count": len(suppressed),
        "interaction_suppressed": len(visible_interactions) != len(summary["interactions"]),
    }


def analyze(
    rows: ExperimentRows,
    config: Optional[ReportConfig],
    *,
    provenance: dict,
    control_label: str = "Control",
    treatment_label: str = "Treatment",
    archival: bool = False,
    assignments: Optional[AssignmentRows] = None,
    paired_roster: Optional[PairedRosterRows] = None,
    include_pair_trace: bool = False,
) -> dict:
    """Apply the planned design, or report exploratory evidence when no plan is supplied."""
    alpha = 0.05 if config is None else config.alpha
    has_guardrail = config is not None and config.revenue_guardrail is not None
    if has_guardrail:
        if assignments is None or archival:
            raise ValueError("revenue_guardrail requires --assignments for a current independent experiment")
        if rows.revenue is None or len(rows.revenue) != len(rows.outcome):
            raise ValueError("revenue_guardrail requires one revenue value in each outcome row")
    paired = config is not None and config.design == "randomized_pairs"
    if paired:
        if archival:
            raise ValueError("randomized_pairs requires prospectively ordered live pairs")
        if assignments is not None:
            raise ValueError("randomized_pairs does not support an independent assignments ledger")
        if rows.segment is not None or rows.covariate is not None:
            raise ValueError("randomized_pairs does not support segment or covariate columns")
    elif rows.pair_order is not None:
        raise ValueError("pair_order requires the randomized_pairs design")
    elif paired_roster is not None or include_pair_trace:
        raise ValueError("paired_roster and include_pair_trace require the randomized_pairs design")
    elif config is not None and config.segment_reference is not None and rows.segment is None:
        raise ValueError("segment_reference requires a segment column")

    assignment_audit, srm = _assignment_diagnostics(
        rows, assignments, treatment_share=None if config is None else config.treatment_share,
        srm_alpha=.01 if config is None else config.srm_alpha, archival=archival, paired=paired,
    )
    primary = _descriptive_primary(rows, alpha)
    sequence, segments = None, None
    if paired:
        c_index, t_index = _paired_indices(
            rows.treatment, rows.pair_order, rows.pair_source_lines, column=rows.pair_order_column,
        )
        assignment_audit = _paired_roster_audit(rows, paired_roster, len(c_index), assignment_audit)
        srm["scope"] = assignment_audit["scope"]
        if assignment_audit["status"] == "complete" and len(c_index):
            sequence = _paired_summary(rows.outcome[c_index], rows.outcome[t_index], alpha, include_pair_trace)
        if assignment_audit["status"] == "inconsistent":
            primary["effect"] = None
        decision = _paired_decision(sequence, assignment_audit)
    else:
        decision = _independent_hold(config, primary, srm, assignment_audit, archival)
        if decision is None:
            primary = fixed_effect(rows.outcome, rows.treatment, alpha=alpha)
            if config is None:
                primary["inference_status"] = "exploratory"
                decision = {
                    "status": NO_PREREGISTERED_PLAN,
                    "detail": f"Exploratory estimates use alpha {alpha:g}. Supply a pre-registered plan for a fixed-horizon decision.",
                    "tone": "neutral",
                }
            else:
                primary["inference_status"] = "available"
                decision = _independent_decision(config, primary, archival)
                if rows.segment is not None:
                    segments = _segment_result(rows, config)
        else:
            primary["inference_status"] = "withheld"
            if assignment_audit["status"] == "inconsistent":
                primary["effect"] = None
    cuped, cuped_status = _cuped_result(rows, config, decision["tone"] == "hold")
    _release_primary(primary, bool(sequence is not None and sequence["trace_included"]))
    if not primary["n_treatment"] and control_label.casefold() == treatment_label.casefold():
        treatment_label = "Treatment (absent from export)"
    public_config = asdict(config) if config is not None else None
    optional_results = {}
    planning = None
    if config is not None:
        if has_guardrail:
            primary["interval_method"] = "Newcombe"
            optional_results["revenue_guardrail"], decision = _revenue_readout(rows, config, primary, decision)
        else:
            public_config.pop("revenue_guardrail")
        if config.batch_note is None:
            public_config.pop("batch_note")
        if segments is None or segments["reference"] is None:
            public_config["segment_reference"] = None
        planning = plan_sample_size(
            config.baseline_rate, config.absolute_lift, target_power=config.target_power,
            alpha=alpha, treatment_share=config.treatment_share,
        )
    return {
        "schema_version": 3,
        "software_version": __version__,
        "experiment": "Exploratory analysis" if config is None else config.experiment,
        "metric": "Binary outcome" if config is None else config.metric,
        "control_label": control_label,
        "treatment_label": treatment_label,
        "design": "independent" if config is None else config.design,
        "archival": archival,
        "config": public_config,
        "planned_total": None if config is None else config.planned_total,
        "alpha": alpha,
        "provenance": provenance,
        "planning": planning,
        "decision": decision,
        "primary": primary,
        "srm": srm,
        "assignment_audit": assignment_audit,
        "cuped": cuped,
        "cuped_status": cuped_status,
        "segments": segments,
        "sequential": sequence,
        **optional_results,
    }
