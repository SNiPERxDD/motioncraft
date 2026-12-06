# Project log

MotionCraft tests whether adapted SVG animation data remains valid and behaves as specified when rendered in Chromium. This log summarizes the published evidence; setup and reproduction steps are in [README.md](README.md) and [VALIDATION.md](VALIDATION.md).

The current results cover two adaptation runs on 116 source rows, repair of failed V2 rows, and three runs on a 24-task compound benchmark. Reports include the verifier's limits, a post-hoc timing sensitivity analysis, and the exploratory Tier-3 calibration results.

## Evidence

- [Compound benchmark results](reports/compound_v2_results.md)
- [Timing sensitivity analysis](reports/compound_v2_timing_sensitivity.md)
- [Tier-3 protocol](reports/tier3_protocol_v2.md)
- [Results gallery](docs/index.html)

The benchmark is small, differences are not statistically significant, human labels are provisional, and Tier 3 is exploratory. See [VALIDATION.md](VALIDATION.md) for the full limitations and checks.
