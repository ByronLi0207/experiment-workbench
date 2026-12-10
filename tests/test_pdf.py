import numpy as np
from pypdf import PdfReader

from abtest_workbench.analysis import AssignmentRows, ExperimentRows, ReportConfig, analyze
from abtest_workbench.report import write_pdf


def test_pdf_preserves_chinese_labels(tmp_path):
    experiment = "\u7ed3\u8d26\u9875\u5730\u5740\u81ea\u52a8\u586b\u5145"
    metric = "\u4e03\u65e5\u4ed8\u6b3e\u8f6c\u5316\u7387"
    control = "A/B & \u5bf9\u7167\u7ec4"
    treatment = "\u5b9e\u9a8c\u7ec4"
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
    text = PdfReader(path).pages[0].extract_text()
    for label in (experiment, metric, control, treatment):
        assert label in text
