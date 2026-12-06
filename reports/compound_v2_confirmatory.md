# Compound V2 confirmatory rerun

Pre-registration: [`compound_v2_confirmatory_prereg.md`](compound_v2_confirmatory_prereg.md), committed before any request (commit `138fe56`). Primary predicate: arrival timing; secondary: the default predicate.

Three fresh runs, `gemma-4-26b-a4b-it`, the same 24 frozen tasks (SHA-256 matches the manifest), six conditions, k=3: 432 new outputs in `eval/compound_results_v2_confirm_r{1,2,3}.jsonl`, graded with `grade_confirm.py` (no change to predicate code). Pooled pass rates, n=72 per condition:

| Condition | Default | Arrival (primary) | Original run, default / arrival |
|---|---:|---:|---:|
| A no examples | 56% | 56% | 56% / 56% |
| B original examples | 69% | 69% | 71% / 71% |
| E1 first rewrite | 74% | 74% | 72% / 72% |
| E2 second rewrite | 71% | 71% | 72% / 72% |
| F second rewrite + repair | 58% | 71% | 61% / 74% |
| G | 61% | 74% | 60% / 72% |

Reading: the original-run pattern replicates on fresh outputs. The arrival predicate changes only F and G, and under it F is level with B and the rewrites. Examples still help over no examples. With 24 tasks, no difference between example pools is statistically significant. The tasks are the same as before, so this confirms the outputs-side finding only. The re-grade with the default predicate reproduced every stored verdict.
