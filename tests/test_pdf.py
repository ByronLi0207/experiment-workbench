import csv
import json

import numpy as np
import pytest
from pypdf import PdfReader

from abtest_workbench.analysis import AssignmentRows, ExperimentRows, ReportConfig, analyze
from abtest_workbench.report import _joint_table, write_pdf, write_reports


@pytest.mark.parametrize(("experiment", "metric", "control", "treatment"), [
    pytest.param(
        "\u7ed3\u8d26\u9875\u5730\u5740\u81ea\u52a8\u586b\u5145",
        "\u4e03\u65e5\u4ed8\u6b3e\u8f6c\u5316\u7387",
        "A/B & \u5bf9\u7167\u7ec4",
        "\u5b9e\u9a8c\u7ec4",
        id="chinese",
    ),
    pytest.param(
        "\u30c1\u30a7\u30c3\u30af\u30a2\u30a6\u30c8",
        "\u041e\u043f\u043b\u0430\u0442\u0430",
        "A/B & \u30c6\u30b9\u30c8",
        "\u0422\u0435\u0441\u0442",
        id="japanese-and-cyrillic",
    ),
])
def test_pdf_preserves_international_labels(tmp_path, experiment, metric, control, treatment):
    units = np.array([f"unit-{index}" for index in range(40)])
    arms = np.repeat([0, 1], 20)
    rows = ExperimentRows(units, arms, np.tile([0, 1], 20))
    result = analyze(
        rows, ReportConfig(experiment, metric, 0.10, 0.045, planned_total=40),
        provenance={"label": "Test export"}, control_label=control, treatment_label=treatment,
        assignments=AssignmentRows(units, arms),
    )

    path = tmp_path / "executive-summary.pdf"
    write_pdf(result, path)
    sizes = {}

    def save_size(text, _matrix, _text_matrix, _font, size):
        sizes[text.strip()] = size

    text = PdfReader(path).pages[0].extract_text(visitor_text=save_size)
    for label in (experiment, metric, control, treatment):
        assert label in text
    assert 16 <= sizes[experiment] <= 18
    assert sizes["Experiment summary · page 1"] <= 9


def test_guardrail_bundle_renders_one_joint_readout_and_preserves_keys(tmp_path):
    units = np.array([f"private-shopper-{index}" for index in range(200)])
    arms = np.repeat([0, 1], 100)
    outcomes = np.concatenate((np.arange(100) < 20, np.arange(100) < 45)).astype(int)
    rows = ExperimentRows(units, arms, outcomes)
    experiment = 'Checkout, "express" & mobile'
    batch = "Enrolled Nov 23–28 <UTC>. Seven days & export on Dec 6."
    result = analyze(
        rows, ReportConfig(experiment, "7-day purchase rate", 0.12, 0.04, planned_total=200),
        provenance={"label": "Test export"}, assignments=AssignmentRows(units, arms),
    )
    result["config"]["batch_note"] = batch
    result["revenue_guardrail"] = {
        "metric_column": "Net_Revenue_7D_CAD", "unit": "CAD per assigned user", "loss_floor": -1,
        "status": "Hold", "detail": "The lower bound did not clear the revenue floor.",
        "control_mean": 7.128, "treatment_mean": 6.25, "effect": -0.878,
        "ci_lower": -1.774, "ci_upper": 0.024, "p_value": 0.055,
    }
    result["decision"] = {
        "status": "Hold rollout", "detail": "The revenue floor was not cleared.", "tone": "hold",
    }

    output = tmp_path / "joint"
    write_reports(result, output)
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "Enrolled Nov 23–28 &lt;UTC&gt;. Seven days &amp; export on Dec 6." in html
    assert "<summary>Plan details</summary>" in html
    assert "How many units for the next test?" not in html
    pages = PdfReader(output / "executive-summary.pdf").pages
    assert len(pages) == 1
    first_page = " ".join(pages[0].extract_text().split())
    assert batch in first_page
    for text in (html, first_page):
        assert "Hold rollout" in text
        assert "7-day purchase rate" in text
        assert text.count("CAD per assigned user") == 1
        assert "USD per assigned user" not in text
        assert "Rate differences, intervals and thresholds are in percentage points." in text
        assert "Lower bound must exceed" in text
        assert "All 200 assigned units matched by ID and arm." in text
        assert "Exact binomial p-value" in text
        assert "Plan details" in text
        assert "Planned outcome count 200." in text
        assert "private-shopper" not in text

    table = output / "metric-results.csv"
    assert table.read_bytes().startswith(b"\xef\xbb\xbf")
    with table.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        assert reader.fieldnames == [
            "Experiment", "Metric", "Source column", "Arm value unit", "Difference unit",
            "Control", "Treatment", "Difference", "Confidence level (%)", "Lower bound", "Upper bound",
            "Required lower bound", "Check", "Batch note", "Overall decision",
        ]
        primary, revenue = reader
    assert primary["Experiment"] == revenue["Experiment"] == experiment
    assert primary["Batch note"] == revenue["Batch note"] == batch
    assert primary["Overall decision"] == revenue["Overall decision"] == "Hold rollout"
    assert primary["Source column"] == "outcome"
    assert primary["Difference unit"] == "Percentage points"
    assert float(primary["Control"]) == pytest.approx(20)
    assert float(primary["Difference"]) == pytest.approx(25)
    assert primary["Check"] == "Pass"
    assert revenue["Source column"] == "Net_Revenue_7D_CAD"
    assert revenue["Arm value unit"] == revenue["Difference unit"] == "CAD per assigned user"
    assert revenue["Lower bound"] == "-1.774"
    assert revenue["Required lower bound"] == "-1"
    assert revenue["Check"] == "Hold"
    saved = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert saved["config"]["batch_note"] == batch

    result["revenue_guardrail"].update(ci_lower=-0.9999, ci_upper=-0.9998, status="Pass")
    *_, revenue_readout = _joint_table(result)
    assert revenue_readout[-3:] == ["-0.9999 to -0.9998", "-1", "Pass"]
