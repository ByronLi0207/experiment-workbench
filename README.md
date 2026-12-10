# experiment-workbench

Plans and analyzes A/B tests with a yes/no outcome. `plan` gives the sample size for a lift you want to detect. `analyze` reads the experiment export and writes a report with the lift and its interval, a check that the split between the arms is the planned one, a covariate-adjusted estimate (CUPED), and segment comparisons corrected for multiple tests.

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

## Install

```sh
pip install git+https://github.com/ByronLi0207/experiment-workbench
```

Python 3.9 or newer, with NumPy, SciPy, Matplotlib and ReportLab.

## Plan a test

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02
```

This prints the design as JSON. For a 10% baseline, a 2-point lift, 80% power and a 5% two-sided level, `total_sample` is 7682. `--power`, `--alpha` and `--treatment-share` change the defaults.

## Analyze a test

The data file has one row per unit:

```csv
unit_id,arm,outcome,covariate,segment
checkout-0001,control,0,9,Desktop
checkout-0002,control,0,8,Mobile
```

`covariate` is a pre-experiment measurement used for the adjusted estimate, and `segment` is optional. The plan that was fixed before the test goes in a small JSON file; [examples/experiment.json](examples/experiment.json) shows the fields.

```sh
abtest-workbench analyze --input examples/experiment.csv \
  --config examples/experiment.json \
  --assignments examples/experiment-assignments.csv --output report
```

```text
Evidence of a higher rate: +15.42 pp observed lift
Reports: report/index.html, report/executive-summary.pdf, report/results.json
```

`--assignments` is the list of units as they were randomized. With it, the report checks whether units are missing from the outcome file unevenly between the arms.

A paired design, where units are matched in pairs and results arrive pair by pair, is also supported. See [examples/paired.json](examples/paired.json) and [docs/runbook.md](docs/runbook.md).

## Analyze a continuous metric

Use one row per randomized unit at the planned end of an independent two-arm test. Verify allocation and outcome coverage first. Include zero revenue for users who spent nothing.

Plan with a common within-arm standard deviation and a minimum detectable difference in the metric's units. Power is for a two-sided pooled t test.
```console
$ abtest-workbench plan --sd 100 --mde 10
{"achieved_power": 0.800066682051053, "alpha": 0.05, "mde": 10.0, "n_control": 1571, "n_treatment": 1571, "sd": 100.0, "target_power": 0.8, "total_sample": 3142, "treatment_share": 0.5}
$ abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue
{
  "metric_column": "net_revenue",
  "n_control": 8,
  "n_treatment": 10,
  "control_mean": 250.0,
  "treatment_mean": 300.0,
  "effect": 50.0,
  "ci_lower": -337.6270957555788,
  "ci_upper": 437.6270957555788,
  "p_value": 0.7874531307099049,
  "alpha": 0.05
}
```

`effect` is treatment minus control in the original units, with a 95% Welch interval by default. The CSV needs `unit_id`, `arm` (`control` or `treatment`), and a numeric metric column. The default metric column is `outcome`.

## Why the plan is fixed first

![False-positive rate by number of completed pairs for four decision rules. Testing at every look climbs to about 19%; a single planned test stays near 4%.](docs/figures/false-positive-rates.png)

On data with no real effect, testing after each of 20 looks and stopping at the first p < 0.05 gave a false positive in 19.40% of 4,000 replays. One test at the planned end gave 4.30%. The report includes this comparison, and the paired mode offers a rule that can be checked at every look without inflating the error.

## A full example

[sample/sample-report.html](sample/sample-report.html) and [sample/executive-summary.pdf](sample/executive-summary.pdf) are the report for a public data set, Kevin Hillstrom's 2008 MineThatData email experiment. `abtest-workbench demo` downloads the data and rebuilds them.

## Limits

- One yes/no metric and two arms. Clustered assignment and adaptive allocation need other methods.
- The adjusted estimate uses part of the data as a pilot, and its gain can be small.
- Segment results are exploratory.

More in [docs/details.md](docs/details.md) and [docs/methodology.md](docs/methodology.md).

## Tests

```sh
sh scripts/ci.sh fast
```

This needs [uv](https://docs.astral.sh/uv/). MIT license.

Developed with AI coding assistants under the author's direction.
