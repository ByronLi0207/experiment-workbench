"""Verify design gates and both export formats through the CLI."""

import csv
import hashlib
import json
import os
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


def test_analyze_without_config_reports_exploratory_inference(tmp_path, capsys):
    data = export(tmp_path, [
        (f"{arm}{index}", arm, int(index < events))
        for arm, events in (("control", 20), ("treatment", 45))
        for index in range(100)
    ])
    output = tmp_path / "exploratory"
    assert main(["analyze", "--input", str(data), "--output", str(output)]) == 0
    result = results_at(output)
    assert result["alpha"] == 0.05
    assert result["config"] is None and result["planning"] is None
    assert result["srm"]["applicable"] is False
    assert result["decision"]["status"] == "No pre-registered plan"
    assert result["primary"]["inference_status"] == "exploratory"
    assert result["primary"]["effect"] == pytest.approx(0.25)
    assert result["primary"]["p_value"] < 0.05
    assert "No pre-registered plan" in capsys.readouterr().out
    html = (output / "index.html").read_text(encoding="utf-8")
    pdf = " ".join(page.extract_text() for page in PdfReader(output / "executive-summary.pdf").pages)
    for report in (html, pdf):
        assert "No pre-registered plan" in report
        assert "Exploratory" in report
        assert "Plan details" not in report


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


def test_sparse_plan_cli_warns_before_using_saved_plan(tmp_path, capsys):
    config = tmp_path / "rare.json"
    assert main(["plan", "--baseline", "0.001", "--lift", "0.010", "--config-output", str(config)]) == 0
    summary = capsys.readouterr().out
    assert "Plan for 1,871 units" in summary
    warning = "Sparse planning cells make the normal approximation unreliable."
    assert warning in summary
    assert summary.index(warning) < summary.index("with analyze --config")

    assert main(["plan", "--baseline", "0.001", "--lift", "0.010", "--details"]) == 0
    assert json.loads(capsys.readouterr().out)["sparse"] is True


@pytest.mark.parametrize("repeat", [("--power", "0.80"), ("--power=0.80",), ("--pow", "0.80")])
def test_plan_cli_rejects_repeated_scalar_option(tmp_path, capsys, repeat):
    config = tmp_path / "twice.json"
    with pytest.raises(SystemExit) as error:
        main([
            "plan", "--baseline", "0.10", "--lift", "0.02", "--power", "0.90",
            *repeat, "--config-output", str(config),
        ])
    assert error.value.code == 2
    assert "--power" in capsys.readouterr().err
    assert not config.exists()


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
    assert "Did adjustment increase precision?" not in html
    pages = PdfReader(output / "executive-summary.pdf").pages
    assert "+12.50 pp" in pages[0].extract_text()
    pdf = "\n".join(page.extract_text() for page in pages)
    assert "Variance reduction" not in pdf
    assert "<summary>Plan details</summary>" in html
    assert "Plan details" in pdf
    assert "How many units for the next test?" not in pdf


def test_checkout_reports_cohort_verification_and_borderline_interval(tmp_path, capsys):
    rows = [
        (f"{prefix}{index:03}", arm, int(index <= events))
        for prefix, arm, events in (("c", "control", 22), ("t", "treatment", 36))
        for index in range(1, 241)
    ]
    data = export(tmp_path, rows)
    config = config_for(tmp_path, planned_total=480, absolute_lift=.045)
    assignments = tmp_path / "assignments.csv"
    assignments.write_text("unit_id,arm\n" + "".join(f"{uid},{arm}\n" for uid, arm, _ in rows))

    warning = "Full assignment cohort unverified."
    code, output = run(tmp_path, data, config)
    assert code == 0
    assert results_at(output)["srm"]["p_value"] == 1
    assert capsys.readouterr().out.startswith(f"{warning} Evidence of a higher rate: +5.83 pp")
    html = (output / "index.html").read_text()
    pdf = PdfReader(output / "executive-summary.pdf").pages[0].extract_text()
    assert f"<h2>{warning} Evidence of a higher rate</h2>" in html
    assert f"{warning} Evidence of a higher rate" in " ".join(pdf.split())

    code, output = run(tmp_path, data, config, name="verified", extra=("--assignments", str(assignments)))
    assert code == 0
    assert capsys.readouterr().out.startswith("Evidence of a higher rate: +5.83 pp")
    primary = results_at(output)["primary"]
    assert primary["p_value"] < .05 and primary["ci_lower"] < 0 < primary["ci_upper"]
    html = (output / "index.html").read_text().split("<h2>Allocation check</h2>")[0]
    pdf = PdfReader(output / "executive-summary.pdf").pages[0].extract_text().split("Allocation check")[0]
    for summary in (html, " ".join(pdf.split())):
        assert "0.04993127" in summary
        assert "Two-sided score p-value (alpha = 0.05)" in summary
        assert "95% Newcombe interval" in summary
        assert "-0.03 pp to 11.74 pp" in summary
        assert "The Newcombe interval includes zero." in summary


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
    output = tmp_path / "report-\u6d4b"
    completed = subprocess.run(
        [
            sys.executable, "-c", script, "analyze", "--input", str(data),
            "--config", str(config), "--output", str(output),
        ],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
    )
    assert completed.returncode == 0, completed.stderr
    assert str(output / "index.html") in completed.stdout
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


def test_analyze_summary_explains_outcome_count_shortfall(tmp_path, capsys):
    rows = [(f"{arm}-{index}", arm, index % 2) for arm in ("control", "treatment") for index in range(80)]
    code, _ = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=396))
    assert code == 0
    summary = capsys.readouterr().out
    assert "Fixed-horizon decision unavailable" in summary
    assert "The CSV contains 160 outcomes, and the plan calls for 396." in summary
    assert "one mature outcome per unit in the planned cohort" in summary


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


def test_paired_roster_reads_dispatch_headers(tmp_path, capsys):
    roster = tmp_path / "dispatch.csv"
    roster.write_text(
        "Premise ID,Guide allocation,Planned sequence\n"
        "00001,control,1\n00002,treatment,1\n00003,control,2\n00004,treatment,2\n",
        encoding="utf-8",
    )
    data = export(tmp_path, [("00001", "control", 0, 1), ("00002", "treatment", 1, 1)],
                  ("unit_id", "arm", "outcome", "pair_order"))
    differences = tmp_path / "differences.csv"
    code, output = run(tmp_path, data, config_for(tmp_path, design="randomized_pairs"), extra=(
        "--pair-roster", str(roster), "--pair-roster-unit-column", "Premise ID",
        "--pair-roster-arm-column", "Guide allocation", "--pair-roster-order-column", "Planned sequence",
        "--reconciliation-output", str(differences),
    ))
    assert code == 0
    result = results_at(output)
    assert result["assignment_audit"]["status"] == "complete"
    assert result["assignment_audit"]["pending_pairs"] == 1
    assert result["provenance"]["paired_roster_sha256"] == hashlib.sha256(roster.read_bytes()).hexdigest()
    assert not differences.exists()
    assert "No assignment differences found." in capsys.readouterr().out


def test_paired_outcomes_read_exported_monitoring_sequence(tmp_path, capsys):
    roster = tmp_path / "roster.csv"
    roster.write_text("unit_id,arm,pair_order\n00001,control,1\n00002,treatment,1\n", encoding="utf-8")
    data = export(tmp_path, [("00002", "treatment", 1, 1), ("00001", "control", 0, 1)],
                  ("unit_id", "arm", "outcome", "Monitoring sequence"))
    code, output = run(tmp_path, data, config_for(tmp_path, design="randomized_pairs"), extra=(
        "--pair-roster", str(roster), "--pair-order-column", "Monitoring sequence",
    ))
    assert code == 0
    result = results_at(output)
    assert result["assignment_audit"]["reconciled_pairs"] == 1
    assert result["input_columns"]["pair_order"] == "Monitoring sequence"
    assert "pair_order='Monitoring sequence'" in capsys.readouterr().out


def test_paired_column_overrides_win_and_canonical_headers_keep_priority(tmp_path):
    roster = tmp_path / "dispatch.csv"
    roster.write_bytes((
        "\ufeffunit_id,arm,pair_order,Premise ID,Guide allocation,Planned sequence\r\n"
        "00099,treatment,2,00001,control,1\r\n"
        "m\u00e8tre-02,control,2,m\u00e8tre-02,treatment,1\r\n"
    ).encode("utf-8"))
    data = tmp_path / "activations.csv"
    data.write_bytes((
        "\ufeffunit_id,user_id,arm,variant,outcome,converted,pair_order,Monitoring sequence\r\n"
        "00001,00099,control,treatment,0,1,2,1\r\n"
        "m\u00e8tre-02,other,treatment,control,1,0,2,1\r\n"
    ).encode("utf-8"))
    config = config_for(tmp_path, design="randomized_pairs")
    code, output = run(tmp_path, data, config, extra=(
        "--pair-roster", str(roster), "--pair-roster-unit-column", "Premise ID",
        "--pair-roster-arm-column", "Guide allocation", "--pair-roster-order-column", "Planned sequence",
        "--pair-order-column", "Monitoring sequence", "--include-pair-trace",
    ))
    assert code == 0
    result = results_at(output)
    assert result["input_columns"] == {
        "unit_id": "unit_id", "arm": "arm", "outcome": "outcome", "pair_order": "Monitoring sequence",
    }
    assert result["assignment_audit"]["status"] == "complete"
    assert result["assignment_audit"]["reconciled_pairs"] == 1
    assert result["primary"]["effect"] == 1.0


@pytest.mark.parametrize("side", ["roster", "outcomes"])
@pytest.mark.parametrize("order", ["", "1,0", "1_0", "9223372036854775808"])
def test_paired_mapped_order_rejects_invalid_integer_cells(tmp_path, capsys, side, order):
    roster_value, outcomes_value = (order, "1") if side == "roster" else ("1", order)
    roster = tmp_path / "dispatch.csv"
    roster.write_text(
        "unit_id,arm,pair_order,Planned sequence\n"
        f'00001,control,1,"{roster_value}"\n00002,treatment,1,1\n',
        encoding="utf-8",
    )
    data = export(
        tmp_path, [("00001", "control", 0, 1, outcomes_value),
                   ("00002", "treatment", 1, 1, 1)],
        ("unit_id", "arm", "outcome", "pair_order", "Monitoring sequence"),
    )
    code, output = run(tmp_path, data, config_for(tmp_path, design="randomized_pairs"), extra=(
        "--pair-roster", str(roster), "--pair-roster-order-column", "Planned sequence",
        "--pair-order-column", "Monitoring sequence",
    ))
    assert code == 2
    selected = "dispatch.csv: CSV line 2, column Planned sequence" if side == "roster" else (
        "data.csv: CSV line 2, column Monitoring sequence"
    )
    assert f"{selected}: enter a positive integer" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize("options,error", [
    (("--pair-roster-unit-column", "Unknown"), "Missing required headers (unknown)"),
    (("--pair-roster-arm-column", " unit_ID "), "Choose separate unit, arm and order headers"),
    (("--pair-order-column", "Unknown"), "--pair-order-column must name a header in the export"),
    (("--pair-order-column", " unit_ID "), "map the pair order to a separate column"),
])
def test_paired_explicit_header_errors_do_not_fall_back_to_canonical_columns(tmp_path, capsys, options, error):
    roster = tmp_path / "dispatch.csv"
    roster.write_text("unit_id,arm,pair_order\n00001,control,1\n00002,treatment,1\n", encoding="utf-8")
    data = export(tmp_path, [("00001", "control", 0, 1), ("00002", "treatment", 1, 1)],
                  ("unit_id", "arm", "outcome", "pair_order"))
    code, output = run(tmp_path, data, config_for(tmp_path, design="randomized_pairs"), extra=(
        "--pair-roster", str(roster), *options,
    ))
    assert code == 2
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_paired_mapped_sequence_identifies_incomplete_single_row(tmp_path, capsys):
    data = export(tmp_path, [("00001", "control", 0, 1)], ("unit_id", "arm", "outcome", "Monitoring sequence"))
    code, output = run(tmp_path, data, config_for(tmp_path, design="randomized_pairs"),
                       extra=("--pair-order-column", "Monitoring sequence"))
    assert code == 2
    assert "CSV line 2, column 'Monitoring sequence': pair_order 1 has no treatment outcome" in capsys.readouterr().err
    assert not output.exists()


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
        assert "score p-value" not in rendered
        assert "Newcombe interval" not in rendered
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


def test_reconciliation_export_keeps_unit_ids_out_of_reports(tmp_path, capsys):
    data = tmp_path / "outcomes.csv"
    data.write_bytes(
        b"\xef\xbb\xbf UNIT_ID , ARM , OUTCOME , COVARIATE , region\r\n"
        b'checkout-foreign,TREATMENT,1,"1,250.00",web\r\n\r\n'
        b'checkout-flipped,CONTROL,0,"2,400.00",web\r\n'
        b"checkout-matched,control,0,0,web\r\n"
    )
    ledger = tmp_path / "assignments.csv"
    ledger.write_bytes(
        b"\xef\xbb\xbf Unit_ID , aRM , cohort\r\n"
        b"checkout-missing,treatment,eligible\r\n\r\n"
        b"checkout-flipped, Treatment ,eligible\r\n"
        b"checkout-matched,control,eligible\r\n"
    )
    differences = tmp_path / "differences.csv"
    config = config_for(tmp_path, planned_total=4)
    options = ("--assignments", str(ledger), "--reconciliation-output", str(differences))

    code, output = run(tmp_path, data, config, extra=options)
    assert code == 0
    assert capsys.readouterr().out.splitlines()[0] == (
        "Hold for assignment reconciliation: observed lift unavailable"
    )
    with differences.open(newline="", encoding="utf-8") as file:
        header, *records = csv.reader(file)
    assert header == ["unit_id", "issue", "assigned_arm", "observed_arm"]
    assert sorted(records) == [
        ["checkout-flipped", "arm_mismatch", "treatment", "control"],
        ["checkout-foreign", "unexpected_outcome", "", "treatment"],
        ["checkout-missing", "missing_outcome", "treatment", ""],
    ]
    assert differences.stat().st_mode & 0o077 == 0
    result = results_at(output)
    assert result["primary"]["p_value"] is None
    assert result["assignment_audit"]["missing_outcomes"] == 1
    assert result["assignment_audit"]["unexpected_outcomes"] == 1
    assert result["assignment_audit"]["arm_mismatches"] == 1
    public = (
        (output / "index.html").read_text(encoding="utf-8"),
        (output / "results.json").read_text(encoding="utf-8"),
        " ".join(page.extract_text() for page in PdfReader(output / "executive-summary.pdf").pages),
    )
    for rendered in public:
        assert all(unit_id not in rendered for unit_id, *_ in records)

    saved = differences.read_bytes()
    code, output = run(tmp_path, data, config, name="second-report", extra=options)
    assert code == 2
    assert "differences.csv" in capsys.readouterr().err
    assert differences.read_bytes() == saved
    assert not output.exists()


def test_continuous_reconciliation_requires_fresh_path_even_without_differences(tmp_path, capsys):
    examples = Path(__file__).resolve().parents[1] / "examples"
    differences = tmp_path / "reconciliation.csv"
    options = ["analyze-continuous", "--metric-column", "net_revenue"]
    assert main([
        *options, "--input", str(examples / "reconciliation-outcomes.csv"), "--reconciliation-output", str(differences),
        "--assignments", str(examples / "reconciliation-assignments.csv"),
    ]) == 0
    original = differences.read_bytes()
    assert b"acct-208,arm_mismatch,treatment,control" in original
    capsys.readouterr()

    data = examples / "revenue-per-user.csv"
    ledger = tmp_path / "clean.csv"
    with data.open(encoding="utf-8", newline="") as source, ledger.open("w", encoding="utf-8", newline="") as target:
        csv.writer(target).writerows(row[:2] for row in csv.reader(source))
    arguments = [*options, "--input", str(data), "--assignments", str(ledger)]
    assert main([*arguments, "--reconciliation-output", str(differences)]) == 2
    assert "reconciliation.csv already exists. Choose a new path for --reconciliation-output." in capsys.readouterr().err
    assert differences.read_bytes() == original

    fresh = tmp_path / "fresh.csv"
    arguments += ["--reconciliation-output", str(fresh)]
    assert main(arguments) == 0
    assert "No assignment differences found. No reconciliation CSV was written." in capsys.readouterr().out
    assert not fresh.exists()

    assert main([*arguments, "--details"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["effect"] == 50
    assert "No assignment differences found. No reconciliation CSV was written." in output.err
    assert not fresh.exists()


def test_duplicate_reconciliation_exports_one_row_per_unit_before_rejecting(tmp_path, capsys):
    data = tmp_path / "outcomes.csv"
    data.write_bytes(b"unit_id,arm,outcome\r\nshared,control,1\r\n\r\nshared,treatment,0\r\n")
    ledger = tmp_path / "assignments.csv"
    ledger.write_text("unit_id,arm\nshared,control\nshared,treatment\n", encoding="utf-8")
    differences = tmp_path / "duplicates.csv"
    code, output = run(
        tmp_path, data, config_for(tmp_path),
        extra=("--assignments", str(ledger), "--reconciliation-output", str(differences)),
    )

    assert code == 2
    assert not output.exists()
    assert "outcomes.csv: CSV line 4, column unit_id: duplicate unit_id" in capsys.readouterr().err
    with differences.open(newline="", encoding="utf-8") as file:
        record, = csv.DictReader(file)
    assert record["unit_id"] == "shared"
    assert set(record["issue"].split("|")) == {"duplicate_assignment", "duplicate_outcome"}
    assert record["assigned_arm"] == record["observed_arm"] == "control|treatment"


def test_paired_reconciliation_checks_observed_prefix_only(tmp_path, capsys):
    rows = [
        ("pair-1-c", "control", 0, 1), ("pair-1-t", "treatment", 1, 1),
        ("pair-2-c", "control", 0, 2), ("pair-2-t", "treatment", 1, 2),
        ("pair-3-c", "control", 0, 3), ("pair-3-t", "treatment", 1, 3),
    ]
    roster = tmp_path / "roster.csv"
    roster.write_text(
        "unit_id,arm,pair_order\n" + "".join(f"{unit},{arm},{order}\n" for unit, arm, _, order in rows),
        encoding="utf-8",
    )
    columns = ("unit_id", "arm", "outcome", "pair_order")
    config = config_for(tmp_path, design="randomized_pairs")
    differences = tmp_path / "paired-differences.csv"
    options = ("--pair-roster", str(roster), "--reconciliation-output", str(differences))

    code, output = run(tmp_path, export(tmp_path, rows[:2], columns), config, extra=options)
    assert code == 0
    assert results_at(output)["assignment_audit"]["pending_pairs"] == 2
    assert not differences.exists()

    code, output = run(
        tmp_path, export(tmp_path, rows[:3], columns), config, name="broken-prefix", extra=options,
    )
    assert code == 2
    assert "pair_order 2 has no treatment outcome" in capsys.readouterr().err
    assert not output.exists()
    with differences.open(newline="", encoding="utf-8") as file:
        assert list(csv.DictReader(file)) == [
            {"unit_id": "pair-2-t", "issue": "missing_outcome", "assigned_arm": "treatment", "observed_arm": ""},
        ]


def test_paired_reconciliation_reports_unit_order_mismatches(tmp_path):
    roster = tmp_path / "roster.csv"
    roster.write_text(
        "unit_id,arm,pair_order\nc1,control,1\nt1,treatment,1\nc2,control,2\nt2,treatment,2\n",
        encoding="utf-8",
    )
    data = export(
        tmp_path, [("c2", "control", 0, 1), ("t1", "treatment", 1, 1),
                   ("c1", "control", 0, 2), ("t2", "treatment", 1, 2)],
        ("unit_id", "arm", "outcome", "pair_order"),
    )
    differences = tmp_path / "pair-order-differences.csv"
    code, output = run(
        tmp_path, data, config_for(tmp_path, design="randomized_pairs"),
        extra=("--pair-roster", str(roster), "--reconciliation-output", str(differences)),
    )
    assert code == 0
    result = results_at(output)
    assert result["assignment_audit"]["order_mismatches"] == 2
    assert result["sequential"] is None
    with differences.open(newline="", encoding="utf-8") as file:
        _, *records = csv.reader(file)
    assert sorted(records) == [
        ["c1", "pair_order_mismatch", "control", "control"],
        ["c2", "pair_order_mismatch", "control", "control"],
    ]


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


def test_underflowed_score_tail_does_not_cross_tiny_alpha(tmp_path):
    rows = [
        (f"{arm}-{index}", arm, int(index < events))
        for arm, events in (("control", 78), ("treatment", 922))
        for index in range(1000)
    ]
    data = export(tmp_path, rows)
    config = config_for(tmp_path, planned_total=len(rows), absolute_lift=.2, alpha=1e-320)
    assignments = tmp_path / "ultra-ledger.csv"
    with assignments.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("unit_id", "arm"))
        writer.writerows((unit_id, arm) for unit_id, arm, _ in rows)

    code, output = run(tmp_path, data, config, extra=("--assignments", str(assignments)))
    assert code == 0
    result = results_at(output)
    assert result["primary"]["p_value"] == pytest.approx(9.145011392767e-312, rel=1e-10, abs=0)
    assert result["decision"]["status"] == "Inconclusive at the planned horizon"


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
