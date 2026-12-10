# experiment-workbench

Plan A/B tests for binary and continuous metrics. `analyze` writes a binary experiment report with the lift, allocation check, and optional CUPED and segment estimates. `analyze-continuous` estimates the difference in means for a completed test.

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

## Install

```sh
pip install git+https://github.com/ByronLi0207/experiment-workbench
```

Use Python 3.9 or newer with Git and pip. Run the install in your Python environment.

## Plan a test

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02
```

This prints the design as JSON. For a 10% baseline, a 2-point lift, 80% power and a 5% two-sided level, `total_sample` is 7682. `--power`, `--alpha` and `--treatment-share` change the defaults.

## Analyze a test

The example export starts with these rows:

```csv
unit_id,arm,outcome,covariate,segment
checkout-0001,control,0,9,Desktop
checkout-0002,control,0,8,Mobile
```

Use one row per unit, with a unique `unit_id`, arm `control` or `treatment`, and outcome `0` or `1`. For CUPED, include the pre-experiment `covariate` and set `pilot_share` in the plan. `segment` is optional. Save the planned outcome count as `planned_total` for fixed-horizon inference.

Get the example files from the repository and run the file-based examples below from its root. The pip install supplies the command.

```sh
git clone https://github.com/ByronLi0207/experiment-workbench
cd experiment-workbench
```

```sh
abtest-workbench analyze --input examples/experiment.csv \
  --config examples/experiment.json \
  --assignments examples/experiment-assignments.csv --output report
```

```text
Evidence of a higher rate: +15.42 pp observed lift
Reports: report/index.html, report/executive-summary.pdf, report/results.json
```

Choose a fresh directory for `--output` on each run. `--assignments` is the optional list of all randomized units. The report compares it with the outcome export to check for missing units and mismatched assignments.

For paired monitoring, supply the predeclared roster and the completed pairs:

```sh
abtest-workbench analyze --input examples/paired.csv \
  --config examples/paired.json --pair-roster examples/paired-roster.csv \
  --output paired-report
```

See the [runbook](docs/runbook.md) for CSV and plan fields.

CSV headers and arm values ignore case and outer spaces. Quote amounts with thousands separators, such as `"1,250.00"`. Fill each required cell with the value from your export.

## Analyze a continuous metric

Use one row per randomized unit at the planned end of an independent two-arm test. Verify allocation and outcome coverage first. Include zero revenue for users who spent nothing.

Plan with a common within-arm standard deviation and a minimum detectable difference in the metric's units. The two-sided pooled t test plan below needs 3142 units at the default power and allocation.

```sh
abtest-workbench plan --sd 100 --mde 10
abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue
```

The example gives an `effect` of 50, with a 95% Welch interval of about −338 to 438. `effect` is treatment minus control in the original units. The CSV needs `unit_id`, `arm`, and a numeric metric column. Welch inference requires at least two units per arm and variation in at least one arm. The default metric column is `outcome`.

## Why the plan is fixed first

![False-positive rate by number of completed pairs for four decision rules. Testing at every look climbs to about 19%; a single planned test stays near 4%.](docs/figures/false-positive-rates.png)

On data with no real effect, testing after each of 20 looks and stopping at the first p < 0.05 gave a false positive in 19.40% of 4,000 replays. One test at the planned end gave 4.30%. The report includes this comparison, and the paired mode offers a rule that can be checked at every look without inflating the error.

## A full example

[View the HTML sample](sample/sample-report.html) or [open its PDF summary](sample/executive-summary.pdf). Rebuild the MineThatData email experiment report under `output/demo/` with the following command. The first run downloads and verifies the 4 MB source CSV.

```sh
abtest-workbench demo
```

## Limits

- One metric and two arms per analysis. Clustered assignment and adaptive allocation need other methods.
- The adjusted estimate uses part of the data as a pilot, and its gain can be small.
- Segment results are exploratory.

More in [docs/details.md](docs/details.md) and [docs/methodology.md](docs/methodology.md).

## Tests

Run from the repository root with [uv](https://docs.astral.sh/uv/) installed.

```sh
sh scripts/ci.sh fast
```

MIT license.

Developed with AI coding assistants under the author's direction.
