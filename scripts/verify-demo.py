"""Check the generated archival report against the four committed examples."""

from __future__ import annotations

import argparse
import base64
import json
import math
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from PIL import Image, ImageChops
from pypdf import PdfReader
from pypdf.errors import PdfReadError


ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "index.html": ROOT / "deliverables/sample-report.html",
    "results.json": ROOT / "deliverables/sample-results.json",
    "executive-summary.pdf": ROOT / "deliverables/executive-summary.pdf",
    "false-positive-rates.png": ROOT / "docs/figures/false-positive-rates.png",
}
CHART = "false-positive-rates.png"
INLINE_CHART = re.compile(r"data:image/png;base64,([A-Za-z0-9+/=]+)")


@dataclass(frozen=True)
class Demo:
    results: dict
    html: str
    pdf: tuple
    chart: Image.Image


def compare_json(expected: Any, actual: Any, location: str = "$") -> None:
    """Allow roundoff for floats while checking structure and other values exactly."""
    if type(expected) is not type(actual):
        raise ValueError(f"JSON type changed at {location}")
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            raise ValueError(f"JSON fields changed at {location}")
        for key, value in expected.items():
            compare_json(value, actual[key], f"{location}.{key}")
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            raise ValueError(f"JSON list length changed at {location}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            compare_json(left, right, f"{location}[{index}]")
    elif isinstance(expected, float):
        if not math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(f"JSON numeric drift at {location}")
    elif expected != actual:
        raise ValueError(f"JSON value changed at {location}")


def read_html(path: Path, chart_bytes: bytes) -> str:
    html = path.read_text(encoding="utf-8")
    embedded = INLINE_CHART.findall(html)
    if len(embedded) != 1 or base64.b64decode(embedded[0], validate=True) != chart_bytes:
        raise ValueError("HTML does not embed its bundle's chart")
    return INLINE_CHART.sub("data:image/png;base64,EMBEDDED_CHART", html)


def read_pdf(path: Path, chart: Image.Image) -> tuple:
    pdf = PdfReader(path)
    if len(pdf.pages) != 2:
        raise ValueError("PDF must have two pages")

    pages = []
    embedded_charts = 0
    for page in pdf.pages:
        words = " ".join(page.extract_text().split())
        if not words:
            raise ValueError("PDF page has no extractable report text")
        pages.append((tuple(page.mediabox), tuple(page.cropbox), page.rotation, words))
        for embedded in page.images:
            if embedded.image is not None and embedded.image.size == chart.size:
                pixels = embedded.image.convert("RGB")
                if ImageChops.difference(pixels, chart).getbbox() is None:
                    embedded_charts += 1
    if embedded_charts != 1:
        raise ValueError("PDF does not embed exactly one copy of its bundle's chart")
    metadata = pdf.metadata or {}
    return (metadata.get("/Title"), metadata.get("/Author"), tuple(pages))


def reject_json_constant(name: str) -> None:
    raise ValueError(f"JSON contains non-finite constant {name}")


def read_demo(paths: dict[str, Path]) -> Demo:
    results = json.loads(paths["results.json"].read_text(encoding="utf-8"), parse_constant=reject_json_constant)
    if not isinstance(results, dict) or results.get("archival") is not True or "benchmark" not in results:
        raise ValueError("JSON is missing the archival experiment or its monitoring benchmark")
    with Image.open(paths[CHART]) as image:
        if image.format != "PNG":
            raise ValueError("Chart must use PNG encoding")
        chart = image.convert("RGB")
    if all(low == high for low, high in chart.getextrema()):
        raise ValueError("Chart has no visible content")
    html = read_html(paths["index.html"], paths[CHART].read_bytes())
    pdf = read_pdf(paths["executive-summary.pdf"], chart)
    return Demo(results, html, pdf, chart)


def compare_charts(expected: Image.Image, actual: Image.Image) -> None:
    if expected.size != actual.size:
        raise ValueError(f"Chart dimensions changed from {expected.size} to {actual.size}")
    histogram = ImageChops.difference(expected, actual).histogram()
    channels = 3 * expected.width * expected.height
    mean_difference = sum((value % 256) * count for value, count in enumerate(histogram)) / channels
    visible_fraction = sum(count for value, count in enumerate(histogram) if value % 256 > 24) / channels
    if mean_difference > 1 or visible_fraction > 0.01:
        raise ValueError(f"Chart pixel drift exceeds tolerance (mean {mean_difference:.3f}, affected {visible_fraction:.2%})")
    print(f"Chart {expected.width} x {expected.height}, mean channel difference {mean_difference:.3f}")


def refresh_assets(generated: dict[str, Path]) -> None:
    # Publish each verified asset only after its replacement is fully written.
    for name, target in ASSETS.items():
        staged = NamedTemporaryFile(dir=target.parent, prefix=".demo-", delete=False)
        scratch = Path(staged.name)
        try:
            with staged, generated[name].open("rb") as source:
                shutil.copyfileobj(source, staged)
            scratch.chmod(0o644)
            scratch.replace(target)
        finally:
            scratch.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="fresh demo report directory")
    parser.add_argument("--refresh", action="store_true", help="replace the four committed snapshots")
    args = parser.parse_args()
    generated = {name: args.bundle / name for name in ASSETS}
    try:
        actual = read_demo(generated)
        if args.refresh:
            refresh_assets(generated)
        expected = read_demo(ASSETS)
        compare_json(expected.results, actual.results)
        if expected.html != actual.html:
            raise ValueError("HTML content changed outside the embedded PNG encoding")
        if expected.pdf != actual.pdf:
            raise ValueError("PDF page size, extractable text or identifying metadata changed")
        compare_charts(expected.chart, actual.chart)
    except (OSError, ValueError, PdfReadError) as error:
        print(f"Demo verification: {error}", file=sys.stderr)
        return 1
    print("Verified demo JSON, standalone HTML, two-page PDF and chart.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
