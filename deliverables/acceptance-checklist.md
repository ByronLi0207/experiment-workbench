# Scope and acceptance checklist

The demonstration uses a historical public experiment and makes no claim of
client sign-off or a rollout result.

| Acceptance item | Evidence |
| --- | --- |
| Plan sample size from baseline, lift, power, alpha and allocation | `abtest-workbench plan`; numerical comparison with R and statsmodels |
| Flag sample ratio mismatch | Exact allocation p-value and decision gate; tests for an unbalanced export |
| Quantify what variance adjustment buys | Same-cohort raw and adjusted estimates, intervals and estimated variance reduction from a disjoint CUPED pilot |
| Support optional stopping for a specified design | Paired e-test, first threshold crossing and anytime p-value; exact path enumeration and published method references |
| Quantify repeated-looking risk | Bernoulli null simulation and no-email outcome replay; common look schedule, counts and Monte Carlo intervals |
| Explore segment heterogeneity | Segment risk differences and reference interactions with separate Holm adjustments |
| Deliver a decision readout | Standalone HTML, two-page PDF and numeric JSON generated in a single run |
| Transfer ownership | Data provenance, analysis configuration examples, runbook, methodology, tests and Linux CI workflow |

## Before accepting a new experiment

- [ ] The experiment owner confirms unit, eligibility, arm design, outcome
  maturity, stopping rule, alpha and operational guardrails.
- [ ] The analyst verifies export counts, outcomes, and the pre-assignment
  timing of every covariate and segment.
- [ ] The reviewer can run the CLI and reproduce the readout from archived
  inputs and the same software version.
- [ ] The decision owner records the business action and its rationale after
  reviewing uncertainty, data integrity, and the relevant guardrails.
