"""Prepare a frozen cohort from two local warehouse exports."""

from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator

from .analysis import RevenueGuardrail, _csv_error, _input_csv
from .continuous import _NUMBER


@dataclass(frozen=True)
class ExportSummary:
    included: int
    matched_outcomes: int
    immature: int
    outside_window: int
    unexpected_outcomes: int
    arm_mismatches: int


@dataclass(frozen=True)
class _ColumnMap:
    columns: dict[str, str]
    variants: dict[str, str]
    day_first: bool
    delimiter: str


@dataclass(frozen=True)
class _Template:
    scope: dict[str, str]
    start: date
    end: date
    snapshot: date
    follow_up_days: int
    net_sales_column: str | None
    assignments: _ColumnMap
    outcomes: _ColumnMap


def parse_export_date(text: str, *, day_first: bool = False) -> date:
    """Read the calendar date as written in a business export."""
    value = text.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])", value):
        try:
            iso = value[:-1] + "+00:00" if value.endswith("Z") else value
            return datetime.fromisoformat(iso).date()
        except ValueError:
            pass
    if day_first:
        try:
            return datetime.strptime(value, "%d/%m/%Y").date()
        except ValueError:
            raise ValueError(
                "Enter a valid day-first date such as 28/11/2026 or an ISO date such as 2026-11-28."
            ) from None
    for pattern in ("%m/%d/%Y", "%Y/%m/%d", "%m-%d-%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError(
        "Enter a valid date such as 2026-11-30. Convert day/month/year dates to YYYY-MM-DD. "
        "Slash dates with the year last use month/day/year."
    )


def _fields(value: object, location: str, required: set[str], optional: set[str]) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{location}: enter a JSON object.")
    missing = required - value.keys()
    if missing:
        raise ValueError(f"{location}: add required fields {', '.join(sorted(missing))}.")
    unknown = value.keys() - required - optional
    if unknown:
        raise ValueError(f"{location}: remove or correct unknown fields {', '.join(sorted(unknown))}.")
    return value


def _text(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip() or not value.strip().isprintable():
        raise ValueError(f"{location}: enter nonempty text on one line.")
    return value.strip()


def _column_map(value: object, location: str, required: set[str], optional: set[str]) -> _ColumnMap:
    settings = {"date_format", "delimiter"}
    fields = _fields(value, location, required | {"variants"}, optional | settings)
    day_first = "date_format" in fields
    if day_first and fields["date_format"] != "day-first":
        raise ValueError(f'{location}.date_format: use "day-first" for DD/MM/YYYY dates.')
    delimiter = fields.get("delimiter", ",")
    if delimiter not in (",", "|"):
        raise ValueError(f'{location}.delimiter: use "," or "|" as the field separator.')
    columns = {
        name: _text(column, f"{location}.{name}").casefold()
        for name, column in fields.items() if name not in settings and name != "variants"
    }
    if len(set(columns.values())) != len(columns):
        raise ValueError(f"{location}: map each field to a different CSV column.")
    codes = fields["variants"]
    if not isinstance(codes, dict):
        raise ValueError(f"{location}.variants: map exported codes to control or treatment.")
    variants: dict[str, str] = {}
    for raw, arm in codes.items():
        code = _text(raw, f"{location}.variants").casefold()
        target = _text(arm, f"{location}.variants.{raw}").casefold()
        if code in variants or target not in {"control", "treatment"}:
            raise ValueError(f"{location}.variants.{raw}: give each code a unique mapping to control or treatment.")
        variants[code] = target
    if set(variants.values()) != {"control", "treatment"}:
        raise ValueError(f"{location}.variants: map at least one code to each of control and treatment.")
    return _ColumnMap(columns, variants, day_first, delimiter)


def _read_export_json(path: Path, kind: str) -> object:
    def unique_fields(pairs: list) -> dict:
        fields: dict = {}
        for name, value in pairs:
            if name in fields:
                raise ValueError(f"{path.name}: remove duplicate JSON key {name}.")
            fields[name] = value
        return fields

    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name}: invalid JSON at line {error.lineno}, column {error.colno}. Fix the {kind} syntax.") from error
    except UnicodeDecodeError as error:
        raise ValueError(f"{path.name}: save the JSON {kind} in UTF-8.") from error


def _parse_template(value: object, location: str, *, require_revenue: bool = True) -> _Template:
    fields = _fields(value, location, {
        "experiment_id", "window_start", "window_end", "snapshot_date", "follow_up_days",
        "net_sales_column", "assignments", "outcomes",
    }, {"market"})
    scope = {"experiment_id": _text(fields["experiment_id"], f"{location}: experiment_id")}
    if "market" in fields:
        scope["market"] = _text(fields["market"], f"{location}: market")

    dates = {}
    for name in ("window_start", "window_end", "snapshot_date"):
        field = f"{location}: {name}"
        value = _text(fields[name], field)
        try:
            dates[name] = parse_export_date(value)
        except ValueError as error:
            raise ValueError(f"{field}: {error}") from error
    if dates["window_start"] > dates["window_end"]:
        raise ValueError(f"{location}: window_end must be on or after window_start.")
    follow_up = fields["follow_up_days"]
    if type(follow_up) is not int or follow_up < 1:
        raise ValueError(f"{location}: follow_up_days must be a positive integer.")
    revenue_column = _text(fields["net_sales_column"], f"{location}: net_sales_column")
    try:
        RevenueGuardrail(revenue_column, 0)
    except ValueError as error:
        raise ValueError(f"{location}: net_sales_column: {error}") from error
    assignments = _column_map(
        fields["assignments"], f"{location}: assignments",
        {"unit_id", "variant", "assigned_at"} | scope.keys(), {"market"},
    )
    sales_fields = {"gross_sales", "refunds"}
    required_sales = sales_fields if require_revenue else set()
    outcomes = _column_map(
        fields["outcomes"], f"{location}: outcomes",
        {"unit_id", "variant", "snapshot_date", "orders"} | required_sales,
        {"experiment_id", "market"} | (sales_fields - required_sales),
    )
    mapped_sales = sales_fields & outcomes.columns.keys()
    if len(mapped_sales) == 1:
        raise ValueError(f"{location}: outcomes: map gross_sales and refunds together, or omit both.")
    return _Template(
        scope, dates["window_start"], dates["window_end"], dates["snapshot_date"], follow_up,
        revenue_column if mapped_sales else None, assignments, outcomes,
    )


def _scoped_rows(path: Path, mapping: _ColumnMap, scope: dict[str, str]) -> Iterator[tuple[int, dict[str, str]]]:
    delimiter_help = 'Check the "delimiter" setting against the source separator.'
    _, _, records = _input_csv(
        path, set(mapping.columns.values()), delimiter=mapping.delimiter,
        missing_header_help=(
            "Update the column map to match the CSV headers, or add the missing columns to the export. "
            f"{delimiter_help}"
        ),
        quote_hint=f"Check quoted fields. {delimiter_help}",
    )
    for line, raw in records:
        if not any(value.strip() for value in raw.values()):
            continue
        row = {name: raw[column].strip() for name, column in mapping.columns.items()}
        for name, expected in scope.items():
            if name not in row:
                continue
            actual = row[name]
            if not actual or "\x00" in actual:
                raise _csv_error(path, line, mapping.columns[name], f"restore the {name} value from the source export.")
            if name == "market":
                actual, expected = actual.casefold(), expected.casefold()
            if actual != expected:
                break
        else:
            yield line, row


def _date_value(value: str, path: Path, line: int, column: str, *, day_first: bool) -> date:
    try:
        return parse_export_date(value, day_first=day_first)
    except ValueError as error:
        raise _csv_error(path, line, column, str(error)) from error


def _unit_id(value: str, path: Path, line: int, column: str) -> str:
    if not value or "\x00" in value:
        raise _csv_error(path, line, column, "restore the nonempty unit ID from the source export.")
    return value


def _arm(value: str, path: Path, line: int, mapping: _ColumnMap) -> str:
    arm = mapping.variants.get(value.casefold())
    if arm is None:
        raise _csv_error(path, line, mapping.columns["variant"], "add this variant to the template or correct the CSV value.")
    return arm


def _fits_float(value: Decimal) -> bool:
    converted = float(value)
    return math.isfinite(converted) and (converted != 0 or not value)


def _number(value: str, path: Path, line: int, column: str) -> Decimal:
    if _NUMBER.fullmatch(value):
        try:
            parsed = Decimal(value.replace(",", ""))
        except InvalidOperation:
            pass
        else:
            if _fits_float(parsed):
                return parsed if parsed else Decimal(0)
    raise _csv_error(path, line, column, 'enter a finite number with a decimal point. Quote grouped values like "1,250.00".')


def _metric_values(row: dict[str, str], path: Path, line: int, columns: dict[str, str]) -> tuple[int, str | None]:
    has_sales = "gross_sales" in columns
    event_name = "paid orders" if has_sales else "events"
    if not row["orders"]:
        count_name = "Paid order count" if has_sales else "Event count"
        raise _csv_error(
            path, line, columns["orders"],
            f"{count_name} is blank. Use 0 only after confirming there were no {event_name}. "
            "If the count is unknown, omit the outcome row and keep the assignment.",
        )
    orders = _number(row["orders"], path, line, columns["orders"])
    if orders < 0 or orders != orders.to_integral_value():
        raise _csv_error(path, line, columns["orders"], f"enter a nonnegative whole number of {event_name}.")
    converted = int(orders > 0)
    if not has_sales:
        return converted, None
    gross = _number(row["gross_sales"], path, line, columns["gross_sales"])
    refunds = _number(row["refunds"], path, line, columns["refunds"])
    with localcontext() as context:
        # Align the decimal places before subtracting, including for large exports with cents.
        highest_place = max(gross.adjusted(), refunds.adjusted())
        lowest_place = min(gross.as_tuple().exponent, refunds.as_tuple().exponent)
        context.prec = highest_place - lowest_place + 2
        net = gross - refunds
    if not _fits_float(net):
        raise _csv_error(path, line, columns["gross_sales"], "gross sales minus refunds is out of range. Check the source amounts.")
    return converted, format(net, "f")


def _write_bundle(
    output: Path, ledger: dict[str, str], metrics: list[tuple[str, str, int, str | None]], net_sales_column: str | None,
) -> None:
    existing = f"{output} already exists. Choose a new directory for --output."
    if output.exists() or output.is_symlink():
        raise ValueError(existing)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".exports-", dir=output.parent) as temporary:
        stage = Path(temporary) / "bundle"
        stage.mkdir(mode=0o700)
        metric_header = ("unit_id", "arm", "outcome")
        if net_sales_column is not None:
            metric_header += (net_sales_column,)
        metric_rows = (row[:len(metric_header)] for row in metrics)
        for name, header, rows in (
            ("ledger.csv", ("unit_id", "arm"), ledger.items()),
            ("metrics.csv", metric_header, metric_rows),
        ):
            with (stage / name).open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(header)
                writer.writerows(rows)
        try:
            stage.rename(output)
        except OSError as error:
            if output.exists() or output.is_symlink():
                raise ValueError(existing) from error
            raise


def prepare_exports(assignments: Path, outcomes: Path, template: Path, output: Path) -> ExportSummary:
    """Write analysis-ready inputs and count the cohort and observable differences."""
    plan = _parse_template(_read_export_json(template, "template"), template.name)
    return _prepare_exports(assignments, outcomes, plan, output)


def _prepare_exports(assignments: Path, outcomes: Path, plan: _Template, output: Path) -> ExportSummary:
    assignment_columns = plan.assignments.columns
    ledger: dict[str, str] = {}
    seen_assignments: set[str] = set()
    immature = outside = 0
    for line, row in _scoped_rows(assignments, plan.assignments, plan.scope):
        key = _unit_id(row["unit_id"], assignments, line, assignment_columns["unit_id"])
        if key in seen_assignments:
            raise _csv_error(assignments, line, assignment_columns["unit_id"], "duplicate ID. Keep one assignment per unit.")
        seen_assignments.add(key)
        assigned = _date_value(
            row["assigned_at"], assignments, line, assignment_columns["assigned_at"], day_first=plan.assignments.day_first,
        )
        in_window = plan.start <= assigned <= plan.end
        mature = (plan.snapshot - assigned).days >= plan.follow_up_days
        outside += not in_window
        immature += not mature
        if in_window and mature:
            ledger[key] = _arm(row["variant"], assignments, line, plan.assignments)

    if not ledger:
        raise ValueError(f"{assignments.name}: no mature assignments in the frozen window. Check the template scope, dates, and follow-up.")

    outcome_columns = plan.outcomes.columns
    metrics: list[tuple[str, str, int, str | None]] = []
    seen_outcomes: set[str] = set()
    matched = unexpected = arm_mismatches = 0
    for line, row in _scoped_rows(outcomes, plan.outcomes, plan.scope):
        snapshot = _date_value(
            row["snapshot_date"], outcomes, line, outcome_columns["snapshot_date"], day_first=plan.outcomes.day_first,
        )
        if snapshot != plan.snapshot:
            continue
        key = _unit_id(row["unit_id"], outcomes, line, outcome_columns["unit_id"])
        assigned_arm = ledger.get(key)
        if assigned_arm is None and key in seen_assignments:
            continue
        if key in seen_outcomes:
            raise _csv_error(outcomes, line, outcome_columns["unit_id"], "duplicate ID at this snapshot. Keep one outcome per unit.")
        seen_outcomes.add(key)
        arm = _arm(row["variant"], outcomes, line, plan.outcomes)
        converted, net = _metric_values(row, outcomes, line, outcome_columns)
        metrics.append((key, arm, converted, net))
        if assigned_arm is None:
            unexpected += 1
        else:
            matched += 1
            arm_mismatches += assigned_arm != arm

    _write_bundle(output, ledger, metrics, plan.net_sales_column)
    return ExportSummary(len(ledger), matched, immature, outside, unexpected, arm_mismatches)
