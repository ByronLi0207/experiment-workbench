# experiment-workbench

For growth analysts who can export one row per user. Work out how many users an A/B test needs, then check how much the conversion rate or average changed.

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

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

Preview from the historical email experiment. On the [HTML sample's file page](sample/sample-report.html), choose **Download raw file** and open it in a browser. You can also open the [PDF summary](sample/executive-summary.pdf).

## More commands

Use new paths when a command saves a plan, a report or a differences file.

| Task | Command | Runbook |
| --- | --- | --- |
| Size a conversion test and save the plan | `abtest-workbench plan --baseline 0.10 --lift 0.02 --experiment "Checkout layout" --metric "Purchase conversion" --config-output experiment-plan.json` | [Plan a conversion test](docs/runbook.md#plan-a-conversion-test) |
| Review conversion and a revenue guardrail | `abtest-workbench analyze --input examples/checkout-metrics-7d.csv --config examples/checkout-plan.json --assignments examples/checkout-assignments.csv --output output/checkout-report` | [Review conversion and revenue together](docs/runbook.md#review-conversion-and-revenue-together) |
| Review a Canadian checkout batch | `abtest-workbench analyze --input examples/canada-checkout-metrics-7d.csv --config examples/canada-checkout-plan.json --assignments examples/canada-checkout-assignments.csv --output canada-checkout-report` | [Review a Canadian checkout batch](docs/runbook.md#review-a-canadian-checkout-batch) |
| Check completed pairs as they arrive | `abtest-workbench analyze --input examples/paired.csv --config examples/paired.json --pair-roster examples/paired-roster.csv --output paired-report` | [Check completed pairs](docs/runbook.md#check-completed-pairs) |
| Estimate the change in an average | `abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue` | [Plan and analyze an average](docs/runbook.md#plan-and-analyze-an-average) |
| Export differences between assignments and outcomes | `abtest-workbench analyze-continuous --input examples/reconciliation-outcomes.csv --metric-column net_revenue --assignments examples/reconciliation-assignments.csv --reconciliation-output reconciliation.csv` | [Export assignment differences](docs/runbook.md#export-assignment-differences) |

See the [runbook](docs/runbook.md) for more planning options, private pair traces and [how to rebuild the historical sample](docs/runbook.md#reproduce-the-sample).

See a real direct-mail A/B test in the [fundraising case](docs/case-fundraising.md).

## Input format

- Use one CSV row per randomized unit with a unique `unit_id` and an `arm` of `control` or `treatment`.
- Use `outcome` values `0` or `1` for conversion, or a numeric metric column for an average.
- For CUPED, include a pre-experiment `covariate` and set `pilot_share` in the plan. `segment` is optional.
- For fixed-horizon inference, save the planned outcome count as `planned_total` in the JSON plan.
- CSV headers and arm values ignore case and outer spaces. Quote numbers containing commas and fill all required cells.
- For continuous metrics, use a decimal point or [choose the number format](docs/runbook.md#plan-and-analyze-an-average).

See the [runbook](docs/runbook.md#analyze-a-new-experiment) for CSV and plan fields.

## Limits

- Two arms and one primary metric. Fixed-horizon conversion reports can include a revenue guardrail. Clustered assignment and adaptive allocation need other methods.
- The adjusted estimate uses part of the data as a pilot, and its gain can be small.
- Segment results are exploratory.

See the [methodology](docs/methodology.md) for the statistical assumptions and the paired monitoring simulation.

## Tests

Run `sh scripts/ci.sh fast` from the repository root with [uv](https://docs.astral.sh/uv/) installed.

## Data and license

Run the demo to rebuild the report under `output/demo/`. The first run downloads and verifies the 4 MB CSV from the [2008 MineThatData challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html). The publisher provides the file for public analysis and gives no explicit redistribution license. See the [data notes](data/README.md).

MIT license.

Developed with AI coding assistants under the author's direction.
