"""Check frozen cohort preparation with independent expected counts and amounts."""

import csv
import json
from datetime import date
from decimal import Decimal

import pytest

from abtest_workbench.analysis import ReportConfig, RevenueGuardrail, analyze, load_assignment_csv, load_experiment_csv
from abtest_workbench.warehouse import parse_export_date, prepare_exports


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle))


def inputs(tmp_path):
    assignments, metrics, template = (
        tmp_path / "warehouse-assignments.csv", tmp_path / "warehouse-outcomes.csv", tmp_path / "template.json",
    )
    write_csv(assignments, [" CUSTOMER_ID ", "Experiment_Key", " VARIANT ", "Assigned At PT", "MARKET"], [
        ("00042", "checkout-key", "base", "2026-11-16T23:30:00-08:00", "CA"),
        (),
        ("shop-été", "checkout-key", " Trial ", "11/23/2026 10:30", "ca"),
        ("not-mature", "checkout-key", "trial", "11/25/2026", "CA"),
        ("before-window", "checkout-key", "base", "11/15/2026", "CA"),
        ("other-market", "checkout-key", "", "", "US"),
        ("other-experiment", "next-release", "", "", "CA"),
        ("other-key-case", "CHECKOUT-KEY", "", "", "CA"),
    ])
    write_csv(metrics, ["Customer", " Checkout Variant ", "Snapshot PT", "Orders Paid", "Gross (CAD)", "Refunds (CAD)", "Country"], [
        (),
        ("00042", "v0", "11/29/2026", "", "", "", "CA"),
        ("00042", " V0 ", "11/30/2026", "1,250", "1,250.25", "11.12", "CA"),
        ("shop-été", "v1", "2026-11-30", "0", "3.36", "6.20", "CA"),
        ("not-mature", "", "2026-11-30", "", "", "", "CA"),
        ("before-window", "", "2026-11-30", "", "", "", "CA"),
        ("other-market", "", "", "", "", "", "US"),
    ])
    template.write_text(json.dumps({
        "experiment_id": "checkout-key",
        "market": "CA",
        "window_start": "2026-11-16",
        "window_end": "11/23/2026",
        "snapshot_date": "2026/11/30",
        "follow_up_days": 7,
        "net_sales_column": "net_sales_cad_7d",
        "assignments": {
            "unit_id": "customer_id", "experiment_id": "experiment_key", "variant": "variant",
            "assigned_at": "assigned at pt", "market": "market",
            "variants": {"base": "control", "trial": "treatment"},
        },
        "outcomes": {
            "unit_id": "customer", "variant": "checkout variant", "snapshot_date": "snapshot pt",
            "orders": "orders paid", "gross_sales": "gross (cad)", "refunds": "refunds (cad)",
            "market": "country", "variants": {"v0": "control", "v1": "treatment"},
        },
    }), encoding="utf-8-sig")
    return assignments, metrics, template


def test_export_freezes_dates_keeps_keys_and_subtracts_components(tmp_path):
    output = tmp_path / "prepared"
    summary = prepare_exports(*inputs(tmp_path), output)
    assert (summary.included, summary.matched_outcomes, summary.immature, summary.outside_window) == (2, 2, 1, 2)
    assert (summary.unexpected_outcomes, summary.arm_mismatches) == (0, 0)
    assert {path.name for path in output.iterdir()} == {"ledger.csv", "metrics.csv"}
    assert read_csv(output / "ledger.csv") == [["unit_id", "arm"], ["00042", "control"], ["shop-été", "treatment"]]
    header, control, treatment = read_csv(output / "metrics.csv")
    assert header == ["unit_id", "arm", "outcome", "net_sales_cad_7d"]
    assert control[:3] == ["00042", "control", "1"]
    assert treatment[:3] == ["shop-été", "treatment", "0"]
    # Subtract in integer cents independently of the export's decimal arithmetic.
    assert Decimal(control[3]) * 100 == 125025 - 1112
    assert Decimal(treatment[3]) * 100 == 336 - 620


def test_outcome_differences_survive_preparation(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    header, _, _, control, treatment, *_ = read_csv(metrics)
    control[1] = "v1"
    unexpected = ["unexpected-id", "v0", "11/30/2026", "1", "25.00", "0", "CA"]
    write_csv(metrics, header, [control, unexpected])
    output = tmp_path / "prepared"
    summary = prepare_exports(assignments, metrics, template, output)
    assert (summary.included, summary.matched_outcomes, summary.unexpected_outcomes, summary.arm_mismatches) == (2, 1, 1, 1)
    ledger, _ = load_assignment_csv(output / "ledger.csv")
    outcomes, _ = load_experiment_csv(output / "metrics.csv", revenue_column="net_sales_cad_7d")
    config = ReportConfig("Checkout example", "Conversion", .3, .2, planned_total=4,
                          revenue_guardrail=RevenueGuardrail("net_sales_cad_7d", -1, "CAD"))
    result = analyze(outcomes, config, provenance={}, assignments=ledger)
    assert result["decision"]["status"] == "Hold for assignment reconciliation"
    assert read_csv(output / "ledger.csv")[-1][0] == treatment[0]
    assert read_csv(output / "metrics.csv")[-1][0] == unexpected[0]


def test_assignment_inside_window_must_finish_full_follow_up(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["window_end"] = "2026-11-25"
    template.write_text(json.dumps(fields), encoding="utf-8")
    summary = prepare_exports(assignments, metrics, template, tmp_path / "prepared")
    assert (summary.included, summary.matched_outcomes, summary.immature, summary.outside_window) == (2, 2, 1, 1)


def test_no_mature_outcome_records_leave_empty_metrics_and_analyze_holds(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    header = read_csv(metrics)[0]
    write_csv(metrics, header, [])
    output = tmp_path / "prepared"
    summary = prepare_exports(assignments, metrics, template, output)
    assert (summary.included, summary.matched_outcomes) == (2, 0)
    assert read_csv(output / "metrics.csv") == [["unit_id", "arm", "outcome", "net_sales_cad_7d"]]
    ledger, _ = load_assignment_csv(output / "ledger.csv")
    outcomes, _ = load_experiment_csv(output / "metrics.csv", revenue_column="net_sales_cad_7d")
    config = ReportConfig("Checkout example", "Conversion", .3, .2, planned_total=4,
                          revenue_guardrail=RevenueGuardrail("net_sales_cad_7d", -1, "CAD"))
    result = analyze(outcomes, config, provenance={}, assignments=ledger)
    assert result["decision"]["status"] == "Hold for incomplete outcomes"


@pytest.mark.parametrize(("file_index", "field", "bad_value", "message"), [
    (0, 3, "11/32/2026", "assigned at pt: Enter a valid date"),
    (0, 2, "unmapped", "variant: add this variant to the template"),
    (0, 4, "", "market: restore the market value"),
    (1, 3, "1.25", "orders paid: enter a nonnegative whole number"),
    (1, 4, "12,50", "gross (cad): enter a finite number with a decimal point"),
])
def test_bad_values_identify_source_column_and_line(tmp_path, file_index, field, bad_value, message):
    files = inputs(tmp_path)
    source = files[file_index]
    header, _, _, row, *_ = read_csv(source)
    row[field] = bad_value
    write_csv(source, header, [(), row])
    output = tmp_path / "prepared"
    with pytest.raises(ValueError) as exc_info:
        prepare_exports(*files, output)
    assert f"{source.name}: CSV line 3, column {message}" in str(exc_info.value)
    assert not output.exists()


def test_duplicate_mature_outcome_errors_and_existing_bundle_is_preserved(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    output = tmp_path / "prepared"
    prepare_exports(assignments, metrics, template, output)
    preserved = (output / "metrics.csv").read_bytes()
    with pytest.raises(ValueError, match="Choose a new directory"):
        prepare_exports(assignments, metrics, template, output)
    assert (output / "metrics.csv").read_bytes() == preserved

    header, _, _, row, *_ = read_csv(metrics)
    write_csv(metrics, header, [row, row])
    fresh = tmp_path / "fresh"
    with pytest.raises(ValueError, match="warehouse-outcomes.csv: CSV line 3, column customer: duplicate ID"):
        prepare_exports(assignments, metrics, template, fresh)
    assert not fresh.exists()


def test_template_needs_columns_for_the_declared_scope(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["assignments"].pop("market")
    template.write_text(json.dumps(fields), encoding="utf-8")
    with pytest.raises(ValueError, match="template.json: assignments: add required fields market"):
        prepare_exports(assignments, metrics, template, tmp_path / "prepared")


def test_missing_mapped_header_shows_export_names_and_how_to_fix_mapping(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    header, *rows = read_csv(assignments)
    header[0] = "Customer-ID"
    write_csv(assignments, [*header, ""], [(*row, "") for row in rows if row])
    output = tmp_path / "prepared"

    with pytest.raises(ValueError) as error:
        prepare_exports(assignments, metrics, template, output)

    message = str(error.value)
    assert "warehouse-assignments.csv: CSV line 1: Missing required headers (customer_id)." in message
    assert "Update the column map to match the CSV headers" in message
    assert "Found headers: 'Customer-ID', 'Experiment_Key'" in message
    assert not output.exists()


def test_day_first_csv_date_error_tells_user_to_export_iso_dates(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    header, row, *_ = read_csv(assignments)
    row[3] = "16/11/2026"
    write_csv(assignments, header, [row])

    with pytest.raises(ValueError) as error:
        prepare_exports(assignments, metrics, template, tmp_path / "prepared")

    message = str(error.value)
    assert "warehouse-assignments.csv: CSV line 2, column assigned at pt" in message
    assert "Convert day/month/year dates to YYYY-MM-DD" in message


def test_day_first_format_is_local_to_its_mapped_column(tmp_path):
    assignments, outcomes, template = inputs(tmp_path)
    assigned_header, assignment, *_ = read_csv(assignments)
    outcome_header, _, _, outcome, *_ = read_csv(outcomes)
    assignment[0] = outcome[0] = "reader-é"
    assignment[3] = "16/11/2026"
    write_csv(assignments, [*assigned_header, "assigned_at"], [[*assignment, "24/11/2026"]])
    write_csv(outcomes, outcome_header, [outcome])  # The snapshot is still 11/30/2026.
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["assignments"]["date_format"] = "day-first"
    template.write_text(json.dumps(fields), encoding="utf-8-sig")

    output = tmp_path / "prepared"
    summary = prepare_exports(assignments, outcomes, template, output)
    assert (summary.included, summary.matched_outcomes) == (1, 1)
    assert read_csv(output / "ledger.csv") == [["unit_id", "arm"], ["reader-é", "control"]]


@pytest.mark.parametrize("snapshot", ["", "12/31/2026", "31/11/2026"])
def test_day_first_snapshot_rejects_bad_dates_without_publishing(tmp_path, snapshot):
    assignments, outcomes, template = inputs(tmp_path)
    header, _, _, row, *_ = read_csv(outcomes)
    row[2] = snapshot
    write_csv(outcomes, header, [row])
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["outcomes"]["date_format"] = "day-first"
    template.write_text(json.dumps(fields), encoding="utf-8")

    output = tmp_path / "prepared"
    expected = "warehouse-outcomes.csv: CSV line 2, column snapshot pt: Enter a valid day-first date"
    with pytest.raises(ValueError, match=expected):
        prepare_exports(assignments, outcomes, template, output)
    assert not output.exists()


def test_day_first_format_accepts_iso_dates_and_validates_calendar():
    assert parse_export_date("2024-02-29T23:30:00-08:00", day_first=True) == date(2024, 2, 29)
    assert parse_export_date("29/02/2024", day_first=True) == date(2024, 2, 29)
    with pytest.raises(ValueError, match="Enter a valid day-first date"):
        parse_export_date("29/02/2026", day_first=True)


def test_blank_order_count_distinguishes_unknown_from_confirmed_zero(tmp_path):
    assignments, metrics, template = inputs(tmp_path)
    header, _, _, row, *_ = read_csv(metrics)
    row[3] = ""
    write_csv(metrics, header, [row])
    output = tmp_path / "prepared"

    with pytest.raises(ValueError) as error:
        prepare_exports(assignments, metrics, template, output)

    message = str(error.value)
    assert "warehouse-outcomes.csv: CSV line 2, column orders paid" in message
    assert "Use 0 only after confirming there were no paid orders" in message
    assert "omit the outcome row and keep the assignment" in message
    assert not output.exists()


def test_parse_written_calendar_date():
    assert parse_export_date(" 2026-11-16T23:30:00-08:00 ") == date(2026, 11, 16)
    assert parse_export_date("2026-11-16T08:03:00Z") == date(2026, 11, 16)
    assert parse_export_date("11/16/2026") == date(2026, 11, 16)
    assert parse_export_date("2026/11/16") == date(2026, 11, 16)
    with pytest.raises(ValueError, match="Enter a valid date"):
        parse_export_date("11/16/26")


def test_pipe_outcomes_preserve_mapped_headers_ids_and_amounts(tmp_path):
    assignments, outcomes, template = inputs(tmp_path)
    assignment_header, *assigned = read_csv(assignments)
    for row in assigned:
        if row and row[0] == "shop-été":
            row[0] = "shop|été"
    write_csv(assignments, assignment_header, assigned)

    outcome_header, *observed = read_csv(outcomes)
    for row in observed:
        if row and row[0] == "shop-été":
            row[0] = "shop|été"
    outcome_header[0] = "Rider|Key"
    with outcomes.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="|")
        writer.writerow([*outcome_header, "Customer"])
        writer.writerows([*row, "wrong-id"] if row else row for row in observed)
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["outcomes"].update({"delimiter": "|", "unit_id": "Rider|Key"})
    template.write_text(json.dumps(fields), encoding="utf-8-sig")

    output = tmp_path / "normalized"
    summary = prepare_exports(assignments, outcomes, template, output)
    assert (summary.matched_outcomes, summary.unexpected_outcomes, summary.arm_mismatches) == (2, 0, 0)
    assert read_csv(output / "ledger.csv") == [["unit_id", "arm"], ["00042", "control"], ["shop|été", "treatment"]]
    assert read_csv(output / "metrics.csv")[1:] == [
        ["00042", "control", "1", "1239.13"], ["shop|été", "treatment", "0", "-2.84"],
    ]


@pytest.mark.parametrize(("row", "message"), [
    ('00042|v0|2026-11-30|1|12.50|0|CA|unquoted', "unexpected field. Enclose values containing '|'"),
    ('00042|v0|2026-11-30|""|12.50|0|CA', "Paid order count is blank"),
    ('00042|v0|2026-11-30|1|12,50|0|CA', "enter a finite number with a decimal point"),
])
def test_bad_pipe_outcomes_explain_error_without_publishing(tmp_path, row, message):
    assignments, outcomes, template = inputs(tmp_path)
    header, *_ = read_csv(outcomes)
    outcomes.write_bytes(("\ufeff" + "|".join(header) + "\r\n" + row + "\r\n").encode("utf-8"))
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["outcomes"]["delimiter"] = "|"
    template.write_text(json.dumps(fields), encoding="utf-8-sig")

    output = tmp_path / "normalized"
    with pytest.raises(ValueError) as error:
        prepare_exports(assignments, outcomes, template, output)
    assert "warehouse-outcomes.csv: CSV line 2" in str(error.value)
    assert message in str(error.value)
    assert not output.exists()


@pytest.mark.parametrize("delimiter", ["||", [], None])
def test_bad_warehouse_delimiter_is_a_configuration_error(tmp_path, delimiter):
    assignments, outcomes, template = inputs(tmp_path)
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["outcomes"]["delimiter"] = delimiter
    template.write_text(json.dumps(fields), encoding="utf-8-sig")

    output = tmp_path / "normalized"
    with pytest.raises(ValueError, match=r"outcomes\.delimiter: use"):
        prepare_exports(assignments, outcomes, template, output)
    assert not output.exists()


@pytest.mark.parametrize("quote_all", [False, True])
def test_wrong_warehouse_delimiter_does_not_guess_other_separator(tmp_path, quote_all):
    assignments, outcomes, template = inputs(tmp_path)
    if quote_all:
        rows = read_csv(outcomes)
        with outcomes.open("w", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle, quoting=csv.QUOTE_ALL).writerows(rows)
    fields = json.loads(template.read_text(encoding="utf-8-sig"))
    fields["outcomes"]["delimiter"] = "|"
    template.write_text(json.dumps(fields), encoding="utf-8-sig")

    output = tmp_path / "normalized"
    with pytest.raises(ValueError) as error:
        prepare_exports(assignments, outcomes, template, output)
    assert "warehouse-outcomes.csv: CSV line 1" in str(error.value)
    assert 'Check the "delimiter" setting' in str(error.value)
    assert not output.exists()
