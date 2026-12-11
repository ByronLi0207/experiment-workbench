"""Check the command-line display of export headers across console encodings."""

import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    ("encoding", "display_header"),
    [("utf-8", "revenue \u20ac (\u6536\u76ca)"), ("cp1252", "revenue \u20ac (\\u6536\\u76ca)")],
)
def test_continuous_export_summary_uses_console_encoding(tmp_path, encoding, display_header):
    header = "revenue \u20ac (\u6536\u76ca)"
    export = tmp_path / "finance.csv"
    export.write_bytes((
        f"user_id,variant,{header}\r\n"
        "c1,baseline,0\r\nc2,baseline,1\r\nt1,new layout,2\r\nt2,new layout,4\r\n"
    ).encode("utf-8-sig"))

    completed = subprocess.run(
        [
            sys.executable, "-m", "abtest_workbench", "analyze-continuous", "--input", str(export),
            "--outcome-column", header, "--control-label", "baseline",
        ],
        env={**os.environ, "PYTHONIOENCODING": encoding},
        capture_output=True,
        encoding=encoding,
    )

    assert completed.returncode == 0, completed.stderr
    assert f"Estimated average difference in {display_header}: +2.5" in completed.stdout
    assert "Mean was 0.5 in control and 3 in treatment." in completed.stdout
    assert completed.stderr == ""
