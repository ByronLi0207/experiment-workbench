"""Create a synthetic volunteer training snapshot in private/training."""

import csv
import json
from datetime import date, timedelta
from pathlib import Path


root = Path("private/training")
root.mkdir(parents=True)
snapshot = "2026-12-11"
window_start = date(2026, 11, 28)
keys = {
    "unit_id": "Enrollment ID", "experiment_id": "Trial ID", "variant": "Reminder Group",
    "variants": {"standard": "control", "new": "treatment"},
}
assignments, outcomes, experiments = [], [], []
for trial, offset, control_completions, treatment_completions, missing_ids in (
    ("orientation-subject", 0, 18, 32, set()),
    ("orientation-timing", 100, 18, 25, {119, 142, 191}),
):
    plan_file = f"{trial}.json"
    (root / plan_file).write_text(json.dumps({
        "experiment": trial, "metric": "7-day training completion",
        "baseline_rate": 0.375, "absolute_lift": 0.285, "planned_total": 96,
        "treatment_share": 0.5, "target_power": 0.8, "alpha": 0.05,
    }, indent=2) + "\n", encoding="utf-8")
    experiments.append({
        "experiment_id": trial, "plan": plan_file,
        "window_start": window_start.isoformat(), "window_end": "2026-12-04", "follow_up_days": 7,
        "assignments": {**keys, "assigned_at": "Assigned At"},
        "outcomes": {**keys, "snapshot_date": "Snapshot Date", "orders": "Course Completions 7d"},
    })
    for index in range(96):
        number = offset + index + 1
        arm, completed = ("standard", control_completions) if index < 48 else ("new", treatment_completions)
        assigned = window_start + timedelta(days=index % 7)
        key = [f"{number:04d}", trial, arm]
        assignments.append([*key, f"{assigned}T09:00:00-08:00"])
        if number not in missing_ids:
            outcomes.append([*key, snapshot, int(index % 48 < completed)])
    # Include one later enrollment and one outcome from an older snapshot.
    assignments.append([f"{offset + 97:04d}", trial, "new", "2026-12-09T09:00:00-08:00"])
    outcomes.append([f"{offset + 97:04d}", trial, "new", snapshot, 1])
    outcomes.append([f"{offset + 1:04d}", trial, "standard", "2026-12-10", 0])

for name, fields, rows in (
    ("assignments", ["Assigned At"], assignments),
    ("completions", ["Snapshot Date", "Course Completions 7d"], outcomes),
):
    with (root / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Enrollment ID", "Trial ID", "Reminder Group", *fields])
        writer.writerows(rows)
(root / "weekly.json").write_text(json.dumps({
    "snapshot_date": snapshot, "experiments": experiments,
}, indent=2) + "\n", encoding="utf-8")
