"""Validate one-row-per-unit exports and compose an experiment analysis."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from . import __version__
from .sequential import sequential_test
from .statistics import (
    InsufficientCupedSample,
    _count_summary,
    cuped_effect,
    fixed_effect,
    plan_sample_size,
    segment_effects,
    srm_test,
)

SEGMENT_DISCLOSURE_MINIMUM = 5


@dataclass(frozen=True)
class ReportConfig:
    experiment: str
    metric: str
    baseline_rate: float
    absolute_lift: float
    treatment_share: float = 0.5
    target_power: float = 0.8
    alpha: float = 0.05
    srm_alpha: float = 0.01
    planned_total: Optional[int] = None
    pilot_share: Optional[float] = None
    min_segment_arm: int = 100
    segment_reference: Optional[str] = None
    design: str = "independent"

    def __post_init__(self) -> None:
        for field in ("experiment", "metric"):
            label = getattr(self, field)
            if not isinstance(label, str) or not label.strip() or len(label) > 100:
                raise ValueError(f"{field} must be a nonempty string of at most 100 characters")
        for field in ("baseline_rate", "treatment_share", "target_power", "alpha", "srm_alpha"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1:
                raise ValueError(f"{field} must be strictly between 0 and 1")
        lift = self.absolute_lift
        if isinstance(lift, bool) or not isinstance(lift, (int, float)) or not 0 < lift < 1 - self.baseline_rate:
            raise ValueError("absolute_lift must be positive and keep the alternative rate below 1")
        if self.pilot_share is not None:
            value = self.pilot_share
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1:
                raise ValueError("pilot_share must be strictly between 0 and 1")
        for field, minimum in (("planned_total", 4), ("min_segment_arm", 2)):
            value = getattr(self, field)
            if field == "planned_total" and value is None:
                continue
            if type(value) is not int or value < minimum:
                raise ValueError(f"{field} must be an integer of at least {minimum}")
        if self.segment_reference is not None and (
            not isinstance(self.segment_reference, str) or not self.segment_reference.strip()
        ):
            raise ValueError("segment_reference must be a nonempty string")
        if self.design not in ("independent", "randomized_pairs"):
            raise ValueError("design must be 'independent' or 'randomized_pairs'")
        if self.design == "randomized_pairs":
            if self.treatment_share != 0.5:
                raise ValueError("randomized_pairs requires treatment_share = 0.5")
            unsupported = (
                ("planned_total", None), ("pilot_share", None), ("segment_reference", None),
                ("min_segment_arm", 100), ("srm_alpha", .01),
            )
            for name, default in unsupported:
                if getattr(self, name) != default:
                    raise ValueError(f"randomized_pairs does not support {name}")


@dataclass(frozen=True)
class ExperimentRows:
    unit_id: np.ndarray
    treatment: np.ndarray
    outcome: np.ndarray
    covariate: Optional[np.ndarray] = None
    segment: Optional[np.ndarray] = None
    pair_order: Optional[np.ndarray] = None


@dataclass(frozen=True)
class AssignmentRows:
    unit_id: np.ndarray
    treatment: np.ndarray


def read_config(path: Path) -> ReportConfig:
    """Load an explicit analysis plan, rejecting unknown keys and duplicate names."""
    def unique_object(pairs: list) -> dict:
        fields: dict = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError(f"duplicate config key: {key}")
            fields[key] = value
        return fields

    values = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(values, dict):
        raise ValueError("config must be a JSON object")
    try:
        return ReportConfig(**values)
    except TypeError as error:
        raise ValueError(f"invalid report config: {error}") from error


def _input_csv(path: Path, required: set[str]) -> tuple[bytes, csv.DictReader]:
    payload = path.read_bytes()
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if not required <= set(fields) or len(set(fields)) != len(fields):
        raise ValueError(f"CSV must contain unique column names including {', '.join(sorted(required))}")
    return payload, reader


def _assignment_row(row: dict, line: int, seen_ids: set[str]) -> tuple[str, int]:
    if None in row or any(value is None for value in row.values()):
        raise ValueError(f"CSV line {line} has an inconsistent number of fields")
    unit_id, arm = row["unit_id"].strip(), row["arm"].strip()
    if not unit_id or unit_id in seen_ids:
        raise ValueError(f"CSV line {line} has a blank or duplicate unit_id")
    if arm not in ("control", "treatment"):
        raise ValueError(f"CSV line {line} requires arm control/treatment")
    seen_ids.add(unit_id)
    return unit_id, int(arm == "treatment")


def load_assignment_csv(path: Path) -> tuple[AssignmentRows, str]:
    """Return unique assigned units before outcome filtering and a source digest."""
    payload, reader = _input_csv(path, {"unit_id", "arm"})
    seen_ids: set[str] = set()
    unit_ids, assignments = [], []
    for row in reader:
        unit_id, arm = _assignment_row(row, reader.line_num, seen_ids)
        unit_ids.append(unit_id)
        assignments.append(arm)
    if not unit_ids:
        raise ValueError("assignment ledger must include at least one randomized unit")
    return AssignmentRows(np.asarray(unit_ids, dtype=str), np.asarray(assignments, dtype=np.int8)), hashlib.sha256(payload).hexdigest()


def load_experiment_csv(path: Path) -> tuple[ExperimentRows, str]:
    """Return a normalized export and its SHA-256 digest without disclosing unit data."""
    payload, reader = _input_csv(path, {"unit_id", "arm", "outcome"})
    fields = reader.fieldnames or []
    unit_ids: list[str] = []
    seen_ids: set[str] = set()
    assignments: list[int] = []
    outcomes: list[int] = []
    covariates: list[float] = []
    segments: list[str] = []
    pair_orders: list[int] = []
    for row in reader:
        line = reader.line_num
        unit_id, arm = _assignment_row(row, line, seen_ids)
        outcome = row["outcome"].strip()
        if outcome not in ("0", "1"):
            raise ValueError(f"CSV line {line} requires outcome 0/1")
        unit_ids.append(unit_id)
        assignments.append(arm)
        outcomes.append(int(outcome))
        if "covariate" in fields:
            try:
                covariate = float(row["covariate"])
            except ValueError as error:
                raise ValueError(f"CSV line {line} requires a finite covariate") from error
            if not math.isfinite(covariate):
                raise ValueError(f"CSV line {line} requires a finite covariate")
            covariates.append(covariate)
        if "segment" in fields:
            segment = row["segment"].strip()
            if not segment or len(segment) > 100:
                raise ValueError(f"CSV line {line} requires a segment of 1 to 100 characters")
            segments.append(segment)
        if "pair_order" in fields:
            try:
                pair_order = int(row["pair_order"])
            except ValueError as error:
                raise ValueError(f"CSV line {line} requires a positive integer pair_order") from error
            if not 1 <= pair_order <= np.iinfo(np.int64).max:
                raise ValueError(f"CSV line {line} requires a positive integer pair_order")
            pair_orders.append(pair_order)
    return (
        ExperimentRows(
            np.asarray(unit_ids, dtype=str),
            np.asarray(assignments, dtype=np.int8),
            np.asarray(outcomes, dtype=np.int8),
            np.asarray(covariates) if "covariate" in fields else None,
            np.asarray(segments, dtype=str) if "segment" in fields else None,
            np.asarray(pair_orders, dtype=np.int64) if "pair_order" in fields else None,
        ),
        hashlib.sha256(payload).hexdigest(),
    )


def _paired_outcomes(rows: ExperimentRows) -> tuple[np.ndarray, np.ndarray]:
    if rows.pair_order is None:
        raise ValueError("randomized_pairs requires the CSV pair_order column")
    control = rows.treatment == 0
    treatment = rows.treatment == 1
    c_order = np.argsort(rows.pair_order[control])
    t_order = np.argsort(rows.pair_order[treatment])
    c_pairs = rows.pair_order[control][c_order]
    t_pairs = rows.pair_order[treatment][t_order]
    if not len(c_pairs) or len(c_pairs) != len(t_pairs) or not np.array_equal(c_pairs, t_pairs):
        raise ValueError("every observed pair_order must have one control and one treatment")
    if not np.array_equal(c_pairs, np.arange(1, len(c_pairs) + 1)):
        raise ValueError("pair_order must identify a complete consecutive prefix starting at 1")
    return rows.outcome[control][c_order], rows.outcome[treatment][t_order]


def _pilot_mask(unit_ids: np.ndarray, share: float) -> np.ndarray:
    # An outcome-independent ranking gives an exact pilot size and survives row reordering.
    order = sorted(
        range(len(unit_ids)),
        key=lambda index: hashlib.sha256(str(unit_ids[index]).encode("utf-8")).digest(),
    )
    pilot = np.zeros(len(unit_ids), dtype=bool)
    pilot[order[: math.floor(len(unit_ids) * share)]] = True
    return pilot


def _assignment_diagnostics(
    rows: ExperimentRows, config: ReportConfig, assignments: Optional[AssignmentRows], archival: bool,
) -> tuple[dict, dict]:
    scope = "archival_contrast" if archival else "outcome_export"
    audit = {
        "scope": scope,
        "status": "unverified",
        "assigned_total": None,
        "missing_outcomes": None,
        "missing_control": None,
        "missing_treatment": None,
        "unexpected_outcomes": None,
        "arm_mismatches": None,
    }
    assignment = rows.treatment
    if config.design == "randomized_pairs":
        audit["scope"] = "paired_prefix"
        return audit, {
            "scope": "paired_prefix", "applicable": False, "flagged": False,
            "n_control": int((assignment == 0).sum()), "n_treatment": int((assignment == 1).sum()),
            "expected_control": None, "expected_treatment": None, "p_value": None,
        }
    if assignments is not None:
        scope = "assignment_ledger"
        assignment = assignments.treatment
        expected = dict(zip(assignments.unit_id, assignments.treatment))
        observed = dict(zip(rows.unit_id, rows.treatment))
        if len(expected) != len(assignments.unit_id) or len(assignment) != len(assignments.unit_id):
            raise ValueError("assignments must contain one arm for each unique unit ID")
        missing = expected.keys() - observed.keys()
        missing_treatment = sum(int(expected[unit_id]) for unit_id in missing)
        unexpected = len(observed.keys() - expected.keys())
        mismatches = sum(int(expected[unit_id] != observed[unit_id]) for unit_id in expected.keys() & observed.keys())
        status = "complete"
        if missing:
            status = "incomplete"
        if unexpected or mismatches:
            status = "inconsistent"
        audit = {
            "scope": scope,
            "status": status,
            "assigned_total": len(expected),
            "missing_outcomes": len(missing),
            "missing_control": len(missing) - missing_treatment,
            "missing_treatment": missing_treatment,
            "unexpected_outcomes": unexpected,
            "arm_mismatches": mismatches,
        }
    if assignment.size:
        srm = srm_test(assignment, treatment_share=config.treatment_share, alpha=config.srm_alpha)
        return audit, {**srm, "applicable": True, "scope": scope}
    return audit, {
        "scope": scope, "applicable": False, "flagged": False, "n_control": 0,
        "n_treatment": 0, "expected_control": None, "expected_treatment": None, "p_value": None,
    }


def _descriptive_primary(rows: ExperimentRows, alpha: float) -> dict:
    control, treatment = rows.outcome[rows.treatment == 0], rows.outcome[rows.treatment == 1]
    summary = _count_summary(control, treatment)
    effect = None
    if control.size and treatment.size:
        effect = summary["treatment_rate"] - summary["control_rate"]
    return {
        **summary,
        "effect": effect, "alpha": alpha, "standard_error": None, "ci_lower": None,
        "ci_upper": None, "p_value": None, "inference_status": "descriptive_only",
    }


def _independent_hold(config: ReportConfig, primary: dict, srm: dict, audit: dict, archival: bool) -> Optional[dict]:
    if audit["status"] == "inconsistent":
        return {
            "status": "Hold for assignment reconciliation",
            "detail": "Resolve outcome records with unexpected unit IDs or inconsistent arms before estimating effects.",
            "tone": "hold",
        }
    if srm["applicable"] and srm["flagged"]:
        return {
            "status": "Hold for assignment audit",
            "detail": "The allocation check flagged a mismatch. Reconcile eligibility, assignment and logging before using effects.",
            "tone": "hold",
        }
    if audit["status"] == "incomplete":
        return {
            "status": "Hold for incomplete outcomes",
            "detail": "Reconcile randomized units without an observed outcome before using effects.",
            "tone": "hold",
        }
    if primary["effect"] is None:
        return {
            "status": "Hold for missing outcome arm",
            "detail": "The export needs matured outcomes in both arms to estimate lift.",
            "tone": "hold",
        }
    enrolled = primary["n_control"] + primary["n_treatment"]
    if not archival and config.planned_total != enrolled:
        return {
            "status": "Fixed-horizon decision unavailable",
            "detail": "Interpret fixed-sample inference at the predeclared total. The export and plan must agree.",
            "tone": "hold",
        }
    if primary["sparse"]:
        return {
            "status": "Hold for sparse outcomes",
            "detail": "The normal-approximation test has sparse observed cells. Review a suitable exact analysis.",
            "tone": "hold",
        }
    return None


def _independent_decision(config: ReportConfig, primary: dict, archival: bool) -> dict:
    if archival:
        detail = (
            "The archive supports a fixed-sample comparison. Assignment chronology and a live stopping plan are unavailable."
        )
        if primary["p_value"] <= config.alpha:
            direction = "higher" if primary["effect"] > 0 else "lower"
            detail = f"The observed treatment rate was {direction}. {detail}"
        return {"status": "Retrospective evidence", "detail": detail, "tone": "neutral"}
    if primary["p_value"] <= config.alpha:
        direction = "higher" if primary["effect"] > 0 else "lower"
        return {
            "status": f"Evidence of a {direction} rate",
            "detail": "The planned fixed-horizon test crossed its threshold. Review lift, guardrails and rollout costs.",
            "tone": "signal",
        }
    return {
        "status": "Inconclusive at the planned horizon",
        "detail": "The primary test did not detect a difference at the configured threshold. Review the interval before acting.",
        "tone": "neutral",
    }


def _paired_decision(sequence: dict) -> dict:
    crossing = sequence["first_crossing"]
    if crossing is not None:
        return {
            "status": "Sequential threshold crossed",
            "detail": f"Evidence against the sharp no-effect null first crossed the threshold at {crossing:,} completed pairs.",
            "tone": "signal",
        }
    return {
        "status": "Sequential threshold pending",
        "detail": "Follow the predeclared monitoring rule and review operational guardrails.",
        "tone": "neutral",
    }


def _cuped_result(rows: ExperimentRows, config: ReportConfig, held: bool) -> tuple[Optional[dict], dict]:
    if config.pilot_share is None:
        return None, {"status": "not_requested", "detail": "CUPED was omitted from this analysis plan."}
    if held:
        return None, {"status": "withheld", "detail": "CUPED inference is withheld during an analysis hold."}
    if rows.covariate is None:
        return None, {"status": "unavailable", "detail": "CUPED requires a pre-assignment covariate column."}
    pilot = _pilot_mask(rows.unit_id, config.pilot_share)
    try:
        cuped = cuped_effect(rows.outcome, rows.treatment, rows.covariate, pilot, alpha=config.alpha)
    except InsufficientCupedSample as error:
        return None, {"status": "unavailable", "detail": str(error)}
    detail = "The pilot-fitted adjustment uses a disjoint evaluation cohort."
    if cuped["adjusted"]["status"] == "zero_adjusted_variance":
        detail = "The adjusted scores have zero within-arm variance. Only the adjusted point estimate is available."
    return cuped, {"status": "available", "detail": detail}


def _segment_result(rows: ExperimentRows, config: ReportConfig) -> dict:
    summary = segment_effects(
        rows.outcome, rows.treatment, rows.segment, alpha=config.alpha,
        min_per_arm=config.min_segment_arm, reference=config.segment_reference,
    )

    def cells(row):
        control, treatment = row["successes_control"], row["successes_treatment"]
        return control, row["n_control"] - control, treatment, row["n_treatment"] - treatment

    suppressed, eligible = [], []
    for row in summary["effects"]:
        group = suppressed if min(cells(row)) < SEGMENT_DISCLOSURE_MINIMUM else eligible
        group.append(row)
    withheld_totals = [sum(cell) for cell in zip(*(cells(row) for row in suppressed))]
    if suppressed and eligible and (len(suppressed) == 1 or min(withheld_totals) < SEGMENT_DISCLOSURE_MINIMUM):
        # Keep a withheld cell from being recoverable by subtracting published
        # groups from the primary totals. Choose the complement by group size.
        suppressed.append(min(eligible, key=lambda row: (row["n_control"] + row["n_treatment"], row["segment"])))
    hidden_labels = {row["segment"] for row in suppressed}
    reference = summary["reference"]
    visible_interactions = [
        row for row in summary["interactions"]
        if row["segment"] not in hidden_labels and reference not in hidden_labels
    ]
    return {
        **summary,
        "reference": None if reference in hidden_labels else reference,
        "effects": [row for row in summary["effects"] if row["segment"] not in hidden_labels],
        "interactions": visible_interactions,
        "suppressed_count": len(suppressed),
        "interaction_suppressed": len(visible_interactions) != len(summary["interactions"]),
    }


def analyze(
    rows: ExperimentRows,
    config: ReportConfig,
    *,
    provenance: dict,
    control_label: str = "Control",
    treatment_label: str = "Treatment",
    archival: bool = False,
    assignments: Optional[AssignmentRows] = None,
) -> dict:
    """Apply the declared design, keeping paired and independent inference separate."""
    paired = config.design == "randomized_pairs"
    if paired:
        if archival:
            raise ValueError("randomized_pairs requires prospectively ordered live pairs")
        if assignments is not None:
            raise ValueError("randomized_pairs does not support an independent assignments ledger")
        if rows.segment is not None or rows.covariate is not None:
            raise ValueError("randomized_pairs does not support segment or covariate columns")
    elif rows.pair_order is not None:
        raise ValueError("pair_order requires the randomized_pairs design")
    elif config.segment_reference is not None and rows.segment is None:
        raise ValueError("segment_reference requires a segment column")

    assignment_audit, srm = _assignment_diagnostics(rows, config, assignments, archival)
    primary = _descriptive_primary(rows, config.alpha)
    sequence, segments = None, None
    if paired:
        control, treatment = _paired_outcomes(rows)
        # Keep the report compact while checking every completed pair for crossing.
        sequence = sequential_test(control, treatment, alpha=config.alpha)
        trace = sequence["looks"]
        if len(trace) > 100:
            indices = set(np.linspace(0, len(trace) - 1, num=100, dtype=int).tolist())
            if sequence["first_crossing"] is not None:
                indices.add(sequence["first_crossing"] - 1)
            sequence["looks"] = [trace[index] for index in sorted(indices)]
        decision = _paired_decision(sequence)
    else:
        decision = _independent_hold(config, primary, srm, assignment_audit, archival)
        if decision is None:
            primary = fixed_effect(rows.outcome, rows.treatment, alpha=config.alpha)
            primary["inference_status"] = "available"
            decision = _independent_decision(config, primary, archival)
            if rows.segment is not None:
                segments = _segment_result(rows, config)
        else:
            primary["inference_status"] = "withheld"
            if assignment_audit["status"] == "inconsistent":
                primary["effect"] = None
    cuped, cuped_status = _cuped_result(rows, config, decision["tone"] == "hold")
    public_config = asdict(config)
    if segments is None or segments["reference"] is None:
        public_config["segment_reference"] = None
    return {
        "schema_version": 2,
        "software_version": __version__,
        "experiment": config.experiment,
        "metric": config.metric,
        "control_label": control_label,
        "treatment_label": treatment_label,
        "design": config.design,
        "archival": archival,
        "config": public_config,
        "planned_total": config.planned_total,
        "alpha": config.alpha,
        "provenance": provenance,
        "planning": plan_sample_size(
            config.baseline_rate,
            config.absolute_lift,
            target_power=config.target_power,
            alpha=config.alpha,
            treatment_share=config.treatment_share,
        ),
        "decision": decision,
        "primary": primary,
        "srm": srm,
        "assignment_audit": assignment_audit,
        "cuped": cuped,
        "cuped_status": cuped_status,
        "segments": segments,
        "sequential": sequence,
    }
