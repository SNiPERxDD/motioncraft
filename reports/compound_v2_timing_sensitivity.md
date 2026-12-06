# Compound Benchmark V2 results — alternative arrival-timing predicate (gemma-4-26b-a4b-it, 3 runs)

Benchmark: eval/heldout_compound_v2.jsonl (24 tasks, frozen before inference). Matched-source retrieval, k=3.
Rescored from saved completions in eval/compound_results_v2_r{1,2,3}.jsonl (432 rows; no inference calls) into eval/compound_results_v2_r{1,2,3}_timingalt.jsonl.
Default-verifier reproduction check: 432/432 matched stored `passed` (0 mismatches).

| Condition | Run 1 | Run 2 | Run 3 | Mean pass rate | Mean input tokens |
|---|---:|---:|---:|---:|---:|
| A | 13 | 13 | 14 | 56% | 396 |
| B | 16 | 17 | 18 | 71% | 1824 |
| E1 | 18 | 17 | 17 | 72% | 4271 |
| E2 | 17 | 17 | 18 | 72% | 2127 |
| F | 18 | 17 | 18 | 74% | 2145 |
| G | 17 | 17 | 18 | 72% | 2145 |

## Paired comparisons across the 24 tasks (passes summed over 3 runs; two-sided sign test)

| Pair | Tasks where left wins | Tasks where right wins | p |
|---|---:|---:|---:|
| B vs A | 7 | 4 | 0.549 |
| E2 vs B | 1 | 1 | 1 |
| E1 vs B | 3 | 3 | 1 |
| E2 vs F | 1 | 2 | 1 |
| F vs G | 1 | 0 | 1 |
| E1 vs E2 | 2 | 3 | 1 |

## By composition (passes out of 18)

| Composition | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
| crane | 14 | 13 | 18 | 16 | 18 | 18 |
| pipeline | 4 | 2 | 3 | 0 | 1 | 0 |
| planetary | 9 | 18 | 16 | 18 | 16 | 16 |
| stepper | 13 | 18 | 15 | 18 | 18 | 18 |

## By task type (passes out of 36)

| Task type | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
| generate | 14 | 22 | 25 | 25 | 26 | 25 |
| repair | 26 | 29 | 27 | 27 | 27 | 27 |

## Per task (passes out of 3)

| Task | A | B | E1 | E2 | F | G |
|---|---:|---:|---:|---:|---:|---:|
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
| compound_crane_0 | 0 | 3 | 3 | 3 | 3 | 3 |
| compound_crane_1 | 3 | 0 | 3 | 3 | 3 | 3 |
| compound_crane_2 | 2 | 1 | 3 | 1 | 3 | 3 |
| compound_crane_3 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_crane_4 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_crane_5 | 3 | 3 | 3 | 3 | 3 | 3 |
| compound_pipeline_0 | 0 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_1 | 0 | 0 | 0 | 0 | 1 | 0 |
| compound_pipeline_2 | 0 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_3 | 3 | 2 | 3 | 0 | 0 | 0 |
| compound_pipeline_4 | 1 | 0 | 0 | 0 | 0 | 0 |
| compound_pipeline_5 | 0 | 0 | 0 | 0 | 0 | 0 |

## Verdict changes (18 rows out of 432)

| Task | Condition | Run | Old verdict | Old failure | New verdict |
|---|---|---:|---|---|---|
| compound_crane_0 | F | 1 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_0 | G | 1 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_1 | F | 1 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_1 | G | 1 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_2 | F | 1 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |
| compound_crane_2 | G | 1 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |
| compound_crane_0 | F | 2 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_0 | G | 2 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_1 | F | 2 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_1 | G | 2 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_2 | F | 2 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |
| compound_crane_2 | G | 2 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |
| compound_crane_0 | F | 3 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_0 | G | 3 | FAIL | [translation] #payload reached 95% at 3.762s, expected 4.00s±0.15s | PASS |
| compound_crane_1 | F | 3 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_1 | G | 3 | FAIL | [translation] #payload reached 95% at 4.158s, expected 4.50s±0.15s | PASS |
| compound_crane_2 | F | 3 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |
| compound_crane_2 | G | 3 | FAIL | [translation] #payload reached 95% at 4.653s, expected 5.00s±0.15s | PASS |

## Reading

- All 18 verdict flips (`FAIL -> PASS`) are `compound_crane_0`, `compound_crane_1`, and `compound_crane_2` under conditions `F` (9/9) and `G` (9/9), which use `calcMode="spline" keySplines="0.42 0 0.58 1"` with exact `begin`/`dur` timing. Zero passing rows flipped to `FAIL`.
- Under the arrival-timing predicate, `F` improves from 61% (44/72) to 74% (53/72), `G` improves from 60% (43/72) to 72% (52/72), and `crane` reaches 18/18 for both `F` and `G` (matching `E1` and ahead of `E2`'s 16/18).
- Condition `F`'s entire crane deficit relative to `E2` under the default 95%-progress predicate came from easing sensitivity rather than late arrival; `E2 vs F` shifts from `4 vs 1 (p=0.375)` to `1 vs 2 (p=1)`.

