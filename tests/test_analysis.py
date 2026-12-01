import json

import numpy as np
import pytest

from abtest_workbench import analysis
from abtest_workbench.analysis import AssignmentRows, ExperimentRows, ReportConfig, analyze, load_assignment_csv


def rows(control, treatment, **extra):
    units = [f"c{i}" for i in range(len(control))] + [f"t{i}" for i in range(len(treatment))]
    return ExperimentRows(
        np.asarray(units, dtype=str),
        np.asarray([0] * len(control) + [1] * len(treatment)),
        np.asarray(list(control) + list(treatment)),
        **extra,
    )


def config(**changes):
    return ReportConfig("Placement", "Purchase", .1, .02, **changes)


def test_pre_filtered_ledger_detects_lost_outcomes_in_balanced_export(tmp_path, monkeypatch):
    export = rows([0, 1] * 50, [0, 1] * 50)
    path = tmp_path / "ledger.csv"
    lines = ["unit_id,arm"]
    lines += [f"{unit},{'treatment' if arm else 'control'}" for unit, arm in zip(export.unit_id, export.treatment)]
    lines += ["c50-missing,control", "t50-missing,treatment"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assigned, digest = load_assignment_csv(path)
    assert len(digest) == 64

    def fail(*args, **kwargs):
        pytest.fail("fixed inference ran on a known incomplete outcome export")

    monkeypatch.setattr(analysis, "fixed_effect", fail)
    result = analyze(export, config(planned_total=202), provenance={}, assignments=assigned)
    audit = result["assignment_audit"]
    assert audit["scope"] == "assignment_ledger"
    assert audit["status"] == "incomplete"
    assert audit["assigned_total"] == 202
    assert audit["missing_control"] == audit["missing_treatment"] == 1
    assert result["srm"]["n_control"] == result["srm"]["n_treatment"] == 101
    assert result["decision"]["tone"] == "hold"
    assert result["primary"]["inference_status"] == "withheld"
    assert result["primary"]["p_value"] is result["primary"]["ci_lower"] is None


def test_ledger_reconciliation_counts_unknown_units_and_changed_arm_without_identifiers():
    export = rows([0, 1], [1, 0])
    assigned = AssignmentRows(np.array(["c0", "c1", "t0", "different-unit"]), np.array([0, 1, 1, 0]))
    result = analyze(export, config(planned_total=4), provenance={}, assignments=assigned)
    audit = result["assignment_audit"]
    assert audit["status"] == "inconsistent"
    assert audit["unexpected_outcomes"] == audit["arm_mismatches"] == audit["missing_outcomes"] == 1
    assert "different-unit" not in json.dumps(result, allow_nan=False)
    assert result["decision"]["tone"] == "hold"
    assert result["primary"]["effect"] is result["primary"]["p_value"] is None


def test_complete_ledger_yields_inference_and_empty_export_yields_audit():
    complete = rows([0, 1] * 35, [1, 0] * 35)
    assigned = AssignmentRows(complete.unit_id, complete.treatment)
    result = analyze(complete, config(planned_total=140), provenance={}, assignments=assigned)
    assert result["assignment_audit"]["status"] == "complete"
    assert result["primary"]["inference_status"] == "available"
    result = analyze(rows([], []), config(planned_total=140), provenance={}, assignments=assigned)
    assert result["assignment_audit"]["missing_outcomes"] == 140
    assert result["primary"]["effect"] is None
    assert result["decision"]["tone"] == "hold"


def test_assignment_ledger_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "ledger.csv"
    path.write_text("unit_id,arm\nsame,control\nsame,treatment\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate unit_id"):
        load_assignment_csv(path)


@pytest.mark.parametrize(
    "export, planned_total, expected_status",
    [
        (rows([0, 1] * 100, []), 200, "Hold for assignment audit"),
        (rows([0, 1] * 50, [0, 1] * 50), 220, "Fixed-horizon decision unavailable"),
        (rows([0] * 50, [0] * 50), 100, "Hold for sparse outcomes"),
        (rows([0, 1] * 100, [0, 1] * 20), 240, "Hold for assignment audit"),
    ],
)
def test_assignment_and_decision_gates_precede_inferential_estimation(export, planned_total, expected_status, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("inferential estimation ran on a held analysis")

    monkeypatch.setattr(analysis, "fixed_effect", fail)
    result = analyze(export, config(planned_total=planned_total), provenance={})
    primary = result["primary"]
    assert result["srm"]["scope"] == "outcome_export"
    assert result["assignment_audit"]["status"] == "unverified"
    assert result["decision"]["status"] == expected_status
    assert primary["inference_status"] == "withheld"
    assert primary["p_value"] is primary["ci_lower"] is primary["ci_upper"] is None
    if not primary["n_treatment"]:
        assert primary["control_rate"] == .5
        assert primary["treatment_rate"] is primary["effect"] is None


def test_undersized_cuped_pilot_leaves_primary_result_available():
    export = rows([0, 1] * 20, [1, 0] * 20, covariate=np.arange(80))
    result = analyze(export, config(planned_total=80, pilot_share=.02), provenance={})
    assert result["primary"]["inference_status"] == "available"
    assert result["cuped"] is None
    assert result["cuped_status"]["status"] == "unavailable"
    assert "at least two" in result["cuped_status"]["detail"]


def test_shareable_report_omits_sparse_segment_and_complement():
    labels = np.array(["small-secret"] * 5 + ["hidden-complement"] * 20 + ["visible"] * 40)
    export = rows(
        [0, 0, 0, 0, 1] + [0, 1] * 30,
        [0, 0, 0, 1, 1] + [0, 1] * 30,
        segment=np.tile(labels, 2),
    )
    result = analyze(
        export, config(planned_total=130, min_segment_arm=10, segment_reference="small-secret"),
        provenance={},
    )
    segments = result["segments"]
    assert segments["suppressed_count"] == 2
    assert [row["segment"] for row in segments["effects"]] == ["visible"]
    assert segments["interaction_suppressed"] is True
    assert segments["interactions"] == []
    assert segments["reference"] is result["config"]["segment_reference"] is None
    payload = json.dumps(result, allow_nan=False)
    assert "small-secret" not in payload
    assert "hidden-complement" not in payload


def test_suppressed_aggregate_with_small_cells_uses_a_complement_and_keeps_safe_interactions():
    labels = np.repeat(
        ["hidden-one", "hidden-two", "hidden-complement", "reference", "comparison"],
        [2, 2, 12, 20, 30],
    )
    outcomes = [0] * 4 + [0, 1] * 31
    export = rows(outcomes, outcomes, segment=np.tile(labels, 2))
    result = analyze(
        export, config(planned_total=132, min_segment_arm=10, segment_reference="reference"),
        provenance={},
    )
    segments = result["segments"]
    assert segments["suppressed_count"] == 3
    assert [row["segment"] for row in segments["effects"]] == ["comparison", "reference"]
    assert [row["segment"] for row in segments["interactions"]] == ["comparison"]
    assert segments["interaction_suppressed"] is True
    assert segments["reference"] == result["config"]["segment_reference"] == "reference"
    assert "hidden-" not in json.dumps(result, allow_nan=False)


def test_design_mismatch_and_paired_unsupported_options_are_rejected():
    paired = rows([0] * 10, [1] * 10, pair_order=np.tile(np.arange(1, 11), 2))
    with pytest.raises(ValueError, match="pair_order"):
        analyze(paired, config(planned_total=20), provenance={})
    with pytest.raises(ValueError, match="planned_total"):
        config(design="randomized_pairs", planned_total=20)
    with pytest.raises(ValueError, match="assignments"):
        analyze(
            paired, config(design="randomized_pairs"), provenance={},
            assignments=AssignmentRows(paired.unit_id, paired.treatment),
        )
    report = analyze(paired, config(design="randomized_pairs"), provenance={})
    assert report["sequential"]["first_crossing"] == 7
    assert "fixed_p_value" not in report["sequential"]["final"]
