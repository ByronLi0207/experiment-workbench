"""Fixed-horizon statistics for outcomes measured per randomized unit."""

import math
import operator
from collections import defaultdict

import numpy as np
from scipy import special, stats


SPARSE_PLANNING_WARNING = (
    "Sparse planning cells make the normal approximation unreliable. "
    "Consider exact or simulation-based planning."
)


class InsufficientCupedSample(ValueError):
    """The pilot or held-out evaluation lacks two rows in an arm."""


class UnstableCupedAdjustment(ValueError):
    """The fitted adjustment exceeds supported floating-point precision."""


def _probability(value, name):
    value = float(value)
    if not 0 < value < 1:
        raise ValueError(f"{name} must be strictly between 0 and 1")
    return value


def _integer(value, name, minimum):
    if not isinstance(value, (bool, np.bool_)):
        try:
            result = operator.index(value)
            if result >= minimum:
                return result
        except TypeError:
            pass
    raise ValueError(f"{name} must be an integer greater than or equal to {minimum}")


def _binary(values, name, dimensions=(1,)):
    array = np.asarray(values)
    if array.ndim not in dimensions or array.size == 0:
        raise ValueError(f"{name} must be a nonempty binary array")
    if array.dtype.kind not in "biuf" or not np.isin(array, [0, 1]).all():
        raise ValueError(f"{name} must contain only 0 and 1")
    return array.astype(np.int8, copy=False)


def _binary_vectors(outcome, assignment):
    outcome = _binary(outcome, "outcome")
    assignment = _binary(assignment, "assignment")
    if outcome.shape != assignment.shape:
        raise ValueError("outcome and assignment must be the same length")
    return outcome, assignment


def _planning_inputs(baseline_rate, absolute_lift, alpha, treatment_share):
    control = _probability(baseline_rate, "baseline_rate")
    lift = float(absolute_lift)
    treatment = _probability(control + lift, "treatment rate")
    if treatment == control:
        raise ValueError("absolute_lift must change the baseline rate")
    alpha = _probability(alpha, "alpha")
    share = _probability(treatment_share, "treatment_share")
    return control, treatment, lift, alpha, share


def _arm_sizes(total, treatment_share, *, minimum=1):
    n_treatment = math.floor(total * treatment_share + 0.5)
    n_treatment = min(max(n_treatment, minimum), total - minimum)
    return total - n_treatment, n_treatment


def _normal_critical(alpha):
    # Work in log probability when halving alpha would lose precision.
    return float(-special.ndtri_exp(math.log(alpha) - math.log(2)))


def _power_at_sizes(control, treatment, n_control, n_treatment, z_critical):
    control_sd = math.sqrt(control * (1 - control))
    treatment_sd = math.sqrt(treatment * (1 - treatment))
    root_control, root_treatment = math.sqrt(n_control), math.sqrt(n_treatment)
    lift = abs(treatment - control)
    # Equivalent to weighted pooled rate times its complement times (1/nc + 1/nt).
    null_se = math.hypot(
        control_sd / root_treatment, treatment_sd / root_control, lift / math.sqrt(n_control + n_treatment)
    )
    alt_se = math.hypot(control_sd / root_control, treatment_sd / root_treatment)
    cutoff = z_critical * null_se
    return float(stats.norm.cdf((lift - cutoff) / alt_se) + stats.norm.cdf((-lift - cutoff) / alt_se))


def binary_power(baseline_rate, absolute_lift, total_sample, alpha=.05, treatment_share=.5):
    """Approximate power of a two-sided pooled-score test under a specified alternative.

    Both rejection tails are included. The discrete allocation rounds to the
    nearest treatment count, with half-up ties and at least one row in each arm.
    Equal arm sizes agree with R's power.prop.test(strict=TRUE). This normal
    approximation is most useful when expected successes and failures are ample.
    """
    control, treatment, _, alpha, share = _planning_inputs(
        baseline_rate, absolute_lift, alpha, treatment_share
    )
    total = _integer(total_sample, "total_sample", 2)
    n_control, n_treatment = _arm_sizes(total, share)
    return _power_at_sizes(control, treatment, n_control, n_treatment, _normal_critical(alpha))


def plan_sample_size(baseline_rate, absolute_lift, target_power=.80, alpha=.05, treatment_share=.5, *, minimum_total=2):
    """Recommend rounded arm sizes whose model power meets the target.

    Invert the monotone power function at the requested allocation, then check
    the actual integer arm sizes. Rounding can make discrete power locally
    nonmonotone, so the recommendation need not be the shortest integer design.
    An analysis plan can impose a minimum total above the calculator default.
    """
    control, treatment, lift, alpha, share = _planning_inputs(
        baseline_rate, absolute_lift, alpha, treatment_share
    )
    target_power = _probability(target_power, "target_power")
    if target_power <= alpha:
        raise ValueError("target_power must be greater than alpha")
    z_critical = _normal_critical(alpha)
    range_error = "required sample exceeds the supported planning range. Increase the absolute lift or use a less imbalanced allocation."

    def continuous_power(total):
        return _power_at_sizes(control, treatment, total * (1 - share), total * share, z_critical)

    limit = 2**52
    lower = upper = _integer(minimum_total, "minimum_total", 2)
    if upper > limit:
        raise ValueError(range_error)
    while continuous_power(upper) < target_power:
        if upper >= limit:
            raise ValueError(range_error)
        lower, upper = upper + 1, min(limit, upper * 2)
    while lower < upper:
        middle = (lower + upper) // 2
        if continuous_power(middle) >= target_power:
            upper = middle
        else:
            lower = middle + 1

    total, step = lower, 1
    n_control, n_treatment = _arm_sizes(total, share)
    achieved_power = _power_at_sizes(control, treatment, n_control, n_treatment, z_critical)
    while achieved_power < target_power:
        if total >= limit:
            raise ValueError(range_error)
        total = min(limit, total + step)
        step *= 2
        n_control, n_treatment = _arm_sizes(total, share)
        achieved_power = _power_at_sizes(control, treatment, n_control, n_treatment, z_critical)

    min_cell = min(
        n_control * control,
        n_control * (1 - control),
        n_treatment * treatment,
        n_treatment * (1 - treatment),
    )
    return {
        "baseline_rate": control,
        "absolute_lift": lift,
        "treatment_rate": treatment,
        "target_power": target_power,
        "alpha": alpha,
        "treatment_share": share,
        "n_control": n_control,
        "n_treatment": n_treatment,
        "total_sample": total,
        "achieved_power": achieved_power,
        "min_expected_cell": min_cell,
        "sparse": min_cell < 5,
    }


def plan_continuous_sample_size(sd, mde, target_power=.80, alpha=.05, treatment_share=.5):
    """Size a two-sided pooled two-sample t test with a common population SD.

    Equal allocation keeps the arm sizes equal. Other allocations use the
    nearest treatment count with half-up ties and at least two units per arm.
    """
    sd, mde = float(sd), float(mde)
    for value, name in ((sd, "sd"), (mde, "mde")):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    alpha = _probability(alpha, "alpha")
    target_power = _probability(target_power, "target_power")
    share = _probability(treatment_share, "treatment_share")
    if target_power <= alpha:
        raise ValueError("target_power must be greater than alpha")
    effect_size = mde / sd
    if not math.isfinite(effect_size) or effect_size == 0 or alpha / 2 == 0:
        raise ValueError("mde / sd or alpha is outside the supported planning range")

    # Search the integer designs directly. Within this allocation rule both
    # arm sizes are nondecreasing, so power increases with sample size.
    step = 2 if share == .5 else 1

    def design_at(size):
        total = step * size
        n_control, n_treatment = _arm_sizes(total, share, minimum=2)
        degrees = total - 2
        cutoff = stats.t.isf(alpha / 2, degrees)
        noncentrality = effect_size / math.sqrt(1 / n_control + 1 / n_treatment)
        power = float(stats.nct.sf(cutoff, degrees, noncentrality) + stats.nct.cdf(-cutoff, degrees, noncentrality))
        if not math.isfinite(power):
            raise ValueError("could not compute t-test power within the supported numeric range")
        return n_control, n_treatment, power

    limit = 2**52 // step
    lower = upper = 4 // step
    while design_at(upper)[2] < target_power:
        if upper == limit:
            raise ValueError("required sample exceeds the supported planning range")
        lower, upper = upper + 1, min(2 * upper, limit)
    while lower < upper:
        middle = (lower + upper) // 2
        if design_at(middle)[2] < target_power:
            lower = middle + 1
        else:
            upper = middle

    n_control, n_treatment, achieved_power = design_at(lower)
    return {
        "sd": sd,
        "mde": mde,
        "target_power": target_power,
        "alpha": alpha,
        "treatment_share": share,
        "n_control": n_control,
        "n_treatment": n_treatment,
        "total_sample": n_control + n_treatment,
        "achieved_power": achieved_power,
    }


def srm_test(assignment, treatment_share=.5, alpha=.01):
    """Exact two-sided allocation check for a fixed sample of IID Bernoulli assignments.

    The Pearson chi-square statistic and its asymptotic p-value are diagnostic
    outputs. Only the exact binomial p-value is used to flag a mismatch.
    """
    assignment = _binary(assignment, "assignment")
    share = _probability(treatment_share, "treatment_share")
    alpha = _probability(alpha, "alpha")
    total = assignment.size
    n_treatment = int(assignment.sum())
    n_control = total - n_treatment
    expected_treatment = total * share
    expected_control = total * (1 - share)
    chi_square = (n_treatment - expected_treatment) ** 2 / expected_treatment
    chi_square += (n_control - expected_control) ** 2 / expected_control
    p_value = float(stats.binomtest(n_treatment, total, share).pvalue)
    return {
        "n_control": n_control,
        "n_treatment": n_treatment,
        "expected_control": expected_control,
        "expected_treatment": expected_treatment,
        "p_value": p_value,
        "pearson_statistic": chi_square,
        "pearson_p_value": float(stats.chi2.sf(chi_square, 1)),
        "alpha": alpha,
        "flagged": p_value <= alpha,
    }


def pooled_score_p_value(successes_control, successes_treatment, n_control, n_treatment):
    """Vectorized two-sided, uncorrected pooled-score p-value.

    Inputs may broadcast. All-zero and all-one pooled outcomes yield p=1.
    """
    c, t, nc, nt = np.broadcast_arrays(
        *map(lambda values: np.asarray(values, dtype=float),
             (successes_control, successes_treatment, n_control, n_treatment))
    )
    if not all(np.isfinite(v).all() and np.equal(v, np.floor(v)).all() for v in (c, t, nc, nt)):
        raise ValueError("counts must be finite integers")
    if ((nc <= 0) | (nt <= 0) | (c < 0) | (t < 0) | (c > nc) | (t > nt)).any():
        raise ValueError("arm sizes must be positive and successes within each arm size")
    pooled = (c + t) / (nc + nt)
    se = np.sqrt(pooled * (1 - pooled) * (1 / nc + 1 / nt))
    z = np.abs(np.divide(t / nt - c / nc, se, out=np.zeros_like(se), where=se > 0))
    p_value = 2 * stats.norm.sf(z)
    underflow = p_value == 0
    if np.any(underflow):
        # The one-sided tail can underflow before the two-sided p-value does.
        p_value = np.asarray(p_value)
        p_value[underflow] = np.exp(math.log(2) + special.log_ndtr(-z[underflow]))
        return p_value[()]
    return p_value


def _wilson(rate, size, z):
    z_squared = z * z
    scale = 1 + z_squared / size
    center = (rate + z_squared / (2 * size)) / scale
    half = z * math.sqrt(rate * (1 - rate) / size + z_squared / (4 * size * size)) / scale
    return max(0, center - half), min(1, center + half)


def _count_summary(control, treatment):
    nc, nt = control.size, treatment.size
    c, t = int(control.sum()), int(treatment.sum())
    return {
        "n_control": nc,
        "n_treatment": nt,
        "successes_control": c,
        "successes_treatment": t,
        "control_rate": c / nc if nc else None,
        "treatment_rate": t / nt if nt else None,
        "sparse": min(c, t, nc - c, nt - t) < 5,
    }


def fixed_effect(outcome, assignment, alpha=.05):
    """Independent-arm lift, Newcombe's interval, and a pooled-score p-value.

    The interval combines Wilson bounds (Newcombe's method 10). Its inversion
    need not coincide with the score test. Counts smaller than five in any
    arm-by-outcome cell flag the p-value as sparse.
    """
    outcome, assignment = _binary_vectors(outcome, assignment)
    alpha = _probability(alpha, "alpha")
    control, treatment = outcome[assignment == 0], outcome[assignment == 1]
    result = _count_summary(control, treatment)
    nc, nt = control.size, treatment.size
    if not nc or not nt:
        raise ValueError("outcome must include both treatment and control arms")
    pc, pt = result["control_rate"], result["treatment_rate"]
    effect = pt - pc
    z = _normal_critical(alpha)
    lc, uc = _wilson(pc, nc, z)
    lt, ut = _wilson(pt, nt, z)
    return {
        **result,
        "effect": effect,
        "standard_error": math.sqrt(pc * (1 - pc) / nc + pt * (1 - pt) / nt),
        "ci_lower": max(-1.0, effect - math.hypot(pt - lt, uc - pc)),
        "ci_upper": min(1.0, effect + math.hypot(ut - pt, pc - lc)),
        "p_value": float(pooled_score_p_value(control.sum(), treatment.sum(), nc, nt)),
        "alpha": alpha,
        "status": "sparse_outcomes" if result["sparse"] else "ok",
    }


def cuped_effect(outcome, assignment, covariate, pilot_mask, alpha=.05):
    """Learn one CUPED slope on a disjoint pilot, then evaluate fixed-horizon lift.

    Pilot membership and the numeric covariate must be determined before outcomes
    are examined. The pilot slope removes arm means before fitting. The
    evaluation uses Welch inference conditional on that slope, with raw and
    adjusted variance compared on identical held-out units. Both tests and
    intervals are withheld if the holdout has fewer than five events or
    non-events in either arm. A zero adjusted variance also withholds adjusted
    inference. Constant pilot covariates use zero slope. Adjusted arm means
    are covariate-adjusted scores and can fall outside the unit interval.
    """
    outcome, assignment = _binary_vectors(outcome, assignment)
    covariate = np.asarray(covariate, dtype=float)
    pilot = _binary(pilot_mask, "pilot_mask").astype(bool)
    if covariate.shape != outcome.shape or pilot.shape != outcome.shape:
        raise ValueError("outcome, covariate and pilot_mask must be the same length")
    if not np.isfinite(covariate).all():
        raise ValueError("covariate must be finite")
    alpha = _probability(alpha, "alpha")
    pilot_control = pilot & (assignment == 0)
    pilot_treatment = pilot & (assignment == 1)
    control = ~pilot & (assignment == 0)
    treatment = ~pilot & (assignment == 1)
    if min(mask.sum() for mask in (pilot_control, pilot_treatment, control, treatment)) < 2:
        raise InsufficientCupedSample("CUPED requires at least two rows per arm in both pilot and evaluation.")

    # Center and scale before fitting to avoid squaring raw covariate magnitudes.
    scale = float(np.abs(covariate).max()) or 1.0
    scaled_covariate = covariate / scale
    centered_x, centered_y = [], []
    for arm_mask in (pilot_control, pilot_treatment):
        x = scaled_covariate[arm_mask]
        y = outcome[arm_mask]
        centered_x.append(x - x.mean())
        centered_y.append(y - y.mean())
    xc, yc = np.concatenate(centered_x), np.concatenate(centered_y)
    # Elementwise reductions avoid spurious BLAS warnings on macOS.
    cross = float(np.sum(xc * xc))
    scaled_theta = float(np.sum(xc * yc)) / cross if cross else 0.0
    theta = scaled_theta / scale
    center = float(scaled_covariate[pilot].mean())
    with np.errstate(over="ignore", invalid="ignore"):
        adjusted_control = outcome[control] - scaled_theta * (scaled_covariate[control] - center)
        adjusted_treatment = outcome[treatment] - scaled_theta * (scaled_covariate[treatment] - center)
        nc, nt = adjusted_control.size, adjusted_treatment.size
        vc = float(adjusted_control.var(ddof=1)) / nc
        vt = float(adjusted_treatment.var(ddof=1)) / nt
        control_score = float(adjusted_control.mean())
        treatment_score = float(adjusted_treatment.mean())
    adjusted_variance = vc + vt
    effect = treatment_score - control_score
    if not all(math.isfinite(value) for value in (adjusted_variance, control_score, treatment_score, effect)):
        raise UnstableCupedAdjustment("The fitted CUPED adjustment is outside the supported numeric range.")

    raw_variance = float(outcome[control].var(ddof=1)) / nc + float(outcome[treatment].var(ddof=1)) / nt
    raw = _count_summary(outcome[control], outcome[treatment])
    sparse = raw["sparse"]
    if sparse:
        raw.update(
            effect=raw["treatment_rate"] - raw["control_rate"], alpha=alpha, status="sparse_holdout",
            standard_error=None, ci_lower=None, ci_upper=None, p_value=None,
        )
    else:
        raw = fixed_effect(outcome[~pilot], assignment[~pilot], alpha)
    se = math.sqrt(adjusted_variance)
    p_value, ci_lower, ci_upper, df = None, None, None, None
    status = "sparse_holdout" if sparse else "zero_adjusted_variance"
    if se and not sparse:
        df = 1 / ((vc / adjusted_variance) ** 2 / (nc - 1) + (vt / adjusted_variance) ** 2 / (nt - 1))
        p_value = float(2 * stats.t.sf(abs(effect / se), df))
        half = float(stats.t.isf(alpha / 2, df)) * se
        ci_lower, ci_upper = effect - half, effect + half
        status = "ok"
        if not math.isfinite(ci_lower) or not math.isfinite(ci_upper):
            raise UnstableCupedAdjustment("The fitted CUPED interval is outside the supported numeric range.")
    reduction = 1 - adjusted_variance / raw_variance if raw_variance and se else None
    if reduction is not None and not math.isfinite(reduction):
        raise UnstableCupedAdjustment("The CUPED variance ratio is outside the supported numeric range.")
    scores = {key: value for key, value in raw.items() if key not in ("control_rate", "treatment_rate")}
    return {
        "theta": theta if math.isfinite(theta) else None,
        "covariate_center": center * scale,
        "pilot_n": int(pilot.sum()),
        "analysis_n": int((~pilot).sum()),
        "pilot_status": "ok" if cross else "constant_within_arm_covariate",
        "holdout_status": status,
        "raw": raw,
        "adjusted": {
            **scores,
            "control_score": control_score,
            "treatment_score": treatment_score,
            "effect": effect,
            "standard_error": se if status == "ok" else None,
            "ci_lower": ci_lower,
            "ci_upper": ci_upper,
            "p_value": p_value,
            "degrees_of_freedom": df,
            "status": status,
        },
        "raw_variance": raw_variance,
        "adjusted_variance": adjusted_variance,
        "variance_reduction": reduction,
    }


def holm_adjust(p_values):
    """Adjust over the full family, retaining None tests as p=1 internally."""
    p_values = list(p_values)
    values = np.array([1 if p is None else p for p in p_values], dtype=float)
    if not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("p-values must be within [0, 1] or None")
    order = np.argsort(values)
    ranked = np.minimum(1, np.maximum.accumulate(values[order] * (len(values) - np.arange(len(values)))))
    adjusted = np.empty_like(ranked)
    adjusted[order] = ranked
    return [float(value) if p is not None else None for p, value in zip(p_values, adjusted)]


def segment_effects(outcome, assignment, segments, alpha=.05, min_per_arm=30, reference=None):
    """Explore disjoint segment effects and contrasts versus one reference.

    Supply baseline-defined segments and a reference selected before outcomes.
    If the reference is omitted, the first sorted label is used. If the
    specified reference is absent, within-segment effects remain available.
    Contrasts use
    independent-arm plug-in variances on the additive risk-difference scale.
    Segment and interaction p-values use two separate Holm families and the
    shown intervals are pointwise. An unavailable test retains its place in its
    family and its adjusted p-value is returned as None.
    """
    outcome, assignment = _binary_vectors(outcome, assignment)
    segments = np.asarray(segments, dtype=object)
    if segments.shape != outcome.shape:
        raise ValueError("outcome and segments must be the same length")
    group_indices = defaultdict(list)
    for index, name in enumerate(segments):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("segments must contain nonempty string labels")
        group_indices[name].append(index)
    alpha = _probability(alpha, "alpha")
    min_per_arm = _integer(min_per_arm, "min_per_arm", 1)
    groups = sorted(group_indices)
    reference = groups[0] if reference is None else reference
    rows = {}
    for name in groups:
        indices = group_indices[name]
        y, a = outcome[indices], assignment[indices]
        result = _count_summary(y[a == 0], y[a == 1])
        minimum = min(result["n_control"], result["n_treatment"])
        if minimum:
            result = fixed_effect(y, a, alpha)
        else:
            result.update(dict.fromkeys(("effect", "standard_error", "ci_lower", "ci_upper", "p_value")))
        if minimum < min_per_arm:
            result["status"] = "insufficient_arms"
        if result["status"] != "ok":
            result["p_value"] = None
        rows[name] = {**result, "segment": name}

    base = rows.get(reference)
    contrasts = []
    z = _normal_critical(alpha)
    contrast_groups = rows.items() if base is not None else ()
    for name, group in contrast_groups:
        if name == reference:
            continue
        effect = None
        if group["effect"] is not None and base["effect"] is not None:
            effect = group["effect"] - base["effect"]
        status = group["status"] if group["status"] != "ok" else base["status"]
        contrast = {
            "segment": name, "reference": reference, "effect": effect,
            "standard_error": None, "ci_lower": None, "ci_upper": None,
            "p_value": None, "status": status,
        }
        if status == "ok":
            se = math.hypot(base["standard_error"], group["standard_error"])
            contrast.update(
                standard_error=se, ci_lower=effect - z * se, ci_upper=effect + z * se,
                p_value=float(2 * stats.norm.sf(abs(effect / se))),
            )
        contrasts.append(contrast)

    effects = list(rows.values())
    for family in (effects, contrasts):
        adjusted = holm_adjust([row["p_value"] for row in family])
        for row, p in zip(family, adjusted):
            row["p_holm"] = p
            row["reject_holm"] = p is not None and p <= alpha
    return {
        "effects": effects,
        "interactions": contrasts,
        "reference": reference if base is not None else None,
        "reference_status": "available" if base is not None else "absent",
        "alpha": alpha,
        "min_per_arm": min_per_arm,
    }
