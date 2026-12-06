# Validation

What has been run, how it was checked, and what has not been validated. Results are in [README.md](README.md) and [reports/](reports/).

## Unit tests

```bash
./.venv/bin/python -m unittest discover -s tests
```

49 tests pass. Besides extraction, policy and pipeline logic, they include a negative control for each behaviour predicate, so that a known-bad animation fails for the intended reason:

- translation that reaches the right endpoint but finishes too early;
- a stagger delayed as a whole;
- oscillating scale where monotonic scale is required;
- cumulative drift of a "static" element;
- wrong orbit radius;
- a frozen secondary animation;
- unrelated artwork damaged during repair.

Three further groups of tests cover the rest:

- Arrival-timing mode: linear and ease-in-out moves pass; early start, late arrival and early settling fail.
- XML-aware fidelity parsing, for single- and double-quoted attributes.
- Nested-group static restore.

## Real Chromium runs

The Tier 1 and Tier 2 results reported in the README come from Playwright Chromium. The verifier seeks SMIL and CSS timelines to fixed times, so they do not depend on wall-clock speed.

**Benchmark checks.** Before any inference, every Compound Benchmark V2 reference solution passed and every injected corruption failed for its intended predicate. The benchmark file was then frozen; its SHA-256 is in `eval/heldout_compound_v2.jsonl.manifest.json`.

**Re-verification under the final verifier.** After the verifier fixes, saved datasets and outputs were re-checked without any new inference:

| Dataset | Historical | Final verifier |
|---|---:|---:|
| Original seed | 116/116 | 116/116 (Tier 2: 30/30 procedural) |
| Tier 1 vs 129 human labels | 81.4% agreement (TP 86, TN 19, FP 14, FN 10) | 82.2% (TP 87, TN 19, FP 14, FN 9) |
| Invent V1 | 53/100 | 56/100 (Tier 1) |
| Benchmark V2 references | 30/30 | 30/30 |
| Compound V2 references | — | 24/24 |
| Saved Benchmark V2 outputs | 90/120 | 90/120 (same per-condition counts) |
| Retrieval pools E1, E2, F | — | 116/116 each |
| Compound V2 outputs (default predicate) | 432 verdicts | 432/432 reproduced |

Sources: `reports/reverification_finalverifier.json`, `reports/compound_v2_timing_sensitivity.md`.

## Pre-declared vs post-hoc

**Fixed before results were seen:**

- the Compound V2 tasks, conditions and k;
- the default verifier;
- the Tier-3 v2 protocol (`reports/tier3_protocol_v2.md`).

**Post-hoc, and labelled as such wherever it appears:**

- the arrival-timing predicate;
- the timing re-score.

**Confirmatory rerun.** The arrival predicate was then pre-registered as primary (commit `138fe56`) before three fresh Compound V2 runs (432 new outputs). It replicated the post-hoc pattern: arrival changes only F and G (F 58% → 71%). Same 24 tasks, so this confirms the outputs-side finding only (`reports/compound_v2_confirmatory.md`).

The Tier-3 v2 validation split is not fully blind: the validation results of an earlier video-input run were viewed first.

## Not validated

**Human labels.** They are provisional, single-annotator, and were collected with a preview that changed `repeatCount`.

**Small samples.**

- The downstream comparisons cover 24–30 tasks and one model. No difference between example pools is statistically significant.
- The compound benchmark never retrieves SAgoge rows. SAgoge adaptations are evaluated only by the audit.

**Tier 3.** Its semantic check is at chance (ROC-AUC 0.51). Tier 3 is exploratory and was not used to build any pool.

**Fine-tuning.** No model was fine-tuned. All downstream results use in-context retrieval.

**Verifier scope.**

- It supports declarative SVG/CSS animation only.
- Sampling and geometry tolerances are approximations.
- It does not judge aesthetic quality or faithfulness to the source; fidelity is reported separately by the audit.
