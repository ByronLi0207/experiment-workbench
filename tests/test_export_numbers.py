"""Check numeric edge cases in raw platform exports."""

import json

import pytest

from abtest_workbench.cli import main


def run_export(tmp_path, capsys, column, rows, *options):
    export = tmp_path / "export.csv"
    export.write_text(f"User ID,Variant,{column}\n{rows}", encoding="utf-8")
    code = main([
        "analyze-continuous", "--input", str(export), "--outcome-column", column, "--details", *options,
    ])
    return code, capsys.readouterr()


def test_decimal_comma_accounting_refunds_reduce_arm_means(tmp_path, capsys):
    status, output = run_export(
        tmp_path, capsys, "Net Sales",
        'c1,Control,"$1.250,50"\nc2,Control,"($250,50)"\nt1,Offer,"$1.500,25"\nt2,Offer,"($300,25)"\n',
        "--number-format", "decimal-comma",
    )
    assert status == 0, output.err
    result = json.loads(output.out)
    assert result["control_mean"] == 500
    assert result["treatment_mean"] == 600
    assert result["effect"] == 100


def test_invalid_decimal_comma_grouping_uses_matching_format_hint(tmp_path, capsys):
    status, output = run_export(
        tmp_path, capsys, "Net Sales",
        'c1,Control,"$1.25,50"\nc2,Control,250\nt1,Offer,1500\nt2,Offer,300\n',
        "--number-format", "decimal-comma",
    )
    assert status == 2
    assert output.out == ""
    assert "CSV line 2, column Net Sales:" in output.err
    assert 'Use a decimal comma and quote values with commas, as in "1.250,00".' in output.err


def test_nonzero_percentage_below_float_range_reports_the_cell(tmp_path, capsys):
    status, output = run_export(
        tmp_path, capsys, "Sample Rate", "c1,Control,1e-330%\nc2,Control,0%\nt1,Offer,0.5%\nt2,Offer,1.5%\n",
    )
    assert status == 2
    assert output.out == ""
    assert "CSV line 2, column Sample Rate:" in output.err
    assert "Rescale the metric" in output.err


def test_fractional_timestamps_keep_nanosecond_differences(tmp_path, capsys):
    status, output = run_export(
        tmp_path, capsys, "Event Time",
        "c1,Control,1765000000.000000001\nc2,Control,1765000000.000000003\n"
        "t1,Offer,1765000000.000000004\nt2,Offer,1765000000.000000006\n",
    )
    assert status == 0, output.err
    result = json.loads(output.out)
    assert result["effect"] == pytest.approx(3e-9, rel=1e-12, abs=0)
    assert result["p_value"] == pytest.approx(0.1679497056621563)
