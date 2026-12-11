"""Create synthetic assignment and activation exports for a transit app trial."""

import csv
import json
from datetime import date, timedelta
from pathlib import Path


def write_example(root):
    root.mkdir(parents=True)
    experiment = "fare-cap-notice"
    snapshot = "2026-12-11"
    start = date(2026, 12, 1)
    variants = {"existing": "control", "with-example": "treatment"}
    assignments, outcomes = [], []
    for index in range(200):
        arm, activations = ("existing", 28) if index % 2 == 0 else ("with-example", 51)
        rider = f"{index + 1:06d}"
        assigned = start + timedelta(days=index // 2 % 4)
        key = (rider, experiment, arm)
        assignments.append((*key, f"{assigned} 08:30:00", "App | Rider account"))
        outcomes.append((*key, snapshot, int((index // 2 * 37) % 100 < activations)))

    # Include an assignment too recent for follow-up and an older outcome snapshot.
    assignments.append(("000201", experiment, "existing", "2026-12-09 08:30:00", "App | Rider account"))
    outcomes.extend([
        ("000201", experiment, "existing", snapshot, 1),
        ("000001", experiment, "existing", "2026-12-10", 0),
    ])
    with (root / "assignments.txt").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="|", quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writerow(["rider_key", "experiment_key", "message_arm", "assigned_at", "source_channel"])
        writer.writerows(assignments)
    with (root / "activations.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Rider Key", "Trial Key", "Message Arm", "Snapshot Day", "Activations 7d"])
        writer.writerows(outcomes)

    (root / "plan.json").write_text(json.dumps({
        "experiment": "Fare cap notice with an example",
        "metric": "7-day fare-cap activation",
        "baseline_rate": 0.28,
        "absolute_lift": 0.23,
        "planned_total": 200,
    }, indent=2) + "\n", encoding="utf-8")
    (root / "weekly.json").write_text(json.dumps({
        "snapshot_date": snapshot,
        "experiments": [{
            "experiment_id": experiment, "plan": "plan.json",
            "window_start": start.isoformat(), "window_end": "2026-12-04", "follow_up_days": 7,
            "assignments": {
                "delimiter": "|", "unit_id": "rider_key", "experiment_id": "experiment_key",
                "variant": "message_arm", "assigned_at": "assigned_at", "variants": variants,
            },
            "outcomes": {
                "unit_id": "Rider Key", "experiment_id": "Trial Key", "variant": "Message Arm",
                "snapshot_date": "Snapshot Day", "orders": "Activations 7d", "variants": variants,
            },
        }],
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    directory = Path("private/fare-notice")
    try:
        write_example(directory)
    except FileExistsError:
        raise SystemExit(f"{directory} already exists. Run the example in a fresh directory.") from None
