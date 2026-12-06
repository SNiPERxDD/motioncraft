# Evaluation files

Start with `heldout_compound_v2.jsonl` and its manifest for the frozen compound benchmark, the three `compound_results_v2_r*.jsonl` files for the primary runs, and the matching `_timingalt.jsonl` files for the disclosed arrival-timing re-score. `heldout.jsonl` and `downstream_results.jsonl` hold the single-motion benchmark and outputs; final-verifier files record later re-checks.

## Benchmarks

| File | Rows | What it is | Status |
|---|---:|---|---|
| `heldout.jsonl` | 30 | Frozen 30-task single-motion benchmark used by the Benchmark V2 evaluator. | current |
| `heldout.jsonl.manifest.json` | — | Frozen single-motion benchmark digest and reference verification results. | current |
| `heldout_compound.jsonl` | 24 | Earlier frozen compound benchmark, before the V2 task set. | superseded — replaced by heldout_compound_v2.jsonl |
| `heldout_compound.jsonl.manifest.json` | — | Digest and reference checks for the earlier compound benchmark. | superseded — replaced by heldout_compound_v2.jsonl.manifest.json |
| `heldout_compound_v2.jsonl` | 24 | Frozen 24-task Compound Benchmark V2 used by all three result runs. | current |
| `heldout_compound_v2.jsonl.manifest.json` | — | Digest and reference verification for Compound Benchmark V2. | current |

## Benchmark V2 outputs

| File | Rows | What it is | Status |
|---|---:|---|---|
| `downstream_results.jsonl` | 120 | Saved Benchmark V2 model outputs and verifier results. | current |
| `downstream_results.jsonl.config.json` | — | Evaluator configuration saved alongside Benchmark V2 outputs. | current |
| `downstream_results.jsonl.summary.json` | — | Aggregate results saved by the Benchmark V2 evaluator. | current |

## Compound V2 outputs

| File | Rows | What it is | Status |
|---|---:|---|---|
| `compound_results_v2_r1.jsonl` | 144 | Saved outputs and default-verifier scores for Compound Benchmark V2 run 1. | current |
| `compound_results_v2_r1.jsonl.config.json` | — | Evaluator configuration saved alongside this compound run. | current |
| `compound_results_v2_r1.jsonl.summary.json` | — | Aggregate evaluator summary saved alongside this compound run. | current |
| `compound_results_v2_r2.jsonl` | 144 | Saved outputs and default-verifier scores for Compound Benchmark V2 run 2. | current |
| `compound_results_v2_r2.jsonl.config.json` | — | Evaluator configuration saved alongside this compound run. | current |
| `compound_results_v2_r2.jsonl.summary.json` | — | Aggregate evaluator summary saved alongside this compound run. | current |
| `compound_results_v2_r3.jsonl` | 144 | Saved outputs and default-verifier scores for Compound Benchmark V2 run 3. | current |
| `compound_results_v2_r3.jsonl.config.json` | — | Evaluator configuration saved alongside this compound run. | current |
| `compound_results_v2_r3.jsonl.summary.json` | — | Aggregate evaluator summary saved alongside this compound run. | current |

## Timing re-score

| File | Rows | What it is | Status |
|---|---:|---|---|
| `compound_results_v2_r1_timingalt.jsonl` | 144 | Compound outputs rescored with the arrival-timing predicate. | current |
| `compound_results_v2_r2_timingalt.jsonl` | 144 | Compound outputs rescored with the arrival-timing predicate. | current |
| `compound_results_v2_r3_timingalt.jsonl` | 144 | Compound outputs rescored with the arrival-timing predicate. | current |

## Confirmatory rerun

| File | Rows | What it is | Status |
|---|---:|---|---|
| `compound_results_v2_confirm_r1.jsonl` | 144 | Confirmatory rerun outputs (arrival predicate pre-registered). | current |
| `compound_results_v2_confirm_r1_graded.jsonl` | 144 | The same outputs graded with both predicates by `grade_confirm.py`. | current |
| `compound_results_v2_confirm_r1.jsonl.config.json`, `.summary.json` | — | Run configuration and default-predicate summary. | current |
| `compound_results_v2_confirm_r2.jsonl` | 144 | Confirmatory rerun outputs (arrival predicate pre-registered). | current |
| `compound_results_v2_confirm_r2_graded.jsonl` | 144 | The same outputs graded with both predicates by `grade_confirm.py`. | current |
| `compound_results_v2_confirm_r2.jsonl.config.json`, `.summary.json` | — | Run configuration and default-predicate summary. | current |
| `compound_results_v2_confirm_r3.jsonl` | 144 | Confirmatory rerun outputs (arrival predicate pre-registered). | current |
| `compound_results_v2_confirm_r3_graded.jsonl` | 144 | The same outputs graded with both predicates by `grade_confirm.py`. | current |
| `compound_results_v2_confirm_r3.jsonl.config.json`, `.summary.json` | — | Run configuration and default-predicate summary. | current |
| `compound_confirm_summary.json` | — | Pooled and per-run pass rates under both predicates. | current |

## Re-verification

| File | Rows | What it is | Status |
|---|---:|---|---|
| `heldout_finalverifier.jsonl` | 30 | Benchmark V2 reference solutions re-checked under the final verifier (30/30). | current |
| `heldout_compound_v2_finalverifier.jsonl` | 24 | Compound V2 reference solutions re-checked under the final verifier (24/24). | current |
| `downstream_results_finalverifier.jsonl` | 120 | Saved Benchmark V2 outputs re-scored under the final verifier (90/120, unchanged per condition). | current |
