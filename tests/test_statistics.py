import numpy as np
import pytest
from statsmodels.stats.proportion import power_proportions_2indep

from abtest_workbench.statistics import (
    binary_power,
    cuped_effect,
    fixed_effect,
    holm_adjust,
    plan_sample_size,
    pooled_score_p_value,
    segment_effects,
    srm_test,
)


def sample(n_control, wins_control, n_treatment, wins_treatment):
    outcomes = (
        [1] * wins_control
        + [0] * (n_control - wins_control)
        + [1] * wins_treatment
        + [0] * (n_treatment - wins_treatment)
    )
    assignments = [0] * n_control + [1] * n_treatment
    return np.asarray(outcomes), np.asarray(assignments)


def test_power_matches_base_r_strict_two_sided():
    # stats::power.prop.test(n=3841,p1=.1,p2=.12,strict=TRUE)
    assert binary_power(.10, .02, 7682) == pytest.approx(.8000165286163741)
    plan = plan_sample_size(.10, .02)
    assert (plan["n_control"], plan["n_treatment"]) == (3841, 3841)
    assert plan["achieved_power"] == pytest.approx(.8000165286163741)
    assert binary_power(.10, .02, 7681) < .80


def test_unequal_allocation_and_negative_lift():
    plan = plan_sample_size(.13, -.02, treatment_share=.30)
    assert plan["n_treatment"] / plan["total_sample"] == pytest.approx(.30, abs=.0001)
    assert binary_power(.13, -.02, plan["total_sample"], treatment_share=.30) >= .80
    assert binary_power(.13, -.02, plan["total_sample"] - 1, treatment_share=.30) < .80
    assert plan["achieved_power"] == pytest.approx(
        power_proportions_2indep(
            -.02, .13, plan["n_treatment"],
            ratio=plan["n_control"] / plan["n_treatment"],
        ).power
    )


def test_binary_plan_can_use_smallest_positive_alpha():
    alpha = float.fromhex("0x0.0000000000001p-1022")
    plan = plan_sample_size(.10, .02, alpha=alpha)
    assert plan["achieved_power"] >= .80
    assert binary_power(.10, .02, plan["total_sample"], alpha=alpha) == pytest.approx(plan["achieved_power"])


@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_extreme_allocation_reports_planning_limit_without_warning():
    share = float.fromhex("0x0.0000000000001p-1022")
    with pytest.raises(ValueError, match="less imbalanced allocation"):
        plan_sample_size(.10, .02, treatment_share=share)


def test_rounded_plan_meets_target_even_when_discrete_power_dips():
    baseline = .1303868721664012
    lift = .35566830857219783 - baseline
    share = .9497867793352289
    target = .07744945617825802
    assert binary_power(baseline, lift, 70, treatment_share=share) > target
    assert binary_power(baseline, lift, 71, treatment_share=share) < target
    plan = plan_sample_size(baseline, lift, target_power=target, treatment_share=share)
    assert plan["sparse"] is True
    assert plan["achieved_power"] >= target
    assert plan["achieved_power"] == pytest.approx(
        binary_power(baseline, lift, plan["total_sample"], treatment_share=share)
    )


def test_binomial_srm_matches_r_and_retains_pearson_diagnostic():
    # stats::binom.test(60,100,p=.5) and chisq.test(c(40,60),p=c(.5,.5)).
    result = srm_test([0] * 40 + [1] * 60, alpha=.06)
    assert result["p_value"] == pytest.approx(.05688793364098087)
    assert result["pearson_p_value"] == pytest.approx(.0455002638963583)
    assert result["expected_treatment"] == 50
    assert result["flagged"] is True
    assert srm_test([1] * 10)["p_value"] == pytest.approx(.001953125)


def test_fixed_binary_effect_matches_r_score_test_and_newcombe():
    # stats::prop.test(c(25,15),c(100,100),correct=FALSE).
    outcome, assignment = sample(100, 15, 100, 25)
    result = fixed_effect(outcome, assignment)
    assert result["effect"] == pytest.approx(.10)
    assert result["p_value"] == pytest.approx(.0770998717435417)
    # Newcombe (1998), method 10, evaluated using stats::qnorm in R.
    assert result["ci_lower"] == pytest.approx(-.0114411203855361)
    assert result["ci_upper"] == pytest.approx(.2090847585628450)
    assert result["sparse"] is False


def test_fixed_binary_interval_keeps_uncertainty_with_no_events():
    result = fixed_effect(*sample(5, 0, 5, 0))
    assert result["p_value"] == 1
    assert result["ci_upper"] == pytest.approx(.4344824647831746)
    assert result["ci_lower"] == pytest.approx(-.4344824647831746)
    assert result["sparse"] is True
    assert np.allclose(pooled_score_p_value([0, 15], [0, 25], [5, 100], [5, 100]),
                       [1, .0770998717435417])


def test_cuped_pilot_and_welch_evaluation_match_r():
    # lm(y ~ x + a) on the pilot, then stats::t.test on held-out adjusted outcomes.
    covariate = np.tile([0, 0, 0, 0, 1, 1, 1, 1], 6)
    arm = np.asarray([0] * 8 + [1] * 8 + [0] * 16 + [1] * 16)
    outcome = covariate.copy()
    outcome[[20, 28]] = 0
    outcome[[32, 40]] = 1
    result = cuped_effect(outcome, arm, covariate, np.arange(48) < 16)
    assert result["theta"] == pytest.approx(1)
    assert result["analysis_n"] == 32
    assert result["pilot_n"] == 16
    assert result["holdout_status"] == "ok"
    adjusted = result["adjusted"]
    assert adjusted["control_score"] == pytest.approx(.375)
    assert adjusted["treatment_score"] == pytest.approx(.625)
    assert "control_rate" not in adjusted
    assert "treatment_rate" not in adjusted
    assert adjusted["effect"] == pytest.approx(.25)
    assert adjusted["standard_error"] == pytest.approx(.120761472884912)
    assert adjusted["p_value"] == pytest.approx(.04713721947955542)
    assert adjusted["ci_lower"] == pytest.approx(.003372170144775417)
    assert adjusted["ci_upper"] == pytest.approx(.496627829855224523)
    assert result["variance_reduction"] == pytest.approx(.5333333333333333)
    assert result["adjusted_variance"] == pytest.approx(.01458333333333333)
    assert result["raw_variance"] == pytest.approx(.03125)


@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_cuped_large_pilot_uses_finite_covariates_without_warnings():
    index = np.arange(16384)
    outcome, assignment = index % 7 == 1, index % 2
    covariate = (index % 997) / 19.0
    result = cuped_effect(outcome, assignment, covariate, index < 8192)
    assert result["theta"] == pytest.approx(7.959386389242252e-07)
    assert result["adjusted"]["status"] == "ok"


def test_sparse_cuped_holdout_is_descriptive_even_with_nonzero_variance():
    y = np.tile([0, 1], 6)
    a = np.asarray([0] * 4 + [1] * 4 + [0] * 2 + [1] * 2)
    x = np.arange(len(y), dtype=float)
    result = cuped_effect(y, a, x, np.arange(len(y)) < 8)
    assert result["holdout_status"] == "sparse_holdout"
    assert result["adjusted"]["effect"] is not None
    assert result["raw_variance"] > 0
    assert result["adjusted_variance"] > 0
    for estimate in (result["raw"], result["adjusted"]):
        assert estimate["p_value"] is estimate["ci_lower"] is estimate["ci_upper"] is None


def test_degenerate_cuped_retains_point_but_marks_inference_unavailable():
    x = np.tile([0, 1], 14)
    a = np.asarray([0] * 4 + [1] * 4 + [0] * 10 + [1] * 10)
    result = cuped_effect(x, a, x, np.arange(28) < 8)
    assert result["adjusted"]["effect"] == 0
    assert result["adjusted"]["p_value"] is None
    assert result["adjusted"]["ci_lower"] is None
    assert result["adjusted"]["ci_upper"] is None
    assert result["adjusted"]["status"] == "zero_adjusted_variance"
    assert result["holdout_status"] == "zero_adjusted_variance"
    assert result["adjusted_variance"] == 0
    assert result["variance_reduction"] is None


def test_holm_matches_base_r_and_preserves_absent_positions():
    assert holm_adjust([.01, .04, .03, .002, .35]) == pytest.approx([.04, .09, .09, .01, .35])
    assert holm_adjust([.01, None, .04]) == [.03, None, .08]


def test_segment_interactions_compare_effects_and_keep_sparse_member():
    y1, a1 = sample(100, 10, 100, 30)
    y2, a2 = sample(100, 20, 100, 30)
    y3, a3 = sample(100, 0, 100, 2)
    labels = ["new"] * 200 + ["returning"] * 200 + ["sparse"] * 200
    result = segment_effects(np.r_[y1, y2, y3], np.r_[a1, a2, a3], labels, reference="returning")
    assert result["reference"] == "returning"
    new, sparse = result["interactions"]
    # Difference of independent risk differences and stats::pnorm in R.
    assert new["effect"] == pytest.approx(.10)
    assert new["p_value"] == pytest.approx(.2218231983068058)
    assert new["p_holm"] == pytest.approx(2 * .2218231983068058)
    assert sparse["p_holm"] is None
    assert sparse["status"] == "sparse_outcomes"
    assert result["effects"][0]["reject_holm"] is True


def test_segment_analysis_is_independent_of_export_order():
    control, arm = sample(20, 7, 20, 11)
    other, _ = sample(20, 8, 20, 15)
    outcome = np.r_[control, other]
    assignment = np.tile(arm, 2)
    labels = np.repeat(["mobile", "desktop"], len(arm))
    order = np.arange(len(outcome)).reshape(2, -1).T.ravel()
    grouped = segment_effects(outcome, assignment, labels, min_per_arm=10)
    interleaved = segment_effects(outcome[order], assignment[order], labels[order], min_per_arm=10)
    assert grouped == interleaved
    assert [row["segment"] for row in grouped["effects"]] == ["desktop", "mobile"]
    assert grouped["reference"] == "desktop"


@pytest.mark.parametrize(
    "function, args",
    [
        (fixed_effect, ([0, 2], [0, 1])),
        (fixed_effect, ([0, 1], [0, 0])),
        (srm_test, ([0, 1], 1)),
        (plan_sample_size, (.99, .02)),
        (cuped_effect, ([0, 1, 1, 0], [0, 1, 0, 1], [1, 1, 2, 2], [0, 0, 0, 0])),
        (segment_effects, ([0, 1, 1, 0], [0, 1, 0, 1], ["a", None, "a", "b"])),
    ],
)
def test_invalid_inputs_are_rejected(function, args):
    with pytest.raises(ValueError):
        function(*args)
