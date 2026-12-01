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
`executive-summary.pdf` for a two-page readout, or inspect `results.json` for
unrounded results. An output directory per experiment keeps report versions
easy to trace.

To rerun with an existing verified cache, use:

```sh
uv run --locked abtest-workbench demo --offline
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
2. Export one row per randomized unit after its outcome window closes. Use the
   assignment cohort for integrity checks, reconcile missing outcomes upstream,
   and preserve the same eligibility rule across arms. Encode the event as `1`
   and a true non-event as `0`.
3. Copy [the independent plan](../examples/experiment.json) or
   [the paired plan](../examples/paired.json), then edit the fields. Analyze the
   export with the corresponding design.

```sh
uv run --locked abtest-workbench analyze \
  --input experiment.csv --config analysis-plan.json --output output/checkout
```

| CSV header | Required when | Meaning |
| --- | --- | --- |
| `unit_id` | Always | Stable, unique, opaque identifier for the randomized unit. |
| `arm` | Always | Literal `control` or `treatment`. |
| `outcome` | Always | Literal `0` or `1`. |
| `covariate` | Independent plan with `pilot_share` | Finite numeric value measured before assignment. |
| `segment` | Segment analysis | One pre-assignment category per participant. |
| `pair_order` | `randomized_pairs` design | Preassigned integer starting at 1. Each pair has one row per arm and completed pair IDs form a contiguous prefix. |

Headers are case-sensitive. Extra fields are ignored. Missing outcomes,
duplicate IDs and incomplete completed pairs raise an error. The CSV may be
unordered because `pair_order` provides the prespecified sequence. Do not
renumber pairs based on when favorable outcomes appear.

| JSON field | Guidance |
| --- | --- |
| `experiment`, `metric` | Short names that appear in the report. |
| `baseline_rate`, `absolute_lift` | Fractions. For 10% baseline and a two-point lift, enter `0.10` and `0.02`. |
| `treatment_share`, `alpha`, `target_power` | Default to `0.5`, `0.05`, and `0.8`. |
| `srm_alpha` | Allocation audit threshold, default `0.01`. |
| `planned_total` | Total units fixed before reading outcomes. Matching this total enables a fixed-horizon decision. |
| `pilot_share` | Optional share of independent-arm units used to estimate the adjustment coefficient. Requires a covariate and adequate rows per arm in both sets. |
| `min_segment_arm`, `segment_reference` | Default minimum is 100 per arm. When omitted, the reference is the first label in lexical order. |
| `design` | `independent` (default) uses independent-arm inference. `randomized_pairs` uses the paired sharp-null e-test and requires 50/50 allocation. |

Paired mode assumes an independent fair treatment coin for every preformed
pair and a fixed ordering and follow-up rule. It reports the raw difference
descriptively. Paired power, paired CUPED and paired subgroup inference require
a separate design. Independent-arm power is supplied as a reference.

## Review and hand off

- Start with the decision and allocation. For flagged SRM, audit assignment,
  eligibility, missingness, and logging. Compare assignments at exposure and
  analysis before trusting effects.
- Interpret risk differences in percentage points. Compare the full-cohort
  estimate for the primary decision. Compare raw and adjusted precision on
  the same held-out CUPED cohort.
- Discuss subgroup interaction contrasts when lift varies by segment. Review
  the Holm-adjusted p-values and pointwise intervals together.
- Use the outcome and interval within the agreed decision criteria. Cost,
  guardrail metrics and rollout approval come from the experiment owner.
- Archive the analysis plan, input snapshot or digest, software version,
  report bundle and any allocation investigation.

## Maintenance and troubleshooting

`sh scripts/ci.sh fast` runs the tests and build with no dataset fetch.
`sh scripts/ci.sh demo` also runs the public sample and its published-reference
check. An initial dependency install requires access to the package registry.
Retry a transient source failure using the same command. To investigate
different rates, compare the input hash, configuration, numerical package
versions, seed and number of benchmark replications. Source and numerical
reference details are in [the methodology](../docs/methodology.md).
