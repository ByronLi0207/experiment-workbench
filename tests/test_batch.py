"""Exercise the weekly command from shared warehouse exports to the handoff."""

import csv
import json
import shutil
from pathlib import Path

import pytest

from abtest_workbench.cli import main


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "weekly-checkout"


def _command(inputs, output):
    return [
        "weekly-batch", "--assignments", str(inputs / "assignments.csv"), "--outcomes", str(inputs / "outcomes.csv"),
        "--batch", str(inputs / "weekly.json"), "--output", str(output),
    ]


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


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
