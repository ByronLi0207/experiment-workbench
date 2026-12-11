# experiment-workbench

For growth analysts who can export one row per user. Work out how many users an A/B test needs, then check how much the conversion rate or average changed.

## Install

On macOS or Linux, create and activate a virtual environment so the install uses its copy of pip.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install git+https://github.com/ByronLi0207/experiment-workbench
```

Use Python 3.9 or newer with Git and pip.

If you have [uv](https://docs.astral.sh/uv/), you can run the command without a separate install. uv picks a suitable Python.

```sh
uvx --from git+https://github.com/ByronLi0207/experiment-workbench abtest-workbench --help
```

## Analyze a test

Clone the repository and run the example from its root.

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

![Top of a report: the observed lift, its 95% interval and p-value, the allocation check, the adjusted estimate and the segment table.](docs/figures/sample-report-preview.png)

Preview from the historical email experiment. On the [HTML sample's file page](sample/sample-report.html), choose **Download raw file** and open it in a browser. You can also open the [PDF summary](sample/executive-summary.pdf).

## More commands

After installing with pip, run these commands from the clone root.

| Task | Command |
| --- | --- |
| [Size a conversion test](docs/runbook.md#plan-a-conversion-test) | `abtest-workbench plan --baseline 0.10 --lift 0.02 --config-output plan.json` |
| [Check a revenue guardrail](docs/runbook.md#review-conversion-and-revenue-together) | `abtest-workbench analyze --input examples/checkout-metrics-7d.csv --config examples/checkout-plan.json --assignments examples/checkout-assignments.csv --output output/checkout-guardrail-report` |
| [Estimate a change in an average](docs/runbook.md#plan-and-analyze-an-average) | `abtest-workbench analyze-continuous --input examples/revenue-per-user.csv --metric-column net_revenue` |
| [Run a real fundraising case](docs/case-fundraising.md#prepare-the-export) | Download the public CSV (10 MB), keep three columns with `awk`, then run `analyze-continuous` (steps in the case page) |

The [usage guide](docs/runbook.md) has full commands and example output.
For handoff, [export assignment differences](docs/runbook.md#export-assignment-differences) with the original unit IDs, [build a weekly report](docs/runbook.md#build-a-weekly-report), [run several experiments from one snapshot](docs/runbook.md#run-several-experiments-from-one-snapshot), or [export a batch repair list](docs/runbook.md#export-a-batch-repair-list).

## Input format

See the [CSV and plan fields](docs/runbook.md#analyze-a-new-experiment) and [number formats](docs/runbook.md#plan-and-analyze-an-average).

## Limits

Use two arms and one primary metric. See the [methodology](docs/methodology.md) for assumptions and limits.

## Tests

Run `sh scripts/ci.sh fast` from the repository root with [uv](https://docs.astral.sh/uv/) installed.

The fast check runs the core tests and both examples from an installed wheel. It skips the historical dataset. Run `sh scripts/ci.sh demo` separately to build the historical report and check the cached data against published counts. The first dependency install requires access to the package registry.

If benchmark rates differ, compare the input checksum, plan, numerical package versions, random seed and number of runs. See the [benchmark methodology](docs/methodology.md#monitoring-benchmark) for the source and numerical references.

## Data and license

Run the demo to rebuild the report under `output/demo/`. The first run downloads and verifies the 4 MB CSV from the [2008 MineThatData challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html). The publisher provides the file for public analysis and gives no explicit redistribution license. See the [data notes](data/README.md).

```sh
abtest-workbench demo
```

MIT license.

Developed with AI coding assistants under the author's direction.
