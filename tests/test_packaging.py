import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

import pytest


def test_source_distribution_excludes_ci_artifacts(tmp_path):
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is needed to build the source distribution")

    repo = Path(__file__).resolve().parents[1]
    # Hatchling can discard .gitignore rules when the checkout path itself matches them.
    checkout = tmp_path / "tmp" / "checkout"
    checkout.mkdir(parents=True)
    for name in (".gitignore", "LICENSE", "README.md", "pyproject.toml"):
        shutil.copyfile(repo / name, checkout / name)
    shutil.copytree(repo / "src", checkout / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for name in (".cache/uv/builds-v0/environment/bin/python", ".venv/pyvenv.cfg", "output/ci/result.txt"):
        artifact = checkout / name
        artifact.parent.mkdir(parents=True)
        artifact.touch()

    dist = tmp_path / "dist"
    result = subprocess.run(
        [uv, "build", "--sdist", "--out-dir", str(dist)],
        cwd=checkout, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    archive, = dist.glob("*.tar.gz")
    with tarfile.open(archive) as sdist:
        roots = {PurePosixPath(member.name).parts[1] for member in sdist if "/" in member.name}
    assert {"src", "README.md", "LICENSE"} <= roots
    assert roots.isdisjoint({".cache", ".venv", "output"}), sorted(roots)
