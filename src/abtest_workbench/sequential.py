"""Anytime-valid e-process for prospectively ordered binary pairs."""

import math
import sys

import numpy as np
from scipy.special import betaln

from .statistics import _binary, _integer, _probability, pooled_score_p_value


def paired_log_e(treatment_wins, control_wins):
    """Two-sided Jeffreys beta-binomial log-e for cumulative discordant counts.

    Each discordant pair contributes a likelihood ratio for its orientation.
    Under the null, that orientation is fair conditional on the observed past
    and current discordance. Mixing likelihood ratios over Beta(1/2, 1/2)
    gives an e-process starting at one. Concordant pairs leave it unchanged.
    Counts may be scalars or broadcast-compatible arrays of nonnegative integers.
    """
    w, l = np.broadcast_arrays(
        np.asarray(treatment_wins, dtype=float), np.asarray(control_wins, dtype=float)
    )
    for counts in (w, l):
        if not np.isfinite(counts).all() or ((counts < 0) | (counts != np.floor(counts))).any():
            raise ValueError("discordant counts must be finite nonnegative integers")
    return betaln(w + .5, l + .5) - betaln(.5, .5) + (w + l) * math.log(2)


def _schedule(looks, n_pairs):
    if looks is None:
        return np.arange(1, n_pairs + 1)
    looks = [_integer(look, "look", 1) for look in looks]
    if not looks or looks[-1] != n_pairs or any(a >= b for a, b in zip(looks, looks[1:])):
        raise ValueError("looks must be strictly increasing and end at the number of pairs")
    return np.asarray(looks)


def _paths(control, treatment, looks, alpha):
    control = np.atleast_2d(_binary(control, "control", dimensions=(1, 2)))
    treatment = np.atleast_2d(_binary(treatment, "treatment", dimensions=(1, 2)))
    if control.shape != treatment.shape:
        raise ValueError("control and treatment must have the same shape")
    alpha = _probability(alpha, "alpha")
    if alpha < sys.float_info.min:
        raise ValueError("alpha is too small to represent the e-value threshold")
    looks = _schedule(looks, control.shape[1])
    indexes = looks - 1

    treatment_wins = np.cumsum(treatment > control, axis=1)[:, indexes]
    control_wins = np.cumsum(control > treatment, axis=1)[:, indexes]
    log_e = paired_log_e(treatment_wins, control_wins)
    e_values = np.full(log_e.shape, np.inf)
    np.exp(log_e, out=e_values, where=log_e <= math.log(sys.float_info.max))
    running_max = np.maximum(0, np.maximum.accumulate(log_e, axis=1))
    return {
        "looks": looks,
        "treatment_wins": treatment_wins,
        "control_wins": control_wins,
        "log_e": log_e,
        "e_values": e_values,
        "anytime_p_values": np.exp(-running_max),
        "anytime_reject": (log_e >= -math.log(alpha)).any(axis=1),
    }


def monitor_paths(control, treatment, looks=None, alpha=.05):
    """Evaluate a paired e-process and independent-arm score comparators in a batch.

    The independent-arm score comparator is illustrative when pairs contain
    correlated outcomes. Scalar paths are returned with one run dimension.
    `fixed_reject` is final, and `peeking_reject` and `anytime_reject` consider
    all scheduled looks.
    """
    alpha = _probability(alpha, "alpha")
    path = _paths(control, treatment, looks, alpha)
    looks = path["looks"]
    fixed_p = pooled_score_p_value(
        np.cumsum(np.atleast_2d(control), axis=1)[:, looks - 1],
        np.cumsum(np.atleast_2d(treatment), axis=1)[:, looks - 1],
        looks,
        looks,
    )
    return {
        **path,
        "fixed_p_values": fixed_p,
        "fixed_reject": fixed_p[:, -1] <= alpha,
        "peeking_reject": (fixed_p <= alpha).any(axis=1),
    }


def sequential_test(control, treatment, alpha=.05, looks=None, *, include_trace=True):
    """Summarize one sequential test on complete, prospectively ordered pairs.

    Use independent fair within-pair assignment under a sharp null, or a design
    that directly ensures fair discordant orientation conditional on the past.
    Freeze pairing and follow-up in advance and reveal outcomes at pair
    maturity. Looks default to every complete pair. The reported anytime
    p-value uses the maximum e-value through the scheduled looks, including
    the initial e-value of one. Disable the trace to get only the final
    snapshot and whether a crossing occurred, without exact stopping time or
    running-maximum p-value. Unrepresentably large e-values return None and
    keep their natural log.
    """
    control = _binary(control, "control")
    treatment = _binary(treatment, "treatment")
    alpha = _probability(alpha, "alpha")
    path = _paths(control, treatment, looks, alpha)
    def snapshot(index):
        tw = int(path["treatment_wins"][0, index])
        cw = int(path["control_wins"][0, index])
        e_value = float(path["e_values"][0, index])
        return {
            "pairs": int(path["looks"][index]),
            "treatment_wins": tw,
            "control_wins": cw,
            "discordant_pairs": tw + cw,
            "log_e": float(path["log_e"][0, index]),
            "e_value": e_value if math.isfinite(e_value) else None,
            "anytime_p": float(path["anytime_p_values"][0, index]) if include_trace else None,
        }

    crossing = path["log_e"][0] >= -math.log(alpha)
    crossed = bool(crossing.any())
    return {
        "alpha": alpha,
        "threshold": 1 / alpha,
        "n_pairs": len(control),
        "looks": [snapshot(index) for index in range(len(path["looks"]))] if include_trace else [],
        "first_crossing": int(path["looks"][crossing.argmax()]) if include_trace and crossed else None,
        "crossed": crossed,
        "trace_included": include_trace,
        "final": snapshot(-1),
    }
