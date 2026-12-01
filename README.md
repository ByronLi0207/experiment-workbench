# Experiment Workbench

A command-line toolkit for planning binary A/B tests and turning experiment exports into decision reports for growth teams.

![False-positive rates for planned exact paired testing, repeated exact paired testing, and anytime-valid e-testing in two null scenarios.](docs/figures/false-positive-rates.png)

At a nominal 5% threshold, checking the exact paired test 20 times flagged
**19.40%** of the Hillstrom control-outcome replays. The single final paired test
flagged **4.30%**, and the anytime-valid e-test flagged **0.73%**. The replay uses
observed no-email outcomes with new randomized assignments in artificial pairs.
In a separate simulation with a **2-point lift**, the planned paired test
detected **51.23%** of runs, compared with **12.90%** for the e-test by the same
horizon. The benchmark uses 4,000 replications per scenario and 2,000 pairs per
replication.

**[Executive summary (PDF)](deliverables/executive-summary.pdf)** ·
[Standalone HTML report](deliverables/sample-report.html) ·
[Numeric results](deliverables/sample-results.json) ·
[Analyst runbook](deliverables/runbook.md)

## What it does

| Growth team question | Workbench output |
| --- | --- |
| How much traffic do we need? | Two-sided fixed-horizon power and integer arm sizes for an assumed baseline, detectable lift, and allocation. |
| Did we get the split we expected? | Exact sample ratio mismatch (SRM) screen and optional reconciliation against the full assignment ledger. |
| Did pre-period activity improve precision? | CUPED coefficients learned on a disjoint pilot, with raw and adjusted precision compared on the same evaluation cohort. |
| Can we look repeatedly? | Paired randomization e-test, first threshold crossing, and an anytime-valid p-value under the paired sharp null. |
| Does treatment lift differ across segments? | Segment effects and interaction contrasts against one reference, with Holm adjustment within each family. |
| What should the product team see? | Portable HTML, two-page PDF, and numeric JSON with source provenance and decision status. |

## Install and run

From a checkout of this repository, use Python 3.9 or newer and
[uv](https://docs.astral.sh/uv/). The synthetic examples require no dataset
download. Use a fresh output directory for each report.

```sh
uv run --locked abtest-workbench analyze \
  --input examples/experiment.csv --config examples/experiment.json \
  --assignments examples/experiment-assignments.csv \
  --output output/example-independent

uv run --locked abtest-workbench analyze \
  --input examples/paired.csv --config examples/paired.json \
  --output output/example-paired
```

### Reproduce the historical report and benchmark

```sh
uv run --locked abtest-workbench demo
```

This installs the locked environment, fetches and verifies the study data if
needed, and writes `output/demo/index.html`, `executive-summary.pdf`,
`results.json`, and `false-positive-rates.png`. Open the HTML file directly in
a browser. The generated HTML works offline. Use
`--offline --output output/demo-rerun` to reproduce it from a verified source cache
in a fresh directory.

For an installation in an existing virtual environment, use `uv pip install .`
and run `abtest-workbench --help`.

### Plan or analyze your own experiment

```sh
uv run --locked abtest-workbench plan --baseline 0.10 --lift 0.02 --power 0.80

uv run --locked abtest-workbench analyze \
  --input private/experiment.csv --config private/analysis-plan.json \
  --assignments private/assignments.csv --output private/checkout-report
```

The first command recommends **7,682 users** at 50/50 allocation and two-sided
5% alpha. For the second, start from the [independent-arm plan](examples/experiment.json)
or [randomized-pairs plan](examples/paired.json). The
[CSV contract and decision workflow](deliverables/runbook.md) cover both.
The optional assignment ledger enables a full audit for independent designs.
Keep real exports and reports under the Git-ignored `private/` directory.

## What happened in the historical experiment?

The [2008 MineThatData trial](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html)
randomized 64,000 customers among three arms. The demo compares men's merchandise
email with no email and omits the women's merchandise arm. Across 42,613 retained
customers, the two-week site visit rate was **18.28% vs. 10.62%**,
a lift of **7.66 percentage points** (95% interval **7.00 to 8.32**).
The same-cohort CUPED variance estimate fell **0.39%** using prior-year spending.
Neither purchase-channel interaction versus Web crossed the Holm threshold.

The publisher provides the CSV for public analysis and gives no explicit
redistribution license. The raw CSV is downloaded on demand, verified against
a pinned SHA-256, and kept out of Git. The project code is MIT-licensed.
See [data provenance and caching](data/README.md).

## Limitations

- The workflow is for one binary metric and two arms. Clustered assignments,
  shared outcomes, missing outcomes that vary by arm, and adaptive allocation
  require separate handling.
- The paired e-test assumes one fair, independent within-pair assignment and
  a predeclared reveal order for completed pairs. It tests a sharp no-effect
  null. The observed lift in paired mode is descriptive.
- The Hillstrom source has no chronology. The observed treatment contrast is
  retrospective. Its false-positive replay estimates a separate sharp-null
  exercise with fixed observed control outcomes and artificial pair order.
  The benchmark measures false positives under two specified null scenarios
  and power under a single simulated alternative.
- CUPED consumes a pilot and its gain can be small. Segment estimates are
  exploratory, with pointwise intervals and multiplicity-adjusted tests.
  Revenue and other rollout guardrails need their own measurement plan.

[Statistical methods and references](docs/methodology.md) ·
[Acceptance checklist](deliverables/acceptance-checklist.md) ·
[Contributing](CONTRIBUTING.md)

## Verification and citation

Run `sh scripts/ci.sh demo` to run the core suite and build, then validate the
historical report and generated artifacts. `sh scripts/ci.sh fast` runs the
checks that need no dataset download.
Numerical tests include R and statsmodels references, a published Hillstrom
comparison, and exhaustive enumeration for short sequential paths.

Cite `{{AUTHOR}}` (2026), *Experiment Workbench*, version 0.1.0, using
[CITATION.cff](CITATION.cff). Cite the original MineThatData study when using
its results. The project slug is `{{GITHUB_USER}}/experiment-workbench`.

## Development note

This project was developed with AI coding assistants under the author's direction; the author reviewed the code, tests and documentation.
