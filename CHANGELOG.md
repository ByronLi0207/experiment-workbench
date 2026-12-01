# Changelog

## Review round 1 - 2026-12-01

- Run allocation and assignment-ledger checks before inference. Retain an
  audit report for incomplete or one-arm exports, withhold nominal inference
  on decision holds, and validate paired designs against their input schema.
- Make CUPED pilot availability explicit, expose both variance estimates,
  and suppress small and complementary segment cells across report formats.
  Report JSON now uses schema version 2.
- Add exact paired fixed and repeated benchmarks, plus simulated power and
  conditional time to detection. Surface sparse planning assumptions.
- Ship runnable synthetic exports for both designs. Publish reports as a single
  bundle in a fresh directory and reserve `private/` for real exports.
- Run core CI independently of the archival download and scan generated demo
  files for personal paths and credential signatures before upload.

## 0.1.0 - 2026-12-01

- Added binary fixed-horizon planning, allocation checks, fixed-arm effects,
  a disjoint-pilot CUPED comparison, and Holm-adjusted subgroup contrasts.
- Added a paired randomization e-test and a false-positive benchmark against
  simulated and Hillstrom control-arm outcomes.
- Added a validated no-login data fetch, HTML/PDF decision reports, and a
  reproducible analyst handover with numeric reference tests.
