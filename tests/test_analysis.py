import hashlib
import json

import numpy as np
import pytest

from abtest_workbench import analysis
from abtest_workbench.analysis import (
    AssignmentRows, ExperimentRows, PairedRosterRows, ReportConfig, analyze, load_assignment_csv,
    load_experiment_csv, load_paired_roster_csv,
)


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


def paired_inputs():
    control = [0] * 40 + [1] * 15
    treatment = [0] * 10 + [1] * 30 + [0] * 5 + [1] * 10
    export = rows(control, treatment, pair_order=np.tile(np.arange(1, 56), 2))
    future = rows([0] * 57, [0] * 57, pair_order=np.tile(np.arange(1, 58), 2))
    return export, PairedRosterRows(future.unit_id, future.treatment, future.pair_order)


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
    ("load", "columns", "values"),
    [
        (load_experiment_csv, "outcome", "0"),
        (load_assignment_csv, "cohort", "mobile"),
        (load_paired_roster_csv, "pair_order", "1"),
    ],
)
def test_csv_rejects_nul_in_unit_id_before_numpy_conversion(tmp_path, load, columns, values):
    path = tmp_path / "export.csv"
    path.write_bytes(f"arm,unit_id,{columns}\r\n\r\ncontrol,checkout-0001\x00,{values}\r\n".encode("utf-8"))
    with pytest.raises(ValueError, match=r"export\.csv: CSV line 3, column unit_id: .*NUL.*source export"):
        load(path)


def test_binary_csv_accepts_spreadsheet_export(tmp_path):
    path = tmp_path / "outcomes.csv"
    csv_bytes = (
        '\ufeff\r\n Unit_ID , ARM , Outcome , Covariate , Segment , Export_Job \r\n'
        'SHOP-001, Control ,0,"1,250.50",Mobile,morning\r\n'
        '\r\n'
        'shop-001, TREATMENT ,1,"-2,440.00",Desktop,morning\r\n'
    ).encode("utf-8")
    path.write_bytes(csv_bytes)

    rows, digest = load_experiment_csv(path)
    assert rows.unit_id.tolist() == ["SHOP-001", "shop-001"]
    assert rows.treatment.tolist() == [0, 1]
    assert rows.outcome.tolist() == [0, 1]
    assert rows.covariate.tolist() == [1250.50, -2440.0]
    assert rows.segment.tolist() == ["Mobile", "Desktop"]
    assert digest == hashlib.sha256(csv_bytes).hexdigest()


def test_binary_csv_lists_all_missing_headers_to_rename_or_add(tmp_path):
    path = tmp_path / "outcomes.csv"
    path.write_text("user_id,variant,converted\r\nU1,control,1\r\n", encoding="utf-8-sig")

    with pytest.raises(ValueError) as error:
        load_experiment_csv(path)

    assert str(error.value) == (
        "outcomes.csv: CSV line 1: Missing required headers (arm, outcome, unit_id). "
        "Rename the corresponding columns or add them to the export. Found headers: 'user_id', 'variant', 'converted'."
    )


@pytest.mark.parametrize("paired", [False, True])
def test_assignment_and_roster_accept_normalized_headers(tmp_path, paired):
    path = tmp_path / "assignments.csv"
    order_header, order_value = (", Pair_Order ", ",1") if paired else ("", "")
    path.write_bytes(
        (f"\ufeff Unit_ID , ARM {order_header}, Export_Job\r\n"
         f"SHOP-001, CONTROL {order_value},morning\r\n"
         f"shop-001, treatment {order_value},morning\r\n").encode("utf-8")
    )
    loader = load_paired_roster_csv if paired else load_assignment_csv
    assigned, _ = loader(path)
    assert assigned.unit_id.tolist() == ["SHOP-001", "shop-001"]
    assert assigned.treatment.tolist() == [0, 1]
    if paired:
        assert assigned.pair_order.tolist() == [1, 1]


@pytest.mark.parametrize(
    ("csv_text", "message"),
    [
        ("unit_id,arm,outcome, ARM \n", r"line 1, column arm.*duplicate"),
        ("unit_id,arm,purchase\n", r"line 1: Missing required headers \(outcome\).*Rename"),
        ("unit_id,arm,outcome\n\nu,control,\n", r"line 3, column outcome.*0 or 1"),
        ("unit_id,arm,outcome\n\nu,control\n", r"line 3, column outcome.*missing"),
        ("unit_id,arm,outcome,covariate\nu,control,1,\n", r"line 2, column covariate.*finite"),
        ('unit_id,arm,outcome,covariate\nu,control,1,"1,25"\n', r"line 2, column covariate.*finite"),
        ('unit_id,arm,outcome,covariate\nu,control,1,1,250\n', r"line 2, column 5.*quote"),
        ('unit_id,arm,outcome,notes\n\nu,control,,"two\nlines"\n', r"line 3, column outcome"),
        ('unit_id,arm,outcome,notes\n\nu,control,1,"unfinished\n', r"line 3.*quoted"),
    ],
)
def test_binary_csv_errors_identify_file_line_and_column(tmp_path, csv_text, message):
    path = tmp_path / "outcomes.csv"
    path.write_text(csv_text, encoding="utf-8")
    with pytest.raises(ValueError, match=r"outcomes\.csv: CSV " + message):
        load_experiment_csv(path)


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


def test_sparse_primary_in_shareable_result_masks_cells_and_linked_metrics():
    export = rows([0] * 40, [0, 1] * 20)
    report = analyze(export, config(planned_total=80), provenance={})
    primary = report["primary"]
    assert primary["n_control"] == primary["n_treatment"] == 40
    assert primary["outcomes_suppressed"] is True
    for key in ("successes_control", "successes_treatment", "control_rate", "treatment_rate", "effect", "p_value"):
        assert primary[key] is None


@pytest.mark.parametrize("sparse_pilot", [False, True])
def test_shareable_cuped_masks_a_sparse_holdout_or_its_pilot_complement(sparse_pilot):
    share = .20 if sparse_pilot else .80
    export = rows([0, 1] * 50, [1, 0] * 50, covariate=np.arange(200))
    pilot = analysis._pilot_mask(export.unit_id, share)
    export.outcome[pilot if sparse_pilot else ~pilot] = 0
    report = analyze(export, config(planned_total=200, pilot_share=share), provenance={})
    assert report["primary"]["p_value"] is not None
    cuped = report["cuped"]
    assert cuped["outcomes_suppressed"] is True
    assert report["cuped_status"]["status"] == ("withheld" if sparse_pilot else "descriptive_only")
    assert cuped["raw"]["successes_control"] is cuped["adjusted"]["treatment_score"] is None
    assert cuped["raw_variance"] is cuped["adjusted_variance"] is cuped["theta"] is None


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
    assert report["decision"]["tone"] == "hold"
    assert report["assignment_audit"]["status"] == "unverified"
    assert report["sequential"] is None


def test_paired_roster_reconciles_complete_prefix_and_trace_requires_opt_in(tmp_path):
    export, roster = paired_inputs()
    path = tmp_path / "paired.csv"
    lines = ["unit_id,arm,pair_order"] + [
        f"{unit},{'treatment' if arm else 'control'},{order}"
        for unit, arm, order in reversed(list(zip(roster.unit_id, roster.treatment, roster.pair_order)))
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    roster, digest = load_paired_roster_csv(path)
    assert len(digest) == 64
    result = analyze(export, config(design="randomized_pairs"), provenance={}, paired_roster=roster)
    audit = result["assignment_audit"]
    assert audit["scope"] == "paired_roster"
    assert audit["status"] == "complete"
    assert audit["reconciled_pairs"] == 55
    assert audit["roster_pairs"] == 57
    assert audit["pending_pairs"] == 2
    public = result["sequential"]
    assert public["trace_included"] is False and public["crossed"] is True
    assert public["first_crossing"] is None and public["looks"] == []
    assert public["final"]["treatment_wins"] == 30
    assert public["final"]["anytime_p"] is None
    assert all(unit not in json.dumps(result) for unit in ["c54", "t54"])
    internal = analyze(
        export, config(design="randomized_pairs"), provenance={}, paired_roster=roster, include_pair_trace=True,
    )["sequential"]
    assert internal["trace_included"] is True
    assert internal["first_crossing"] is not None
    assert len(internal["looks"]) == 55
    assert internal["final"]["anytime_p"] < .05


@pytest.mark.parametrize(
    ("csv_text", "reason"),
    [
        ("unit_id,arm,pair_order\nc,control,0\n", "positive integer"),
        ("unit_id,arm,pair_order\nc,control,1\nc,treatment,1\n", "duplicate unit_id"),
        ("unit_id,arm,pair_order,outcome\nc,control,1,1\n", "exclude the outcome"),
    ],
)
def test_malformed_roster_csv_is_rejected_before_analysis(tmp_path, csv_text, reason):
    path = tmp_path / "roster.csv"
    path.write_text(csv_text, encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        load_paired_roster_csv(path)


def test_paired_roster_mismatch_or_invalid_layout_holds_the_decision():
    export, roster = paired_inputs()
    roster.pair_order[[0, 1]] = roster.pair_order[[1, 0]]
    result = analyze(export, config(design="randomized_pairs"), provenance={}, paired_roster=roster)
    assert result["assignment_audit"]["status"] == "inconsistent"
    assert result["assignment_audit"]["order_mismatches"] == 2
    assert result["decision"]["tone"] == "hold" and result["sequential"] is None
    roster.pair_order[0] = 1
    result = analyze(export, config(design="randomized_pairs"), provenance={}, paired_roster=roster)
    assert result["assignment_audit"]["status"] == "invalid"
    assert result["decision"]["tone"] == "hold" and result["sequential"] is None


def test_paired_roster_audits_swapped_arms_and_unexpected_units():
    export, roster = paired_inputs()
    roster.treatment[[0, 57]] = roster.treatment[[57, 0]]
    roster.unit_id[1] = "different-control"
    report = analyze(export, config(design="randomized_pairs"), provenance={}, paired_roster=roster)
    audit = report["assignment_audit"]
    assert audit["status"] == "inconsistent"
    assert audit["arm_mismatches"] == 2
    assert audit["missing_control"] == 1
    assert audit["unexpected_outcomes"] == 1
    assert report["primary"]["effect"] is None and report["sequential"] is None


def test_small_pair_contingency_cell_hides_linked_final_evidence_by_default():
    control = [0] * 40 + [1] * 14
    treatment = [0] * 10 + [1] * 30 + [0] * 4 + [1] * 10
    export = rows(control, treatment, pair_order=np.tile(np.arange(1, 55), 2))
    roster = PairedRosterRows(export.unit_id, export.treatment, export.pair_order)
    result = analyze(export, config(design="randomized_pairs"), provenance={}, paired_roster=roster)
    assert result["primary"]["outcomes_suppressed"] is False
    summary = result["sequential"]
    assert summary["outcomes_suppressed"] is True
    assert summary["final"] is summary["crossed"] is summary["first_crossing"] is None
    assert summary["looks"] == []
    assert result["decision"]["tone"] == "hold"


def test_absent_reference_does_not_discard_within_segment_results():
    outcomes = [0, 1] * 30
    segments = np.tile(np.repeat(["first", "second"], 30), 2)
    result = analyze(
        rows(outcomes, outcomes, segment=segments),
        config(planned_total=120, min_segment_arm=10, segment_reference="absent"), provenance={},
    )
    assert result["primary"]["p_value"] is not None
    assert result["segments"]["reference_status"] == "absent"
    assert result["segments"]["reference"] is None
    assert not result["segments"]["interactions"]
    assert len(result["segments"]["effects"]) == 2
