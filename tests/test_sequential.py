from itertools import product
import json

import numpy as np
import pytest

from abtest_workbench.sequential import monitor_paths, paired_log_e, sequential_test


def test_paired_beta_mixture_matches_base_r_lbeta():
    # exp(lbeta(w+.5,l+.5)-lbeta(.5,.5)+(w+l)*log(2)) in R.
    e = np.exp(paired_log_e([0, 2, 7, 9], [0, 1, 0, 4]))
    assert e == pytest.approx([1, .5, 26.8125, .5810546875])


def test_mixture_has_exact_null_mean_and_crossing_control():
    treatment = np.asarray(list(product((0, 1), repeat=10)))
    control = 1 - treatment
    result = monitor_paths(control, treatment, range(1, 11))
    assert result["e_values"].mean(axis=0) == pytest.approx(np.ones(10))
    assert 0 < result["anytime_reject"].mean() <= .05


def test_scheduled_looks_differ_from_all_pairs_and_concordance_does_not_bet():
    result = sequential_test([0] * 8 + [1], [1] * 7 + [0, 1], looks=[1, 7, 9])
    assert result["first_crossing"] == 7
    assert result["final"]["discordant_pairs"] == 7
    assert result["final"]["e_value"] == pytest.approx(26.8125)
    assert result["final"]["anytime_p"] == pytest.approx(1 / 26.8125)
    no_crossing = sequential_test([0] * 7 + [1], [1] * 7 + [0], looks=[1, 8])
    assert no_crossing["first_crossing"] is None
    assert no_crossing["final"]["anytime_p"] == pytest.approx(1 / 3.3515625)


def test_large_evidence_remains_json_serializable():
    report = sequential_test(np.zeros(1200, dtype=int), np.ones(1200, dtype=int), looks=[1200])
    assert report["final"]["e_value"] is None
    assert report["final"]["log_e"] > 700
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("looks", [[0, 2], [1, 1, 2], [1], [2, 1], [1., 2.], [True, 2]])
def test_invalid_monitoring_schedule(looks):
    with pytest.raises(ValueError):
        sequential_test([0, 1], [1, 0], looks=looks)
