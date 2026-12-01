# Scope and acceptance checklist

The demonstration uses a historical public experiment and makes no claim of
client sign-off or a rollout result.

| Acceptance item | Evidence |
| --- | --- |
| Plan sample size from baseline, lift, power, alpha and allocation | `abtest-workbench plan`; numerical comparison with R and statsmodels |
| Flag sample ratio mismatch | Exact allocation p-value, decision gate, and optional reconciliation against the full independent assignment ledger |
| Quantify what variance adjustment buys | Same-cohort raw and adjusted estimates, intervals and estimated variance reduction from a disjoint CUPED pilot |
| Support optional stopping for a specified design | Paired e-test after roster reconciliation, aggregate threshold status and optional internal trace; exact path enumeration and published method references |
| Quantify repeated-looking risk and detection | Bernoulli null, no-email replay and a simulated lift grid with planned and equal-spend paired comparisons, Monte Carlo intervals and conditional detection times |
| Explore segment heterogeneity | Segment risk differences and reference interactions with separate Holm adjustments |
| Deliver a decision readout | Standalone HTML, two-page PDF and numeric JSON published together into a fresh directory |
| Transfer ownership | Provenance, runnable examples, runbook, methodology, demo drift checks and an installed-wheel smoke test in Linux CI |

## Before accepting a new experiment

- [ ] The experiment owner confirms unit, eligibility, arm design, outcome
  maturity, stopping rule, alpha and operational guardrails.
- [ ] The analyst verifies export counts, outcomes, and the pre-assignment
  timing of every covariate and segment.
- [ ] The reviewer can run the CLI and reproduce the readout from archived
  inputs and the same software version.
- [ ] The decision owner records the business action and its rationale after
  reviewing uncertainty, data integrity, and the relevant guardrails.
