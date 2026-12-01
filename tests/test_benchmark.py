import json
from itertools import product

import numpy as np
import pytest

from abtest_workbench.benchmark import _compare_stopping_rules, run_benchmark


def methods(scenario):
    return {result["method"]: result for result in scenario["results"]}


def test_single_look_matches_fixed_horizon():
    outcomes = [0, 1] * 60
    benchmark = run_benchmark(outcomes, pairs=40, looks=1, replications=200)

    assert benchmark["looks"] == [40]
    for scenario in benchmark["scenarios"]:
        results = methods(scenario)
        assert results["fixed_horizon"]["rejections"] == results["naive_peeking"]["rejections"]


def test_real_replay_preserves_the_sample_and_reports_wilson_uncertainty():
    outcomes = [0] * 59 + [1]
    benchmark = run_benchmark(outcomes, pairs=30, looks=4, replications=30)
    replay = benchmark["scenarios"][1]

    assert benchmark["looks"] == [7, 15, 22, 30]
    assert replay["id"] == "real_replay"
    assert replay["realized_event_rate"] == pytest.approx(1 / 60)
    assert replay["discordant_pairs"] == 1
    for result in replay["results"]:
        assert result["rejections"] == 0
        assert result["rate"] == result["ci_low"] == 0.0
        assert result["ci_high"] == pytest.approx(0.113513393174)


def test_null_benchmark_exposes_peeking_inflation():
    benchmark = run_benchmark(
        [0, 0, 0, 1] * 300, pairs=500, looks=20, replications=2500, baseline=0.20
    )
    fixed, naive, anytime = benchmark["scenarios"][0]["results"]

    assert 0.03 < fixed["rate"] < 0.07
    assert naive["rate"] > 0.10
    assert anytime["rate"] < 0.07
    assert fixed["rates_by_look"] == [None] * 19 + [fixed["rate"]]
    for result in (naive, anytime):
        assert result["rates_by_look"] == sorted(result["rates_by_look"])
        assert result["rates_by_look"][-1] == result["rate"]


def test_stopping_rules_against_all_fair_assignments_for_eight_discordant_pairs():
    assignments = np.array(list(product((0, 1), repeat=8)))
    treatment_wins = assignments.reshape(256, 2, 4).sum(axis=2)
    control_wins = 4 - treatment_wins
    no_joint_events = np.array([0, 0])
    schedule = np.array([4, 8])

    fixed, naive, anytime = _compare_stopping_rules(
        treatment_wins, control_wins, no_joint_events, schedule, alpha=0.05
    )

    # At the final fixed look the score test rejects for 0, 1, 2, 6, 7 or 8
    # treatment wins. An earlier crossing catches ten additional paths.
    assert fixed["rejections"] == 74
    assert naive["rejections"] == 84
    # At the two scheduled looks the e-test crosses only on all eight equal signs.
    assert anytime["rejections"] == 2


def test_seed_reproduces_a_serializable_report():
    outcomes = np.array([0, 1] * 30)
    first = run_benchmark(outcomes, pairs=30, looks=4, replications=30, seed=901)
    second = run_benchmark(outcomes, pairs=30, looks=4, replications=30, seed=901)

    assert json.loads(json.dumps(first, allow_nan=False)) == second


@pytest.mark.parametrize(
    ("outcomes", "kwargs", "message"),
    [
        ([0, 1, 0], {}, "at least 8"),
        ([0, 1, 0, 1, 0, 1, 0, np.nan], {}, "real_outcomes"),
        ([[0, 1]] * 4, {}, "real_outcomes"),
        ([0, 1] * 4, {"looks": 5}, "looks"),
        ([0, 1] * 4, {"replications": 0}, "replications"),
        ([0, 1] * 4, {"baseline": 1.0}, "baseline"),
        ([0, 1] * 4, {"alpha": float("nan")}, "alpha"),
    ],
)
def test_invalid_benchmark_inputs_fail_before_analysis(outcomes, kwargs, message):
    options = {"pairs": 4, "looks": 4, "replications": 10}
    options.update(kwargs)

    with pytest.raises(ValueError, match=message):
        run_benchmark(outcomes, **options)
