"""Download and verify the publisher's original Hillstrom CSV."""

import argparse
from pathlib import Path

from abtest_workbench.data import DatasetError, fetch_hillstrom


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache"))
    parser.add_argument("--offline", action="store_true", help="Verify an existing cache without networking.")
    args = parser.parse_args()
    try:
        path = fetch_hillstrom(args.cache_dir, download=not args.offline)
    except (DatasetError, OSError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified {path}")


if __name__ == "__main__":
    main()
