"""Verify design gates and both export formats through the CLI."""

import csv
import json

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


def run(tmp_path, data, config):
    output = tmp_path / "report"
    code = main(["analyze", "--input", str(data), "--config", str(config), "--output", str(output)])
    return code, output


def results_at(output):
    return json.loads((output / "results.json").read_text(encoding="utf-8"))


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
    pdf = PdfReader(output / "executive-summary.pdf")
    assert len(pdf.pages) == 2
    assert "+12.50 pp" in pdf.pages[0].extract_text()
    assert "Sample-size planning" in pdf.pages[1].extract_text()


def test_missing_horizon_and_srm_gate(tmp_path):
    rows = [(f"c{index}", "control", index % 2) for index in range(300)]
    rows += [(f"t{index}", "treatment", index % 2) for index in range(50)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=350))
    assert code == 0
    assert results_at(output)["decision"]["status"] == "Hold for assignment audit"

    balanced = rows[:50] + rows[-50:]
    code, output = run(tmp_path, export(tmp_path, balanced), config_for(tmp_path))
    assert code == 0
    assert results_at(output)["decision"]["status"] == "Fixed-horizon decision unavailable"


def test_paired_analysis_uses_ordinal_order_and_sharp_null(tmp_path):
    columns = ("unit_id", "arm", "outcome", "pair_order")
    rows = [(f"c{index}", "control", 0, index) for index in range(10, 0, -1)]
    rows += [(f"t{index}", "treatment", 1, index) for index in range(1, 11)]
    code, output = run(tmp_path, export(tmp_path, rows, columns), config_for(tmp_path, design="randomized_pairs"))
    assert code == 0
    result = results_at(output)
    assert result["sequential"]["first_crossing"] == 7
    assert result["decision"]["status"] == "Sequential threshold crossed"
    assert "sharp no-effect null" in result["decision"]["detail"]
    assert result["primary"]["p_value"] is None
    assert result["srm"]["applicable"] is False

    code, _ = run(tmp_path, export(tmp_path, rows[1:], columns), config_for(tmp_path, design="randomized_pairs"))
    assert code == 2


def test_duplicate_units_rejected_before_writing_reports(tmp_path, capsys):
    rows = [("same", "control", 1), ("same", "treatment", 0)]
    code, output = run(tmp_path, export(tmp_path, rows), config_for(tmp_path, planned_total=4))
    assert code == 2
    assert "duplicate unit_id" in capsys.readouterr().err
    assert not output.exists()
