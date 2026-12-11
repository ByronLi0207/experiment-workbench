"""Exercise exploratory reports with localized and incomplete outcome exports."""

import csv
import json

import pytest
from pypdf import PdfReader

from abtest_workbench.cli import main


def test_localized_arm_labels_keep_ledger_alignment(tmp_path):
    control_label = "Version\u00a0A"
    treatment_label = "Version\u202fB"
    export = tmp_path / "localized-labels.csv"
    ledger = tmp_path / "ledger.csv"
    with export.open("w", encoding="utf-8", newline="") as outcomes, ledger.open(
        "w", encoding="utf-8", newline="",
    ) as assignments:
        rows, assigned = csv.writer(outcomes), csv.writer(assignments)
        rows.writerow(["User ID", "Variant", "Is Converted", "Captured Date"])
        assigned.writerow(["unit_id", "arm"])
        for arm, label, events in (("control", control_label, 6), ("treatment", treatment_label, 11)):
            for index in range(20):
                unit = f"{arm}-{index}"
                rows.writerow([unit, label, "pass" if index < events else "fail", "11.12.2026"])
                assigned.writerow([unit, arm])

    output = tmp_path / "report"
    assert main([
        "analyze", "--input", str(export), "--control-label", control_label,
        "--assignments", str(ledger), "--output", str(output),
    ]) == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["control_label"] == control_label
    assert result["treatment_label"] == treatment_label
    assert result["assignment_audit"]["status"] == "complete"
    assert result["primary"]["inference_status"] == "exploratory"
    assert result["primary"]["effect"] == pytest.approx(0.25)


def test_missing_treatment_row_is_distinct_from_control_named_treatment(tmp_path):
    export = tmp_path / "control-only.csv"
    export.write_text(
        "User ID,Variant,Is Converted\n" + "".join(
            f"holdout-{index},Treatment,{'100%' if index < 6 else '0%'}\n" for index in range(20)
        ), encoding="utf-8",
    )
    output = tmp_path / "report"
    assert main([
        "analyze", "--input", str(export), "--control-label", "Treatment", "--output", str(output),
    ]) == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["control_label"] == "Treatment"
    assert result["treatment_label"] == "Treatment (absent from export)"
    assert result["primary"]["n_control"] == 20
    assert result["primary"]["n_treatment"] == 0
    assert result["primary"]["effect"] is None
    assert "Treatment (absent from export)" in (output / "index.html").read_text(encoding="utf-8")


def test_exploratory_paired_export_explains_how_to_select_a_design(tmp_path, capsys):
    export = tmp_path / "planned-pairs.csv"
    export.write_text(
        "\nUser ID,Variant,Is Converted,Pair_Order\np1,Control,Yes,1\np2,New onboarding,No,1\n",
        encoding="utf-8",
    )
    output = tmp_path / "report"
    assert main(["analyze", "--input", str(export), "--output", str(output)]) == 2
    error = capsys.readouterr().err
    assert "planned-pairs.csv: CSV line 2, column Pair_Order:" in error
    assert "--config" in error and "randomized_pairs" in error
    assert "Remove this column" in error


def test_distinct_arm_labels_cannot_silently_merge_under_casefold(tmp_path, capsys):
    export = tmp_path / "street-labels.csv"
    export.write_text(
        "User ID,Variant,Is Converted\n" + "".join(
            f"{prefix}-{index},{label},{int(index < events)}\n"
            for prefix, label, events in (("city-a", "Stra\u00dfe", 6), ("city-b", "Strasse", 11))
            for index in range(20)
        ), encoding="utf-8",
    )
    output = tmp_path / "report"
    assert main([
        "analyze", "--input", str(export), "--control-label", "Stra\u00dfe", "--output", str(output),
    ]) == 2
    error = capsys.readouterr().err
    assert "street-labels.csv: CSV line 22, column Variant:" in error
    assert "same case-insensitive spelling" in error
    assert "Give each arm a distinct label in the export" in error


def test_casefold_accepts_single_character_greek_sigma_forms(tmp_path, capsys):
    export = tmp_path / "greek-labels.csv"
    export.write_text(
        "User ID,Variant,Reading\nc1,\u039f\u03a3,1\nc2,\u03bf\u03c3,2\nc3,\u03bf\u03c2,3\n"
        "t1,Test,3\nt2,Test,4\n", encoding="utf-8",
    )
    assert main([
        "analyze-continuous", "--input", str(export), "--control-label", "\u039f\u03a3",
        "--outcome-column", "Reading", "--details",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["n_control"] == 3
    assert result["n_treatment"] == 2
    assert result["effect"] == pytest.approx(1.5)


def test_composed_control_flag_matches_decomposed_export_label(tmp_path):
    control = "Cafe\u0301 baseline"
    export = tmp_path / "combining-label.csv"
    export.write_text(
        "User ID,Variant,Is Converted\n" + "".join(
            f"{prefix}-{index},{label},{int(index < events)}\n"
            for prefix, label, events in (("branch-a", control, 6), ("branch-b", "New checkout", 11))
            for index in range(20)
        ), encoding="utf-8",
    )
    output = tmp_path / "report"
    assert main([
        "analyze", "--input", str(export), "--control-label", "Caf\u00e9 baseline", "--output", str(output),
    ]) == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["control_label"] == control
    assert result["treatment_label"] == "New checkout"
    assert result["primary"]["effect"] == pytest.approx(0.25)
    pdf = " ".join(page.extract_text() for page in PdfReader(output / "executive-summary.pdf").pages)
    assert "Caf\u00e9 baseline" in pdf
