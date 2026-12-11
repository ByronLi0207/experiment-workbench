# Analyst runbook

Follow the README to [install the command](../README.md#install) and [get the example files](../README.md#analyze-a-test). Run these commands from the repository root.
For an example with published data, see the [fundraising case](case-fundraising.md#prepare-the-export).

## Plan a conversion test

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02 --config-output plan.json
```

```text
Plan for 7,682 units (3,841 control, 3,841 treatment).
Use plan.json with analyze --config.
```

To name the experiment and metric in the saved plan, add these options.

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
If expected counts are sparse, the terminal summary warns that the normal approximation is unreliable.

To change the power, significance level and treatment share, run this command.

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02 \
  --power 0.90 --alpha 0.01 --treatment-share 0.40 --details
```

For a conversion lift from 30% to 37.5%, `abtest-workbench plan --baseline 0.30 --lift 0.075` gives 1,246 total units. If revenue has a historical standard deviation of 58 CAD per assigned user and you expect no change, a loss floor of −1 CAD per assigned user leaves a gap of 1 CAD. Use `abtest-workbench plan --sd 58 --mde 1` for a two-sided planning estimate of 105,618 total units. Each command targets 80% power for one metric. The chance of clearing both thresholds also depends on how the estimates are related. At 10,000 eligible assignments a week, the larger estimate means about 11 weeks of enrollment plus follow-up.

## Analyze a new experiment

Start with the [example report command](../README.md#analyze-a-test) and the files in `examples/`.

Choose a new directory for `--output` on each run. The HTML report comes with `executive-summary.pdf` and `results.json`.

1. Before launch, record the baseline rate, detectable absolute lift, arm
   allocation, alpha, outcome maturity window, decision rule and a fixed horizon
   or a paired stopping rule. Choose any precision covariate, pilot fraction,
   segment field and segment reference before inspecting treatment outcomes.
2. Keep real-data inputs and outputs in the Git-ignored `private/` directory.
   For an independent test, export the full randomized-unit assignment ledger
   before filtering on exposure or outcomes. Separately, export one outcome row
   per eligible unit with a mature outcome window. Encode events as `1` and
   true non-events as `0`.
3. [Save an independent plan](#plan-a-conversion-test) with `plan --config-output`, or edit
   [the independent plan](../examples/experiment.json).
   For paired monitoring, start with [the paired plan](../examples/paired.json).
   Record the assigned units, arms and pair order before inspecting outcomes.
   Keep that roster separate from the completed-outcome export.

For a fixed-horizon test, lock the planned cohort using the eligibility rule,
enrollment order and sample size specified before looking at outcomes. Export
assignments for that cohort, then export outcomes for the same units after
their agreed follow-up window. Keep absent outcomes distinct from recorded
non-events. The analysis holds the fixed-horizon decision if the number of
outcomes differs from `planned_total`, including when a later export adds units.

```sh
abtest-workbench analyze \
  --input private/experiment.csv --config private/analysis-plan.json \
  --assignments private/assignments.csv --output private/checkout-report
```

The optional `--assignments` CSV contains `unit_id,arm` for every randomized
unit in the independent test. The audit screens ledger counts for SRM and
reconciles missing outcomes, unexpected IDs and arm mismatches. Incomplete or
inconsistent exports produce an audit-only decision. An export with a single
arm retains its counts and allocation audit. Without a ledger, the allocation
screen covers only the outcome export and the decision summary marks the full
assignment cohort as unverified. Supply the frozen ledger with `--assignments`
to check that the outcome export covers the intended units.

| CSV header | Required when | Meaning |
| --- | --- | --- |
| `unit_id` | Always | Stable, unique, opaque identifier for the randomized unit. |
| `arm` | Always | `control` or `treatment`. |
| `outcome` | Always | Literal `0` or `1`. |
| `covariate` | Independent plan with `pilot_share` | Finite numeric value measured before assignment. Prohibited for pairs. |
| `segment` | Independent segment analysis | One pre-assignment category per participant. Prohibited for pairs. |
| `pair_order` | `randomized_pairs` design | Preassigned integer starting at 1. Each pair has one row per arm and completed pair IDs form a contiguous prefix. |

CSV headers and arm values ignore case and outer spaces. Use a decimal point
and quote values with thousands separators, such as `"1,250.00"`.

Unrecognized columns are ignored. Fields reserved for the other design raise
an error. Fill every outcome and every covariate or segment cell when its
column is present. Duplicate IDs and incomplete pairs raise an error. The
CSV can be unordered because `pair_order` specifies the sequence. Keep the
predeclared pair numbers.

| JSON field | Guidance |
| --- | --- |
| `experiment`, `metric` | Short names that appear in the report. |
| `baseline_rate`, `absolute_lift` | Fractions. For 10% baseline and a two-point lift, enter `0.10` and `0.02`. |
| `treatment_share`, `alpha`, `target_power` | Default to `0.5`, `0.05`, and `0.8`. |
| `srm_alpha` | Allocation audit threshold, default `0.01`. |
| `planned_total` | Independent design only. The predeclared total must match the analyzed outcome count for fixed-horizon inference. |
| `pilot_share` | Optional share of independent-arm units used to estimate the adjustment coefficient. Requires a covariate and adequate rows per arm in both sets. |
| `min_segment_arm`, `segment_reference` | Default minimum is 100 per arm. When omitted, the reference is the first label in lexical order. |
| `design` | `independent` (default) uses independent-arm inference. `randomized_pairs` uses the paired sharp-null e-test and requires 50/50 allocation. |
| `batch_note` | Optional batch description. Use one line of up to 240 characters for assignment dates, follow-up and export date. The HTML, PDF and JSON carry the note. |

## Review conversion and revenue together

Run `abtest-workbench analyze --help` to list the options. The help shows `--input INPUT`, `--config CONFIG` and `--output OUTPUT` as required.

Run one fixed-horizon review with the [synthetic checkout inputs](../examples/checkout-plan.json). Both CSVs contain 278 assigned shoppers.

```sh
abtest-workbench analyze --input examples/checkout-metrics-7d.csv \
  --config examples/checkout-plan.json \
  --assignments examples/checkout-assignments.csv --output output/checkout-guardrail-report
```

```text
Hold rollout. The revenue interval lower bound did not clear the loss floor.
Open output/checkout-guardrail-report/index.html to review the result and assignment checks.
```

All 278 shoppers matched by ID and arm. The allocation check gave p = 0.857 for the planned 50/50 split.

Rates are in percent. Rate differences, intervals and thresholds are in percentage points. Revenue is in USD per assigned user.

| Metric | Control | Treatment | Difference | 95% interval | Lower bound must exceed | Check |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| 7-day purchase conversion | 14.89 | 28.47 | +13.57 | 3.89 to 23.03 | 0.00 | Pass |
| Revenue guardrail | 23.43 | 22.33 | -1.10 | -26.86 to 24.65 | -1.00 | Hold |

Before seeing outcomes, add `"revenue_guardrail": {"metric_column": "net_revenue_7d_usd", "loss_floor": -1.0}` to the independent plan.
For a different currency, set the three-letter `currency` code in `revenue_guardrail`, such as `"currency": "CAD"`. The default is USD. Enter all revenue values and a finite loss floor at or below zero in that currency per assigned user. The Newcombe conversion interval must clear zero and the Welch revenue interval must clear the loss floor. Both are two-sided intervals at the plan's confidence level. The decision waits for a matching ledger, a clear allocation check and the planned outcome count.

Use the original shopper key as `unit_id` in both exports. Set `outcome` to 1 for shoppers who placed an order and 0 for everyone else. Include revenue for every assigned shopper, with zero for shoppers who spent nothing. Filter the cohort before export. The analysis ignores date columns. Use `batch_note` for assignment and follow-up windows.

The two rows appear in `index.html`, `executive-summary.pdf` and `metric-results.csv` in the same folder. Each CSV row includes `Arm value unit`, `Difference unit`, its own `Check` and the `Overall decision`. If the plan includes `batch_note`, both rows include it as `Batch note`. The CSV omits columns with no values. The plan and `results.json` identify the revenue input column as `revenue_guardrail.metric_column`. The JSON also records input digests, unrounded results and interval methods. Use [the private differences export](#export-assignment-differences) when you need the original IDs for reconciliation.

### Review a Canadian checkout batch

This [synthetic address autofill example](../examples/canada-checkout-plan.json) has 96 shoppers assigned November 23–29, 2026, with a seven-day follow-up and a December 7 snapshot. The exports keep the source `customer_id` values as `unit_id`. They map the assigned variant to `arm` and set `outcome` to 1 when `purchase_orders_7d` is positive. The plan uses `net_sales_cad_7d`, sales less refunds, with a loss floor of −1.00 CAD per assigned user.

```sh
abtest-workbench analyze --input examples/canada-checkout-metrics-7d.csv \
  --config examples/canada-checkout-plan.json \
  --assignments examples/canada-checkout-assignments.csv --output canada-checkout-report
```

```text
Rollout criteria met. The primary interval lower bound is above zero and the revenue guardrail passed.
Open canada-checkout-report/index.html to review the result and assignment checks.
```

All 96 shoppers matched, with 48 per arm. The plan uses a 50/50 split and 95% intervals. Revenue is in CAD per assigned user.

| Metric | Control | Treatment | Difference | 95% interval | Lower bound must exceed | Check |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| 7-day purchase conversion | 25.00 | 54.17 | +29.17 | 9.61 to 45.82 | 0.00 | Pass |
| Revenue guardrail | 30.40 | 117.59 | +87.19 | 26.21 to 148.17 | -1.00 | Pass |

To append the two rows to a weekly workbook, open `canada-checkout-report/metric-results.csv`. Use `Experiment` and `Batch note` to identify the snapshot and `Overall decision` to read the rollout decision. The report uses the currency code from the plan and keeps the amounts in the exported currency.

## Build a weekly report

Combine ordinary conversion results and experiments with revenue guardrails in one weekly table. Start with the synthetic warehouse exports below. The example uses invented shoppers and activity.

### Prepare warehouse exports

The [assignment CSV](../examples/warehouse-assigned.csv) has 2,040 shoppers. The [outcome CSV](../examples/warehouse-7d.csv) has 1,800 rows with paid orders, gross sales and refunds over seven days. The amounts are in CAD. The [saved template](../examples/warehouse-template.json) maps the columns and each export's variant labels. It selects the `ca-address-autofill` experiment in the `CA` market.

```sh
abtest-workbench prepare-exports --assignments examples/warehouse-assigned.csv \
  --outcomes examples/warehouse-7d.csv --template examples/warehouse-template.json \
  --output output/warehouse-normalized
```

```text
Included 1,800 mature assignments and matched 1,800 outcome IDs.
Found 240 not yet mature and 240 outside the frozen window.
Exports saved to output/warehouse-normalized/ledger.csv and output/warehouse-normalized/metrics.csv.
```

The template freezes November 16–22, 2026, inclusive, with a November 30 snapshot and seven calendar days of follow-up. Export both files in the same business timezone (PT here). The command uses the local date as written and accepts ISO dates, ISO timestamps and U.S. dates such as `11/30/2026`. CSV headers and variant labels ignore case and outer spaces. Save the files as UTF-8, use a decimal point and quote values with commas such as `"1,250.00"`.

The command counts immature and out-of-window assignments within the selected experiment and market. Those counts can overlap. In this example the same 240 shoppers joined November 25–27, after the window and too recently for the snapshot. `ledger.csv` contains every mature assignment within the window. `metrics.csv` keeps the customer key as `unit_id`, maps a positive paid-order count to `outcome=1` and subtracts refunds from gross sales. Supply explicit zeros for shoppers with no orders or revenue.

Each export needs one row per unit within its scope and snapshot. If the outcome export contains several experiments or markets, add `experiment_id` or `market` to its field map and name the corresponding source headers. Otherwise, export outcomes already scoped to the experiment and market. The command keeps missing mature assignments in the ledger and passes unexpected IDs and arm mismatches through for [assignment reconciliation](#export-assignment-differences). Keep these files with your private data.

Run analysis with the [saved plan](../examples/warehouse-plan.json). The plan specifies 1,800 assignments, a 50/50 split, 95% confidence and a loss floor of −1 CAD per assigned user. Also run the ordinary conversion example to add its result to the weekly table.

```sh
abtest-workbench analyze --input output/warehouse-normalized/metrics.csv \
  --config examples/warehouse-plan.json --assignments output/warehouse-normalized/ledger.csv \
  --output output/weekly-address-report
abtest-workbench analyze --input examples/experiment.csv \
  --config examples/experiment.json --assignments examples/experiment-assignments.csv \
  --output output/weekly-conversion-report
```

```text
Rollout criteria met. The primary interval lower bound is above zero and the revenue guardrail passed.
Open output/weekly-address-report/index.html to review the result and assignment checks.
Evidence of a higher rate: +15.42 pp observed lift
Open output/weekly-conversion-report/index.html to review the result and assignment checks.
```

### Combine the results

Repeat `--report` with the original experiment key, snapshot date and saved `results.json`. Use independent experiment reports with schema version 2 or 3. Each experiment and snapshot combination can appear once.

```sh
abtest-workbench weekly-report \
  --report ca-address-autofill 2026-11-30 output/weekly-address-report/results.json \
  --report checkout-layout 2026-11-30 output/weekly-conversion-report/results.json \
  --output output/weekly-report.csv
```

```text
Weekly report ready: 3 metrics from 2 reports.
Decisions reported: Rollout criteria met (1), Evidence of a higher rate (1).
Weekly report saved to output/weekly-report.csv.
```

The CSV uses UTF-8 with a BOM and has one row per metric. The headers stay the same across weeks, including when a report omits `batch_note`. Rates are in percent. Rate changes, bounds and floors are in percentage points. Revenue uses the plan's currency per assigned user. `Unavailable` marks a value missing from the source report. `Not used` marks the lower-bound rule for a plain conversion report. In a workbook query, replace those labels with null before converting their columns to numbers. Import `Experiment ID` as text to retain leading zeros.

For a compact handoff, choose `--format markdown --output output/weekly-report.md` in the same command. Each run writes one format. The example's Markdown table reads as follows. Rates use percent and rate changes use percentage points. Revenue uses CAD per assigned user. All intervals use 95% confidence.

| Experiment ID | Snapshot date | Metric | Control (units) | Treatment (units) | Change (interval) | Checks | Overall decision |
| --- | --- | --- | ---: | ---: | ---: | --- | --- |
| ca-address-autofill | 2026-11-30 | 7-day purchase conversion | 30.56 (900) | 39.67 (900) | +9.11 (4.70 to 13.47) | Pass (lower bound &gt; 0.00). IDs and arms matched | Rollout criteria met |
| ca-address-autofill | 2026-11-30 | Revenue guardrail | 24.38 (900) | 30.53 (900) | +6.15 (2.24 to 10.06) | Pass (lower bound &gt; -1.00). IDs and arms matched | Rollout criteria met |
| checkout-layout | 2026-11-30 | Seven-day purchase conversion | 16.25 (240) | 31.67 (240) | +15.42 (7.81 to 22.81) | IDs and arms matched | Evidence of a higher rate |

## Check completed pairs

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

To monitor your own experiment, use its plan, outcome export and roster.

```sh
abtest-workbench analyze \
  --input private/paired-outcomes.csv --config private/paired-plan.json \
  --pair-roster private/paired-roster.csv --output private/paired-report
```

The paired roster contains `unit_id,arm,pair_order`, with both units of every
predeclared pair and no outcome. The outcome export must match the roster
prefix by unit, arm and order. Later roster pairs may be pending. A missing
roster or a mismatch yields an audit hold. The software checks the match and
records the roster digest. The experiment owner records when the roster was
frozen and how pairs were randomized and revealed.

Follow the [paired design assumptions](methodology.md#design-and-estimand) and
fix the follow-up rule. The paired report shows the raw difference descriptively
and includes independent-arm power for reference. The default bundle omits
pair-by-pair evidence and suppresses small outcome cells.

### Keep a private pair trace

For authorized internal monitoring, add `--include-pair-trace` and keep the new
bundle under `private/`. The HTML, JSON and monitoring chart in that bundle can
reveal individual outcomes. Successive aggregate snapshots can also disclose
incremental results when a recipient knows the order of the pairs.

Try this with the synthetic example from the repository root.

```sh
abtest-workbench analyze --input examples/paired.csv \
  --config examples/paired.json --pair-roster examples/paired-roster.csv \
  --include-pair-trace --output private/paired-trace
```

## Plan and analyze an average

Run `abtest-workbench analyze-continuous --help` to list the options, including `--metric-column METRIC_COLUMN` and `--number-format`.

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
Mean was 250 in control and 300 in treatment.
95% confidence interval: -337.6 to 437.6.
Analyzed 8 control and 10 treatment rows. Use --details for JSON.
```

The arm means and the treatment-minus-control difference use the original metric units. The CSV needs `unit_id`, `arm`, and a numeric metric column. The default metric column is `outcome`. Welch inference requires at least two units per arm and variation in at least one arm. Use `--details` for the full result as JSON.

By default, commas group thousands and a point marks decimals, as in the quoted CSV values `"1,250"` and `"1,250.5"`. Use `--number-format decimal-comma` for exports with values like `"1.250,00"`.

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

The private CSV has `unit_id,issue,assigned_arm,observed_arm`, one row per affected ID. Multiple issues or arms use `|` as a separator. Always choose a new file path. When the assignments match, the command reports that no CSV was written. With `analyze-continuous --details`, this notice goes to standard error.

Binary `analyze` also accepts `--reconciliation-output` with `--assignments` or `--pair-roster`. The paired check covers the observed prefix and includes order differences. Duplicate IDs still return code 2 after writing the differences.

## Reproduce the sample

The [README](../README.md#analyze-a-test) links to the HTML and PDF samples.
Rebuild the report under `output/demo/` with the installed command. The
[methodology](methodology.md#monitoring-benchmark) describes the replay and simulation.

```sh
abtest-workbench demo
```

```text
Retrospective evidence: +7.66 pp observed lift
Open output/demo/index.html to review the result and assignment checks.
```

To rebuild with the repository's locked dependencies, use Python 3.9 or newer
and [uv](https://docs.astral.sh/uv/). Run from the repository root.

```sh
uv run --locked abtest-workbench demo --output output/demo-locked
```

Both commands download and verify the source CSV if needed. Open `index.html`
for the full report, `executive-summary.pdf` for a short readout, or
`results.json` for unrounded results. To rerun with a verified cache, choose
a new output directory.

```sh
uv run --locked abtest-workbench demo --offline --output output/demo-rerun
```

The [data notes](../data/README.md#access-and-reuse) explain how to supply the
original CSV when the source is unavailable. A checksum error means the copy
differs from the documented version.

## Review and hand off

- Start with the decision and allocation. For flagged SRM, audit assignment,
  eligibility, missingness, and logging. Compare assignments at exposure and
  analysis before trusting effects. The report withholds fixed-sample inference
  on decision holds and labels a calculable lift as descriptive.
- Interpret risk differences in percentage points. Compare the full-cohort
  estimate for the primary decision. Compare raw and adjusted precision on
  the same held-out CUPED cohort. Sparse held-out cohorts have no nominal CUPED
  tests or intervals.
- Treat segment results as exploratory. Discuss subgroup interaction contrasts
  when lift varies by segment. Review the Holm-adjusted p-values and pointwise
  intervals together. Share the
  suppressed report only after checking labels and complementary disclosures
  against your organization's data policy.
- Use the outcome and interval within the agreed decision criteria. Cost,
  guardrail metrics and rollout approval come from the experiment owner.
- Archive the analysis plan, input snapshot or digest, software version,
  report bundle and any allocation investigation.

## Maintenance and troubleshooting

`sh scripts/ci.sh fast` runs the core tests and the installed-wheel examples
without fetching the historical dataset. `sh scripts/ci.sh demo` builds the
historical report and checks the cached data against published counts. It runs
separately from the core checks. An initial dependency install requires access
to the package registry.

Retry a transient source failure using the same command. To investigate
different rates, compare the input hash, configuration, numerical package
versions, seed and number of benchmark replications. Source and numerical
reference details are in [the methodology](methodology.md).
