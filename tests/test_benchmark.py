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
    assert benchmark["alpha_per_look"] == benchmark["alpha"]
    for scenario in benchmark["scenarios"]:
        results = methods(scenario)
        assert results["fixed_horizon"]["rejections"] == results["naive_peeking"]["rejections"]
        assert results["fixed_paired"]["rejections"] == results["paired_peeking"]["rejections"]
        assert results["alpha_spent_paired"]["rejections"] == results["fixed_paired"]["rejections"]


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
        assert result["median_pairs_to_rejection"] is None
        assert result["rate"] == result["ci_low"] == 0.0
        assert result["ci_high"] == pytest.approx(0.113513393174)


def test_null_benchmark_exposes_peeking_inflation():
    benchmark = run_benchmark(
        [0, 0, 0, 1] * 300, pairs=500, looks=20, replications=2500, baseline=0.20
    )
    simulated = methods(benchmark["scenarios"][0])
    fixed, naive, anytime = (simulated[name] for name in ("fixed_horizon", "naive_peeking", "anytime_valid"))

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

    results = _compare_stopping_rules(
        treatment_wins, control_wins, no_joint_events, schedule, alpha=0.05
    )
    by_method = {result["method"]: result for result in results}

    # At the final fixed look the score test rejects for 0, 1, 2, 6, 7 or 8
    # treatment wins. An earlier crossing catches ten additional paths.
    assert by_method["fixed_horizon"]["rejections"] == 74
    assert by_method["naive_peeking"]["rejections"] == 84
    # At the two scheduled looks the e-test crosses only on all eight equal signs.
    assert by_method["anytime_valid"]["rejections"] == 2
    # Four equal signs give exact p=2/16, so only eight equal signs reject.
    assert by_method["fixed_paired"]["rejections"] == 2
    assert by_method["paired_peeking"]["rejections"] == 2


def test_exact_paired_peeking_counts_crossings_at_their_first_scheduled_look():
    assignments = np.array(list(product((0, 1), repeat=8)))
    treatment_wins = np.column_stack((assignments[:, :6].sum(axis=1), assignments[:, 6:].sum(axis=1)))
    control_wins = np.array([6, 2]) - treatment_wins
    results = _compare_stopping_rules(treatment_wins, control_wins, [0, 0], np.array([6, 8]), 0.05)
    by_method = {result["method"]: result for result in results}

    # Six equal signs reject with exact p=2/64. The final planned look only
    # rejects two of those eight paths, namely eight equal signs.
    assert by_method["fixed_paired"]["rejections"] == 2
    assert by_method["fixed_paired"]["median_pairs_to_rejection"] == 8
    assert by_method["paired_peeking"]["rejections"] == 8
    assert by_method["paired_peeking"]["median_pairs_to_rejection"] == 6
    assert by_method["paired_peeking"]["rates_by_look"] == [8 / 256, 8 / 256]
    # The fixed schedule spends alpha/2. The six-sign p-value 2/64 is too
    # large, so this policy accepts all paths at the first look.
    assert by_method["alpha_spent_paired"]["rates_by_look"] == [0, 2 / 256]
    assert by_method["alpha_spent_paired"]["median_pairs_to_rejection"] == 8


def test_equal_spending_can_reject_early_on_a_prespecified_look():
    assignments = np.array(list(product((0, 1), repeat=8)))
    treatment_wins = np.column_stack((assignments[:, :7].sum(axis=1), assignments[:, 7]))
    control_wins = np.array([7, 1]) - treatment_wins
    results = _compare_stopping_rules(treatment_wins, control_wins, [0, 0], np.array([7, 8]), 0.05)
    equal_spend = next(result for result in results if result["method"] == "alpha_spent_paired")

    # The seven-sign p-value 2/128 crosses 0.025. Four paths begin with
    # seven equal signs including both paths with eight equal signs.
    assert equal_spend["rates_by_look"] == [4 / 256, 4 / 256]
    assert equal_spend["median_pairs_to_rejection"] == 7


def test_alternative_keeps_the_null_streams_and_reports_power_and_first_rejection():
    outcomes = [0, 0, 0, 1] * 600
    options = {"pairs": 1000, "looks": 5, "replications": 800, "baseline": 0.10, "seed": 901}
    default = run_benchmark(outcomes, **options)
    lifted = run_benchmark(outcomes, alternative_lift=0.05, **options)

    assert lifted["scenarios"] == default["scenarios"]
    assert lifted == run_benchmark(outcomes, alternative_lift=0.05, **options)
    alternative = lifted["alternative"]
    assert alternative["id"] == "simulated_alternative"
    assert alternative["baseline"] == 0.10
    assert alternative["treatment_rate"] == pytest.approx(0.15)
    assert alternative["absolute_lift"] == 0.05
    assert alternative["realized_event_rate"] == pytest.approx(0.125, abs=0.002)

    results = methods(alternative)
    fixed = results["fixed_paired"]
    peeking = results["paired_peeking"]
    assert 0.85 < fixed["rate"] < 0.97
    assert fixed["ci_low"] < fixed["rate"] < fixed["ci_high"]
    assert fixed["median_pairs_to_rejection"] == 1000
    assert peeking["rejections"] >= fixed["rejections"]
    assert peeking["median_pairs_to_rejection"] < 1000
    assert all(len(result["rates_by_look"]) == len(lifted["looks"]) for result in results.values())


def test_alternative_grid_reuses_the_primary_and_compares_controlled_policies():
    outcomes = [0, 0, 0, 1] * 600
    options = {"pairs": 1000, "looks": 5, "replications": 1000, "baseline": 0.10, "seed": 901}
    benchmark = run_benchmark(outcomes, **options)
    grid = benchmark["alternative_grid"]

    assert benchmark["alpha_per_look"] == 0.01
    assert [scenario["absolute_lift"] for scenario in grid] == [0.01, 0.02, 0.04]
    assert [scenario["treatment_rate"] for scenario in grid] == pytest.approx([0.11, 0.12, 0.14])
    assert grid[1] == benchmark["alternative"]
    for method in ("fixed_paired", "alpha_spent_paired", "anytime_valid"):
        estimates = [methods(scenario)[method] for scenario in grid]
        assert estimates[0]["rate"] < estimates[1]["rate"] < estimates[2]["rate"]
        assert benchmark["looks"][0] <= estimates[2]["median_pairs_to_rejection"] <= benchmark["pairs"]


def test_grid_drops_lifts_that_round_to_an_invalid_treatment_rate():
    benchmark = run_benchmark(
        [0, 1] * 60, pairs=40, looks=4, replications=40, baseline=0.98, alternative_lift=-0.02
    )

    assert benchmark["alternative"]["treatment_rate"] == pytest.approx(0.96)
    assert [scenario["absolute_lift"] for scenario in benchmark["alternative_grid"]] == [0.01]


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
        ([0, 1] * 4, {"alternative_lift": 0.0}, "alternative_lift"),
        ([0, 1] * 4, {"alternative_lift": 0.96}, "alternative_lift"),
    ],
)
def test_invalid_benchmark_inputs_fail_before_analysis(outcomes, kwargs, message):
    options = {"pairs": 4, "looks": 4, "replications": 10}
    options.update(kwargs)

    with pytest.raises(ValueError, match=message):
        run_benchmark(outcomes, **options)
