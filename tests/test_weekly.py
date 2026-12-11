"""Exercise the weekly handoff with reports from both analysis paths."""

import csv
import json
from pathlib import Path

import pytest

from abtest_workbench.cli import main
from abtest_workbench.weekly import write_weekly_reports


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
HEADERS = [
    "Experiment ID", "Snapshot date", "Metric", "Value unit", "Change unit",
    "Control units", "Treatment units", "Control", "Treatment", "Change",
    "Confidence (%)", "Lower bound", "Upper bound", "Required lower bound",
    "Metric check", "Assignment check", "Overall decision",
]


def _analyze(source, plan, assignments, output):
    command = ["analyze", "--input", str(source), "--config", str(plan), "--output", str(output)]
    if assignments is not None:
        command.extend(["--assignments", str(assignments)])
    assert main(command) == 0
    return output / "results.json"


@pytest.fixture
def ordinary_report(tmp_path):
    return _analyze(
        EXAMPLES / "experiment.csv", EXAMPLES / "experiment.json",
        EXAMPLES / "experiment-assignments.csv", tmp_path / "ordinary",
    )


def _weekly(output, *reports, format=None):
    command = ["weekly-report", "--output", str(output)]
    for experiment_id, snapshot, path in reports:
        command.extend(["--report", experiment_id, snapshot, str(path)])
    if format is not None:
        command.extend(["--format", format])
    return main(command)


def _csv_rows(path, *, batch_note=False):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == (HEADERS + ["Batch note"] if batch_note else HEADERS)
        return list(reader)


def test_weekly_csv_combines_checkout_warehouse_exports_with_plain_conversion(
    tmp_path, capsys, ordinary_report,
):
    prepared = tmp_path / "prepared"
    assert main([
        "prepare-exports", "--assignments", str(EXAMPLES / "warehouse-assigned.csv"),
        "--outcomes", str(EXAMPLES / "warehouse-7d.csv"),
        "--template", str(EXAMPLES / "warehouse-template.json"), "--output", str(prepared),
    ]) == 0
    guardrail_report = _analyze(
        prepared / "metrics.csv", EXAMPLES / "warehouse-plan.json",
        prepared / "ledger.csv", tmp_path / "guardrail",
    )
    capsys.readouterr()

    output = tmp_path / "weekly.csv"
    assert _weekly(
        output, ("ca-address-autofill", "11/30/2026", guardrail_report),
        ("checkout-layout", "2026-11-30", ordinary_report),
    ) == 0
    message = capsys.readouterr()
    lines = message.out.splitlines()
    assert lines[0] == "Weekly report ready: 3 metrics from 2 reports."
    assert lines[1] == "Decisions reported: Rollout criteria met (1), Evidence of a higher rate (1)."
    assert str(output).replace("\\", "/") in lines[-1].replace("\\", "/")
    assert not message.err

    conversion, revenue, ordinary = _csv_rows(output, batch_note=True)
    assert {row["Snapshot date"] for row in (conversion, revenue, ordinary)} == {"2026-11-30"}
    assert (conversion["Experiment ID"], revenue["Experiment ID"], ordinary["Experiment ID"]) == (
        "ca-address-autofill", "ca-address-autofill", "checkout-layout",
    )
    for row in (conversion, revenue):
        assert (row["Control units"], row["Treatment units"]) == ("900", "900")
        assert row["Assignment check"] == "IDs and arms matched"
        assert row["Overall decision"] == "Rollout criteria met"
        assert row["Metric check"] == "Pass"
        assert float(row["Confidence (%)"]) == 95
        assert row["Batch note"] == "Assigned November 16-22, 2026 (PT). 7-day follow-up. Snapshot November 30, 2026 (PT)."

    assert conversion["Metric"] == "7-day purchase conversion"
    # Paid-order counts read independently from the two raw export groups.
    assert float(conversion["Control"]) == pytest.approx(275 / 900 * 100, abs=0.01)
    assert float(conversion["Treatment"]) == pytest.approx(357 / 900 * 100, abs=0.01)
    assert float(conversion["Change"]) == pytest.approx((357 - 275) / 900 * 100, abs=0.01)
    # Individual Wilson intervals from R prop.test(correct = FALSE), combined by Newcombe.
    assert float(conversion["Lower bound"]) == pytest.approx(4.703857, abs=0.01)
    assert float(conversion["Upper bound"]) == pytest.approx(13.46899, abs=0.01)
    assert float(conversion["Required lower bound"]) == 0
    assert "point" in conversion["Change unit"].lower()
    assert conversion["Value unit"] == "Percent"

    # CAD totals are gross receipts less refunds, including zero-order customers.
    assert float(revenue["Control"]) == pytest.approx(21941.35 / 900, abs=0.01)
    assert float(revenue["Treatment"]) == pytest.approx(27476.35 / 900, abs=0.01)
    assert float(revenue["Change"]) == pytest.approx((27476.35 - 21941.35) / 900, abs=0.01)
    # R t.test on the joined per-customer net amounts.
    assert float(revenue["Lower bound"]) == pytest.approx(2.240508, abs=0.01)
    assert float(revenue["Upper bound"]) == pytest.approx(10.05949, abs=0.01)
    assert float(revenue["Required lower bound"]) == -1
    assert "CAD" in revenue["Value unit"] and "CAD" in revenue["Change unit"]

    assert ordinary["Metric"] == "Seven-day purchase conversion"
    assert (ordinary["Control units"], ordinary["Treatment units"]) == ("240", "240")
    assert ordinary["Required lower bound"] == "Not used"
    assert ordinary["Metric check"] == "See decision"
    assert ordinary["Overall decision"] == "Evidence of a higher rate"
    assert ordinary["Batch note"] == ""


def test_weekly_markdown_keeps_the_input_key_and_writes_one_file(tmp_path, ordinary_report):
    output = tmp_path / "handoff" / "weekly.md"
    assert _weekly(
        output, ("checkout|layout", "2026-11-30", ordinary_report), format="markdown",
    ) == 0
    assert list(output.parent.iterdir()) == [output]
    markdown = output.read_text(encoding="utf-8-sig")
    assert "checkout&#124;layout" in markdown
    assert "Evidence of a higher rate" in markdown
    assert "2026-11-30" in markdown
    assert "95" in markdown and "percentage points" in markdown
    assert "results.json" in markdown


def test_weekly_markdown_links_each_batch_to_its_report(tmp_path, ordinary_report):
    handoff = tmp_path / "handoff" / "weekly.md"
    first = ordinary_report.parent.rename(tmp_path / "Wallet #1") / ordinary_report.name
    second = tmp_path / "eta [2].json"
    data = json.loads(first.read_text(encoding="utf-8"))
    data["config"]["batch_note"] = "Assigned November 23-29 (PT). 7-day follow-up."
    first.write_text(json.dumps(data), encoding="utf-8")
    data["config"]["batch_note"] = "Assigned November 22-28 (PT). 7-day follow-up | CAD."
    second.write_text(json.dumps(data), encoding="utf-8-sig")

    assert _weekly(
        handoff, ("wallet", "2026-12-07", first), ("eta", "2026-12-07", second), format="markdown",
    ) == 0
    batches = [line for line in handoff.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]
    assert batches == [
        "- wallet (2026-12-07). Assigned November 23-29 (PT). 7-day follow-up. [Open report](../Wallet%20%231/index.html)",
        "- eta (2026-12-07). Assigned November 22-28 (PT). 7-day follow-up &#124; CAD. [Open results JSON](../eta%20%5B2%5D.json)",
    ]


def test_weekly_markdown_uses_mature_counts_from_saved_results(tmp_path, ordinary_report):
    result = json.loads(ordinary_report.read_text(encoding="utf-8"))
    result["provenance"]["cohort_counts"] = {
        "included": 1000, "matched_outcomes": 996, "immature": 80, "arm_mismatches": 1,
    }
    ordinary_report.write_text(json.dumps(result), encoding="utf-8")
    output = tmp_path / "weekly.md"

    assert _weekly(output, ("eta", "2026-12-11", ordinary_report), format="markdown") == 0
    markdown = output.read_text(encoding="utf-8")
    # The 1,000 mature assignments minus 996 with outcomes leave 4 missing.
    # Neither immature assignments nor an arm mismatch changes that subtraction.
    assert (
        "- eta (2026-12-11). 996/1,000 mature assignments matched by ID, 4 missing outcomes. "
        "[Open report](ordinary/index.html)"
    ) in markdown


def test_weekly_rejects_matched_counts_above_the_mature_cohort(tmp_path, capsys, ordinary_report):
    result = json.loads(ordinary_report.read_text(encoding="utf-8"))
    result["provenance"]["cohort_counts"] = {"included": 2, "matched_outcomes": 3}
    ordinary_report.write_text(json.dumps(result), encoding="utf-8")
    output = tmp_path / "weekly.md"

    assert _weekly(output, ("eta", "2026-12-11", ordinary_report), format="markdown") == 2
    error = capsys.readouterr().err
    assert "results.json" in error and "cohort_counts.matched_outcomes cannot exceed included" in error
    assert not output.exists()


def test_batch_handoff_omits_empty_columns_and_lists_shared_snapshot_once(tmp_path, ordinary_report):
    csv_output, md_output = tmp_path / "week.csv", tmp_path / "week.md"
    entries = [("checkout", "2026-12-07", str(ordinary_report))]
    assert write_weekly_reports(entries, csv_output, md_output) == ({"Evidence of a higher rate": 1}, 1)
    with csv_output.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    row, = rows
    assert list(row) == [header for header in HEADERS if header not in {"Required lower bound", "Metric check"}]
    assert float(row["Change"]) == pytest.approx(100 * (76 - 39) / 240)
    markdown = md_output.read_text(encoding="utf-8")
    assert markdown.count("2026-12-07") == 1
    assert "| Experiment ID | Metric |" in markdown
    assert "- checkout [Open report](ordinary/index.html)" in markdown


def test_batch_handoff_combines_scope_and_note_and_keeps_existing_output(tmp_path, ordinary_report):
    data = json.loads(ordinary_report.read_text(encoding="utf-8"))
    data["batch_scope"] = "Assigned 2026-11-23 through 2026-11-29. Follow-up 7 days."
    data["config"]["batch_note"] = 'Includes checkout, "mobile" segment.'
    ordinary_report.write_text(json.dumps(data), encoding="utf-8")
    csv_output, md_output = tmp_path / "week.csv", tmp_path / "week.md"
    entries = [("checkout", "2026-12-07", str(ordinary_report))]
    md_output.write_text("prior content\n", encoding="utf-8")
    with pytest.raises(ValueError, match="week.md already exists"):
        write_weekly_reports(entries, csv_output, md_output)
    assert not csv_output.exists()
    assert md_output.read_text(encoding="utf-8") == "prior content\n"

    md_output = tmp_path / "new.md"
    write_weekly_reports(entries, csv_output, md_output)
    with csv_output.open(encoding="utf-8-sig", newline="") as file:
        row, = csv.DictReader(file)
    assert row["Batch note"] == data["batch_scope"] + " " + data["config"]["batch_note"]
    assert row["Batch note"] in md_output.read_text(encoding="utf-8")


def test_weekly_utf8_csv_keeps_an_experiment_on_distinct_snapshots(tmp_path, ordinary_report):
    output = tmp_path / "weekly.csv"
    identifier = "checkout-é-001"
    assert _weekly(
        output, (identifier, "2026/11/29", ordinary_report),
        (identifier, "2026-11-30", ordinary_report),
    ) == 0
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    assert [(row["Experiment ID"], row["Snapshot date"]) for row in _csv_rows(output)] == [
        (identifier, "2026-11-29"),
        (identifier, "2026-11-30"),
    ]


def test_weekly_holds_when_mature_assignments_have_missing_outcomes(tmp_path):
    assignments = tmp_path / "ledger.csv"
    ledger = (EXAMPLES / "checkout-assignments.csv").read_text(encoding="utf-8-sig")
    with assignments.open("w", encoding="utf-8") as file:
        file.write(ledger + "missing-c,control,2026-11-23T00:00:00Z\n")
        file.write("missing-t,treatment,2026-11-23T00:00:00Z\n")
    result = _analyze(
        EXAMPLES / "checkout-metrics-7d.csv", EXAMPLES / "checkout-plan.json", assignments,
        tmp_path / "hold",
    )
    output = tmp_path / "hold.csv"
    assert _weekly(output, ("test-checkout", "2026-11-30", result)) == 0
    primary, revenue = _csv_rows(output, batch_note=True)
    for row in (primary, revenue):
        assert row["Assignment check"] == "Missing outcomes"
        assert row["Overall decision"] == "Hold for incomplete outcomes"
        assert row["Metric check"] == "Unavailable"
        assert row["Lower bound"] == "Unavailable"
        assert row["Upper bound"] == "Unavailable"
    assert revenue["Change"] == "Unavailable"


def test_weekly_keeps_a_passing_bound_above_its_floor_when_displayed(tmp_path):
    result = _analyze(
        EXAMPLES / "checkout-metrics-7d.csv", EXAMPLES / "checkout-plan.json",
        EXAMPLES / "checkout-assignments.csv", tmp_path / "guardrail",
    )
    data = json.loads(result.read_text(encoding="utf-8"))
    data["revenue_guardrail"].update(ci_lower=-1 + 2e-11, status="Pass")
    data["decision"]["status"] = "Rollout criteria met"
    result.write_text(json.dumps(data), encoding="utf-8")
    report = ("test-checkout", "2026-11-30", result)

    csv_output = tmp_path / "weekly.csv"
    assert _weekly(csv_output, report) == 0
    _, revenue = _csv_rows(csv_output, batch_note=True)
    assert float(revenue["Lower bound"]) > float(revenue["Required lower bound"])

    markdown_output = tmp_path / "weekly.md"
    assert _weekly(markdown_output, report, format="markdown") == 0
    row = next(line for line in markdown_output.read_text(encoding="utf-8").splitlines() if "Revenue guardrail" in line)
    change, check = row.split("|")[6:8]
    lower = change.split("(")[1].split(" to ")[0]
    floor = check.split("&gt; ")[1].split(")")[0]
    assert float(lower) > float(floor)


def test_weekly_plain_conversion_preserves_unverified_assignment_status(tmp_path):
    result = _analyze(
        EXAMPLES / "experiment.csv", EXAMPLES / "experiment.json", None, tmp_path / "unverified",
    )
    output = tmp_path / "weekly.csv"
    assert _weekly(output, ("checkout-layout", "2026-11-30", result)) == 0
    row, = _csv_rows(output)
    assert row["Assignment check"] == "Full cohort unverified"
    assert row["Overall decision"] == "Evidence of a higher rate"


def test_weekly_distinguishes_matched_ids_from_an_allocation_mismatch(tmp_path):
    config = json.loads((EXAMPLES / "experiment.json").read_text(encoding="utf-8"))
    config["treatment_share"] = 0.4
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(config), encoding="utf-8")
    report = _analyze(
        EXAMPLES / "experiment.csv", plan, EXAMPLES / "experiment-assignments.csv",
        tmp_path / "allocation",
    )
    output = tmp_path / "weekly.csv"
    assert _weekly(output, ("checkout-layout", "2026-11-30", report)) == 0
    row, = _csv_rows(output)
    assert row["Assignment check"] == "IDs and arms matched / allocation mismatch"
    assert row["Overall decision"] == "Hold for assignment audit"
    assert row["Lower bound"] == "Unavailable"


def test_weekly_duplicate_id_and_snapshot_leave_existing_file_intact(
    tmp_path, capsys, ordinary_report,
):
    output = tmp_path / "weekly.csv"
    output.write_text("prior content\n", encoding="utf-8")
    assert _weekly(
        output, ("checkout-layout", "2026-11-30", ordinary_report),
        ("checkout-layout", "11/30/2026", ordinary_report),
    ) == 2
    assert output.read_text(encoding="utf-8") == "prior content\n"
    error = capsys.readouterr().err
    assert "checkout-layout" in error
    assert "2026-11-30" in error


def test_weekly_does_not_overwrite_an_existing_file(tmp_path, capsys, ordinary_report):
    output = tmp_path / "weekly.csv"
    output.write_text("prior content\n", encoding="utf-8")
    assert _weekly(output, ("checkout-layout", "2026-11-30", ordinary_report)) == 2
    assert output.read_text(encoding="utf-8") == "prior content\n"
    error = capsys.readouterr().err
    assert output.name in error and "already exists" in error


def test_weekly_rejects_unusable_snapshot_and_results_inputs(tmp_path, capsys, ordinary_report):
    output = tmp_path / "weekly.csv"
    assert _weekly(output, ("checkout-layout", "2026-02-30", ordinary_report)) == 2
    error = capsys.readouterr().err
    assert "2026-02-30" in error and "date" in error.lower()
    assert not output.exists()

    broken = tmp_path / "broken.json"
    broken.write_text('{\n"primary": ,\n}', encoding="utf-8-sig")
    assert _weekly(output, ("checkout-layout", "2026-11-30", broken)) == 2
    error = capsys.readouterr().err
    assert broken.name in error and "line 2" in error and "column" in error
    assert not output.exists()


def test_weekly_accepts_the_previous_independent_results_schema(tmp_path, ordinary_report):
    previous = tmp_path / "previous.json"
    data = json.loads(ordinary_report.read_text(encoding="utf-8"))
    data["schema_version"] = 2
    data["primary"].pop("outcomes_suppressed")
    previous.write_text(json.dumps(data), encoding="utf-8-sig")
    output = tmp_path / "weekly.csv"
    assert _weekly(output, ("checkout-layout", "2026-11-30", previous)) == 0
    row, = _csv_rows(output)
    assert float(row["Change"]) == pytest.approx(15.42, abs=0.01)
    assert row["Assignment check"] == "IDs and arms matched"


def test_weekly_rejects_wrong_report_schema(tmp_path, capsys, ordinary_report):
    wrong = tmp_path / "wrong.json"
    data = json.loads(ordinary_report.read_text(encoding="utf-8"))
    data["schema_version"] = 999
    wrong.write_text(json.dumps(data), encoding="utf-8-sig")
    output = tmp_path / "weekly.csv"
    assert _weekly(output, ("checkout-layout", "2026-11-30", wrong)) == 2
    error = capsys.readouterr().err
    assert wrong.name in error and "schema" in error.lower()
    assert not output.exists()
