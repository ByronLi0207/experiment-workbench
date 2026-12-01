"""Validate one-row-per-unit exports and compose an experiment analysis."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np

from . import __version__
from .sequential import sequential_test
from .statistics import cuped_effect, fixed_effect, plan_sample_size, segment_effects, srm_test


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
        if self.design == "randomized_pairs" and self.treatment_share != 0.5:
            raise ValueError("randomized_pairs requires treatment_share = 0.5")


@dataclass(frozen=True)
class ExperimentRows:
    unit_id: np.ndarray
    treatment: np.ndarray
    outcome: np.ndarray
    covariate: Optional[np.ndarray] = None
    segment: Optional[np.ndarray] = None
    pair_order: Optional[np.ndarray] = None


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


def load_experiment_csv(path: Path) -> tuple[ExperimentRows, str]:
    """Return a normalized export and its SHA-256 digest without disclosing unit data."""
    payload = path.read_bytes()
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if not {"unit_id", "arm", "outcome"} <= set(fields) or len(set(fields)) != len(fields):
        raise ValueError("CSV must contain unique column names including unit_id, arm, and outcome")
    unit_ids: list[str] = []
    seen_ids: set[str] = set()
    assignments: list[int] = []
    outcomes: list[int] = []
    covariates: list[float] = []
    segments: list[str] = []
    pair_orders: list[int] = []
    for row in reader:
        line = reader.line_num
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV line {line} has an inconsistent number of fields")
        unit_id = row["unit_id"].strip()
        arm = row["arm"].strip()
        outcome = row["outcome"].strip()
        if not unit_id or unit_id in seen_ids:
            raise ValueError(f"CSV line {line} has a blank or duplicate unit_id")
        if arm not in ("control", "treatment") or outcome not in ("0", "1"):
            raise ValueError(f"CSV line {line} requires arm control/treatment and outcome 0/1")
        seen_ids.add(unit_id)
        unit_ids.append(unit_id)
        assignments.append(int(arm == "treatment"))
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


def _decision(config: ReportConfig, primary: dict, srm: dict, sequential: Any, archival: bool) -> dict:
    if srm["applicable"] and srm["flagged"]:
        return {
            "status": "Hold for assignment audit",
            "detail": "The allocation check flagged a mismatch. Reconcile eligibility, assignment and logging before using effects.",
            "tone": "hold",
        }
    if archival:
        detail = (
            "The archive supports a fixed-sample comparison. Assignment chronology and a live stopping plan are unavailable."
        )
        if primary["p_value"] <= config.alpha and not primary["sparse"]:
            direction = "higher" if primary["effect"] > 0 else "lower"
            detail = f"The observed treatment rate was {direction}. {detail}"
        return {"status": "Retrospective evidence", "detail": detail, "tone": "neutral"}
    if sequential is not None:
        crossing = sequential["first_crossing"]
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
    if config.planned_total is None or config.planned_total != primary["n_control"] + primary["n_treatment"]:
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


def analyze(
    rows: ExperimentRows,
    config: ReportConfig,
    *,
    provenance: dict,
    control_label: str = "Control",
    treatment_label: str = "Treatment",
    archival: bool = False,
) -> dict:
    """Apply the declared design, keeping paired and independent inference separate."""
    if config.design == "randomized_pairs":
        if archival or config.pilot_share is not None:
            raise ValueError("randomized_pairs requires live paired data and an independent CUPED design is unavailable")
        control, treatment = _paired_outcomes(rows)
        primary = {
            "n_control": len(control),
            "n_treatment": len(treatment),
            "successes_control": int(control.sum()),
            "successes_treatment": int(treatment.sum()),
            "control_rate": float(control.mean()),
            "treatment_rate": float(treatment.mean()),
            "effect": float(treatment.mean() - control.mean()),
            "ci_lower": None,
            "ci_upper": None,
            "p_value": None,
            "sparse": None,
        }
        # Keep the report compact while checking every completed pair for crossing.
        sequence = sequential_test(control, treatment, alpha=config.alpha)
        trace = sequence["looks"]
        if len(trace) > 100:
            indices = set(np.linspace(0, len(trace) - 1, num=100, dtype=int).tolist())
            if sequence["first_crossing"] is not None:
                indices.add(sequence["first_crossing"] - 1)
            sequence["looks"] = [trace[index] for index in sorted(indices)]
        srm = {
            "applicable": False,
            "flagged": False,
            "n_control": len(control),
            "n_treatment": len(treatment),
        }
        cuped = None
        segments = None
    else:
        primary = fixed_effect(rows.outcome, rows.treatment, alpha=config.alpha)
        srm = srm_test(rows.treatment, treatment_share=config.treatment_share, alpha=config.srm_alpha)
        srm["applicable"] = True
        sequence = None
        cuped = None
        if config.pilot_share is not None:
            if rows.covariate is None:
                raise ValueError("pilot_share requires the CSV covariate column")
            pilot = _pilot_mask(rows.unit_id, config.pilot_share)
            cuped = cuped_effect(rows.outcome, rows.treatment, rows.covariate, pilot, alpha=config.alpha)
        segments = None
        if rows.segment is not None:
            segments = segment_effects(
                rows.outcome,
                rows.treatment,
                rows.segment,
                alpha=config.alpha,
                min_per_arm=config.min_segment_arm,
                reference=config.segment_reference,
            )
    return {
        "schema_version": 1,
        "software_version": __version__,
        "experiment": config.experiment,
        "metric": config.metric,
        "control_label": control_label,
        "treatment_label": treatment_label,
        "design": config.design,
        "archival": archival,
        "config": asdict(config),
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
        "decision": _decision(config, primary, srm, sequence, archival),
        "primary": primary,
        "srm": srm,
        "cuped": cuped,
        "segments": segments,
        "sequential": sequence,
    }
