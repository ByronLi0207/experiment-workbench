"""Command-line entry points for planning and report generation."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from io import TextIOWrapper
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .analysis import (
    FIXED_HORIZON_UNAVAILABLE, MIN_PLANNED_TOTAL, CsvColumns, ExperimentRows, ReportConfig, analyze,
    input_columns_note, load_assignment_csv, load_experiment_csv, load_paired_roster_csv, read_config,
    write_reconciliation,
)
from .data import HILLSTROM_HOME, HILLSTROM_SHA256, load_hillstrom
from .statistics import SPARSE_PLANNING_WARNING, plan_continuous_sample_size, plan_sample_size


_NO_RECONCILIATION_CSV = "No assignment differences found. No reconciliation CSV was written."


class _StoreOnce(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        seen = vars(namespace).setdefault("_seen_options", set())
        if self.dest in seen:
            raise argparse.ArgumentError(self, "specify this option only once")
        seen.add(self.dest)
        setattr(namespace, self.dest, values)


class _ArgumentParser(argparse.ArgumentParser):
    def add_argument(self, *args, **kwargs):
        kwargs.setdefault("action", _StoreOnce)
        return super().add_argument(*args, **kwargs)


def _parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="abtest-workbench",
        description="Plan and analyze A/B tests with binary or continuous outcomes.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    demo = commands.add_parser("demo", help="rebuild the historical email experiment report")
    demo.add_argument("--output", type=Path, default=Path("output/demo"), help="new output directory")
    demo.add_argument("--cache", type=Path, default=Path(".cache"), help="directory for the pinned publisher CSV")
    demo.add_argument("--offline", action="store_true", help="require an existing verified publisher CSV")
    demo.add_argument("--replications", type=int, default=4000, help="replications per scenario (default 4000)")
    demo.add_argument("--seed", type=int, default=20261201, help="seed for the benchmark")

    custom = commands.add_parser("analyze", help="analyze a binary outcome with or without a declared plan")
    custom.add_argument("--input", type=Path, required=True, help="one-row-per-unit CSV")
    custom.add_argument("--config", type=Path, help="JSON analysis plan (omit for exploratory estimates at alpha 0.05)")
    custom.add_argument("--outcome-column", help="column with the binary outcome (default outcome)")
    custom.add_argument("--assignments", type=Path, help="unfiltered unit_id,arm assignment ledger for independent mode")
    custom.add_argument("--assignment-unit-column", help="ID header in --assignments (default unit_id)")
    custom.add_argument("--assignment-arm-column", help="arm header in --assignments (default arm)")
    custom.add_argument("--assignment-control-label", help="control arm value in --assignments (pair with the treatment label)")
    custom.add_argument("--assignment-treatment-label", help="treatment arm value in --assignments (pair with the control label)")
    custom.add_argument("--pair-roster", type=Path, help="predeclared unit_id,arm,pair_order roster for paired mode")
    custom.add_argument("--pair-roster-unit-column", help="unit ID header in --pair-roster (default unit_id)")
    custom.add_argument("--pair-roster-arm-column", help="arm header in --pair-roster (default arm)")
    custom.add_argument("--pair-roster-order-column", help="pair order header in --pair-roster (default pair_order)")
    custom.add_argument("--pair-order-column", help="pair order header in --input for paired mode (default pair_order)")
    custom.add_argument(
        "--include-pair-trace", action="store_true",
        help="include ordered pair evidence in an internal paired report",
    )
    custom.add_argument("--output", type=Path, required=True, help="new output directory")

    continuous = commands.add_parser("analyze-continuous", help="estimate a difference in means with a Welch interval")
    continuous.add_argument("--input", type=Path, required=True, help="one-row-per-unit CSV from a completed test")
    continuous.add_argument("--outcome-column", "--metric-column", help="numeric outcome column (default outcome)")
    continuous.add_argument(
        "--number-format", choices=("decimal-point", "decimal-comma", "duration-hms"),
        help='use decimal-point for "1,250.00", decimal-comma for "1.250,00", or duration-hms for "00:01:14"',
    )
    continuous.add_argument("--alpha", type=float, default=0.05, help="two-sided significance level (default 0.05)")
    continuous.add_argument("--assignments", type=Path, help="unfiltered unit_id,arm assignment ledger")
    continuous.add_argument("--treatment-share", type=float, help="expected treatment share with --assignments (default 0.5)")
    continuous.add_argument("--details", action="store_true", help="print the numerical results as JSON")
    for command in (custom, continuous):
        command.add_argument("--unit-column", help="column with the unit ID (default unit_id)")
        command.add_argument("--arm-column", help="column with the assigned arm (default arm)")
        command.add_argument("--control-label", help="arm value for control (default control)")
        command.add_argument(
            "--reconciliation-output", type=Path, metavar="FILE", help="write unit-level differences to a new private CSV",
        )

    weekly = commands.add_parser("weekly-report", help="combine saved experiment results into one weekly table")
    weekly.add_argument(
        "--report", action="append", nargs=3, metavar=("EXPERIMENT_ID", "SNAPSHOT_DATE", "RESULTS_JSON"),
        required=True, help="experiment key, local snapshot date and results.json path (repeat for each report)",
    )
    weekly.add_argument("--format", choices=("csv", "markdown"), default="csv", help="output format (default csv)")
    weekly.add_argument("--output", type=Path, required=True, help="new weekly report file")

    batch = commands.add_parser("weekly-batch", help="run a weekly handoff from one pair of warehouse exports")
    batch.add_argument("--assignments", type=Path, required=True, help="raw warehouse assignment CSV")
    batch.add_argument("--outcomes", type=Path, required=True, help="raw warehouse outcome CSV")
    batch.add_argument("--batch", type=Path, required=True, help="JSON snapshot date, experiment mappings and plan paths")
    batch.add_argument("--output", type=Path, required=True, help="new directory for experiment reports and weekly tables")
    batch.add_argument(
        "--reconciliation-output", type=Path, metavar="FILE", help="write experiment and unit differences to a new private CSV",
    )

    exports = commands.add_parser("prepare-exports", help="prepare a mature cohort from saved warehouse CSVs")
    exports.add_argument("--assignments", type=Path, required=True, help="raw warehouse assignment CSV")
    exports.add_argument("--outcomes", type=Path, required=True, help="raw warehouse outcome CSV")
    exports.add_argument("--template", type=Path, required=True, help="JSON field mappings, frozen dates and follow-up")
    exports.add_argument("--output", type=Path, required=True, help="new directory for ledger.csv and metrics.csv")

    plan = commands.add_parser("plan", help="calculate fixed-horizon power and required sample size")
    plan.add_argument("--baseline", type=float, help="binary baseline probability, used with --lift")
    plan.add_argument("--lift", type=float, help="absolute lift as a probability, e.g. 0.02")
    plan.add_argument("--sd", type=float, help="common within-arm standard deviation, used with --mde")
    plan.add_argument("--mde", type=float, help="minimum detectable difference in the metric's units")
    plan.add_argument("--treatment-share", type=float, default=0.5)
    plan.add_argument("--power", type=float, default=0.8)
    plan.add_argument("--alpha", type=float, default=0.05)
    plan.add_argument("--config-output", type=Path, metavar="PATH", help="save a new binary analysis plan for analyze --config")
    plan.add_argument("--experiment", help="experiment name in the saved plan")
    plan.add_argument("--metric", help="metric name in the saved plan")
    plan.add_argument("--details", action="store_true", help="print the sample-size calculation as JSON")

    return parser


def _write_plan_config(args: argparse.Namespace, plan: dict) -> None:
    if plan["absolute_lift"] <= 0:
        raise ValueError("--config-output requires a positive --lift for binary analysis")
    fields = {
        "experiment": args.experiment if args.experiment is not None else "A/B experiment",
        "metric": args.metric if args.metric is not None else "Conversion",
        "planned_total": plan["total_sample"],
        **{name: plan[name] for name in ("baseline_rate", "absolute_lift", "treatment_share", "target_power", "alpha")},
    }
    ReportConfig(**fields)
    payload = json.dumps(fields, indent=2, allow_nan=False) + "\n"
    try:
        file = args.config_output.open("x", encoding="utf-8")
    except FileExistsError as error:
        raise ValueError(f"{args.config_output} already exists. Choose a new path for --config-output.") from error
    try:
        with file:
            file.write(payload)
    except OSError:
        args.config_output.unlink(missing_ok=True)
        raise


def _plan(args: argparse.Namespace) -> None:
    binary = (args.baseline, args.lift)
    continuous = (args.sd, args.mde)
    is_binary = None not in binary and continuous == (None, None)
    options = dict(target_power=args.power, alpha=args.alpha, treatment_share=args.treatment_share)
    if args.config_output is None and (args.experiment is not None or args.metric is not None):
        raise ValueError("--experiment and --metric require --config-output")
    if is_binary:
        if not 0 < args.baseline < 1:
            raise ValueError("--baseline must be strictly between 0 and 1. Enter 10% as 0.10.")
        minimum = MIN_PLANNED_TOTAL if args.config_output is not None else 2
        plan = plan_sample_size(*binary, **options, minimum_total=minimum)
    elif None not in continuous and binary == (None, None):
        if args.config_output is not None:
            raise ValueError("--config-output is for binary plans. Use --baseline and --lift.")
        plan = plan_continuous_sample_size(*continuous, **options)
    else:
        raise ValueError("plan requires either --baseline and --lift or --sd and --mde")
    if args.config_output is not None:
        _write_plan_config(args, plan)

    if args.details:
        print(json.dumps(plan, indent=2 if is_binary else None, sort_keys=True, allow_nan=False))
        return
    print(f"Plan for {plan['total_sample']:,} units ({plan['n_control']:,} control, {plan['n_treatment']:,} treatment).")
    if is_binary and plan["sparse"]:
        print(SPARSE_PLANNING_WARNING)
    if args.config_output is not None:
        print(f"Use {args.config_output} with analyze --config.")
    elif is_binary:
        print("Use --config-output PATH to save a plan for analyze.")
    else:
        print("Use --details for JSON.")


def _demo(args: argparse.Namespace) -> dict:
    from .benchmark import run_benchmark

    data = load_hillstrom(args.cache, download=not args.offline)
    config = ReportConfig(
        experiment=data.label,
        metric="Website visit within two weeks",
        baseline_rate=0.10,
        absolute_lift=0.02,
        treatment_share=data.expected_treatment_share,
        pilot_share=0.20,
        segment_reference="Web",
    )
    rows = ExperimentRows(data.unit_id, data.treatment, data.outcome, data.covariate, data.segment)
    result = analyze(
        rows,
        config,
        provenance={
            "label": "Hillstrom's 2008 MineThatData randomized email challenge",
            "url": HILLSTROM_HOME,
            "sha256": HILLSTROM_SHA256,
            "chronology_available": data.has_chronology,
            "covariate": "Spending in the prior year",
            "segment": "Previous purchase channel",
            "allocation": "Nominal equal allocation in the selected two-arm contrast",
        },
        control_label=data.control_label,
        treatment_label=data.treatment_label,
        archival=True,
    )
    result["benchmark"] = run_benchmark(
        data.outcome[data.treatment == 0],
        replications=args.replications,
        pairs=2000,
        looks=20,
        baseline=0.10,
        alpha=config.alpha,
        seed=args.seed,
    )
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    if argv is None and isinstance(sys.stdout, TextIOWrapper):
        # Keep the console encoding and escape any unrepresentable characters.
        sys.stdout.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    reconciliation_written = False
    try:
        if args.command == "plan":
            _plan(args)
            return 0

        if args.command == "weekly-report":
            from .weekly import write_weekly_report

            decisions, metrics = write_weekly_report(args.report, args.output, args.format)
            reports = sum(decisions.values())
            print(f"Weekly report ready: {metrics} {'metric' if metrics == 1 else 'metrics'} from "
                  f"{reports} {'report' if reports == 1 else 'reports'}.")
            decision_counts = ", ".join(f"{decision} ({count})" for decision, count in decisions.items())
            print(f"Decisions reported: {decision_counts}.")
            print(f"Weekly report saved to {args.output}.")
            return 0

        if args.command == "weekly-batch":
            from .batch import run_weekly_batch

            decisions, metrics, differences = run_weekly_batch(
                args.assignments, args.outcomes, args.batch, args.output,
                reconciliation_output=args.reconciliation_output,
            )
            decision_counts = ", ".join(f"{decision} ({count})" for decision, count in decisions.items())
            print(f"Decisions reported: {decision_counts}.")
            reports = sum(decisions.values())
            print(f"Weekly report ready: {metrics} {'metric' if metrics == 1 else 'metrics'} from "
                  f"{reports} {'report' if reports == 1 else 'reports'}.")
            if differences == 0:
                print(_NO_RECONCILIATION_CSV)
            elif differences is not None:
                noun = "difference" if differences == 1 else "differences"
                print(f"Found {differences:,} assignment {noun}.")
            print(f"Reports saved to {args.output} (weekly.csv and weekly.md).")
            if differences:
                print(f"Reconciliation differences saved to {args.reconciliation_output}.")
            return 0

        if args.command == "prepare-exports":
            from .warehouse import prepare_exports

            summary = prepare_exports(args.assignments, args.outcomes, args.template, args.output)
            print(f"Included {summary.included:,} mature assignments and matched {summary.matched_outcomes:,} outcome IDs.")
            print(f"Found {summary.immature:,} not yet mature and {summary.outside_window:,} outside the frozen window.")
            missing = summary.included - summary.matched_outcomes
            if missing or summary.unexpected_outcomes or summary.arm_mismatches:
                print(f"Check assignments before using effects. {missing:,} missing outcomes, "
                      f"{summary.unexpected_outcomes:,} unexpected IDs and {summary.arm_mismatches:,} arm mismatches.")
            print(f"Exports saved to {args.output / 'ledger.csv'} and {args.output / 'metrics.csv'}.")
            return 0

        if args.command == "analyze-continuous":
            from .continuous import analyze_continuous

            if args.treatment_share is not None and args.assignments is None:
                raise ValueError("--treatment-share requires --assignments")
            result = analyze_continuous(
                args.input, alpha=args.alpha, assignments=args.assignments,
                columns=CsvColumns(args.unit_column, args.arm_column, args.outcome_column, args.control_label),
                treatment_share=.5 if args.treatment_share is None else args.treatment_share,
                reconciliation_output=args.reconciliation_output, number_format=args.number_format,
            )
            if args.details:
                print(json.dumps(result, indent=2, allow_nan=False))
            elif "decision" in result:
                decision = result["decision"]
                print(f"{decision['status']}. {decision['detail']}")
            else:
                metric = result["metric_column"]
                if "metric_unit" in result:
                    metric += f" ({result['metric_unit']})"
                print(f"Estimated average difference in {metric}: {result['effect']:+.4g} (treatment minus control).")
                print(f"Mean was {result['control_mean']:.4g} in control and {result['treatment_mean']:.4g} in treatment.")
                confidence = 100 * (1 - result["alpha"])
                print(f"{confidence:g}% confidence interval: {result['ci_lower']:.4g} to {result['ci_upper']:.4g}.")
                print(f"Analyzed {result['n_control']:,} control and {result['n_treatment']:,} treatment rows. Use --details for JSON.")
            if not args.details:
                columns_note = input_columns_note(result["input_columns"])
                if columns_note:
                    print(columns_note)
            if args.reconciliation_output is not None:
                if result["assignment_audit"]["status"] == "complete":
                    print(_NO_RECONCILIATION_CSV, file=sys.stderr if args.details else sys.stdout)
                elif not args.details:
                    print(f"Reconciliation differences saved to {args.reconciliation_output}.")
            return 0

        if args.command == "demo":
            result = _demo(args)
        else:
            config = read_config(args.config) if args.config is not None else None
            assignment_options = {
                "unit_column": args.assignment_unit_column, "arm_column": args.assignment_arm_column,
                "control_label": args.assignment_control_label, "treatment_label": args.assignment_treatment_label,
            }
            if args.assignments is None and any(value is not None for value in assignment_options.values()):
                raise ValueError("Assignment column and label options require --assignments")
            roster_options = {
                "unit_column": args.pair_roster_unit_column, "arm_column": args.pair_roster_arm_column,
                "order_column": args.pair_roster_order_column,
            }
            if args.pair_roster is None and any(value is not None for value in roster_options.values()):
                raise ValueError("Pair roster column options require --pair-roster")
            if config is None and (args.pair_roster is not None or args.include_pair_trace):
                raise ValueError("--pair-roster and --include-pair-trace require --config with a randomized_pairs plan")
            if args.pair_order_column is not None and (config is None or config.design != "randomized_pairs"):
                raise ValueError("--pair-order-column requires --config with a randomized_pairs plan")
            guardrail = config.revenue_guardrail if config is not None else None
            if guardrail is not None and args.assignments is None:
                raise ValueError(f"{args.config.name}: revenue_guardrail requires --assignments with the full ledger")
            differences_path = args.reconciliation_output
            if differences_path is not None:
                if config is not None and config.design == "randomized_pairs":
                    if args.pair_roster is None or args.assignments is not None:
                        raise ValueError("--reconciliation-output requires --pair-roster for randomized_pairs")
                elif args.assignments is None or args.pair_roster is not None:
                    raise ValueError("--reconciliation-output requires --assignments for independent analysis")
            outcome_duplicates = {} if differences_path is not None else None
            assignment_duplicates = {} if differences_path is not None else None
            used_columns, used_labels = {}, {}
            rows, digest = load_experiment_csv(
                args.input, duplicates=outcome_duplicates,
                revenue_column=guardrail.metric_column if guardrail is not None else None,
                columns=CsvColumns(args.unit_column, args.arm_column, args.outcome_column, args.control_label),
                used_columns=used_columns, used_labels=used_labels,
                allow_pair_order=config is not None, pair_order_column=args.pair_order_column,
            )
            provenance = {"label": "User-supplied experiment export", "sha256": digest}
            assignments = None
            if args.assignments is not None:
                assignments, provenance["assignment_sha256"] = load_assignment_csv(
                    args.assignments, duplicates=assignment_duplicates, **assignment_options,
                )
            roster = None
            if args.pair_roster is not None:
                roster, provenance["paired_roster_sha256"] = load_paired_roster_csv(
                    args.pair_roster, duplicates=assignment_duplicates, **roster_options,
                )
            if differences_path is not None and (roster is None or rows.pair_order is not None):
                reconciliation_written = write_reconciliation(
                    differences_path, rows, roster if roster is not None else assignments,
                    outcome_duplicates=outcome_duplicates, assignment_duplicates=assignment_duplicates,
                )
            result = analyze(
                rows, config, provenance=provenance, assignments=assignments, paired_roster=roster,
                include_pair_trace=args.include_pair_trace,
                **{f"{arm}_label": label for arm, label in used_labels.items() if label.casefold() != arm},
            )
            result["input_columns"] = used_columns

        from .report import decision_heading, write_reports

        write_reports(result, args.output)
        decision = result["decision"]
        if "revenue_guardrail" in result:
            print(f"{decision_heading(result)}. {decision['detail']}")
        else:
            effect = result["primary"]["effect"]
            lift = "observed lift unavailable" if effect is None else f"{100 * effect:+.2f} pp observed lift"
            print(f"{decision_heading(result)}: {lift}")
            if result["config"] is None or (
                decision["status"] == FIXED_HORIZON_UNAVAILABLE and result["planned_total"] is not None
            ):
                print(decision["detail"])
        columns_note = input_columns_note(result.get("input_columns", {}))
        if columns_note:
            print(columns_note)
        print(f"Open {args.output / 'index.html'} to review the result and assignment checks.")
        if reconciliation_written:
            print(f"Reconciliation differences saved to {args.reconciliation_output}.")
        elif args.command == "analyze" and args.reconciliation_output is not None:
            print(_NO_RECONCILIATION_CSV)
        return 0
    except (OSError, ValueError, csv.Error) as error:
        print(f"abtest-workbench: {error}", file=sys.stderr)
        if reconciliation_written:
            print(f"Reconciliation differences saved to {args.reconciliation_output}.", file=sys.stderr)
        return 2
