# Analyst runbook

Follow the README to [install the command](../README.md#install) and [get the example files](../README.md#analyze-a-test). Run these commands from the repository root.
For an example with published data, see the [fundraising case](case-fundraising.md#prepare-the-export). For a randomized job-training program with earnings as the outcome, see the [job-training case](case-job-training.md#prepare-the-export).
For a manufacturing experiment, see the [ceramic grinding case](case-ceramic-grinding.md#prepare-the-export).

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

`--config-output` saves a new file for `analyze --config` with the planned total and its assumptions. Use it for a binary test with a positive target lift. The defaults are 80% power, a 5% two-sided significance level and a 50/50 split. Power is the chance of detecting a change of the size you plan for. `--power`, `--alpha` and `--treatment-share` change those defaults. Use `--details` for the numerical planning summary as JSON.
If the config file already exists, the command exits with code 2.
If expected counts are sparse, the terminal summary warns that the normal approximation is unreliable.

To change the power, significance level and treatment share, run this command.

```sh
abtest-workbench plan --baseline 0.10 --lift 0.02 \
  --power 0.90 --alpha 0.01 --treatment-share 0.40 --details
```

To plan for a conversion increase from 30% to 37.5%, run `abtest-workbench plan --baseline 0.30 --lift 0.075`. It estimates 1,246 users in total.

The revenue loss floor is the lowest change in revenue you will accept per assigned user. Suppose past revenue had a standard deviation of 58 CAD per assigned user and you expect no change. A floor of −1 CAD is 1 CAD below that expectation. Run `abtest-workbench plan --sd 58 --mde 1` for a two-sided estimate of 105,618 users in total. At 10,000 eligible assignments a week, the larger estimate means about 11 weeks of enrollment plus follow-up. Each command targets 80% power for one metric. The chance of meeting both criteria depends on how the two estimates are related.

## Analyze a new experiment

Start with the [example report command](../README.md#analyze-a-test) and the files in `examples/`.

Choose a new directory for `--output` on each run. The HTML report comes with `executive-summary.pdf` and `results.json`.

1. Before launch, record the current rate, the smallest change you want to
   detect in percentage points, the split between control and treatment and the
   significance level (`alpha`). Decide how long to wait for each unit's outcome
   and how you will make the decision. Set a sample size for a test you will
   analyze at the end, or a stopping rule for a test you will check as pairs
   finish. Make any adjustment and segment choices before looking at treatment
   outcomes. For an adjustment, choose a measure taken before assignment and a
   pilot share. The pilot share is the fraction of units used to set the
   adjustment. For segment comparisons, choose the field that defines the
   segments and the segment you will compare the others with.
2. Keep real data and reports in `private/`. Git ignores this directory. For an
   independent test, export the full assignment list before filtering on
   exposure or outcomes. In a separate file, export one outcome row per eligible
   unit that has completed follow-up. Record an event as `1` and a confirmed
   non-event as `0`.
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

For an ad-hoc readout, omit `--config`. The report says “No pre-registered plan” and labels the two-sided 0.05-alpha estimates as exploratory. Use a pre-registered plan for a fixed-horizon decision and allocation check.

Both analysis commands take `--unit-column`, `--arm-column`, `--outcome-column`, and `--control-label` for the outcome export. Without a column flag, exact default headers take priority over aliases such as `User ID`, `Variant`, and, for binary outcomes, `Converted`. If several aliases match, use the column flag to choose one. With two arms, the other label is treatment.

This platform export has `user_id,variant,converted,revenue`, with `Control` and `Variant A` as its arm labels.

```sh
abtest-workbench analyze --input private/platform-export.csv \
  --unit-column user_id --arm-column variant --outcome-column converted \
  --control-label Control --output private/platform-conversion
```

```text
Full assignment cohort unverified. No pre-registered plan: +1.50 pp observed lift
Exploratory estimates use alpha 0.05. Supply a pre-registered plan for a fixed-horizon decision.
CSV columns used: unit_id='user_id', arm='variant', outcome='converted'.
Open private/platform-conversion/index.html to review the result and assignment checks.
```

For an independent test, `--assignments` takes the original list of all assigned
units. Give each unit's ID (`unit_id`) and group (`arm`) in the CSV. The report
calls this list the assignment ledger.

For a binary `analyze` run, use `--assignment-unit-column` and `--assignment-arm-column` to select existing ledger headers, independently of the outcome headers. If the ledger uses custom arm codes, supply both `--assignment-control-label` and `--assignment-treatment-label` using the source spellings.

The [library-card example](../examples/library-card.py) uses two exports with different headers and arm codes but the same session IDs.

```sh
python3 examples/library-card.py
abtest-workbench plan --baseline .30 --lift .25 --experiment 'Online library card form' \
  --metric 'Card issued within seven days' --config-output private/library-card/plan.json
abtest-workbench analyze --input private/library-card/outcomes.csv \
  --config private/library-card/plan.json --unit-column 'Application Session' \
  --arm-column 'Form Variant' --outcome-column 'Card Issued' --control-label 'Current form' \
  --assignments private/library-card/assignments.csv --assignment-unit-column 'Experiment Session' \
  --assignment-arm-column 'Allocation Bucket' --assignment-control-label A --assignment-treatment-label B \
  --reconciliation-output private/library-card/differences.csv --output private/library-card/report
```

```text
Evidence of a higher rate: +29.02 pp observed lift
CSV columns used: unit_id='Application Session', arm='Form Variant', outcome='Card Issued'.
Open private/library-card/report/index.html to review the result and assignment checks.
No assignment differences found. No reconciliation CSV was written.
```

The report checks the group counts against the planned split. It flags a sample
ratio mismatch (SRM) when a gap that large would be unusual by chance. It also
looks for assigned IDs with missing outcomes, IDs that appear only in the
outcome file and IDs with different groups in the two files. If a check flags a
problem, the report holds the decision and asks you to check the data. Even if
the outcome file has only one group, the report still shows group counts and
the split check. Without the assignment list, the split check uses the outcome
file and the report marks the full list as unverified.

| CSV header | Required when | Meaning |
| --- | --- | --- |
| `unit_id` | Always | Stable, unique, opaque identifier for the randomized unit. |
| `arm` | Always | `control` or a label chosen with `--control-label`, and at most one treatment label. |
| `outcome` | Always | `0`/`1`, `FALSE`/`TRUE`, `no`/`yes`, `fail`/`pass`, or `0%`/`100%`. |
| `covariate` | Independent plan with `pilot_share` | Finite numeric value measured before assignment. Prohibited for pairs. |
| `segment` | Independent segment analysis | One pre-assignment category per participant. Prohibited for pairs. |
| `pair_order` | `randomized_pairs` design | Pair number set before looking at outcomes. Each pair has one row per arm, and completed pairs start at 1 with no gaps. |

Save the export as a comma-delimited UTF-8 CSV, with or without a byte order
mark. CSV headers and arm values ignore case and outer spaces. Use a decimal
point and quote values with thousands separators, such as `"1,250.00"`.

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

Run `abtest-workbench analyze --help` to list the options. Supply `--config` and `--assignments` for a fixed-horizon review with a revenue guardrail.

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

### Run several experiments from one snapshot

Use two shared warehouse exports and a batch file for a recurring rollout meeting. This synthetic checkout example has 452 assignment rows and 440 outcome rows for December 7, 2026, plus four outcome rows from the day before. The shoppers and activity are invented. The exports keep the original shopper and experiment keys, including shoppers who appear in both experiments. Download the [assignments](../examples/weekly-checkout/assignments.csv), [outcomes](../examples/weekly-checkout/outcomes.csv) and [batch file](../examples/weekly-checkout/weekly.json).

```sh
abtest-workbench weekly-batch --assignments examples/weekly-checkout/assignments.csv \
  --outcomes examples/weekly-checkout/outcomes.csv --batch examples/weekly-checkout/weekly.json \
  --output output/weekly-checkout
```

```text
Decisions reported: Hold rollout (1), Rollout criteria met (1).
Weekly report ready: 4 metrics from 2 reports.
Reports saved to output/weekly-checkout (weekly.csv and weekly.md).
```

Open `weekly.csv` in Excel and use `weekly.md` for the meeting. The Markdown lists each assignment window and links to the full report. Keep the `experiments/` folder next to it so the links work. The wallet experiment had 120 mature shoppers per arm and gained 15.00 percentage points in paid conversion. It held because the 95% interval for the net revenue change was −27.03 to 34.68 CAD per assigned user. The delivery estimate experiment had 100 mature shoppers per arm. It gained 22.00 percentage points in conversion and cleared the revenue floor with a 95% interval of 19.10 to 52.66 CAD per assigned user. Both plans use a floor of −1.00 CAD per assigned user.

For your own run, put the exports and plans in `private/` and choose a new output directory there. Set `snapshot_date` once in the batch file. Add the source experiment ID, inclusive assignment window, follow-up days, column and variant maps, and independent analysis plan path for each experiment. Plan paths are relative to the batch file. Use the source headers in each column map. Map the experiment column in both exports. If you select a market, map its column in both exports too. Map `orders` to a nonnegative event count per assigned unit. Any positive count is a conversion. A conversion-only batch entry can omit both `gross_sales` and `refunds`. Set confidence in the plan. For a revenue guardrail, map both amounts and set the currency and loss floor in the plan. The batch uses the plan's revenue column for gross sales less refunds. Enter zero for confirmed zero activity. For an unknown outcome, keep the assignment and omit the outcome row until it is resolved.

Export both files in the same business timezone. Save CSV as UTF-8, with or without a byte order mark. Headers ignore case and outer spaces. Use ISO dates (`YYYY-MM-DD`) or ISO timestamps. Slash dates with the year last use U.S. order by default. See [day-first exports](#read-day-first-subscription-exports) for `DD/MM/YYYY`. Quote amounts with thousands separators, such as `"1,250.00"`. The example includes six assignments per experiment past its window and too recent for seven days of follow-up.

### Read day-first subscription exports

Add `"date_format": "day-first"` to each `assignments` or `outcomes` map whose date column contains `DD/MM/YYYY`. ISO dates and timestamps still work in those columns, and the dates you declare in the batch or template can stay in ISO format.

```sh
python3 examples/weekly-subscriptions.py
abtest-workbench weekly-batch --assignments private/subscriptions/assignments.csv \
  --outcomes private/subscriptions/outcomes.csv --batch private/subscriptions/weekly.json \
  --output output/weekly-subscriptions
```

```text
Decisions reported: Rollout criteria met (1).
Weekly report ready: 2 metrics from 1 report.
Reports saved to output/weekly-subscriptions (weekly.csv and weekly.md).
```

The synthetic paywall test reached 20.00% and 33.33% paid starts, a change of +13.33 percentage points, and gained £1.70 net revenue per assigned visitor.

### Report weekly training completions

The [synthetic training example](../examples/weekly-training.py) maps `orders` to `Course Completions 7d` with no finance columns. Each count covers the first seven days after assignment, and the plan labels the reported rate as `7-day training completion`.

```sh
python3 examples/weekly-training.py
abtest-workbench weekly-batch --assignments private/training/assignments.csv \
  --outcomes private/training/completions.csv --batch private/training/weekly.json \
  --output output/training-weekly --reconciliation-output private/training/missing-enrollments.csv
```

```text
Decisions reported: Evidence of a higher rate (1), Hold for incomplete outcomes (1).
Weekly report ready: 2 metrics from 2 reports.
Found 3 assignment differences.
Reports saved to output/training-weekly (weekly.csv and weekly.md).
Reconciliation differences saved to private/training/missing-enrollments.csv.
```

The subject-line trial went from 37.50% to 66.67%, a change of +29.17 percentage points (95% interval 9.18 to 46.10). The timing trial stays on hold with 3 of 96 mature outcomes missing. Use the private CSV to look up those enrollments.

### Read pipe-delimited warehouse exports

Set `"delimiter": "|"` in either column map for `weekly-batch` or `prepare-exports` when that file uses pipes. A map without the setting keeps comma-separated input. Include a header row and double-quote values containing the delimiter.

```sh
python3 examples/weekly-fare-notice.py
abtest-workbench weekly-batch --assignments private/fare-notice/assignments.txt \
  --outcomes private/fare-notice/activations.csv --batch private/fare-notice/weekly.json \
  --output output/weekly-fare-notice --reconciliation-output private/fare-notice/differences.csv
```

```text
Decisions reported: Evidence of a higher rate (1).
Weekly report ready: 1 metric from 1 report.
No assignment differences found. No reconciliation CSV was written.
Reports saved to output/weekly-fare-notice (weekly.csv and weekly.md).
```

The synthetic fare-cap notice trial joins a quoted pipe-delimited assignment export to a comma-separated activation snapshot. Seven-day activation was 28% and 51%, a change of +23.00 percentage points (95% interval 9.47 to 35.39).

### Export a batch repair list

Add `--reconciliation-output` to the same weekly batch command. This synthetic checkout example uses [236 assignments](../examples/weekly-checkout-repair/assignments.csv), [216 outcomes](../examples/weekly-checkout-repair/outcomes.csv) and a [batch file](../examples/weekly-checkout-repair/batch.json) for address autofill and delivery estimates. The window is November 28 to December 4, 2026, with a December 11 snapshot in Pacific time and seven days of follow-up. Both plans use 95% intervals and a revenue floor of −1 CAD per assigned user. Sixteen recent assignments fall outside the mature window.

```sh
abtest-workbench weekly-batch --assignments examples/weekly-checkout-repair/assignments.csv \
  --outcomes examples/weekly-checkout-repair/outcomes.csv --batch examples/weekly-checkout-repair/batch.json \
  --output output/weekly-checkout-repair --reconciliation-output output/checkout-differences.csv
```

```text
Decisions reported: Rollout criteria met (1), Hold for incomplete outcomes (1).
Weekly report ready: 4 metrics from 2 reports.
Found 4 assignment differences.
Reports saved to output/weekly-checkout-repair (weekly.csv and weekly.md).
Reconciliation differences saved to output/checkout-differences.csv.
```

`weekly.md` shows `120/120 mature assignments matched by ID, 0 missing outcomes.` for address autofill and `96/100 mature assignments matched by ID, 4 missing outcomes.` for delivery estimates. An ID with the wrong arm still counts as a match by ID. The repair list includes missing mature outcomes, unexpected outcomes at the snapshot and arm mismatches.

```csv
experiment_id,unit_id,issue,assigned_arm
ca-delivery-eta,cust_00019,missing_outcome,control
ca-delivery-eta,cust_00042,missing_outcome,control
ca-delivery-eta,cust_00063,missing_outcome,treatment
ca-delivery-eta,cust_00091,missing_outcome,treatment
```

Use both keys to look up each row. These shoppers also have outcomes in the address experiment. Arm columns use the batch's `control` and `treatment` mappings. An arm column is omitted when it has no values, as with `observed_arm` here. The CSV uses UTF-8 with a byte order mark. In Excel, import the key columns as text to retain leading zeros. Choose a new file path and keep the CSV with the private exports. A clean batch writes only the usual reports.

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

The template freezes November 16–22, 2026, inclusive, with a November 30 snapshot and seven calendar days of follow-up. Export both files in the same business timezone (PT here). The command uses the local date as written. Use ISO dates, ISO timestamps, or [configure day-first dates](#read-day-first-subscription-exports) in the template's column maps. CSV headers and variant labels ignore case and outer spaces. Save the files as UTF-8, use a decimal point and quote values with commas such as `"1,250.00"`.

The command counts immature and out-of-window assignments within the selected experiment and market. Those counts can overlap. In this example the same 240 shoppers joined November 25–27, after the window and too recently for the snapshot. `ledger.csv` contains every mature assignment within the window. `metrics.csv` keeps the customer key as `unit_id`, maps a positive paid-order count to `outcome=1` and subtracts refunds from gross sales. Enter zero for confirmed zero activity. For an unknown outcome, keep the assignment and omit the outcome row.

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

Add one `--report` per experiment snapshot. Give the original experiment ID,
the snapshot date and the path to its saved `results.json`. Use reports from
independent tests. In `results.json`, check that `design` is `independent` and
`schema_version` is `2` or `3`. Include each experiment and date combination once.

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

The CSV uses UTF-8 with a BOM and has one row per metric. Columns keep the same order. `Batch note` appears when at least one source report supplies a batch note or comes from `weekly-batch`. Rates are in percent. Rate changes, bounds and floors are in percentage points. Revenue uses the plan's currency per assigned user. `Unavailable` marks a value missing from the source report. `Not used` marks the lower-bound rule for a plain conversion report. In a workbook query, replace those labels with null before converting their columns to numbers. Import `Experiment ID` as text to retain leading zeros.

For a compact handoff, choose `--format markdown --output output/weekly-report.md` in the same command. Each run writes one format. When a source supplies a batch note, the Markdown lists the notes and links to each HTML report or its saved results JSON. The example's Markdown table reads as follows. Rates use percent and rate changes use percentage points. Revenue uses CAD per assigned user. All intervals use 95% confidence.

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

The pair roster lists both units in every planned pair with `unit_id`, `arm`
and `pair_order`. Keep outcomes in a separate file. Include both outcomes for
each pair, starting with the first pair and stopping before the first unfinished
pair. Match the IDs, groups and pair numbers in the roster. If the roster is
missing or the files disagree, the report holds the decision. The tool records a
fingerprint of the supplied roster in `results.json`. Record when you fixed the
roster, how you randomized each pair and how you revealed the outcomes.

Use `--pair-order-column` for the outcome export's sequence header and the
`--pair-roster-*-column` options for the roster's own header names. Each option
selects its named header, and the roster still uses `control` and `treatment`
for arm values.

The synthetic energy program example checks 24 completed pairs against a
32-pair dispatch roster. Run it from the clone root for an internal weekly review.

```sh
python3 examples/paired-energy.py private/paired-energy
abtest-workbench analyze --input private/paired-energy/activations.csv \
  --config private/paired-energy/plan.json --unit-column 'Premise key' \
  --arm-column 'Guide delivered' --outcome-column 'Schedule active within 7 days' \
  --control-label 'Standard guide' --pair-order-column 'Monitoring sequence' \
  --pair-roster private/paired-energy/dispatch.csv --pair-roster-unit-column 'Premise ID' \
  --pair-roster-arm-column 'Guide allocation' --pair-roster-order-column 'Planned sequence' \
  --include-pair-trace --output private/paired-energy/report \
  --reconciliation-output private/paired-energy/differences.csv
```

```text
Sequential threshold pending: +25.00 pp observed lift
CSV columns used: unit_id='Premise key', arm='Guide delivered', outcome='Schedule active within 7 days', pair_order='Monitoring sequence'.
Open private/paired-energy/report/index.html to review the result and assignment checks.
No assignment differences found. No reconciliation CSV was written.
```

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

Run `abtest-workbench analyze-continuous --help` to list the options, including `--outcome-column` (also `--metric-column`) and `--number-format`.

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
CSV columns used: unit_id='unit_id', arm='arm', outcome='net_revenue'.
```

The arm means and the treatment-minus-control difference use the original metric units. The CSV needs `unit_id`, `arm`, and a numeric metric column. The default metric column is `outcome`. Welch inference requires at least two units per arm and variation in at least one arm. Use `--details` for the full result as JSON.

By default, commas group thousands and a point marks decimals, as in the quoted CSV values `"1,250"` and `"1,250.5"`. Use `--number-format decimal-comma` for exports with values like `"1.250,00"`.

The same option reads quoted values with a no-break space (U+00A0) or narrow no-break space (U+202F) between thousands groups, as in `"1 250,50"`. Use a single grouping character per value.

```sh
abtest-workbench analyze-continuous --input examples/sealing-cycle.csv \
  --unit-column 'Run ID' --arm-column Recipe --metric-column 'Seal cycle (ms)' \
  --control-label Standard --number-format decimal-comma
```

```text
Estimated average difference in seal cycle (ms): -65.02 (treatment minus control).
Mean was 1257 in control and 1192 in treatment.
95% confidence interval: -84.47 to -45.57.
Analyzed 12 control and 12 treatment rows. Use --details for JSON.
CSV columns used: unit_id='Run ID', arm='Recipe', outcome='Seal cycle (ms)'.
```

Use `--number-format duration-hms` for elapsed times such as `00:01:14`, with two digits per field and minutes and seconds from `00` through `59`. The report expresses means, differences and intervals in seconds.

```sh
abtest-workbench analyze-continuous --input examples/contact-center-queue.csv \
  --unit-column 'SESSION ID' --arm-column 'IVR FLOW' --metric-column 'QUEUE TIME' \
  --control-label 'Standard routing' --number-format duration-hms
```

```text
Estimated average difference in queue time (seconds): -27.75 (treatment minus control).
Mean was 80.83 in control and 53.08 in treatment.
95% confidence interval: -52.71 to -2.792.
Analyzed 12 control and 12 treatment rows. Use --details for JSON.
CSV columns used: unit_id='SESSION ID', arm='IVR FLOW', outcome='QUEUE TIME'.
```

Select `revenue` from the same platform export to read dollar values directly, including `$12.50`, `"$1,234.00"`, and accounting negatives such as `"($1,234.00)"`. Percentages in a numeric outcome are read as fractions (`12.5%` becomes `0.125`).

```sh
abtest-workbench analyze-continuous --input private/platform-export.csv \
  --unit-column user_id --arm-column variant --outcome-column revenue --control-label Control
```

```text
Estimated average difference in revenue: +610.8 (treatment minus control).
Mean was 6.25 in control and 617 in treatment.
95% confidence interval: 583.7 to 637.8.
Analyzed 2,000 control and 2,000 treatment rows. Use --details for JSON.
CSV columns used: unit_id='user_id', arm='variant', outcome='revenue'.
```

## Export assignment differences

Run from the cloned repository root. This synthetic checkout export has a missing outcome, a wrong arm, and an ID outside the assignment ledger.

```sh
abtest-workbench analyze-continuous --input examples/reconciliation-outcomes.csv \
  --metric-column net_revenue --assignments examples/reconciliation-assignments.csv \
  --reconciliation-output reconciliation.csv
```

```text
Hold for assignment reconciliation. Resolve outcome records with unexpected unit IDs or inconsistent arms before estimating effects.
CSV columns used: unit_id='unit_id', arm='arm', outcome='net_revenue'.
Reconciliation differences saved to reconciliation.csv.
```

The ledger needs `unit_id,arm`. Use `--treatment-share` for a planned split other than 50/50. With the ledger, continuous analysis holds for any missing or mismatched outcome or a flagged allocation check. `--details` includes the allocation test and the fraction of IDs with an outcome for each assigned arm.

The private CSV has `unit_id,issue,assigned_arm,observed_arm`, one row per affected ID. Multiple issues or arms use `|` as a separator. Always choose a new file path. When the assignments match, the command reports that no CSV was written. With `analyze-continuous --details`, this notice goes to standard error.

Binary `analyze` also accepts `--reconciliation-output` with `--assignments` or `--pair-roster`. The paired check covers the completed pairs from the start of the roster and flags differences in pair numbers. Duplicate IDs still return code 2 after writing the differences.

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

- Start with the decision and the split between groups. If the split check flags
  a problem, check how the system assigned units, who was eligible, which
  outcomes are missing and what the system logged. Compare the assignments
  recorded at exposure with the assignments in your analysis before using the
  results. When a data check puts the analysis on hold, the report leaves out
  tests and confidence intervals. Any lift it can show describes the exported
  outcomes.
- Read rate differences in percentage points. Use the estimate from all units
  for the main decision. CUPED uses a measure taken before assignment to try to
  improve precision. Compare the precision of the adjusted and unadjusted
  estimates on the same units outside the pilot. The report leaves out CUPED
  tests and intervals if either group outside the pilot has too few events or
  non-events.
- Treat segment results as exploratory. To discuss whether lift varies, compare
  each segment's lift with the lift in your chosen reference segment. Review
  each p-value adjusted for multiple comparisons alongside the interval for that
  estimate. The shareable report hides segments with too few events or
  non-events in either group. Before sharing, check that the labels follow your
  data policy and that readers cannot work out a hidden segment's results from
  the visible rows and totals.
- Use the outcome and interval within the agreed decision criteria. Cost,
  guardrail metrics and rollout approval come from the experiment owner.
- Archive the analysis plan, input snapshot or digest, software version,
  report bundle and any allocation investigation.

## Maintenance and troubleshooting

If the demo download fails temporarily, run the same command again. If your
results differ from the sample, compare the input file, plan and software version.
