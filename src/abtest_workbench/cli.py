"""Command-line entry points for planning and report generation."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .analysis import ExperimentRows, ReportConfig, analyze, load_experiment_csv, read_config
from .data import HILLSTROM_HOME, HILLSTROM_SHA256, load_hillstrom
from .statistics import plan_continuous_sample_size, plan_sample_size


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abtest-workbench",
        description="Plan binary experiments and analyze randomized-unit exports.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    demo = commands.add_parser("demo", help="reproduce the Hillstrom analysis and monitoring benchmarks")
    demo.add_argument("--output", type=Path, default=Path("output/demo"), help="report bundle directory")
    demo.add_argument("--cache", type=Path, default=Path(".cache"), help="directory for the pinned publisher CSV")
    demo.add_argument("--offline", action="store_true", help="require an existing verified publisher CSV")
    demo.add_argument("--replications", type=int, default=4000, help="replications per scenario (default 4000)")
    demo.add_argument("--seed", type=int, default=20261201, help="seed for the benchmark")

    custom = commands.add_parser("analyze", help="analyze a CSV against a declared analysis plan")
    custom.add_argument("--input", type=Path, required=True, help="one-row-per-unit CSV")
    custom.add_argument("--config", type=Path, required=True, help="JSON analysis plan")
    custom.add_argument("--assignments", type=Path, help="unfiltered unit_id,arm assignment ledger for independent mode")
    custom.add_argument("--pair-roster", type=Path, help="predeclared unit_id,arm,pair_order roster for paired mode")
    custom.add_argument(
        "--include-pair-trace", action="store_true",
        help="include ordered pair evidence in an internal paired report",
    )
    custom.add_argument("--output", type=Path, required=True, help="fresh report bundle directory")

    continuous = commands.add_parser("analyze-continuous", help="estimate a difference in means with a Welch interval")
    continuous.add_argument("--input", type=Path, required=True, help="one-row-per-unit CSV from a completed test")
    continuous.add_argument("--metric-column", default="outcome", help="numeric outcome column (default outcome)")
    continuous.add_argument("--alpha", type=float, default=0.05, help="two-sided significance level (default 0.05)")

    plan = commands.add_parser("plan", help="calculate fixed-horizon power and required sample size")
    plan.add_argument("--baseline", type=float, help="binary baseline probability, used with --lift")
    plan.add_argument("--lift", type=float, help="absolute lift as a probability, e.g. 0.02")
    plan.add_argument("--sd", type=float, help="common within-arm standard deviation, used with --mde")
    plan.add_argument("--mde", type=float, help="minimum detectable difference in the metric's units")
    plan.add_argument("--treatment-share", type=float, default=0.5)
    plan.add_argument("--power", type=float, default=0.8)
    plan.add_argument("--alpha", type=float, default=0.05)

    return parser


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
    args = _parser().parse_args(argv)
    try:
        if args.command == "plan":
            options = dict(target_power=args.power, alpha=args.alpha, treatment_share=args.treatment_share)
            binary = (args.baseline, args.lift)
            continuous = (args.sd, args.mde)
            if None not in binary and continuous == (None, None):
                plan = plan_sample_size(*binary, **options)
                print(json.dumps(plan, indent=2, sort_keys=True, allow_nan=False))
            elif None not in continuous and binary == (None, None):
                plan = plan_continuous_sample_size(*continuous, **options)
                print(json.dumps(plan, sort_keys=True, allow_nan=False))
            else:
                raise ValueError("plan requires either --baseline and --lift or --sd and --mde")
            return 0

        if args.command == "analyze-continuous":
            from .continuous import analyze_continuous

            result = analyze_continuous(args.input, args.metric_column, args.alpha)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0

        if args.command == "demo":
            result = _demo(args)
        else:
            config = read_config(args.config)
            rows, digest = load_experiment_csv(args.input)
            provenance = {"label": "User-supplied experiment export", "sha256": digest}
            assignments = None
            if args.assignments is not None:
                from .analysis import load_assignment_csv

                assignments, provenance["assignment_sha256"] = load_assignment_csv(args.assignments)
            roster = None
            if args.pair_roster is not None:
                from .analysis import load_paired_roster_csv

                roster, provenance["paired_roster_sha256"] = load_paired_roster_csv(args.pair_roster)
            result = analyze(
                rows, config, provenance=provenance, assignments=assignments, paired_roster=roster,
                include_pair_trace=args.include_pair_trace,
            )

        from .report import write_reports

        write_reports(result, args.output)
        effect = result["primary"]["effect"]
        lift = "observed lift unavailable" if effect is None else f"{100 * effect:+.2f} pp observed lift"
        print(f"{result['decision']['status']}: {lift}")
        print(f"Reports: {args.output / 'index.html'}, {args.output / 'executive-summary.pdf'}, {args.output / 'results.json'}")
        if "benchmark" in result:
            print(f"Monitoring benchmark: {result['benchmark']['replications']:,} replications per scenario")
        return 0
    except (OSError, ValueError, csv.Error) as error:
        print(f"abtest-workbench: {error}", file=sys.stderr)
        return 2
