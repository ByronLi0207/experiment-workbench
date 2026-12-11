"""Verify continuous analysis and planning against independent implementations."""

import csv
import json
from math import comb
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


def test_missing_default_metric_explains_how_to_select_an_existing_column(tmp_path, capsys):
    csv_text = (
        "unit_id,arm,strength\nc1,control,2\nc2,control,4\n"
        "t1,treatment,3\nt2,treatment,5\n"
    )
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert output.out == ""
    assert "CSV line 1, column outcome" in output.err
    assert "Use --metric-column" in output.err

    code, output = run_analysis(tmp_path, capsys, csv_text, "--metric-column", "strength")
    assert code == 0
    assert json.loads(output.out)["effect"] == 1


def test_valid_thousands_groups_are_read_by_default(tmp_path, capsys):
    csv_text = (
        'unit_id,arm,outcome\nc1,control,"1,250"\nc2,control,"12,480"\n'
        't1,treatment,"-1,250.5"\nt2,treatment,"+123,450"\nt3,treatment,"1,200,000.05"\n'
    )
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 0
    assert output.err == ""
    assert_welch(json.loads(output.out), [1250, 12480], [-1250.5, 123450, 1200000.05], .05)


@pytest.mark.parametrize(
    ("amount", "options"),
    [(amount, ()) for amount in ("0,125", "01,250.5", "1,25", "12,34,567", "1,2345", "1,2")]
    + [("0,125", ("--number-format", "decimal-point"))],
)
def test_invalid_thousands_groups_report_location_and_format(tmp_path, capsys, amount, options):
    csv_text = f'unit_id,arm,outcome\nc1,control,"{amount}"\nc2,control,0\nt1,treatment,1\nt2,treatment,2\n'
    code, output = run_analysis(tmp_path, capsys, csv_text, *options)
    assert code == 2
    assert output.out == ""
    assert "export.csv: CSV line 2, column outcome:" in output.err
    assert "no leading zero" in output.err
    assert "three digits" in output.err
    assert "--number-format decimal-comma" in output.err


def test_explicit_decimal_comma_reads_fractional_values(tmp_path, capsys):
    csv_text = 'unit_id,arm,outcome\nc1,control,"0,125"\nc2,control,"0,375"\nt1,treatment,1\nt2,treatment,2\n'
    code, output = run_analysis(tmp_path, capsys, csv_text, "--number-format", "decimal-comma")
    assert code == 0
    assert output.err == ""
    assert json.loads(output.out)["effect"] == 1.25


def test_call_log_duration_export_matches_welch_in_seconds(tmp_path, capsys):
    ledger = tmp_path / "assignments.csv"
    ledger.write_text("unit_id,arm\n001,control\n002,control\n003,treatment\n004,treatment\n", encoding="utf-8")
    csv_text = (
        "SESSION ID,IVR FLOW,QUEUE TIME\n"
        "001,Standard routing,00:01:14\n002,Standard routing,00:01:32\n"
        "003,Priority menu,00:00:47\n004,Priority menu,00:00:55\n"
    )
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--unit-column", "SESSION ID", "--arm-column", "IVR FLOW",
        "--control-label", "Standard routing", "--metric-column", "QUEUE TIME",
        "--assignments", str(ledger), "--number-format", "duration-hms",
    )
    assert code == 0, output.err
    assert output.err == ""
    result = json.loads(output.out)
    assert result["metric_unit"] == "seconds"
    assert result["assignment_audit"]["status"] == "complete"
    assert_welch(result, [74, 92], [47, 55], .05)


def test_duration_export_honors_selected_header_and_elapsed_hours(tmp_path, capsys):
    csv_text = (
        "\ufeffunit_id,user_id,arm,variant,outcome,Queue wait\r\n"
        'c\u00e91,decoy,control,other,700,"24:00:00"\r\n'
        "c\u00e92,decoy,control,other,900,24:00:20\r\n"
        "t\u00e91,decoy,treatment,other,800,24:00:30\r\n"
        "t\u00e92,decoy,treatment,other,801,24:00:50\r\n"
    )
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--metric-column", "Queue wait", "--number-format", "duration-hms",
    )
    assert code == 0, output.err
    result = json.loads(output.out)
    assert result["input_columns"] == {"unit_id": "unit_id", "arm": "arm", "outcome": "Queue wait"}
    assert_welch(result, [86400, 86420], [86430, 86450], .05)


@pytest.mark.parametrize(
    ("amount", "diagnostic"),
    [
        ("", "missing metric value"),
        ("00:60:00", "expected an elapsed duration"),
        ("00:00:60", "expected an elapsed duration"),
        ("00:00:12,5", "expected an elapsed duration"),
        ("\u0660\u0660:00:05", "expected an elapsed duration"),
        ("1,250", "expected an elapsed duration"),
    ],
)
def test_duration_export_rejects_malformed_values_with_column_context(tmp_path, capsys, amount, diagnostic):
    csv_text = f'unit_id,arm,Wait\nc1,control,"{amount}"\n'
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--metric-column", "Wait", "--number-format", "duration-hms",
    )
    assert code == 2
    assert output.out == ""
    assert f"export.csv: CSV line 2, column Wait: {diagnostic}" in output.err


def test_duration_export_with_one_valid_row_requires_two_rows_per_arm(tmp_path, capsys):
    code, output = run_analysis(
        tmp_path, capsys, "unit_id,arm,outcome\nc1,control,00:00:00\n", "--number-format", "duration-hms",
    )
    assert code == 2
    assert output.out == ""
    assert "Welch inference requires at least two rows per arm (control: 1, treatment: 0)" in output.err


@pytest.mark.parametrize("separator", ["\u202f", "\u00a0"], ids=["narrow-no-break", "no-break"])
def test_decimal_comma_accepts_french_thousands_groups(tmp_path, capsys, separator):
    csv_text = (
        "\ufeffunit_id,arm,Seal cycle (ms),outcome\r\n"
        f'c1,control,"1{separator}250,50",0\r\n'
        f'c2,control,"1{separator}270,50",0\r\n'
        f't1,treatment,"1{separator}190,25",0\r\n'
        f't2,treatment,"1{separator}210,25",0\r\n'
    )
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--metric-column", "Seal cycle (ms)", "--number-format", "decimal-comma",
    )
    assert code == 0, output.err
    result = json.loads(output.out)
    assert result["input_columns"]["outcome"] == "Seal cycle (ms)"
    assert_welch(result, [1250.50, 1270.50], [1190.25, 1210.25], .05)


@pytest.mark.parametrize(
    "value",
    ["1.234\u202f567,89", "1\u00a0234\u202f567,89", "1\u202f23,45", "1\u202f,25", "1 234,56"],
    ids=["mixed-dot", "mixed-spaces", "short-group", "missing-group", "ordinary-space"],
)
def test_decimal_comma_rejects_invalid_space_grouping(tmp_path, capsys, value):
    csv_text = f'unit_id,arm,outcome\nc1,control,"{value}"\nc2,control,1\nt1,treatment,2\nt2,treatment,3\n'
    code, output = run_analysis(tmp_path, capsys, csv_text, "--number-format", "decimal-comma")
    assert code == 2
    assert output.out == ""
    assert "CSV line 2, column outcome: expected a finite number" in output.err


def test_french_space_grouping_requires_explicit_decimal_comma(tmp_path, capsys):
    csv_text = 'unit_id,arm,outcome\nc1,control,"1\u202f234"\nc2,control,1\nt1,treatment,2\nt2,treatment,3\n'
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert output.out == ""
    assert "CSV line 2, column outcome: expected a finite number" in output.err


def test_reconciled_continuous_export_accepts_dirty_csv_and_matches_welch(tmp_path, capsys):
    ledger = tmp_path / "ledger.csv"
    ledger.write_bytes((
        "\ufeff ARM , Unit_ID , Cohort\r\n"
        "Control,c1,web\r\n\r\nCONTROL,c2,web\r\n"
        "Treatment,t1,mobile\r\n treatment ,t2,mobile\r\n"
    ).encode("utf-8"))
    differences = tmp_path / "differences.csv"
    csv_text = (
        "\ufeff Unit_ID , ARM , Revenue , Country\r\n"
        'c1,Control,"1,250.50",US\r\n\r\nc2,control,0,US\r\n'
        't1,Treatment,"2,500.25",CA\r\nt2,TREATMENT,350,CA\r\n'
    )
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--metric-column", "revenue",
        "--assignments", str(ledger), "--reconciliation-output", str(differences),
    )
    assert code == 0
    assert output.err == "No assignment differences found. No reconciliation CSV was written.\n"
    result = json.loads(output.out)
    assert_welch(result, [1250.50, 0], [2500.25, 350], 0.05)
    audit = result["assignment_audit"]
    assert audit["status"] == "complete"
    assert audit["coverage_control"] == audit["coverage_treatment"] == 1
    assert result["srm"]["scope"] == "assignment_ledger"
    assert not differences.exists()


def test_continuous_holds_for_missing_unexpected_and_wrong_arm_outcomes(tmp_path, capsys):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(
        "unit_id,arm\nc1,control\nc2,control\nt1,treatment\nt2,treatment\n", encoding="utf-8",
    )
    differences = tmp_path / "differences.csv"
    csv_text = "unit_id,arm,outcome\nc1,control,2\nt1,control,1\nt2,treatment,4\nx,treatment,8\n"
    code, output = run_analysis(
        tmp_path, capsys, csv_text, "--assignments", str(ledger),
        "--reconciliation-output", str(differences),
    )
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    audit = result["assignment_audit"]
    assert audit["status"] == "inconsistent"
    assert audit["missing_control"] == audit["unexpected_outcomes"] == audit["arm_mismatches"] == 1
    assert audit["coverage_control"] == .5
    assert result["effect"] is result["ci_lower"] is result["ci_upper"] is result["p_value"] is None
    with differences.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        assert next(reader) == ["unit_id", "issue", "assigned_arm", "observed_arm"]
        assert sorted(reader) == [
            ["c2", "missing_outcome", "control", ""],
            ["t1", "arm_mismatch", "treatment", "control"],
            ["x", "unexpected_outcome", "", "treatment"],
        ]

    assert main([
        "analyze-continuous", "--input", str(tmp_path / "export.csv"), "--assignments", str(ledger),
    ]) == 0
    summary = capsys.readouterr()
    assert summary.out.startswith("Hold for assignment reconciliation")
    assert "confidence interval" not in summary.out


def test_continuous_holds_for_missing_arm_before_welch_sample_size_check(tmp_path, capsys):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(
        "unit_id,arm\nc1,control\nc2,control\nt1,treatment\nt2,treatment\n", encoding="utf-8",
    )
    code, output = run_analysis(
        tmp_path, capsys, "unit_id,arm,outcome\nc1,control,2\nc2,control,3\n",
        "--assignments", str(ledger),
    )
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    audit = result["assignment_audit"]
    assert audit["status"] == "incomplete"
    assert audit["missing_treatment"] == 2
    assert audit["coverage_control"] == 1
    assert audit["coverage_treatment"] == 0
    assert result["effect"] is None


def test_continuous_srm_hold_matches_exact_binomial_tail(tmp_path, capsys):
    units = [("c1", "control"), ("c2", "control")]
    units.extend((f"t{i}", "treatment") for i in range(1, 19))
    csv_text = "unit_id,arm,outcome\n" + "".join(
        f"{unit},{arm},{index}\n" for index, (unit, arm) in enumerate(units)
    )
    ledger = tmp_path / "ledger.csv"
    ledger.write_text(
        "unit_id,arm\n" + "".join(f"{unit},{arm}\n" for unit, arm in units), encoding="utf-8",
    )
    differences = tmp_path / "differences.csv"
    options = ("--assignments", str(ledger), "--reconciliation-output", str(differences))
    code, output = run_analysis(tmp_path, capsys, csv_text, *options)
    assert code == 0
    result = json.loads(output.out)
    assert result["assignment_audit"]["status"] == "complete"
    assert result["srm"]["flagged"]
    # For a fair split, 18 of 20 is as extreme as the symmetric tails 0..2 and 18..20.
    exact_tail = 2 * sum(comb(20, count) for count in range(3)) / 2**20
    assert result["srm"]["p_value"] == pytest.approx(exact_tail, rel=0, abs=1e-14)
    assert result["effect"] is None
    assert not differences.exists()

    code, output = run_analysis(tmp_path, capsys, csv_text, *options, "--treatment-share", ".9")
    assert code == 0
    result = json.loads(output.out)
    assert not result["srm"]["flagged"]
    assert_welch(result, [0, 1], list(range(2, 20)), .05)
    assert not differences.exists()


def test_continuous_exports_duplicates_and_reports_the_source_location(tmp_path, capsys):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text("unit_id,arm\nc1,control\nc1,control\nt1,treatment\n", encoding="utf-8")
    differences = tmp_path / "differences.csv"
    code, output = run_analysis(
        tmp_path, capsys, "unit_id,arm,outcome\r\nc1,control,2\r\nt1,treatment,4\r\n\r\nt1,treatment,7\r\n",
        "--assignments", str(ledger), "--reconciliation-output", str(differences),
    )
    assert code == 2
    assert output.out == ""
    assert (
        "ledger.csv: CSV line 3, column unit_id:" in output.err
        or "export.csv: CSV line 5, column unit_id:" in output.err
    )
    assert "duplicate" in output.err
    assert "one row" in output.err
    with differences.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        assert next(reader) == ["unit_id", "issue", "assigned_arm", "observed_arm"]
        assert sorted(reader) == [
            ["c1", "duplicate_assignment", "control", "control"],
            ["t1", "duplicate_outcome", "treatment", "treatment"],
        ]


def test_continuous_reconciliation_locates_invalid_metric_and_tells_how_to_fix(tmp_path, capsys):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text("unit_id,arm\nc1,control\n", encoding="utf-8")
    differences = tmp_path / "differences.csv"
    code, output = run_analysis(
        tmp_path, capsys, 'unit_id,arm,outcome\r\n\r\nc1,control,"12,50"\r\n',
        "--assignments", str(ledger), "--reconciliation-output", str(differences),
    )
    assert code == 2
    assert "export.csv: CSV line 3, column outcome:" in output.err
    assert '"1,250.00"' in output.err
    assert not differences.exists()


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


def test_welch_retains_integer_differences_below_float_spacing(tmp_path, capsys):
    base = 1_700_000_000_000_000_000
    control = [0, 12, 15, 256]
    treatment = [value + 10 for value in control]
    csv_text = "unit_id,arm,cost\n" + "".join(
        f"{arm}{index},{arm},{base + value}\n"
        for arm, values in (("control", control), ("treatment", treatment))
        for index, value in enumerate(values)
    )
    code, output = run_analysis(tmp_path, capsys, csv_text, "--metric-column", "cost")
    assert code == 0
    assert output.err == ""
    result = json.loads(output.out)
    reference = stats.ttest_ind(treatment, control, equal_var=False)
    interval = reference.confidence_interval()
    assert result["effect"] == 10
    assert result["p_value"] == pytest.approx(reference.pvalue)
    assert result["ci_lower"] == pytest.approx(interval.low)
    assert result["ci_upper"] == pytest.approx(interval.high)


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


def test_continuous_summary_shows_the_mean_for_each_arm(tmp_path, capsys):
    path = tmp_path / "donations.csv"
    path.write_text(
        "unit_id,arm,donation_usd\nc1,control,0\nc2,control,1.50\n"
        "t1,treatment,0.25\nt2,treatment,3.25\n",
        encoding="utf-8",
    )

    assert main(["analyze-continuous", "--input", str(path), "--metric-column", "donation_usd"]) == 0
    assert "Mean was 0.75 in control and 1.75 in treatment." in capsys.readouterr().out.splitlines()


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
    ("csv_text", "diagnostic", "remedy"),
    [
        ("unit_id,arm,conversion\n", "CSV line 1, column outcome", None),
        ('unit_id,arm,outcome\r\n\r\nc1,control,"12,50"\r\n', "CSV line 3, column outcome", None),
        ("unit_id,arm,outcome\nc1,control\n", "CSV line 2, column outcome", None),
        ("unit_id,arm,outcome\nc1,control,NaN\n", "CSV line 2, column outcome", None),
        (
            "unit_id,arm,outcome\r\n\r\nc1,control,\r\n",
            "CSV line 3, column outcome: missing metric value",
            "source export",
        ),
        ("unit_id,arm,outcome\nc1,control,0\n c1 ,treatment,20\n", "CSV line 3, column unit_id", None),
        ("unit_id,arm,outcome\nc1,holdout,10\n", "CSV line 2, column arm", None),
        ("unit_id,arm,outcome, OUTCOME \n", "CSV line 1, column outcome", None),
        ('unit_id,arm,outcome\nc1,control,"1,250\nc2,control,0\n', "CSV line 2", "closing quotes"),
    ],
)
def test_malformed_export_reports_location_and_remedy(tmp_path, capsys, csv_text, diagnostic, remedy):
    code, output = run_analysis(tmp_path, capsys, csv_text)
    assert code == 2
    assert output.out == ""
    assert "\n" not in output.err.strip()
    assert diagnostic in output.err
    if remedy:
        assert remedy in output.err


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


def test_binary_plan_cli_explains_baseline_percentage(capsys):
    assert main(["plan", "--baseline", "10", "--lift", "2"]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "--baseline must be strictly between 0 and 1" in output.err
    assert "10% as 0.10" in output.err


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
