"""Exercise the weekly command from shared warehouse exports to the handoff."""

import csv
import json
import os
import runpy
import shutil
from datetime import date, datetime
from pathlib import Path

import pytest

from abtest_workbench.cli import main


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "weekly-checkout"
REPAIR_EXAMPLE = EXAMPLE.with_name("weekly-checkout-repair")


def _command(inputs, output, *, batch="weekly.json"):
    return [
        "weekly-batch", "--assignments", str(inputs / "assignments.csv"), "--outcomes", str(inputs / "outcomes.csv"),
        "--batch", str(inputs / batch), "--output", str(output),
    ]


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _repair_command(inputs, output, differences):
    return [*_command(inputs, output, batch="batch.json"), "--reconciliation-output", str(differences)]


def test_repair_example_matches_source_keys_and_weekly_counts(tmp_path, capsys):
    output = tmp_path / "week"
    differences = tmp_path / "checkout differences.csv"
    assert main(_repair_command(REPAIR_EXAMPLE, output, differences)) == 0
    captured = capsys.readouterr()
    assert not captured.err
    assert captured.out.splitlines() == [
        "Decisions reported: Rollout criteria met (1), Hold for incomplete outcomes (1).",
        "Weekly report ready: 4 metrics from 2 reports.",
        "Found 4 assignment differences.",
        f"Reports saved to {output} (weekly.csv and weekly.md).",
        f"Reconciliation differences saved to {differences}.",
    ]
    assert differences.read_bytes().startswith(b"\xef\xbb\xbf")
    if os.name == "posix":
        assert differences.stat().st_mode & 0o077 == 0
    rows = _rows(differences)
    assert tuple(rows[0]) == ("experiment_id", "unit_id", "issue", "assigned_arm")

    # Independently join the synthetic snapshot on both source keys after the frozen date cutoff.
    assignments = {}
    for row in _rows(REPAIR_EXAMPLE / "assignments.csv"):
        assigned = row["assigned_at_pt"]
        day = (datetime.strptime(assigned.split()[0], "%m/%d/%Y").date()
               if "/" in assigned else date.fromisoformat(assigned[:10]))
        if date(2026, 11, 28) <= day <= date(2026, 12, 4):
            assignments[row[" experiment_key "], row["CUSTOMER_ID"]] = row["experiment_bucket"]
    outcomes = {(row["experiment_key"], row["customer_id"]) for row in _rows(REPAIR_EXAMPLE / "outcomes.csv")}
    missing = sorted(assignments.keys() - outcomes)
    assert len(assignments) == 220 and len(outcomes) == 216 and len(missing) == 4
    assert [(row["experiment_id"], row["unit_id"]) for row in rows] == missing
    assert all(("ca-address-autofill", key) in outcomes for _, key in missing)
    for row, key in zip(rows, missing):
        assert row["issue"] == "missing_outcome"
        assert row["assigned_arm"] == {"standard": "control", "early_eta": "treatment"}[assignments[key]]

    weekly = (output / "weekly.md").read_text(encoding="utf-8")
    assert "120/120 mature assignments matched by ID, 0 missing outcomes." in weekly
    assert "96/100 mature assignments matched by ID, 4 missing outcomes." in weekly
    for _, key in missing:
        assert key not in weekly
        assert key not in (output / "experiments" / "2" / "results.json").read_text(encoding="utf-8")


def test_batch_creates_external_reconciliation_parent_directories(tmp_path):
    output = tmp_path / "reports" / "week"
    differences = tmp_path / "private" / "checkout" / "differences.csv"

    assert main(_repair_command(REPAIR_EXAMPLE, output, differences)) == 0
    assert (output / "weekly.md").is_file()
    assert len(_rows(differences)) == 4


@pytest.mark.parametrize("parent", [Path("occupied"), Path("occupied") / "nested"])
def test_batch_identifies_file_blocking_reconciliation_parent(parent, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    blocker = Path("occupied")
    blocker.write_text("existing file", encoding="utf-8")
    output = Path("reports") / "week"

    assert main(_repair_command(REPAIR_EXAMPLE, output, parent / "differences.csv")) == 2

    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err == (
        f"abtest-workbench: {blocker} is a file. "
        "Choose a --reconciliation-output file path inside a directory.\n"
    )
    assert blocker.read_text(encoding="utf-8") == "existing file"
    assert not output.parent.exists()


def test_batch_identifies_generated_file_blocking_reconciliation_parent(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    output = Path("week")
    blocker = output / "weekly.md"

    assert main(_repair_command(REPAIR_EXAMPLE, output, blocker / "differences.csv")) == 2

    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err == (
        f"abtest-workbench: {blocker} is a file. "
        "Choose a --reconciliation-output file path inside a directory.\n"
    )
    assert not list(tmp_path.iterdir())


def test_repair_keeps_same_customer_in_both_experiments_and_all_issue_types(tmp_path, capsys):
    inputs = tmp_path / "inputs"
    shutil.copytree(REPAIR_EXAMPLE, inputs)
    outcomes = inputs / "outcomes.csv"
    with outcomes.open(encoding="utf-8-sig", newline="") as handle:
        header, *records = csv.reader(handle)
    records = [row for row in records if row[:2] != ["cust_00019", "ca-address-autofill"]]
    for row in records:
        if row[:2] == ["cust_00001", "ca-delivery-eta"]:
            row[4] = "early_eta"
    records.append(["cust_00999", "ca-delivery-eta", "CA", "2026-12-11", "standard", "0", "0", "0"])
    with outcomes.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(records)

    output = tmp_path / "week"
    differences = output / "private" / "differences.csv"
    assert main(_repair_command(inputs, output, differences)) == 0
    assert "Found 7 assignment differences." in capsys.readouterr().out
    rows = _rows(differences)
    assert tuple(rows[0]) == ("experiment_id", "unit_id", "issue", "assigned_arm", "observed_arm")
    by_key = {(row["experiment_id"], row["unit_id"]): row for row in rows}
    assert len(by_key) == 7
    for experiment in ("ca-address-autofill", "ca-delivery-eta"):
        row = by_key[experiment, "cust_00019"]
        assert (row["issue"], row["assigned_arm"], row["observed_arm"]) == ("missing_outcome", "control", "")
    row = by_key["ca-delivery-eta", "cust_00001"]
    assert (row["issue"], row["assigned_arm"], row["observed_arm"]) == ("arm_mismatch", "control", "treatment")
    row = by_key["ca-delivery-eta", "cust_00999"]
    assert (row["issue"], row["assigned_arm"], row["observed_arm"]) == ("unexpected_outcome", "", "control")


def test_clean_batch_does_not_write_reconciliation_file(tmp_path, capsys):
    output = tmp_path / "week"
    differences = tmp_path / "clean.csv"
    command = [*_command(EXAMPLE, output), "--reconciliation-output", str(differences)]
    assert main(command) == 0
    assert "No assignment differences found. No reconciliation CSV was written." in capsys.readouterr().out
    assert output.is_dir()
    assert not differences.exists()


def test_weekly_batch_with_zero_matches_explains_how_to_check_snapshot(tmp_path):
    inputs = tmp_path / "inputs"
    shutil.copytree(EXAMPLE, inputs)
    outcomes = inputs / "outcomes.csv"
    contents = outcomes.read_bytes()
    assert b",2026-12-07," in contents
    outcomes.write_bytes(contents.replace(b",2026-12-07,", b",07/12/2026,")
                         .replace(b",12/07/2026,", b",07/12/2026,"))
    output = tmp_path / "week"

    assert main(_command(inputs, output)) == 0

    weekly = (output / "weekly.md").read_text(encoding="utf-8")
    assert "0/240 mature assignments matched by ID, 240 missing outcomes." in weekly
    assert "Hold for incomplete outcomes" in weekly
    assert "Check the snapshot date and unit IDs in the outcome export. Use YYYY-MM-DD for dates." in weekly


def test_batch_preserves_existing_reconciliation_file(tmp_path, capsys):
    output = tmp_path / "week"
    differences = tmp_path / "previous.csv"
    differences.write_text("previous run", encoding="utf-8")
    assert main(_repair_command(REPAIR_EXAMPLE, output, differences)) == 2
    assert "previous.csv already exists. Choose a new path for --reconciliation-output." in capsys.readouterr().err
    assert differences.read_text(encoding="utf-8") == "previous run"
    assert not output.exists()


def test_batch_removes_private_file_if_report_publish_fails(tmp_path, monkeypatch, capsys):
    output = tmp_path / "week"
    differences = tmp_path / "differences.csv"
    rename = Path.rename

    def fail_publish(path, target):
        if target == output:
            raise OSError("could not publish reports")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_publish)
    assert main(_repair_command(REPAIR_EXAMPLE, output, differences)) == 2
    assert "could not publish reports" in capsys.readouterr().err
    assert not differences.exists()
    assert not output.exists()


def test_shared_exports_build_both_handoffs_and_individual_reports(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    output = Path("handoff files") / "week"
    command = _command(EXAMPLE, output)
    assert main(command) == 0
    captured = capsys.readouterr()
    assert not captured.err
    assert captured.out.splitlines() == [
        "Decisions reported: Hold rollout (1), Rollout criteria met (1).",
        "Weekly report ready: 4 metrics from 2 reports.",
        f"Reports saved to {output} (weekly.csv and weekly.md).",
    ]

    csv_path = output / "weekly.csv"
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf")
    rows = _rows(csv_path)
    wallet_rate, wallet_revenue, eta_rate, eta_revenue = rows
    assert wallet_rate["Experiment ID"] == wallet_revenue["Experiment ID"] == "ca-express-wallet"
    assert eta_rate["Experiment ID"] == eta_revenue["Experiment ID"] == "ca-delivery-eta"
    assert {row["Snapshot date"] for row in rows} == {"2026-12-07"}
    # Compute the rate changes from counts in the source export.
    assert float(wallet_rate["Change"]) == pytest.approx(100 * (51 - 33) / 120)
    assert float(eta_rate["Change"]) == pytest.approx(100 * (46 - 24) / 100)
    assert wallet_rate["Change unit"] == eta_rate["Change unit"] == "Percentage points"
    # Reference intervals come from stats::t.test in R on source gross amounts minus refunds.
    assert float(wallet_revenue["Change"]) == pytest.approx(3.827083, abs=1e-5)
    assert float(wallet_revenue["Lower bound"]) == pytest.approx(-27.02559, abs=1e-5)
    assert float(eta_revenue["Change"]) == pytest.approx(35.8825, abs=1e-5)
    assert float(eta_revenue["Lower bound"]) == pytest.approx(19.10397, abs=1e-5)
    for revenue, decision in [(wallet_revenue, "Hold rollout"), (eta_revenue, "Rollout criteria met")]:
        assert revenue["Value unit"] == "CAD per assigned user"
        assert float(revenue["Required lower bound"]) == -1
        assert revenue["Overall decision"] == decision

    output.rename(tmp_path / "moved")
    moved = tmp_path / "moved"
    markdown = (moved / "weekly.md").read_text(encoding="utf-8")
    assert markdown.count("2026-12-07") == 1
    assert "Input files: assignments.csv, outcomes.csv, weekly.json." in markdown
    assert "Hold (needs lower bound &gt; -1.00)" in markdown
    for number, (row, start, end, count) in enumerate([
        (wallet_rate, "2026-11-23", "2026-11-29", 240), (eta_rate, "2026-11-22", "2026-11-28", 200),
    ], start=1):
        batch_note = f"Assigned {start} to {end} (inclusive). 7-day follow-up."
        assert row["Batch note"] == batch_note
        assert f"{batch_note} [Open report](experiments/{number}/index.html)" in markdown
        report = moved / "experiments" / str(number)
        assert batch_note in (report / "index.html").read_text(encoding="utf-8")
        metric = _rows(report / "metric-results.csv")[0]
        assert metric["Batch note"] == batch_note
        assert metric["Experiment ID"] == row["Experiment ID"]
        assert (report / "executive-summary.pdf").is_file()
        result = json.loads((report / "results.json").read_text(encoding="utf-8"))
        assert result["experiment_id"] == row["Experiment ID"]
        counts = result["provenance"]["cohort_counts"]
        assert counts["included"] == counts["matched_outcomes"] == count
        assert counts["immature"] == counts["outside_window"] == 6
    assert {path.name for path in moved.iterdir()} == {"experiments", "weekly.csv", "weekly.md"}


def test_existing_output_is_preserved(tmp_path, capsys):
    output = tmp_path / "occupied"
    output.mkdir()
    (output / "weekly.csv").write_text("previous run", encoding="utf-8")
    assert main(_command(EXAMPLE, output)) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "already exists. Choose a new directory for --output." in captured.err
    assert (output / "weekly.csv").read_text(encoding="utf-8") == "previous run"


def test_conversion_only_batch_keeps_a_full_length_plan_note(tmp_path, capsys):
    inputs = tmp_path / "inputs"
    shutil.copytree(EXAMPLE, inputs)
    batch_path = inputs / "weekly.json"
    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    batch["experiments"] = batch["experiments"][:1]
    batch_path.write_text(json.dumps(batch), encoding="utf-8")
    plan_path = inputs / "wallet-plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    del plan["revenue_guardrail"]
    note = "0123456789 " * 21 + "End note."
    assert len(note) == 240
    plan["batch_note"] = note
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    output = tmp_path / "week"
    assert main(_command(inputs, output)) == 0
    assert "Weekly report ready: 1 metric from 1 report." in capsys.readouterr().out
    row, = _rows(output / "weekly.csv")
    assert {"Metric check", "Required lower bound"}.isdisjoint(row)
    assert row["Batch note"] == f"Assigned 2026-11-23 to 2026-11-29 (inclusive). 7-day follow-up. {note}"
    report = output / "experiments" / "1"
    assert row["Batch note"] in (report / "index.html").read_text(encoding="utf-8")
    assert json.loads((report / "results.json").read_text(encoding="utf-8"))["config"]["batch_note"] == note


def test_conversion_only_batch_reads_training_counts_without_finance_columns(tmp_path):
    variants = {"standard": "control", "new": "treatment"}
    keys = {
        "unit_id": "Enrollment ID", "experiment_id": "Trial ID",
        "variant": "Reminder Group", "variants": variants,
    }
    (tmp_path / "weekly.json").write_text(json.dumps({
        "snapshot_date": "2026-12-11",
        "experiments": [{
            "experiment_id": "orientation-subject", "plan": "plan.json",
            "window_start": "2026-11-28", "window_end": "2026-12-04", "follow_up_days": 7,
            "assignments": {**keys, "assigned_at": "Assigned At"},
            "outcomes": {**keys, "snapshot_date": "Snapshot Date", "orders": "Course Completions 7d"},
        }],
    }), encoding="utf-8")
    (tmp_path / "plan.json").write_text(json.dumps({
        "experiment": "Orientation reminder subject",
        "metric": "7-day training completion",
        "baseline_rate": 0.3, "absolute_lift": 0.4, "planned_total": 40,
    }), encoding="utf-8")
    with (tmp_path / "assignments.csv").open("w", encoding="utf-8", newline="") as assignments, (
        tmp_path / "outcomes.csv"
    ).open("w", encoding="utf-8", newline="") as outcomes:
        assigned, observed = csv.writer(assignments), csv.writer(outcomes)
        assigned.writerow(["Enrollment ID", "Trial ID", "Reminder Group", "Assigned At"])
        observed.writerow(["Enrollment ID", "Trial ID", "Reminder Group", "Snapshot Date", "Course Completions 7d"])
        for arm, complete in (("standard", 6), ("new", 14)):
            for index in range(20):
                key = [f"{arm}-{index:02}", "orientation-subject", arm]
                assigned.writerow([*key, "2026-12-04"])
                observed.writerow([*key, "2026-12-11", int(index < complete)])

    output = tmp_path / "week"
    assert main(_command(tmp_path, output)) == 0
    row, = _rows(output / "weekly.csv")
    assert row["Metric"] == "7-day training completion"
    assert tuple(float(row[key]) for key in ("Control", "Treatment", "Change")) == pytest.approx((30, 70, 40))
    assert row["Assignment check"] == "IDs and arms matched"


def test_weekly_batch_preserves_day_first_cohort_and_snapshot(tmp_path):
    example = runpy.run_path(str(EXAMPLE.parent / "weekly-subscriptions.py"))
    example["write_example"](tmp_path)

    output = tmp_path / "week"
    assert main(_command(tmp_path, output)) == 0
    starts, revenue = _rows(output / "weekly.csv")
    assert starts["Metric"] == "7-day paid starts"
    assert [float(starts[key]) for key in ("Control", "Treatment", "Change")] == pytest.approx(
        [20, 100 / 3, 40 / 3],
    )
    assert [starts["Control units"], starts["Treatment units"]] == ["120", "120"]
    assert starts["Assignment check"] == "IDs and arms matched"
    assert float(revenue["Change"]) == pytest.approx((16 * 1299 - 349) / 12000)
    assert revenue["Overall decision"] == "Rollout criteria met"


def test_weekly_batch_reads_pipe_assignments_and_comma_outcomes(tmp_path):
    example = runpy.run_path(str(EXAMPLE.parent / "weekly-fare-notice.py"))
    inputs = tmp_path / "exports"
    example["write_example"](inputs)
    output, differences = tmp_path / "week", tmp_path / "differences.csv"
    assert main([
        "weekly-batch", "--assignments", str(inputs / "assignments.txt"),
        "--outcomes", str(inputs / "activations.csv"), "--batch", str(inputs / "weekly.json"),
        "--output", str(output), "--reconciliation-output", str(differences),
    ]) == 0
    row, = _rows(output / "weekly.csv")
    assert row["Metric"] == "7-day fare-cap activation"
    assert [row["Control units"], row["Treatment units"]] == ["100", "100"]
    assert [float(row[key]) for key in ("Control", "Treatment", "Change")] == [28, 51, 23]
    assert row["Assignment check"] == "IDs and arms matched"
    assert not differences.exists()


def test_weekly_batch_repairs_a_missing_id_from_pipe_assignments(tmp_path):
    example = runpy.run_path(str(EXAMPLE.parent / "weekly-fare-notice.py"))
    inputs = tmp_path / "exports"
    example["write_example"](inputs)
    assignments = inputs / "assignments.txt"
    assignments.write_text(
        assignments.read_text(encoding="utf-8").replace('"000001"', '"000001|été"'), encoding="utf-8-sig",
    )
    outcomes = inputs / "activations.csv"
    with outcomes.open(encoding="utf-8", newline="") as handle:
        header, *observed = csv.reader(handle)
    with outcomes.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(row for row in observed if row[0] != "000001")
    output, differences = tmp_path / "week", tmp_path / "differences.csv"
    assert main([
        "weekly-batch", "--assignments", str(assignments), "--outcomes", str(outcomes),
        "--batch", str(inputs / "weekly.json"), "--output", str(output), "--reconciliation-output", str(differences),
    ]) == 0
    row, = _rows(output / "weekly.csv")
    assert row["Overall decision"] == "Hold for incomplete outcomes"
    repair, = _rows(differences)
    assert repair == {
        "experiment_id": "fare-cap-notice", "unit_id": "000001|été", "issue": "missing_outcome", "assigned_arm": "control",
    }


def test_bad_second_export_row_leaves_no_partial_batch(tmp_path, capsys):
    inputs = tmp_path / "inputs"
    shutil.copytree(EXAMPLE, inputs)
    outcomes = inputs / "outcomes.csv"
    with outcomes.open("a", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerow([
            "late-bad-row", "ca-delivery-eta", "CA", "2026-12-07", "new", 1, "12,50", "0.00",
        ])
    output = tmp_path / "week"
    assert main(_command(inputs, output)) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "Experiment 'ca-delivery-eta': outcomes.csv: CSV line" in captured.err
    assert "column booked_sales_cad_7d: enter a finite number" in captured.err
    assert not output.exists()
    assert not list(tmp_path.glob(".weekly-*"))


@pytest.mark.parametrize("problem", ["duplicate experiment ID", "map experiment_id", "snapshot_date: Enter a valid date"])
def test_invalid_batch_fields_explain_how_to_fix_them(tmp_path, capsys, problem):
    inputs = tmp_path / "inputs"
    shutil.copytree(EXAMPLE, inputs)
    path = inputs / "weekly.json"
    batch = json.loads(path.read_text(encoding="utf-8"))
    if problem == "duplicate experiment ID":
        batch["experiments"][1]["experiment_id"] = batch["experiments"][0]["experiment_id"]
    elif problem == "map experiment_id":
        del batch["experiments"][1]["outcomes"]["experiment_id"]
    else:
        batch["snapshot_date"] = "12/32/2026"
    path.write_text(json.dumps(batch), encoding="utf-8-sig")
    output = tmp_path / "week"
    assert main(_command(inputs, output)) == 2
    assert problem in capsys.readouterr().err
    assert not output.exists()
