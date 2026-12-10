"""Check that the runbook's private examples work with the installed CLI."""

import os
import re
import shutil
import subprocess
import sysconfig
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("files", "output"),
    [
        (
            {
                "experiment.csv": "experiment.csv",
                "experiment.json": "analysis-plan.json",
                "experiment-assignments.csv": "assignments.csv",
            },
            "checkout-report",
        ),
        (
            {
                "paired.csv": "paired-outcomes.csv",
                "paired.json": "paired-plan.json",
                "paired-roster.csv": "paired-roster.csv",
            },
            "paired-report",
        ),
    ],
    ids=["independent", "paired"],
)
def test_private_runbook_command_runs_without_uv(tmp_path, files, output):
    root = Path(__file__).resolve().parents[1]
    private = tmp_path / "private"
    private.mkdir()
    for example, name in files.items():
        shutil.copyfile(root / "examples" / example, private / name)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    installed = Path(sysconfig.get_path("scripts")) / "abtest-workbench"
    (bin_dir / installed.name).symlink_to(installed)

    runbook = (root / "docs" / "runbook.md").read_text(encoding="utf-8")
    command, = (
        block
        for block in re.findall(r"^```sh\n(.*?)^```$", runbook, re.MULTILINE | re.DOTALL)
        if f"--output private/{output}" in block
    )
    completed = subprocess.run(
        ["/bin/sh", "-c", command],
        cwd=tmp_path,
        env={**os.environ, "PATH": str(bin_dir)},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert (private / output / "index.html").is_file()
