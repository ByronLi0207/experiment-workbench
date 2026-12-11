"""Check one-off analysis directly on platform-style exports."""

import csv
import json

import pytest

from abtest_workbench.cli import main


def test_platform_export_runs_for_conversion_and_revenue(tmp_path, capsys):
    export = tmp_path / "export.csv"
    with export.open("w", encoding="utf-8", newline="") as handle:
        rows = csv.writer(handle)
        rows.writerow(["User ID", "Variant", "Converted", "Revenue", "Notes"])
        for arm, conversions, high in (("Control", 6, "$12.50"), ("Variant A", 8, "$1,234.50")):
            for index in range(14):
                converted = ("TRUE", "Yes", "pass")[index % 3] if index < conversions else (
                    "FALSE", "No", "fail",
                )[index % 3]
                rows.writerow([f"{arm}-{index}", arm, converted, high if index == 0 else "$0.00", "unused"])
    config = tmp_path / "plan.json"
    config.write_text(json.dumps({
        "experiment": "Checkout", "metric": "Conversion", "baseline_rate": 0.4,
        "absolute_lift": 0.15, "planned_total": 42,
    }), encoding="utf-8")
    bundle = tmp_path / "report"

    assert main([
        "analyze", "--input", str(export), "--config", str(config), "--output", str(bundle),
    ]) == 0
    binary = json.loads((bundle / "results.json").read_text(encoding="utf-8"))
    assert binary["input_columns"] == {"unit_id": "User ID", "arm": "Variant", "outcome": "Converted"}
    assert binary["primary"]["effect"] == pytest.approx(2 / 14)
    assert binary["decision"]["status"] == "Fixed-horizon decision unavailable"
    capsys.readouterr()

    assert main([
        "analyze-continuous", "--input", str(export), "--unit-column", "User ID", "--arm-column", "Variant",
        "--outcome-column", "Revenue", "--control-label", "control", "--details",
    ]) == 0
    continuous = json.loads(capsys.readouterr().out)
    assert continuous["input_columns"] == {"unit_id": "User ID", "arm": "Variant", "outcome": "Revenue"}
    assert continuous["effect"] == pytest.approx((1234.50 - 12.50) / 14)


def test_exact_headers_win_from_an_export_with_aliases(tmp_path, capsys):
    export = tmp_path / "export.csv"
    export.write_text(
        "user_id,unit_id,variant,arm,converted,outcome,Outcome %,Notes\n"
        "same,c1,ignored,control,ignored,10%,99%,extra\n"
        "same,c2,ignored,control,ignored,20%,99%,extra\n"
        "same,t1,ignored,treatment,ignored,30%,1%,extra\n"
        "same,t2,ignored,treatment,ignored,40%,1%,extra\n",
        encoding="utf-8",
    )
    assert main(["analyze-continuous", "--input", str(export), "--details"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["input_columns"] == {"unit_id": "unit_id", "arm": "arm", "outcome": "outcome"}
    assert result["effect"] == pytest.approx(0.20)


@pytest.mark.parametrize(
    ("csv_text", "message"),
    [
        ("user_id,user-id,arm,outcome\n", "Ambiguous headers for unit_id"),
        (
            "unit_id,arm,outcome\nc1,Control,1\nt1,Variant A,2\nt2,Variant B,3\n",
            "more than one non-control arm",
        ),
    ],
)
def test_export_import_rejects_ambiguous_columns_and_arms(tmp_path, capsys, csv_text, message):
    export = tmp_path / "export.csv"
    export.write_text(csv_text, encoding="utf-8")
    assert main(["analyze-continuous", "--input", str(export)]) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("command", ["analyze", "analyze-continuous"])
def test_legacy_encoding_error_names_physical_line_and_column(tmp_path, capsys, command):
    export = tmp_path / "legacy-windows.csv"
    export.write_bytes(
        "User ID,Variant,Is Converted,Order Value,Note\r\n"
        "c1,control,yes,10,manual\r\n\r\n"
        "c2,control,no,20,caf\xe9\r\n"
        "t1,treatment,yes,30,clean\r\n"
        "t2,treatment,no,50,clean\r\n".encode("cp1252")
    )
    options = ["--output", str(tmp_path / "report")] if command == "analyze" else [
        "--outcome-column", "Order Value",
    ]
    assert main([command, "--input", str(export), *options]) == 2
    assert (
        "legacy-windows.csv: CSV line 4, column 21: invalid UTF-8 byte. Save the CSV as UTF-8."
        in capsys.readouterr().err
    )


@pytest.mark.parametrize("command", ["analyze", "analyze-continuous"])
def test_semicolon_export_error_identifies_the_delimiter(tmp_path, capsys, command):
    export = tmp_path / "regional-semi.csv"
    export.write_bytes(
        b"User ID;Variant;Order Value\r\nc1;control;12,50\r\nc2;control;14,00\r\n"
        b"t1;treatment;17,00\r\nt2;treatment;21,50\r\n"
    )
    options = ["--output", str(tmp_path / "report")] if command == "analyze" else [
        "--outcome-column", "Order Value", "--number-format", "decimal-comma",
    ]
    assert main([command, "--input", str(export), *options]) == 2
    assert (
        "regional-semi.csv: CSV line 1, column 1: expected comma-separated headers. Save as a comma-delimited CSV."
        in capsys.readouterr().err
    )


def test_shared_source_column_error_names_the_header_and_both_flags(tmp_path, capsys):
    export = tmp_path / "wrong-kind.csv"
    export.write_text("User ID,Variant,Is Converted\nc4,control,yes\nt1,treatment,no\n", encoding="utf-8")

    assert main([
        "analyze", "--input", str(export), "--unit-column", "Is Converted", "--output", str(tmp_path / "report"),
    ]) == 2
    assert (
        "wrong-kind.csv: CSV line 1, column Is Converted: selected for both unit_id and outcome. "
        "Choose separate headers with --unit-column and --outcome-column."
        in capsys.readouterr().err
    )
