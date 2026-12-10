"""Verify continuous analysis against an independent Welch implementation."""

import json
from pathlib import Path
from statistics import mean

import pytest
from scipy import stats

from abtest_workbench.cli import main


def run_analysis(tmp_path, capsys, csv_text, *options):
    path = tmp_path / "export.csv"
    path.write_bytes(csv_text.encode("utf-8"))
    code = main(["analyze-continuous", "--input", str(path), *options])
    return code, capsys.readouterr()


def assert_welch(result, control, treatment, alpha):
    reference = stats.ttest_ind(treatment, control, equal_var=False)
    interval = reference.confidence_interval(confidence_level=1 - alpha)
    assert result["n_control"] == len(control)
    assert result["n_treatment"] == len(treatment)
    assert result["control_mean"] == pytest.approx(mean(control))
    assert result["treatment_mean"] == pytest.approx(mean(treatment))
    assert result["effect"] == pytest.approx(mean(treatment) - mean(control))
    assert result["ci_lower"] == pytest.approx(interval.low)
    assert result["ci_upper"] == pytest.approx(interval.high)
    assert result["p_value"] == pytest.approx(reference.pvalue)
    assert result["alpha"] == alpha


def test_revenue_export_matches_welch_reference(tmp_path, capsys):
    csv_text = (
        "\ufeff Unit_ID ,ARM, Revenue ,Country\r\n"
        'c1,Control,"1,250.50",US\r\n'
        "c2,control,0,US\r\n"
        "\r\n"
        "c3,CONTROL,-37.75,CA\r\n"
        't1,Treatment,"2,500.25",CA\r\n'
        't2,treatment,"-1,050.10",US\r\n'
        "t3,treatment,350,CA\r\n"
        "t4,treatment,925.25,US\r\n"
    )
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--metric-column", "revenue", "--alpha", "0.1",
    )
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    assert result["metric_column"] == "revenue"
    assert_welch(result, [1250.50, 0, -37.75], [2500.25, -1050.10, 350, 925.25], 0.1)


def test_one_constant_arm_has_a_valid_interval(tmp_path, capsys):
    csv_text = "unit_id,arm,outcome\nc1,control,0\nc2,control,0\nt1,treatment,-5\nt2,treatment,25\n"
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    assert result["metric_column"] == "outcome"
    assert_welch(result, [0, 0], [-5, 25], 0.05)


def test_revenue_example_matches_r_t_test(capsys):
    example = Path(__file__).resolve().parents[1] / "examples" / "revenue-per-user.csv"
    code = main(["analyze-continuous", "--input", str(example), "--metric-column", "net_revenue"])
    assert code == 0
    output = capsys.readouterr()
    assert output.err == ""
    result = json.loads(output.out)

    # Base R t.test(treatment, control) with its default two-sided Welch settings.
    assert result["n_control"] == 8
    assert result["n_treatment"] == 10
    assert result["control_mean"] == pytest.approx(250.0)
    assert result["treatment_mean"] == pytest.approx(300.0)
    assert result["effect"] == pytest.approx(50.0)
    assert result["ci_lower"] == pytest.approx(-337.6270957555788)
    assert result["ci_upper"] == pytest.approx(437.6270957555788)
    assert result["p_value"] == pytest.approx(0.7874531307099049)


@pytest.mark.parametrize(
    ("csv_text", "line", "column"),
    [
        ("unit_id,arm,conversion\n", 1, "outcome"),
        ('unit_id,arm,outcome\r\n\r\nc1,control,"12,50"\r\n', 3, "outcome"),
        ("unit_id,arm,outcome\nc1,control\n", 2, "outcome"),
        ("unit_id,arm,outcome\nc1,control,NaN\n", 2, "outcome"),
        ("unit_id,arm,outcome\nc1,control,\n", 2, "outcome"),
        ("unit_id,arm,outcome\nc1,control,0\n c1 ,treatment,20\n", 3, "unit_id"),
        ("unit_id,arm,outcome\nc1,holdout,10\n", 2, "arm"),
        ("unit_id,arm,outcome, OUTCOME \n", 1, "outcome"),
    ],
)
def test_malformed_export_reports_line_and_column(tmp_path, capsys, csv_text, line, column):
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert output.out == ""
    message = output.err.strip().lower()
    assert "\n" not in message
    assert f"csv line {line}" in message
    assert "column" in message
    assert column in message


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ("c1,control,2\nt1,treatment,1\nt2,treatment,4\n", "at least two"),
        ("c1,control,0\nc2,control,0\nt1,treatment,1\nt2,treatment,1\n", "variation"),
    ],
)
def test_inference_requires_enough_observations_and_variation(tmp_path, capsys, rows, reason):
    code, output = run_analysis(tmp_path, capsys, "unit_id,arm,outcome\n" + rows)
    assert code == 2
    assert output.out == ""
    assert reason in output.err.lower()
