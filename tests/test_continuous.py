"""Verify continuous analysis and planning against independent implementations."""

import json
from pathlib import Path
from statistics import mean

import pytest
from scipy import stats

from abtest_workbench.cli import main


def run_analysis(tmp_path, capsys, csv_text, *options):
    path = tmp_path / "export.csv"
    path.write_bytes(csv_text.encode("utf-8"))
    code = main(["analyze-continuous", "--input", str(path), "--details", *options])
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


def test_welch_effect_retains_small_differences_at_large_offset(tmp_path, capsys):
    csv_text = (
        "unit_id,arm,outcome\n"
        "c1,control,10000000000000000\nc2,control,10000000000000000\n"
        "t1,treatment,10000000000000000\nt2,treatment,10000000000000002\n"
    )
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    assert result["effect"] == 1
    assert result["p_value"] == pytest.approx(.5)


@pytest.mark.parametrize(("scale", "alpha"), [(1e200, .05), (1.6e308, .9), (1e-200, .05)])
def test_welch_interval_stays_finite_when_the_variance_does_not(tmp_path, capsys, scale, alpha):
    csv_text = (
        f"unit_id,arm,outcome\nc1,control,{-scale}\nc2,control,{scale}\n"
        "t1,treatment,0\nt2,treatment,0\n"
    )
    code, output = run_analysis(tmp_path, capsys, csv_text, "--alpha", str(alpha))
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    reference = stats.ttest_ind([0, 0], [-1, 1], equal_var=False)
    interval = reference.confidence_interval(confidence_level=1 - alpha)
    assert result["ci_lower"] / scale == pytest.approx(interval.low)
    assert result["ci_upper"] / scale == pytest.approx(interval.high)
    assert result["p_value"] == 1


def test_unrepresentable_combined_error_explains_how_to_rescale(tmp_path, capsys):
    csv_text = (
        "unit_id,arm,outcome\nc1,control,-1.6e308\nc2,control,1.6e308\n"
        "t1,treatment,-1.6e308\nt2,treatment,1.6e308\n"
    )
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert output.out == ""
    assert "combined standard error" in output.err
    assert "Rescale the metric" in output.err


def test_alpha_smaller_than_a_two_sided_tail_gives_a_clear_error(tmp_path, capsys):
    csv_text = "unit_id,arm,outcome\nc1,control,0\nc2,control,1\nt1,treatment,0\nt2,treatment,2\n"
    code, output = run_analysis(tmp_path, capsys, csv_text, "--alpha", "5e-324")
    assert code == 2
    assert output.out == ""
    assert "alpha is too small" in output.err
    assert "Use a larger alpha" in output.err


def test_revenue_example_matches_r_t_test(capsys):
    example = Path(__file__).resolve().parents[1] / "examples" / "revenue-per-user.csv"
    arguments = ["analyze-continuous", "--input", str(example), "--metric-column", "net_revenue"]
    assert main(arguments) == 0
    summary = capsys.readouterr().out
    assert "+50" in summary and "95% confidence interval" in summary
    assert "8 control" in summary and "10 treatment" in summary

    code = main([*arguments, "--details"])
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


def test_blank_metric_tells_the_reader_to_recover_the_measurement(tmp_path, capsys):
    csv_text = "unit_id,arm,outcome\r\n\r\nc1,control,\r\n"
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert "CSV line 3, column outcome: missing metric value" in output.err
    assert "source export" in output.err


def test_malformed_quoting_identifies_record_and_remedy(tmp_path, capsys):
    csv_text = 'unit_id,arm,outcome\nc1,control,"1,250\nc2,control,0\n'
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert "CSV line 2" in output.err
    assert "closing quotes" in output.err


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


@pytest.mark.parametrize(
    ("sd", "mde", "power", "alpha", "per_arm", "achieved"),
    [
        (100, 10, .80, .05, 1571, .8000666820513790),
        (30, 8, .90, .01, 421, .9006895902848902),
        (10, 3, .34, .30, 5, .34902800833023184),
    ],
)
def test_continuous_plan_matches_r_power_t_test(capsys, sd, mde, power, alpha, per_arm, achieved):
    # Base R power.t.test(delta=mde, sd=sd, power=power, sig.level=alpha,
    #                      type="two.sample", strict=TRUE).
    # Round n up and call power.t.test again with that integer n for achieved power.
    code = main([
        "plan", "--details", "--sd", str(sd), "--mde", str(mde), "--power", str(power), "--alpha", str(alpha),
    ])
    assert code == 0
    output = capsys.readouterr()
    assert output.err == ""
    result = json.loads(output.out)
    assert (result["n_control"], result["n_treatment"], result["total_sample"]) == (per_arm, per_arm, 2 * per_arm)
    assert result["achieved_power"] == pytest.approx(achieved, abs=1e-9)
    assert result["achieved_power"] >= power
    assert result["sd"] == sd
    assert result["mde"] == mde
    assert result["target_power"] == power
    assert result["alpha"] == alpha
    assert result["treatment_share"] == .5


@pytest.mark.parametrize(
    ("sd", "mde", "power", "share", "control", "treatment", "achieved"),
    [
        (20, 6, .8, .3, 293, 125, .80002526096690874),
        (1, 3, .5, .97, 2, 3, .60229461176728805),
    ],
)
def test_continuous_plan_unequal_allocation(capsys, sd, mde, power, share, control, treatment, achieved):
    # In base R, enumerate integer totals from 4 using the rounded allocation.
    # Use qt(1-alpha/2, nc+nt-2) and both rejection tails from pt() with
    # noncentrality mde/(sd*sqrt(1/nc+1/nt)).
    code = main([
        "plan", "--details", "--sd", str(sd), "--mde", str(mde), "--power", str(power), "--treatment-share", str(share),
    ])
    assert code == 0
    output = capsys.readouterr()
    assert output.err == ""
    result = json.loads(output.out)
    assert (result["n_control"], result["n_treatment"], result["total_sample"]) == (
        control, treatment, control + treatment,
    )
    assert result["achieved_power"] == pytest.approx(achieved, abs=1e-9)
    assert result["treatment_share"] == share


def test_binary_plan_cli_keeps_existing_results(capsys):
    assert main(["plan", "--baseline", "0.10", "--lift", "0.02", "--details"]) == 0
    output = capsys.readouterr()
    assert output.err == ""
    result = json.loads(output.out)
    assert (result["n_control"], result["n_treatment"], result["total_sample"]) == (3841, 3841, 7682)
    assert result["achieved_power"] == pytest.approx(.8000165286163741)
    assert result["baseline_rate"] == .1
    assert result["absolute_lift"] == pytest.approx(.02)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--sd", "100"], "--mde"),
        (["--baseline", ".1"], "--lift"),
        (["--baseline", ".1", "--lift", ".02", "--sd", "100", "--mde", "10"], "--sd"),
        (["--sd", "0", "--mde", "10"], "sd"),
        (["--sd", "nan", "--mde", "10"], "sd"),
        (["--sd", "100", "--mde", "-10"], "mde"),
        (["--sd", "100", "--mde", "inf"], "mde"),
        (["--sd", "100", "--mde", "10", "--power", ".04"], "power"),
        (["--sd", "100", "--mde", "10", "--alpha", "1"], "alpha"),
        (["--sd", "100", "--mde", "10", "--treatment-share", "0"], "treatment"),
    ],
)
def test_plan_reports_invalid_inputs(capsys, arguments, message):
    code = main(["plan", *arguments])
    assert code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert message in output.err
