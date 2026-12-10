# Analyst runbook

## Reproduce the sample

Have Python 3.9 or newer and [uv](https://docs.astral.sh/uv/) available. From the
repository root, run:

```sh
uv run --locked abtest-workbench demo
```

The command resolves locked dependencies, downloads the original Hillstrom CSV
into `.cache/` if needed, verifies its SHA-256 digest, and builds the report
under `output/demo/`. Open `index.html` in a browser, send
`executive-summary.pdf` for a short readout, or inspect `results.json` for
unrounded results. An output directory per experiment keeps report versions
easy to trace.

Every run publishes a complete bundle to a new directory. To rerun with an
existing verified cache, choose a new output path.

```sh
uv run --locked abtest-workbench demo --offline --output output/demo-rerun
```

If the source is unavailable, obtain the original publisher file in accordance
with [the data notes](../data/README.md), place it at `.cache/hillstrom.csv`, and
run offline. A checksum error indicates that the copy differs from the
documented version.

## Analyze a new experiment

1. Before launch, record the baseline rate, detectable absolute lift, arm
   allocation, alpha, outcome maturity window, decision rule and a fixed horizon
   or a paired stopping rule. Choose any precision covariate, pilot fraction,
   segment field and segment reference before inspecting treatment outcomes.
2. Keep real-data inputs and outputs in the Git-ignored `private/` directory.
   For an independent test, export the full randomized-unit assignment ledger
   before filtering on exposure or outcomes. Separately, export one outcome row
   per eligible unit with a mature outcome window. Encode events as `1` and
   true non-events as `0`.
3. Save an independent plan with `plan --config-output` as shown in the
   [README](../README.md#plan-a-test), or edit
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
uv run --locked abtest-workbench analyze \
  --input private/experiment.csv --config private/analysis-plan.json \
  --assignments private/assignments.csv --output private/checkout-report
```

The optional `--assignments` CSV contains `unit_id,arm` for every randomized
unit in the independent test. The audit screens ledger counts for SRM and
reconciles missing outcomes, unexpected IDs and arm mismatches. Incomplete or
inconsistent exports produce an audit-only decision. An export with a single
arm retains its counts and allocation audit. Without a ledger, the allocation
screen covers only the outcome export.

```sh
uv run --locked abtest-workbench analyze \
  --input private/paired-outcomes.csv --config private/paired-plan.json \
  --pair-roster private/paired-roster.csv --output private/paired-report
```

The paired roster contains `unit_id,arm,pair_order`, with both units of every
predeclared pair and no outcome. The outcome export must match the roster
prefix by unit, arm and order. Later roster pairs may be pending. A missing
roster or a mismatch yields an audit hold. The software checks the match and
records the roster digest. The experiment owner records when the roster was
frozen and how pairs were randomized and revealed.

| CSV header | Required when | Meaning |
| --- | --- | --- |
| `unit_id` | Always | Stable, unique, opaque identifier for the randomized unit. |
| `arm` | Always | `control` or `treatment`, with case and outer spaces ignored. |
| `outcome` | Always | Literal `0` or `1`. |
| `covariate` | Independent plan with `pilot_share` | Finite numeric value measured before assignment. Prohibited for pairs. |
| `segment` | Independent segment analysis | One pre-assignment category per participant. Prohibited for pairs. |
| `pair_order` | `randomized_pairs` design | Preassigned integer starting at 1. Each pair has one row per arm and completed pair IDs form a contiguous prefix. |

Headers ignore case and outer spaces. Unrecognized columns are ignored, but
fields reserved for the other design are rejected. Quote covariate values
with thousands separators, such as `"1,250.00"`. Fill every outcome and
every covariate or segment cell when its column is present. Duplicate IDs
and incomplete pairs raise an error. A `pair_order` column requires the
paired design. The CSV may be
unordered because `pair_order` provides the prespecified sequence. Do not
renumber pairs based on when favorable outcomes appear. The two synthetic
examples in the [README](../README.md) are ready to run without historical data.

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

Paired mode assumes an independent fair treatment coin for every preformed
pair and a fixed ordering and follow-up rule. It reports the raw difference
descriptively. Independent-arm power is supplied as a reference. The default
bundle omits pair-by-pair evidence and suppresses small outcome cells. For
authorized internal monitoring, add `--include-pair-trace` and keep the new
bundle under `private/`. The HTML, JSON and monitoring chart in that bundle can
reveal individual outcomes. Successive aggregate snapshots can also disclose
incremental results when a recipient knows the order of the pairs.

## Review and hand off

- Start with the decision and allocation. For flagged SRM, audit assignment,
  eligibility, missingness, and logging. Compare assignments at exposure and
  analysis before trusting effects. The report withholds fixed-sample inference
  on decision holds and labels a calculable lift as descriptive.
- Interpret risk differences in percentage points. Compare the full-cohort
  estimate for the primary decision. Compare raw and adjusted precision on
  the same held-out CUPED cohort. Sparse held-out cohorts have no nominal CUPED
  tests or intervals.
- Discuss subgroup interaction contrasts when lift varies by segment. Review
  the Holm-adjusted p-values and pointwise intervals together. Share the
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
