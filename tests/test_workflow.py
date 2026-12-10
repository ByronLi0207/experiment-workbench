"""Verify design gates and both export formats through the CLI."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader

from abtest_workbench.cli import main


def config_for(tmp_path, **overrides):
    config = {
        "experiment": "A/B <checkout>",
        "metric": "Purchase",
        "baseline_rate": 0.10,
        "absolute_lift": 0.02,
        **overrides,
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def export(tmp_path, rows, columns=("unit_id", "arm", "outcome")):
    path = tmp_path / "data.csv"
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)
    return path


def run(tmp_path, data, config, *, name="report", extra=()):
    output = tmp_path / name
    code = main(["analyze", "--input", str(data), "--config", str(config), "--output", str(output), *extra])
    return code, output


def results_at(output):
    return json.loads((output / "results.json").read_text(encoding="utf-8"))


def test_binary_planning_config_runs_directly_in_analysis(tmp_path):
    config = tmp_path / "plan.json"
    assert main([
        "plan", "--baseline", "0.10", "--lift", "0.02", "--config-output", str(config),
        "--experiment", "Checkout", "--metric", "Purchase conversion",
    ]) == 0
    example = Path(__file__).resolve().parents[1] / "examples" / "experiment.csv"
    code, output = run(tmp_path, example, config)
    assert code == 0
    result = results_at(output)
    assert result["config"]["experiment"] == "Checkout"
    assert result["config"]["metric"] == "Purchase conversion"
    assert result["config"]["planned_total"] == 7682
    assert result["decision"]["status"] == "Fixed-horizon decision unavailable"


@pytest.mark.parametrize("details", [(), ("--details",)], ids=["plain-text", "json"])
def test_planning_summary_explains_how_to_save_config(tmp_path, capsys, details):
    assert main(["plan", "--baseline", "0.10", "--lift", "0.02", *details]) == 0
    summary = tmp_path / "summary.json"
    summary.write_text(capsys.readouterr().out, encoding="utf-8")
    data = export(tmp_path, [("c1", "control", 0), ("t1", "treatment", 1)])
    code, output = run(tmp_path, data, summary)
    assert code == 2
    assert not output.exists()
    message = capsys.readouterr().err
    assert "plan --config-output" in message and "analyze --config" in message


def test_binary_plan_config_applies_analysis_minimum_and_protects_existing_file(tmp_path, capsys):
    config = tmp_path / "plan.json"
    arguments = ["plan", "--baseline", ".01", "--lift", ".98", "--alpha", ".2", "--power", ".3"]
    assert main([*arguments, "--config-output", str(config)]) == 0
    saved = config.read_text(encoding="utf-8")
    assert json.loads(saved)["planned_total"] == 4
    assert "4 units" in capsys.readouterr().out

    assert main([*arguments, "--config-output", str(config), "--metric", "Different metric"]) == 2
    assert "plan.json" in capsys.readouterr().err
    assert config.read_text(encoding="utf-8") == saved


def test_independent_decision_and_public_bundle(tmp_path):
    rows = [
        (f"c{index}", "control", int(index < 20)) for index in range(200)
    ] + [
        (f"t{index}", "treatment", int(index < 45)) for index in range(200)
    ]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=400))
    assert code == 0
    result = results_at(output)
    assert result["decision"]["status"] == "Evidence of a higher rate"
    assert result["primary"]["effect"] == 0.125
    assert str(tmp_path) not in (output / "results.json").read_text(encoding="utf-8")
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "A/B &lt;checkout&gt;" in html
    assert "+12.50 pp" in html
    pages = PdfReader(output / "executive-summary.pdf").pages
    assert "+12.50 pp" in pages[0].extract_text()
    assert "Sample-size planning" in "\n".join(page.extract_text() for page in pages)


def test_chartless_cli_analysis_does_not_load_matplotlib(tmp_path):
    data = export(tmp_path, [("c1", "control", 0), ("t1", "treatment", 0)])
    config = config_for(tmp_path)
    script = (
        "import sys\n"
        "from abtest_workbench.cli import main\n"
        "code = main(sys.argv[1:])\n"
        "assert 'matplotlib' not in sys.modules\n"
        "raise SystemExit(code)\n"
    )
    output = tmp_path / "report"
    completed = subprocess.run(
        [
            sys.executable, "-c", script, "analyze", "--input", str(data),
            "--config", str(config), "--output", str(output),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert (output / "executive-summary.pdf").is_file()


def test_missing_horizon_and_srm_gate(tmp_path):
    rows = [(f"c{index}", "control", index % 2) for index in range(300)]
    rows += [(f"t{index}", "treatment", index % 2) for index in range(50)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=350))
    assert code == 0
    assert results_at(output)["decision"]["status"] == "Hold for assignment audit"

    balanced = rows[:50] + rows[-50:]
    code, output = run(tmp_path, export(tmp_path, balanced), config_for(tmp_path), name="balanced")
    assert code == 0
    assert results_at(output)["decision"]["status"] == "Fixed-horizon decision unavailable"


def test_paired_analysis_uses_ordinal_order_and_sharp_null(tmp_path):
    columns = ("unit_id", "arm", "outcome", "pair_order")
    rows = [(f"c{index}", "control", 0, index) for index in range(10, 0, -1)]
    rows += [(f"t{index}", "treatment", 1, index) for index in range(1, 11)]
    roster = tmp_path / "roster.csv"
    roster.write_text("unit_id,arm,pair_order\n" + "".join(f"{uid},{arm},{seq}\n" for uid, arm, _, seq in rows))
    extra = ("--pair-roster", str(roster))
    data = export(tmp_path, rows, columns)
    config = config_for(tmp_path, design="randomized_pairs")
    code, output = run(tmp_path, data, config, extra=(*extra, "--include-pair-trace"))
    assert code == 0
    result = results_at(output)
    assert result["sequential"]["first_crossing"] == 7
    assert result["decision"]["status"] == "Sequential threshold crossed"
    assert "sharp no-effect null" in result["decision"]["detail"]
    assert result["primary"]["p_value"] is None
    assert result["srm"]["applicable"] is False
    assert (output / "paired-monitoring.png").is_file()

    code, public = run(tmp_path, data, config, name="public", extra=extra)
    assert code == 0
    sequence = results_at(public)["sequential"]
    assert sequence["outcomes_suppressed"] and sequence["looks"] == []
    assert sequence["crossed"] is None
    assert sequence["first_crossing"] is None
    assert not (public / "paired-monitoring.png").exists()
    html = (public / "index.html").read_text()
    assert "Anytime p-value" not in html and "Monitoring trace" not in html
    assert "Small outcome cells" in html

    code, no_roster = run(tmp_path, data, config, name="no-roster")
    assert code == 0
    assert results_at(no_roster)["decision"]["tone"] == "hold"
    assert results_at(no_roster)["sequential"] is None

    code, _ = run(tmp_path, export(tmp_path, rows[1:], columns), config, name="invalid", extra=extra)
    assert code == 2


def test_paired_report_before_first_completed_pair_shows_validated_roster(tmp_path):
    roster = tmp_path / "roster.csv"
    roster.write_text("unit_id,arm,pair_order\nc1,control,1\nt1,treatment,1\n")
    data = export(tmp_path, [], ("unit_id", "arm", "outcome", "pair_order"))
    config = config_for(tmp_path, design="randomized_pairs")
    code, output = run(tmp_path, data, config, extra=("--pair-roster", str(roster)))
    assert code == 0
    assert results_at(output)["assignment_audit"]["pending_pairs"] == 1
    html = (output / "index.html").read_text()
    pages = PdfReader(output / "executive-summary.pdf").pages
    pdf = " ".join(word for page in pages for word in page.extract_text().split())
    for report in (html, pdf):
        assert "wait for both outcomes in the first planned pair" in report
        assert "requires a reconciled predeclared pair roster" not in report


@pytest.mark.parametrize(
    "additional_rows,line,diagnosis",
    [
        ("c2,control,0,2\r\n", 5, "pair_order 2 has no treatment outcome"),
        (
            "c3,control,1,3\r\nt3,treatment,1,3\r\n",
            5,
            "missing control outcome for pair_order 2 before pair_order 3",
        ),
        ("c2,control,0,2\r\nt2,treatment,0,2\r\nc3,control,1,2\r\n", 7, "duplicate control outcome for pair_order 2"),
    ],
)
def test_paired_outcome_order_errors_point_to_physical_csv_lines(tmp_path, capsys, additional_rows, line, diagnosis):
    data = tmp_path / "data.csv"
    prefix = "unit_id,arm,outcome,pair_order\r\nc1,control,0,1\r\nt1,treatment,0,1\r\n\r\n"
    data.write_bytes((prefix + additional_rows).encode("utf-8"))
    config = config_for(tmp_path, design="randomized_pairs")
    code, output = run(tmp_path, data, config)
    assert code == 2
    assert f"CSV line {line}, column 'pair_order': {diagnosis}" in capsys.readouterr().err
    assert not output.exists()


def test_duplicate_units_rejected_before_writing_reports(tmp_path, capsys):
    rows = [("same", "control", 1), ("same", "treatment", 0)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=4))
    assert code == 2
    assert "duplicate unit_id" in capsys.readouterr().err
    assert not output.exists()


def test_horizon_hold_has_no_nominal_inference_in_any_format(tmp_path):
    rows = [(f"c{index}", "control", int(index < 20)) for index in range(200)]
    rows += [(f"t{index}", "treatment", int(index < 60)) for index in range(200)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=500))
    assert code == 0
    assert results_at(output)["primary"]["p_value"] is None
    assert results_at(output)["primary"]["ci_lower"] is None
    html = (output / "index.html").read_text()
    first_page = PdfReader(output / "executive-summary.pdf").pages[0].extract_text()
    for rendered in (html, first_page):
        assert "Fixed-sample p-value" not in rendered
        assert "Observed lift (descriptive)" in rendered


def test_existing_bundle_is_unchanged_after_reused_path(tmp_path, capsys):
    existing = tmp_path / "report"
    existing.mkdir()
    chart = existing / "false-positive-rates.png"
    chart.write_bytes(b"existing benchmark")
    rows = [(f"c{index}", "control", index % 2) for index in range(12)]
    rows += [(f"t{index}", "treatment", index % 2) for index in range(12)]
    code, _ = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=24))
    assert code == 2
    assert "fresh directory" in capsys.readouterr().err
    assert {path.name for path in existing.iterdir()} == {chart.name}
    assert chart.read_bytes() == b"existing benchmark"


def test_render_failure_leaves_no_partial_bundle(tmp_path, monkeypatch):
    from abtest_workbench import report

    def fail_render(*args):
        raise OSError("test rendering failure")

    monkeypatch.setattr(report, "write_pdf", fail_render)
    rows = [(f"c{index}", "control", index % 2) for index in range(12)]
    rows += [(f"t{index}", "treatment", index % 2) for index in range(12)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=24))
    assert code == 2
    assert not output.exists()


def test_one_arm_export_and_assignment_ledger_are_actionable(tmp_path, capsys):
    data = export(tmp_path, [(f"c{index}", "control", index % 2) for index in range(12)])
    ledger = tmp_path / "assignments.csv"
    ledger.write_text(
        "unit_id,arm\n"
        + "".join(f"c{index},control\nt{index},treatment\n" for index in range(12)),
        encoding="utf-8",
    )
    code, output = run(
        tmp_path, data, config_for(tmp_path, planned_total=24), extra=("--assignments", str(ledger)),
    )
    assert code == 0
    assert "observed lift unavailable" in capsys.readouterr().out
    result = results_at(output)
    assert result["assignment_audit"]["missing_treatment"] == 12
    assert result["primary"]["effect"] is None and result["primary"]["p_value"] is None
    html = (output / "index.html").read_text()
    assert "Assignment ledger" in html
    assert "12 missing outcomes" in html


def test_sparse_planning_warning_is_visible(tmp_path):
    rows = [(f"c{index}", "control", index % 2) for index in range(12)]
    rows += [(f"t{index}", "treatment", index % 2) for index in range(12)]
    config = config_for(tmp_path, planned_total=24, baseline_rate=0.0001, absolute_lift=0.2)
    code, output = run(tmp_path, export(tmp_path, rows), config)
    assert code == 0
    assert results_at(output)["planning"]["min_expected_cell"] < 5
    html = (output / "index.html").read_text()
    pdf = "\n".join(page.extract_text() for page in PdfReader(output / "executive-summary.pdf").pages)
    for rendered in (html, pdf):
        assert "Smallest expected arm-by-outcome cell" in rendered
        assert "Sparse planning cells" in rendered


def test_shareable_bundle_omits_suppressed_segment_reference(tmp_path):
    rows = []
    for label, per_arm, events in (("Sparse label", 12, 2), ("Secondary", 25, 10), ("Broad", 50, 20)):
        for arm in ("control", "treatment"):
            rows.extend((f"unit-{len(rows)}", arm, int(index < events), label) for index in range(per_arm))
    data = export(tmp_path, rows, ("unit_id", "arm", "outcome", "segment"))
    config = config_for(tmp_path, planned_total=len(rows), segment_reference="Sparse label", min_segment_arm=5)
    code, output = run(tmp_path, data, config)
    assert code == 0
    html = (output / "index.html").read_text()
    numeric = (output / "results.json").read_text()
    pdf = "\n".join(page.extract_text() for page in PdfReader(output / "executive-summary.pdf").pages)
    for rendered in (html, numeric, pdf):
        assert "Sparse label" not in rendered
        assert "Secondary" not in rendered
        assert "Broad" in rendered


def test_sparse_cuped_holdout_keeps_primary_report(tmp_path):
    units = sorted((f"unit-{index}" for index in range(44)), key=lambda value: hashlib.sha256(value.encode()).digest())
    rows = [
        (unit, "control" if index % 2 == 0 else "treatment", int(index % 4 < 2), index % 7)
        for index, unit in enumerate(units)
    ]
    data = export(tmp_path, rows, ("unit_id", "arm", "outcome", "covariate"))
    config = config_for(tmp_path, planned_total=44, pilot_share=0.91)
    code, output = run(tmp_path, data, config)
    assert code == 0
    result = results_at(output)
    assert result["primary"]["p_value"] is not None
    assert result["cuped_status"]["status"] == "descriptive_only"
    assert result["cuped"]["analysis_n"] == 4
    for key in ("raw", "adjusted"):
        assert result["cuped"][key]["p_value"] is None
        assert result["cuped"][key]["ci_lower"] is None
    notice = "Nominal CUPED tests and intervals are unavailable"
    assert notice in (output / "index.html").read_text()
    assert notice in " ".join(PdfReader(output / "executive-summary.pdf").pages[0].extract_text().split())


@pytest.mark.parametrize(
    ("name", "expected_scope"),
    [("experiment", "assignment_ledger"), ("paired", "paired_roster")],
)
def test_checked_in_examples_run_offline(tmp_path, name, expected_scope):
    examples = Path(__file__).resolve().parents[1] / "examples"
    if name == "experiment":
        extra = ("--assignments", str(examples / "experiment-assignments.csv"))
    else:
        extra = ("--pair-roster", str(examples / "paired-roster.csv"))
    code, output = run(tmp_path, examples / f"{name}.csv", examples / f"{name}.json", extra=extra)
    assert code == 0
    result = results_at(output)
    assert result["assignment_audit"]["scope"] == expected_scope
    assert result["decision"]["tone"] != "hold"
    if name == "paired":
        assert result["sequential"]["crossed"]
        assert result["sequential"]["looks"] == []
        assert result["sequential"]["first_crossing"] is None
    assert (output / "index.html").is_file()
    first_page = PdfReader(output / "executive-summary.pdf").pages[0].extract_text()
    assert result["decision"]["status"] in first_page
