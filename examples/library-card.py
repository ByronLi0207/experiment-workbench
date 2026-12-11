"""Write synthetic library-card experiment exports into a new private directory."""

import csv
from pathlib import Path


def main():
    directory = Path("private/library-card")
    directory.mkdir(parents=True)
    with (directory / "assignments.csv").open("w", encoding="utf-8", newline="") as ledger, (
        directory / "outcomes.csv"
    ).open("w", encoding="utf-8", newline="") as outcomes:
        assigned, observed = csv.writer(ledger), csv.writer(outcomes)
        assigned.writerow(["Experiment Session", "Allocation Bucket", "Experiment Key", "Assigned At UTC"])
        observed.writerow(["Application Session", "Form Variant", "Card Issued", "Snapshot Day"])
        for index in range(121):
            unit = f"{index + 1:06d}"
            day = 27 + index % 4
            control = index % 2 == 1
            bucket, form, events = ("A", "Current form", 18) if control else ("B", "Guided form", 36)
            issued = "Yes" if index // 2 < events else "No"
            assigned.writerow([unit, bucket, "card-form-v2", f"2026-11-{day:02d}T09:30:00Z"])
            observed.writerow([unit, form, issued, "2026-12-11"])


if __name__ == "__main__":
    main()
