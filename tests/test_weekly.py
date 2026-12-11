"""Exercise the weekly handoff with reports from both analysis paths."""

import csv
import json
from pathlib import Path

import pytest

from abtest_workbench.cli import main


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


def _csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == HEADERS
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

    conversion, revenue, ordinary = _csv_rows(output)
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
    primary, revenue = _csv_rows(output)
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
    _, revenue = _csv_rows(csv_output)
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
