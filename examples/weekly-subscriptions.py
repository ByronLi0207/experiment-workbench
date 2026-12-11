"""Generate synthetic UK subscription warehouse exports for the weekly-batch example."""

import csv
import json
from pathlib import Path


def write_example(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "assignments.csv").open("w", encoding="utf-8-sig", newline="") as assignments, (
        directory / "outcomes.csv"
    ).open("w", encoding="utf-8-sig", newline="") as outcomes:
        assigned = csv.writer(assignments)
        observed = csv.writer(outcomes)
        assigned.writerow(["Visitor Key", "Test Key", "Paywall Bucket", "Assigned Date"])
        observed.writerow([
            "Visitor Key", "Test Key", "Billing Bucket", "Report Date",
            "Paid Starts 7d", "Gross GBP 7d", "Refunds GBP 7d",
        ])
        for prefix, assigned_date, snapshot, starts in (
            ("archive", "12/04/2026", "12/11/2026", (26, 14)),
            ("current", "04/12/2026", "11/12/2026", (24, 40)),
        ):
            for (arm, billing, refunds), paid_starts in zip(
                (("Original", "A", 2), ("Benefits", "B", 3)), starts,
            ):
                for index in range(120):
                    key = f"{prefix}-{billing}-{index:04}"
                    converted = index < paid_starts
                    assigned.writerow([key, "gb-paywall", arm, assigned_date])
                    observed.writerow([
                        key, "gb-paywall", billing, snapshot, int(converted),
                        "12.99" if converted else "0.00", "3.49" if index < refunds else "0.00",
                    ])
    keys = {"unit_id": "Visitor Key", "experiment_id": "Test Key", "date_format": "day-first"}
    batch = {
        "snapshot_date": "2026-12-11",
        "experiments": [{
            "experiment_id": "gb-paywall",
            "plan": "plan.json",
            "window_start": "2026-12-01",
            "window_end": "2026-12-04",
            "follow_up_days": 7,
            "assignments": {
                **keys, "variant": "Paywall Bucket", "assigned_at": "Assigned Date",
                "variants": {"Original": "control", "Benefits": "treatment"},
            },
            "outcomes": {
                **keys, "variant": "Billing Bucket", "snapshot_date": "Report Date",
                "orders": "Paid Starts 7d", "gross_sales": "Gross GBP 7d", "refunds": "Refunds GBP 7d",
                "variants": {"A": "control", "B": "treatment"},
            },
        }],
    }
    plan = {
        "experiment": "Subscription paywall wording",
        "metric": "7-day paid starts",
        "baseline_rate": 0.2,
        "absolute_lift": 0.15,
        "planned_total": 240,
        "revenue_guardrail": {"metric_column": "net_revenue_gbp_7d", "loss_floor": -0.25, "currency": "GBP"},
    }
    for name, data in (("weekly.json", batch), ("plan.json", plan)):
        (directory / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_example(Path("private/subscriptions"))
