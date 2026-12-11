"""Create synthetic paired exports for a weekly energy program review."""

import argparse
import csv
import json
import random
from pathlib import Path


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path, help="new directory for the synthetic exports")
output = parser.parse_args().output
try:
    output.mkdir(parents=True)
except FileExistsError:
    parser.error(f"{output} already exists. Choose a new directory for the synthetic exports.")
rng = random.Random(52)
profiles = [(1, 1)] * 5 + [(1, 0)] * 3 + [(0, 1)] * 9 + [(0, 0)] * 7
rng.shuffle(profiles)
roster, outcomes = [], []
for order in range(1, 33):
    premises = [f"{2 * order - 1:07d}", f"{2 * order:07d}"]
    rng.shuffle(premises)
    assigned = "2026-12-01" if order <= len(profiles) else "2026-12-08"
    for arm, premise in enumerate(premises):
        roster.append((premise, ("control", "treatment")[arm], order, assigned))
        if order <= len(profiles):
            active = ("No", "Yes")[profiles[order - 1][arm]]
            outcomes.append((premise, ("Standard guide", "Schedule guide")[arm], active, order, "2026-12-11"))
write_csv(output / "dispatch.csv", ("Premise ID", "Guide allocation", "Planned sequence", "Assigned date"), roster)
write_csv(output / "activations.csv", ("Premise key", "Guide delivered", "Schedule active within 7 days",
                                       "Monitoring sequence", "Snapshot date"), sorted(outcomes))
plan = {
    "experiment": "Home energy guide",
    "metric": "Seven-day schedule activation",
    "baseline_rate": 0.30,
    "absolute_lift": 0.15,
    "treatment_share": 0.5,
    "alpha": 0.05,
    "design": "randomized_pairs",
}
(output / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
