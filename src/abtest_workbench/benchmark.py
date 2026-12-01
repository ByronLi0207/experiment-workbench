"""Compare stopping rules under simulated and observed-outcome sharp nulls."""

from math import log

import numpy as np
from numpy.typing import ArrayLike
from scipy.stats import binomtest

from .sequential import paired_log_e
from .statistics import _binary, _integer, _probability, pooled_score_p_value


def run_benchmark(
    real_outcomes: ArrayLike,
    *,
    replications: int = 2_000,
    pairs: int = 2_000,
    looks: int = 20,
    baseline: float = 0.05,
    alpha: float = 0.05,
    seed: int = 20_261_201,
) -> dict:
    """Return rejection frequencies and 95% Monte Carlo intervals under two nulls.

    The comparison uses a common schedule of completed balanced pairs. Under the
    simulated null, both arms independently draw from Bernoulli(baseline). Under
    the replay null, a single sample and its pair order are held fixed across
    replications, and each pair is independently rerandomized with a fair coin.
    Pass one arm's observed outcomes for a replay conditioned on that arm.
    """
    replications = _integer(replications, "replications", 1)
    pairs = _integer(pairs, "pairs", 1)
    looks = _integer(looks, "looks", 1)
    seed = _integer(seed, "seed", 0)
    if looks > pairs:
        raise ValueError("looks cannot exceed the number of pairs")
    baseline = _probability(baseline, "baseline")
    alpha = _probability(alpha, "alpha")

    outcomes = _binary(real_outcomes, "real_outcomes")
    if outcomes.size < 2 * pairs:
        raise ValueError(f"real_outcomes must contain at least {2 * pairs} observations")

    schedule = np.array([(look * pairs) // looks for look in range(1, looks + 1)])
    block_sizes = np.diff(schedule, prepend=0)
    simulation_seed, replay_seed = np.random.SeedSequence(seed).spawn(2)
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
    simulated = np.stack(
        [
            simulation.multinomial(block_size, outcome_probabilities, size=replications)
            for block_size in block_sizes
        ],
        axis=1,
    )
    sim_treatment_wins = simulated[:, :, 1]
    sim_control_wins = simulated[:, :, 2]
    sim_both = simulated[:, :, 3]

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
        "confidence_level": 0.95,
        "replications": replications,
        "pairs": pairs,
        "looks": schedule.tolist(),
        "seed": seed,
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

    return [
        _summarize("fixed_horizon", "Fixed horizon", score_crossing[:, -1:], pad=len(schedule) - 1),
        _summarize("naive_peeking", "Repeated fixed-z", np.logical_or.accumulate(score_crossing, 1)),
        _summarize(
            "anytime_valid", "Anytime-valid e-test", np.logical_or.accumulate(evidence_crossing, 1)
        ),
    ]


def _summarize(method, label, rejected_by_look, *, pad=0):
    replications = len(rejected_by_look)
    rejections = int(rejected_by_look[:, -1].sum())
    interval = binomtest(rejections, replications).proportion_ci(0.95, method="wilson")
    return {
        "method": method,
        "label": label,
        "rejections": rejections,
        "replications": replications,
        "rate": rejections / replications,
        "ci_low": float(interval.low),
        "ci_high": float(interval.high),
        "rates_by_look": [None] * pad + rejected_by_look.mean(axis=0).tolist(),
    }
