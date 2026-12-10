# experiment-workbench

For growth analysts who can export one row per user. Work out how many users an A/B test needs, then check how much the conversion rate or average changed.

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

## Install

```sh
pip install git+https://github.com/ByronLi0207/experiment-workbench
```

Use Python 3.9 or newer with Git and pip. Run the install in your Python environment.

## Analyze a test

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

Treatment's conversion rate was 15.42 percentage points higher than control's in this export.
Open `report/index.html` for the confidence interval, p-value and assignment checks.
The report also includes `executive-summary.pdf` and `results.json`.

## More commands

Use new paths when a command saves a plan, a report or a differences file.

| Task | Command | Runbook |
| --- | --- | --- |
| Size a conversion test and save the plan | `abtest-workbench plan --baseline 0.10 --lift 0.02 --experiment "Checkout layout" --metric "Purchase conversion" --config-output experiment-plan.json` | [Plan a conversion test](docs/runbook.md#plan-a-conversion-test) |
| Change the planning defaults and see the numbers | `abtest-workbench plan --baseline 0.10 --lift 0.02 --power 0.90 --alpha 0.01 --treatment-share 0.40 --details` | [Plan a conversion test](docs/runbook.md#plan-a-conversion-test) |
| Check completed pairs as they arrive | `abtest-workbench analyze --input examples/paired.csv --config examples/paired.json --pair-roster examples/paired-roster.csv --output paired-report` | [Check completed pairs](docs/runbook.md#check-completed-pairs) |
| Keep the results for each pair in a private report | `abtest-workbench analyze --input examples/paired.csv --config examples/paired.json --pair-roster examples/paired-roster.csv --include-pair-trace --output private/paired-trace` | [Keep a private pair trace](docs/runbook.md#keep-a-private-pair-trace) |
| Size a test for an average | `abtest-workbench plan --sd 100 --mde 10` | [Plan and analyze an average](docs/runbook.md#plan-and-analyze-an-average) |
| Estimate the change in an average | `abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue` | [Plan and analyze an average](docs/runbook.md#plan-and-analyze-an-average) |
| Export differences between assignments and outcomes | `abtest-workbench analyze-continuous --input examples/reconciliation-outcomes.csv --metric-column net_revenue --assignments examples/reconciliation-assignments.csv --reconciliation-output reconciliation.csv` | [Export assignment differences](docs/runbook.md#export-assignment-differences) |
| Rebuild the historical report | `abtest-workbench demo` | [Reproduce the sample](docs/runbook.md#reproduce-the-sample) |
| Rebuild the report with a cached download | `uv run --locked abtest-workbench demo --offline --output output/demo-rerun` | [Reproduce the sample](docs/runbook.md#reproduce-the-sample) |

## Input format

- Use one CSV row per randomized unit with a unique `unit_id` and an `arm` of `control` or `treatment`.
- Use `outcome` values `0` or `1` for conversion, or a numeric metric column for an average.
- For CUPED, include a pre-experiment `covariate` and set `pilot_share` in the plan. `segment` is optional.
- For fixed-horizon inference, save the planned outcome count as `planned_total` in the JSON plan.
- CSV headers and arm values ignore case and outer spaces. Quote numbers with thousands separators and fill all required cells.

See the [runbook](docs/runbook.md#analyze-a-new-experiment) for CSV and plan fields.

## Limits

- One metric and two arms per analysis. Clustered assignment and adaptive allocation need other methods.
- The adjusted estimate uses part of the data as a pilot, and its gain can be small.
- Segment results are exploratory.

See the [methodology](docs/methodology.md) for the statistical assumptions and the paired monitoring simulation.

## Tests

Run `sh scripts/ci.sh fast` from the repository root with [uv](https://docs.astral.sh/uv/) installed.

## Data and license

Run the demo to rebuild the report under `output/demo/`. The first run downloads and verifies the 4 MB CSV from the [2008 MineThatData challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html). The publisher provides the file for public analysis and gives no explicit redistribution license. See the [data notes](data/README.md).

MIT license.

Developed with AI coding assistants under the author's direction.
