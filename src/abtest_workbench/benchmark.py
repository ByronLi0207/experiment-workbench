"""Compare stopping rules under simulated alternatives and two null scenarios."""

from math import log

import numpy as np
from numpy.typing import ArrayLike
from scipy.stats import binom, binomtest

from .sequential import paired_log_e
from .statistics import _binary, _integer, _probability, pooled_score_p_value


_GRID_LIFTS = (0.01, 0.02, 0.04)


def run_benchmark(
    real_outcomes: ArrayLike,
    *,
    replications: int = 2_000,
    pairs: int = 2_000,
    looks: int = 20,
    baseline: float = 0.05,
    alternative_lift: float = 0.02,
    alpha: float = 0.05,
    seed: int = 20_261_201,
) -> dict:
    """Return rejection frequencies and 95% Monte Carlo intervals.

    The comparison uses a common schedule of completed balanced pairs. Under the
    simulated null, both arms independently draw from Bernoulli(baseline). Under
    the replay null, a single sample and its pair order are held fixed across
    replications, and each pair is independently rerandomized with a fair coin.
    Pass one arm's observed outcomes for a replay conditioned on that arm. The
    separate alternative simulation uses the same schedule and draws independent
    binary outcomes at baseline and baseline plus alternative_lift. The lift must
    change the risk and keep the treatment rate strictly between zero and one.
    The sensitivity grid uses one, two and four percentage-point lifts where the
    resulting treatment risk is valid. A grid point matching the primary lift
    shares the primary simulation.
    """
    replications = _integer(replications, "replications", 1)
    pairs = _integer(pairs, "pairs", 1)
    looks = _integer(looks, "looks", 1)
    seed = _integer(seed, "seed", 0)
    if looks > pairs:
        raise ValueError("looks cannot exceed the number of pairs")
    baseline = _probability(baseline, "baseline")
    alpha = _probability(alpha, "alpha")
    alternative_lift = float(alternative_lift)
    treatment_rate = _probability(baseline + alternative_lift, "baseline + alternative_lift")
    if treatment_rate == baseline:
        raise ValueError("alternative_lift must change the treatment rate")

    outcomes = _binary(real_outcomes, "real_outcomes")
    if outcomes.size < 2 * pairs:
        raise ValueError(f"real_outcomes must contain at least {2 * pairs} observations")

    schedule = np.array([(look * pairs) // looks for look in range(1, looks + 1)])
    block_sizes = np.diff(schedule, prepend=0)
    simulation_seed, replay_seed, alternative_seed, *grid_seeds = np.random.SeedSequence(seed).spawn(
        3 + len(_GRID_LIFTS)
    )
    simulation = np.random.default_rng(simulation_seed)
    replay = np.random.default_rng(replay_seed)

    # Block counts have the same law as sampling and classifying each pair.
    # The categories are (0,0), treatment-only, control-only, and (1,1).
    discordance_probability = (1 - baseline) * baseline
    outcome_probabilities = (
        (1 - baseline) ** 2,
        discordance_probability,
        discordance_probability,
        baseline ** 2,
    )
    sim_treatment_wins, sim_control_wins, sim_both = _simulate_pair_counts(
        simulation, block_sizes, outcome_probabilities, replications
    )
    alternative = _simulate_alternative(
        baseline, alternative_lift, alternative_seed, block_sizes, schedule, replications, alpha
    )
    alternative_grid = [
        alternative if lift == alternative_lift else _simulate_alternative(
            baseline, lift, grid_seed, block_sizes, schedule, replications, alpha
        )
        for lift, grid_seed in zip(_GRID_LIFTS, grid_seeds)
        if baseline < baseline + lift < 1
    ]

    # Flipping individual fair coins within a fixed block is equivalent to one
    # binomial draw on the number of discordant pairs in that block.
    chosen = replay.choice(outcomes.size, size=2 * pairs, replace=False)
    paired_outcomes = outcomes[chosen].reshape(pairs, 2)
    pair_totals = paired_outcomes.sum(axis=1)
    block_starts = np.r_[0, schedule[:-1]]
    replay_discordance = np.add.reduceat((pair_totals == 1).astype(int), block_starts)
    replay_both = np.add.reduceat((pair_totals == 2).astype(int), block_starts)
    replay_treatment_wins = replay.binomial(replay_discordance, 0.5, size=(replications, looks))
    replay_control_wins = replay_discordance - replay_treatment_wins

    return {
        "alpha": alpha,
        "alpha_per_look": alpha / looks,
        "confidence_level": 0.95,
        "replications": replications,
        "pairs": pairs,
        "looks": schedule.tolist(),
        "seed": seed,
        "alternative": alternative,
        "alternative_grid": alternative_grid,
        "scenarios": [
            {
                "id": "simulated",
                "label": "Simulated Bernoulli null",
                "description": "Independent binary outcomes with the same event rate in both arms.",
                "baseline": baseline,
                "realized_event_rate": float(
                    (sim_treatment_wins + sim_control_wins + 2 * sim_both).sum()
                    / (2 * pairs * replications)
                ),
                "results": _compare_stopping_rules(
                    sim_treatment_wins, sim_control_wins, sim_both, schedule, alpha
                ),
            },
            {
                "id": "real_replay",
                "label": "Observed-outcome null replay",
                "description": (
                    "Fixed observed outcomes with independent fair reassignment within each "
                    "fixed pair. Replay order is artificial."
                ),
                "realized_event_rate": float(pair_totals.sum() / (2 * pairs)),
                "source_units": int(outcomes.size),
                "discordant_pairs": int(replay_discordance.sum()),
                "results": _compare_stopping_rules(
                    replay_treatment_wins, replay_control_wins, replay_both, schedule, alpha
                ),
            },
        ],
    }


def _simulate_pair_counts(rng, block_sizes, probabilities, replications):
    counts = np.stack(
        [rng.multinomial(size, probabilities, size=replications) for size in block_sizes],
        axis=1,
    )
    return counts[:, :, 1], counts[:, :, 2], counts[:, :, 3]


def _simulate_alternative(baseline, lift, seed, block_sizes, schedule, replications, alpha):
    treatment_rate = baseline + lift
    probabilities = (
        (1 - baseline) * (1 - treatment_rate),
        (1 - baseline) * treatment_rate,
        baseline * (1 - treatment_rate),
        baseline * treatment_rate,
    )
    treatment_wins, control_wins, both = _simulate_pair_counts(
        np.random.default_rng(seed), block_sizes, probabilities, replications
    )
    return {
        "id": "simulated_alternative",
        "label": "Simulated nonzero lift",
        "description": "Independent binary outcomes at distinct control and treatment event rates.",
        "baseline": baseline,
        "treatment_rate": treatment_rate,
        "absolute_lift": lift,
        "realized_event_rate": float(
            (treatment_wins + control_wins + 2 * both).sum() / (2 * int(schedule[-1]) * replications)
        ),
        "results": _compare_stopping_rules(treatment_wins, control_wins, both, schedule, alpha),
    }


def _compare_stopping_rules(treatment_wins, control_wins, both_successes, schedule, alpha):
    """Reduce block counts into first-crossing events on the common look grid."""
    treatment_cumulative = np.cumsum(treatment_wins, axis=-1)
    control_cumulative = np.cumsum(control_wins, axis=-1)
    both_cumulative = np.cumsum(both_successes, axis=-1)
    fixed_p = pooled_score_p_value(
        control_cumulative + both_cumulative,
        treatment_cumulative + both_cumulative,
        schedule,
        schedule,
    )
    score_crossing = fixed_p <= alpha
    evidence_crossing = paired_log_e(treatment_cumulative, control_cumulative) >= -log(alpha)
    # Exact two-sided sign test conditional on the number of discordant pairs.
    # For a fair coin the equal or more extreme outcomes are both symmetric tails.
    discordant = treatment_cumulative + control_cumulative
    fewer_wins = np.minimum(treatment_cumulative, control_cumulative)
    paired_p = np.minimum(1, 2 * binom.cdf(fewer_wins, discordant, 0.5))
    paired_crossing = paired_p <= alpha
    alpha_per_look = alpha / len(schedule)
    spent_crossing = (alpha_per_look > 0) & (paired_p <= alpha_per_look)

    return [
        _summarize("fixed_horizon", "Fixed horizon", score_crossing[:, -1:], schedule),
        _summarize("naive_peeking", "Repeated fixed-z", score_crossing, schedule),
        _summarize("anytime_valid", "Anytime-valid e-test", evidence_crossing, schedule),
        _summarize("fixed_paired", "Planned exact paired sign", paired_crossing[:, -1:], schedule),
        _summarize("paired_peeking", "Repeated exact paired sign", paired_crossing, schedule),
        _summarize("alpha_spent_paired", "Equal-spend exact paired", spent_crossing, schedule),
    ]


def _summarize(method, label, crossings, schedule):
    rejected_by_look = np.logical_or.accumulate(crossings, axis=1)
    rejected = rejected_by_look[:, -1]
    replications = len(rejected)
    rejections = int(rejected.sum())
    interval = binomtest(rejections, replications).proportion_ci(0.95, method="wilson")
    pad = len(schedule) - crossings.shape[1]
    first_pair_counts = schedule[pad:][crossings[rejected].argmax(axis=1)]
    return {
        "method": method,
        "label": label,
        "rejections": rejections,
        "replications": replications,
        "rate": rejections / replications,
        "ci_low": float(interval.low),
        "ci_high": float(interval.high),
        "rates_by_look": [None] * pad + rejected_by_look.mean(axis=0).tolist(),
        "median_pairs_to_rejection": float(np.median(first_pair_counts)) if rejections else None,
    }
