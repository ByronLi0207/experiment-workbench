"""Build one weekly handoff from a shared pair of local exports."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .analysis import (
    _RECONCILIATION_COLUMNS, ReportConfig, _existing_reconciliation, _reconciliation_rows,
    _write_reconciliation_csv, analyze, load_assignment_csv, load_experiment_csv, read_config,
)
from .report import write_reports
from .warehouse import (
    _Template, _fields, _parse_template, _prepare_exports, _read_export_json, _text, parse_export_date,
)
from .weekly import write_weekly_reports


def _read_batch(path: Path) -> list[tuple[ReportConfig, _Template]]:
    batch = _fields(_read_export_json(path, "batch file"), path.name, {"snapshot_date", "experiments"}, set())
    snapshot = _text(batch["snapshot_date"], f"{path.name}: snapshot_date")
    try:
        snapshot = parse_export_date(snapshot).isoformat()
    except ValueError as error:
        raise ValueError(f"{path.name}: snapshot_date: {error}") from error

    entries = batch["experiments"]
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{path.name}: experiments: enter at least one experiment in a JSON array.")
    experiments = []
    seen = set()
    for index, entry in enumerate(entries, start=1):
        location = f"{path.name}: experiment {index}"
        fields = _fields(
            entry, location,
            {"experiment_id", "plan", "window_start", "window_end", "follow_up_days", "assignments", "outcomes"},
            {"market"},
        )
        experiment_id = _text(fields["experiment_id"], f"{location}: experiment_id")
        if experiment_id in seen:
            raise ValueError(f"{location}: duplicate experiment ID {experiment_id!r}. Keep one entry per experiment.")
        seen.add(experiment_id)

        plan_path = path.parent / _text(fields["plan"], f"{location}: plan")
        try:
            config = read_config(plan_path)
        except (OSError, ValueError) as error:
            raise ValueError(f"{location}: plan {plan_path.name}: {error}") from error
        if config.design != "independent":
            raise ValueError(f"{location}: plan {plan_path.name} needs the independent design. Use analyze for paired tests.")

        guardrail = config.revenue_guardrail
        template_fields = {key: value for key, value in fields.items() if key != "plan"}
        template_fields["snapshot_date"] = snapshot
        template_fields["net_sales_column"] = guardrail.metric_column if guardrail is not None else "net_sales"
        template = _parse_template(template_fields, location, require_revenue=guardrail is not None)
        missing = template.scope.keys() - template.outcomes.columns.keys()
        if missing:
            raise ValueError(f"{location}: outcomes: map {', '.join(sorted(missing))} to filter the shared export.")
        experiments.append((config, template))
    return experiments


def _check_reconciliation_parents(path: Path, *, root: Path = Path(), display_root: Path = Path()) -> None:
    for parent in path.parents:
        if (root / parent).is_file():
            raise ValueError(
                f"{display_root / parent} is a file. "
                "Choose a --reconciliation-output file path inside a directory."
            )


def run_weekly_batch(
    assignments: Path, outcomes: Path, batch: Path, output: Path, *, reconciliation_output: Path | None = None,
) -> tuple[Counter[str], int, int | None]:
    """Build the reports and optional reconciliation before publishing the handoff."""
    existing = f"{output} already exists. Choose a new directory for --output."
    if output.exists() or output.is_symlink():
        raise ValueError(existing)
    private_relative = None
    if reconciliation_output is not None:
        if reconciliation_output.exists() or reconciliation_output.is_symlink():
            raise _existing_reconciliation(reconciliation_output)
        _check_reconciliation_parents(reconciliation_output)
        report_dir = output.resolve()
        private_file = reconciliation_output.resolve()
        if private_file == report_dir:
            raise ValueError("--reconciliation-output needs a file path different from the --output directory.")
        if report_dir in private_file.parents:
            private_relative = private_file.relative_to(report_dir)
    experiments = _read_batch(batch)
    output.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".weekly-", dir=output.parent) as temporary:
        stage = Path(temporary) / "reports"
        stage.mkdir()
        entries = []
        differences: list[tuple[str, str, str, str, str]] = []
        for index, (config, template) in enumerate(experiments, start=1):
            experiment_id = template.scope["experiment_id"]
            snapshot = template.snapshot.isoformat()
            normalized = Path(temporary) / f"normalized-{index}"
            report = stage / "experiments" / str(index)
            try:
                summary = _prepare_exports(assignments, outcomes, template, normalized)
                rows, digest = load_experiment_csv(
                    normalized / "metrics.csv",
                    revenue_column=template.net_sales_column if config.revenue_guardrail is not None else None,
                )
                ledger, ledger_digest = load_assignment_csv(normalized / "ledger.csv")
                if reconciliation_output is not None:
                    differences.extend((experiment_id, *row) for row in _reconciliation_rows(rows, ledger))
                scope = f"Assigned {template.start} to {template.end} (inclusive). {template.follow_up_days}-day follow-up."
                provenance = {
                    "label": f"Experiment ID {experiment_id}. Snapshot {snapshot}. "
                             f"Warehouse exports {assignments.name} and {outcomes.name}.",
                    "sha256": digest,
                    "assignment_sha256": ledger_digest,
                    "cohort_counts": asdict(summary),
                }
                result = analyze(rows, config, provenance=provenance, assignments=ledger)
                result["experiment_id"] = experiment_id
                result["batch_scope"] = scope
                write_reports(result, report)
            except ValueError as error:
                raise ValueError(f"Experiment {experiment_id!r}: {error}") from error
            entries.append((experiment_id, snapshot, str(report / "results.json")))

        totals = write_weekly_reports(
            entries, stage / "weekly.csv", stage / "weekly.md",
            source_names=(assignments.name, outcomes.name, batch.name),
        )
        if output.exists() or output.is_symlink():
            raise ValueError(existing)
        published_reconciliation = None
        if differences and reconciliation_output is not None:
            private_path = reconciliation_output
            if private_relative is not None:
                private_path = stage / private_relative
                if private_path.exists():
                    raise _existing_reconciliation(reconciliation_output)
                _check_reconciliation_parents(private_relative, root=stage, display_root=output)
            private_path.parent.mkdir(parents=True, exist_ok=True)
            columns = ("experiment_id", *_RECONCILIATION_COLUMNS)
            used_columns = [
                index for index, name in enumerate(columns)
                if name not in {"assigned_arm", "observed_arm"} or any(row[index] for row in differences)
            ]
            _write_reconciliation_csv(
                private_path, (columns[index] for index in used_columns),
                ((row[index] for index in used_columns) for row in differences), encoding="utf-8-sig",
            )
            if private_relative is None:
                published_reconciliation = private_path
        try:
            stage.rename(output)
        except OSError as error:
            if published_reconciliation is not None:
                published_reconciliation.unlink(missing_ok=True)
            if output.exists() or output.is_symlink():
                raise ValueError(existing) from error
            raise
    decisions, metrics = totals
    return decisions, metrics, len(differences) if reconciliation_output is not None else None
