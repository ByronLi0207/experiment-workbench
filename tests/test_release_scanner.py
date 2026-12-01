import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / "scripts" / "check-release.py"


def run_scan(directory):
    return subprocess.run(
        [sys.executable, str(SCAN), "--include", str(directory)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "content, expected",
    [
        ("report exported by /" + "Users" + "/example_user/workbench", "Personal paths"),
        ("report exported by /" + "home" + "/example_user/workbench", "Personal paths"),
        ("report exported by /" + "root" + "/workbench", "Personal paths"),
        ("report exported by C:" + "\\" + "Users" + "\\" + "example_user", "Personal paths"),
        ("aws-access=" + "AKIA" + "ABCDEF234567ABCD", "Credential signatures"),
        ("github-access=" + "gh" + "p_" + "A0b" * 12, "Credential signatures"),
        ("service-access=" + "sk-" + "proj-" + "zZ0_" * 12, "Credential signatures"),
        ("\n-----BEGIN " + "OPENSSH " + "PRIVATE KEY-----\n", "Credential signatures"),
    ],
)
def test_reports_flag_credentials_and_local_paths_without_echoing_them(tmp_path, content, expected):
    (tmp_path / "example-report.txt").write_text(content, encoding="utf-8")
    result = run_scan(tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"example-report.txt: {expected} (1)" in result.stdout
    assert content not in result.stdout


def test_reports_can_contain_public_url_paths_and_digests(tmp_path):
    (tmp_path / "example-report.html").write_text(
        '<a href="https://example.org/home/research/examples">Public example</a>\n'
        'Source SHA-256: 0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece',
        encoding="utf-8",
    )
    result = run_scan(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Personal paths: 0" in result.stdout
    assert "Credential signatures: 0" in result.stdout


def test_secret_bearing_filename_is_redacted_in_scan_output(tmp_path):
    fixture_name = "gh" + "p_" + "A0b" * 12
    (tmp_path / (fixture_name + ".txt")).write_text("Example report", encoding="utf-8")
    result = run_scan(tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "[redacted filename]: Credential signatures (1)" in result.stdout
    assert fixture_name not in result.stdout
