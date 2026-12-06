# Compound Benchmark V2 results (gemma-4-26b-a4b-it, 3 runs)

Benchmark: eval/heldout_compound_v2.jsonl (24 tasks, frozen before inference). Matched-source retrieval, k=3. Results: eval/compound_results_v2_r{1,2,3}.jsonl.
Total inference cost: $0.118.

| Condition | Run 1 | Run 2 | Run 3 | Mean pass rate | Mean input tokens |
|---|---:|---:|---:|---:|---:|
| A | 13 | 13 | 14 | 56% | 396 |
| B | 16 | 17 | 18 | 71% | 1824 |
| E1 | 18 | 17 | 17 | 72% | 4271 |
| E2 | 17 | 17 | 18 | 72% | 2127 |
| F | 15 | 14 | 15 | 61% | 2145 |
| G | 14 | 14 | 15 | 60% | 2145 |

G receives byte-identical prompts to F (no drifted SAgoge row is ever retrieved), so the F-G gap is an observed identical-prompt repeatability control (not a bound on sampling variability).

## Paired comparisons across the 24 tasks (passes summed over 3 runs; two-sided sign test)

| Pair | Tasks where left wins | Tasks where right wins | p |
|---|---:|---:|---:|
| B vs A | 7 | 4 | 0.549 |
| E2 vs B | 1 | 1 | 1 |
| E1 vs B | 3 | 3 | 1 |
| E2 vs F | 4 | 1 | 0.375 |
| F vs G | 1 | 0 | 1 |
| E1 vs E2 | 2 | 3 | 1 |

## By composition (passes out of 18)

| Composition | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
| crane | 14 | 13 | 18 | 16 | 9 | 9 |
| pipeline | 4 | 2 | 3 | 0 | 1 | 0 |
| planetary | 9 | 18 | 16 | 18 | 16 | 16 |
| stepper | 13 | 18 | 15 | 18 | 18 | 18 |

## By task type (passes out of 36)

| Task type | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
| generate | 14 | 22 | 25 | 25 | 17 | 16 |
| repair | 26 | 29 | 27 | 27 | 27 | 27 |

## Per task (passes out of 3)

| Task | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
| compound_crane_0 | 0 | 3 | 3 | 3 | 0 | 0 |
| compound_crane_1 | 3 | 0 | 3 | 3 | 0 | 0 |
| compound_crane_2 | 2 | 1 | 3 | 1 | 0 | 0 |
| compound_crane_3 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_crane_4 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_crane_5 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_pipeline_0 | 0 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_1 | 0 | 0 | 0 | 0 | 1 | 0 |
| compound_pipeline_2 | 0 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_3 | 3 | 2 | 3 | 0 | 0 | 0 |
| compound_pipeline_4 | 1 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_5 | 0 | 0 | 0 | 0 | 0 | 0 |
| compound_planetary_0 | 0 | 3 | 1 | 3 | 1 | 1 |
| compound_planetary_1 | 0 | 3 | 3 | 3 | 3 | 3 |
| compound_planetary_2 | 0 | 3 | 3 | 3 | 3 | 3 |
| compound_planetary_3 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_planetary_4 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_planetary_5 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_stepper_0 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_stepper_1 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_stepper_2 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_stepper_3 | 0 | 3 | 1 | 3 | 3 | 3 |
| compound_stepper_4 | 2 | 3 | 2 | 3 | 3 | 3 |
| compound_stepper_5 | 2 | 3 | 3 | 3 | 3 | 3 |

## Reading

- With 24 tasks, no paired difference is statistically significant (sign test, all p >= 0.37). Treat every gap as directional.
- B, E1 and E2 beat zero-shot by about 15 points on average (F by about 6, G by about 4); even B vs A is only 7 tasks to 4.
- B, E1 and E2 are effectively tied. E1 does it with about twice the input tokens of E2, since V1 rows are longer.
- Under the pre-declared verifier F trails E2 by about 2.7 tasks per run, all on crane_0-2 and planetary_0. Post-hoc sensitivity analysis (compound_v2_timing_sensitivity.md) shows the crane part is a verifier artefact: the default translation check requires 95% progress within ±0.15 s of the expected end, and the F/G crane outputs use a correctly timed ease-in-out move (e.g. payload begin=2s dur=2s, keySplines 0.42 0 0.58 1), which reaches 95% early. Under an arrival-based timing check (no movement before begin, arrival by end, easing-independent) 18/432 verdicts flip FAIL->PASS, all F/G crane rows, 0 flip the other way, and F becomes 74% (53/72), G 72%, E2 72%, B 71%. The default check reproduces all 432 stored verdicts exactly. The remaining F-vs-E2 gap (planetary_0) is one task. Conclusion: the repaired examples did not measurably hurt transfer; the apparent regression was a false negative of our own timing predicate, now documented. The default results remain the pre-declared primary numbers.
- Pipeline tasks are near the floor for gemma in every condition.
- Scope: every retrieved example in every condition is procedural, so this benchmark does not test the SAgoge rows (or their size/viewBox drift).
