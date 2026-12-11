"""Read raw assignment ledger exports for independent binary analysis."""

import csv
import hashlib
import json

import pytest

from abtest_workbench.cli import main


def test_binary_audit_maps_assignment_headers_and_codes_independently(tmp_path, capsys):
    outcomes = tmp_path / "issued.csv"
    ledger = tmp_path / "assignments.csv"
    with outcomes.open("w", encoding="utf-8", newline="") as observed, ledger.open(
        "w", encoding="utf-8", newline="",
    ) as assigned:
        outcome_writer, ledger_writer = csv.writer(observed), csv.writer(assigned)
        outcome_writer.writerow(["Application Session", "Form Variant", "Card Issued"])
        ledger_writer.writerow(["Experiment Session", "Allocation Bucket"])
        for code, label, events in (("A", "Current form", 6), ("B", "Guided form", 12)):
            for index in range(20):
                unit = f"{code}-{index:04d}"
                outcome_writer.writerow([unit, label, "Yes" if index < events else "No"])
                ledger_writer.writerow([unit, code])

    report = tmp_path / "report"
    differences = tmp_path / "differences.csv"
    assert main([
        "analyze", "--input", str(outcomes), "--output", str(report),
        "--unit-column", "Application Session", "--arm-column", "Form Variant",
        "--outcome-column", "Card Issued", "--control-label", "Current form",
        "--assignments", str(ledger), "--assignment-unit-column", "Experiment Session",
        "--assignment-arm-column", "Allocation Bucket", "--assignment-control-label", "A",
        "--assignment-treatment-label", "B", "--reconciliation-output", str(differences),
    ]) == 0
    result = json.loads((report / "results.json").read_text(encoding="utf-8"))
    assert result["assignment_audit"]["status"] == "complete"
    assert result["assignment_audit"]["assigned_total"] == 40
    assert result["primary"]["effect"] == pytest.approx(0.30)
    assert result["provenance"]["assignment_sha256"] == hashlib.sha256(ledger.read_bytes()).hexdigest()
    assert not differences.exists()
    assert "No assignment differences found." in capsys.readouterr().out


def test_explicit_assignment_label_rejects_a_casefold_collision_on_first_use(tmp_path, capsys):
    outcomes = tmp_path / "issued.csv"
    outcomes.write_text("unit_id,arm,outcome\n0007,control,0\na08,treatment,1\n", encoding="utf-8")
    ledger = tmp_path / "assignments.csv"
    ledger.write_bytes("\ufeffunit_id,arm\r\n0007,Original\r\na08,Strasse\r\n".encode("utf-8"))
    report = tmp_path / "report"

    assert main([
        "analyze", "--input", str(outcomes), "--output", str(report), "--assignments", str(ledger),
        "--assignment-control-label", "Original", "--assignment-treatment-label", "Stra\u00dfe",
    ]) == 2
    assert "assignments.csv: CSV line 3, column arm: arm labels" in capsys.readouterr().err
    assert not report.exists()
