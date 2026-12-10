# experiment-workbench

For growth analysts who can export one row per user. Work out how many users an A/B test needs, then check how much the conversion rate or average changed.

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

## Install

```sh
pip install git+https://github.com/ByronLi0207/experiment-workbench
```

Use Python 3.9 or newer with Git and pip. Run the install in your Python environment.

## Plan a test

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02 \
  --experiment "Checkout layout" --metric "Purchase conversion" \
  --config-output experiment-plan.json
```

```text
Plan for 7,682 units (3,841 control, 3,841 treatment).
Use experiment-plan.json with analyze --config.
```

`--config-output` saves a new file for `analyze --config` with the planned total and its assumptions. Use it for a binary test with a positive target lift. The defaults are 80% power, a 5% two-sided level and a 50/50 split. `--power`, `--alpha` and `--treatment-share` change them. Use `--details` for the numerical planning summary as JSON.
If the config file already exists, the command exits with code 2.

## Analyze a test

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
Open report/index.html to review the result and assignment checks.
```

Choose a new directory for `--output` on each run. The report also includes `executive-summary.pdf` and `results.json`. `--assignments` is the optional list of randomized units. The report compares it with the outcome export to check for missing units and mismatched assignments.

For paired monitoring, supply the predeclared roster and the completed pairs.

```sh
abtest-workbench analyze --input examples/paired.csv \
  --config examples/paired.json --pair-roster examples/paired-roster.csv \
  --output paired-report
```

```text
Sequential threshold crossed: +20.62 pp observed lift
Open paired-report/index.html to review the result and assignment checks.
```

See the [runbook](docs/runbook.md) for CSV and plan fields.

CSV headers and arm values ignore case and outer spaces. Quote amounts with thousands separators, such as `"1,250.00"`. Fill each required cell with the value from your export.

## Analyze a continuous metric

Use one row per randomized unit at the planned end of an independent two-arm test. Include zero revenue for users who spent nothing. Supply `--assignments` to check the arm split and outcome coverage before computing the Welch interval.

Plan with a common within-arm standard deviation and a minimum detectable difference in the metric's units.

```sh
abtest-workbench plan --sd 100 --mde 10
abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue
```

```text
Plan for 3,142 units (1,571 control, 1,571 treatment).
Use --details for JSON.
Estimated average difference in net_revenue: +50 (treatment minus control).
95% confidence interval: -337.6 to 437.6.
Analyzed 8 control and 10 treatment rows. Use --details for JSON.
```

The effect is treatment minus control in the original units. The CSV needs `unit_id`, `arm`, and a numeric metric column. The default metric column is `outcome`. Welch inference requires at least two units per arm and variation in at least one arm. Use `--details` for the full result as JSON.

## Export assignment differences

Run from the cloned repository root. This synthetic checkout export has a missing outcome, a wrong arm, and an ID outside the assignment ledger.

```sh
abtest-workbench analyze-continuous --input examples/reconciliation-outcomes.csv \
  --metric-column net_revenue --assignments examples/reconciliation-assignments.csv \
  --reconciliation-output reconciliation.csv
```

```text
Hold for assignment reconciliation. Resolve outcome records with unexpected unit IDs or inconsistent arms before estimating effects.
Reconciliation differences saved to reconciliation.csv.
```

The ledger needs `unit_id,arm`. Use `--treatment-share` for a planned split other than 50/50. With the ledger, continuous analysis holds for any missing or mismatched outcome or a flagged allocation check. `--details` includes the allocation test and the fraction of IDs with an outcome for each assigned arm.

The private CSV has `unit_id,issue,assigned_arm,observed_arm`, one row per affected ID. Multiple issues or arms use `|` as a separator. The command writes only when it finds unit differences and requires a new file path.

Binary `analyze` also accepts `--reconciliation-output` with `--assignments` or `--pair-roster`. The paired check covers the observed prefix and includes order differences. Duplicate IDs still return code 2 after writing the differences.

## A full example

On the [HTML sample's GitHub file page](sample/sample-report.html), choose **Download raw file** and open the downloaded HTML in a browser. You can also open the [PDF summary](sample/executive-summary.pdf).

Run the demo to rebuild the report under `output/demo/`. The first run downloads and verifies the 4 MB CSV from the [2008 MineThatData challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html). The publisher provides the file for public analysis and gives no explicit redistribution license. See the [data notes](data/README.md).

```sh
abtest-workbench demo
```

```text
Retrospective evidence: +7.66 pp observed lift
Open output/demo/index.html to review the result and assignment checks.
```

## Limits

- One metric and two arms per analysis. Clustered assignment and adaptive allocation need other methods.
- The adjusted estimate uses part of the data as a pilot, and its gain can be small.
- Segment results are exploratory.

See the [methodology](docs/methodology.md) for the statistical assumptions and the paired monitoring simulation.

## Tests

Run from the repository root with [uv](https://docs.astral.sh/uv/) installed.

```sh
sh scripts/ci.sh fast
```

MIT license.

Developed with AI coding assistants under the author's direction.
