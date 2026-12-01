"""Scan release content, including extracted PDF text and image metadata."""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

CJK = re.compile(
    r"[\u2e80-\u2fff\u3000-\u303f\u3040-\u30ff\u3100-\u31ff"
    r"\u3400-\u9fff\uac00-\ud7ff\uf900-\ufaff\uff66-\uff9f"
    r"\U0001b000-\U0001b16f\U00020000-\U000323af]"
)
PERSONAL_PATH = re.compile("/" + "Users" + "/" + r"[^\s<>]+|[A-Za-z]:\\Users\\[^\s<>]+")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")


def scan_content(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        document = PdfReader(path)
        metadata = [str(value) for value in (document.metadata or {}).values()]
        return "\n".join(metadata + [page.extract_text() for page in document.pages])
    if suffix in {".jpg", ".jpeg", ".png"}:
        with Image.open(path) as picture:
            picture.verify()
            return "\n".join(str(value) for value in picture.info.values())
    return path.read_text(encoding="utf-8")


def release_paths(root: Path) -> list[Path]:
    listed = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
    ).decode("utf-8")
    return sorted({root / item for item in listed.split("\0") if item})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", action="append", default=[], help="additional literal personal identifier to check")
    parser.add_argument("--include", action="append", type=Path, default=[], help="also scan a generated output directory")
    args = parser.parse_args()
    if any(not identifier.strip() for identifier in args.name):
        parser.error("personal identifiers must be nonempty")
    root = Path(__file__).resolve().parents[1]
    paths = set(release_paths(root))
    for directory in args.include:
        if not directory.is_dir():
            parser.error(f"directory does not exist: {directory}")
        paths.update(path.resolve() for path in directory.rglob("*") if path.is_file())
    counts = {"CJK": 0, "Personal paths": 0, "Email addresses": 0, "Personal identifiers": 0}
    for path in sorted(paths):
        if not path.is_file():
            continue
        label = str(path.relative_to(root)) if path.is_relative_to(root) else path.name
        text = label + "\n" + scan_content(path)
        lower = text.casefold()
        matches = {
            "CJK": len(CJK.findall(text)),
            "Personal paths": len(PERSONAL_PATH.findall(text)),
            "Email addresses": len(EMAIL.findall(text)),
            "Personal identifiers": sum(lower.count(name.casefold()) for name in args.name),
        }
        for category, count in matches.items():
            counts[category] += count
            if count:
                print(f"{label}: {category} ({count})")
    print(f"Scanned {len(paths)} release files.")
    for category, count in counts.items():
        print(f"{category}: {count}")
    return int(any(counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
