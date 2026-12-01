import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify-demo.py"


@pytest.fixture
def bundle(tmp_path):
    for snapshot, generated in (
        ("deliverables/sample-report.html", "index.html"),
        ("deliverables/sample-results.json", "results.json"),
        ("deliverables/executive-summary.pdf", "executive-summary.pdf"),
        ("docs/figures/false-positive-rates.png", "false-positive-rates.png"),
    ):
        shutil.copyfile(ROOT / snapshot, tmp_path / generated)
    return tmp_path


def check_bundle(bundle):
    return subprocess.run([sys.executable, str(SCRIPT), str(bundle)], capture_output=True, text=True)


def test_demo_numeric_roundoff_is_allowed_but_effect_drift_is_rejected(bundle):
    path = bundle / "results.json"
    results = json.loads(path.read_text(encoding="utf-8"))
    results["primary"]["effect"] += 1e-13
    path.write_text(json.dumps(results), encoding="utf-8")
    close = check_bundle(bundle)
    assert close.returncode == 0, close.stderr

    results["primary"]["effect"] += 1e-3
    path.write_text(json.dumps(results), encoding="utf-8")
    far = check_bundle(bundle)
    assert far.returncode == 1
    assert "$.primary.effect" in far.stderr


def test_demo_html_wording_drift_is_rejected(bundle):
    path = bundle / "index.html"
    html = path.read_text(encoding="utf-8")
    path.write_text(html.replace("MineThatData email experiment", "Different experiment"), encoding="utf-8")
    result = check_bundle(bundle)
    assert result.returncode == 1
    assert "HTML content" in result.stderr


def test_demo_chart_mismatch_is_rejected(bundle):
    from PIL import Image

    chart = Image.new("RGB", (144, 90), "white")
    chart.putpixel((0, 0), (0, 0, 0))
    chart.save(bundle / "false-positive-rates.png")
    result = check_bundle(bundle)
    assert result.returncode == 1
    assert "does not embed its bundle's chart" in result.stderr


def test_demo_pdf_metadata_drift_is_rejected(bundle):
    from pypdf import PdfWriter

    document = bundle / "executive-summary.pdf"
    writer = PdfWriter(clone_from=document)
    writer.add_metadata({"/Title": "Stale snapshot"})
    writer.write(document)

    result = check_bundle(bundle)
    assert result.returncode == 1
    assert "PDF page size, extractable text or identifying metadata changed" in result.stderr
