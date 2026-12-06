# Data files

Start with `seed_original.jsonl` for the seed, `audit_summary_v2.json` for the V2 audit, and `pool_e1.jsonl`, `pool_e2.jsonl`, `pool_f.jsonl`, and `pool_g.jsonl` for the final retrieval pools. The other files retain exports, intermediate checks, repair records, human labels, and exploratory Tier 3 results. Account identifiers and storage paths in `adaption_platform_evaluation*.json` are replaced with `[redacted]`; scores are unchanged.

## Seed and triage

| File | Rows | What it is | Status |
|---|---:|---|---|
| `human_triage.json` | — | Provisional single-annotator labels for the 129 SAgoge candidates; used for seed selection and Tier 3 calibration. | input |
| `sagoge_render_audit.jsonl` | 129 | Tier 1 rendering results for SAgoge candidates considered for the seed. | input |
| `seed_auto_130_backup.jsonl` | 130 | Backup of automatically selected seed candidates used by triage tooling. | history |
| `seed_human_and_tier1.jsonl` | 116 | Seed candidate set filtered by human and Tier 1 review. | input |
| `seed_human_good_all.jsonl` | 126 | Seed candidate set filtered by human review. | input |
| `seed_original.jsonl` | 116 | Frozen seed used by adaptation, auditing, repair, and retrieval. | current |
| `seed_summary.json` | — | Counts of procedural and SAgoge rows selected for the seed. | current |
| `tier1_human_agreement.json` | — | Tier 1 vs human-label agreement (81.4%), historical verifier; same content as the provisional file. | history |
| `tier1_human_agreement_finalverifier.json` | — | Tier 1 vs human-label agreement under the final verifier (82.2%), with the historical figures alongside. | current |
| `tier1_human_agreement_provisional.json` | — | Tier 1 vs human-label agreement (81.4%), historical verifier. | history |

## Adaption exports

| File | Rows | What it is | Status |
|---|---:|---|---|
| `adapted_raw.jsonl` | 116 | All adapted rows from the export (V1, first audit). | superseded — replaced by adapted_raw_v1fix.jsonl |
| `adapted_raw_v1fix.jsonl` | 116 | All adapted rows from the export (V1, re-audit after verifier fixes (the reported V1 numbers)). | current |
| `adapted_raw_v2.jsonl` | 116 | All adapted rows from the V2 export. | current |
| `adapted_verified.jsonl` | 62 | Adapted rows accepted by the verifier (V1, first audit). | superseded — replaced by adapted_verified_v1fix.jsonl |
| `adapted_verified_v1fix.jsonl` | 63 | Adapted rows accepted by the verifier (V1, re-audit after verifier fixes (the reported V1 numbers)). | current |
| `adapted_verified_v2.jsonl` | 91 | Adapted rows accepted by the verifier (V2). | current |
| `adaption_adapt_export.jsonl` | 116 | Raw Adaption export of the V1 adaptation. | input |
| `adaption_adapt_v2_export.jsonl` | 116 | Raw Adaption export of the V2 adaptation. | input |
| `adaption_invent_export.jsonl` | 100 | Raw Adaption export of the 100 Invent rows. | input |
| `adaption_platform_evaluation.json` | — | Platform evaluation response for the V1 Adaption run. | current |
| `adaption_platform_evaluation_v2.json` | — | Platform evaluation response for the V2 Adaption run. | current |
| `adaption_unmatched.jsonl` | 0 | Export rows that could not be paired with a source row (V1, first audit); empty. | history |
| `adaption_unmatched_v1fix.jsonl` | 0 | Export rows that could not be paired with a source row (V1, re-audit after verifier fixes (the reported V1 numbers)); empty. | current |
| `adaption_unmatched_v2.jsonl` | 0 | Export rows that could not be paired with a source row (V2); empty. | current |
| `invented_raw.jsonl` | 100 | Invent rows as audited (first audit). | input |
| `invented_raw_v1fix.jsonl` | 0 | Invent rows for the V1 re-audit; empty because Invent was not re-audited in that pass. | history |
| `invented_raw_v2.jsonl` | 0 | Invent rows for the V2 audit; empty because the V2 audit covered adaptation only. | history |

## Audits

| File | Rows | What it is | Status |
|---|---:|---|---|
| `adaption_audit.jsonl` | 216 | Row-level verifier diagnostics for 116 adapted and 100 Invent rows (V1, first audit). | superseded — replaced by adaption_audit_v1fix.jsonl |
| `adaption_audit_v1fix.jsonl` | 116 | Row-level verifier diagnostics (V1, re-audit after verifier fixes (the reported V1 numbers)). | current |
| `adaption_audit_v2.jsonl` | 116 | Row-level verifier diagnostics (V2). | current |
| `audit_summary.json` | — | Aggregate verifier and fidelity statistics (V1, first audit). | superseded — replaced by audit_summary_v1fix.json |
| `audit_summary_v1fix.json` | — | Aggregate verifier and fidelity statistics (V1, re-audit after verifier fixes (the reported V1 numbers)). | current |
| `audit_summary_v2.json` | — | Aggregate verifier and fidelity statistics (V2). | current |
| `combined_verified.jsonl` | 115 | Accepted adapted (62) and Invent (53) rows (V1, first audit). | superseded — replaced by combined_verified_v1fix.jsonl |
| `combined_verified_v1fix.jsonl` | 63 | Accepted rows (V1, re-audit after verifier fixes (the reported V1 numbers)). | history |
| `combined_verified_v2.jsonl` | 91 | Accepted rows (V2). | history |
| `fidelity_v1.json` | — | Legacy fidelity artifact whose exact producer is not referenced by current code. | history |
| `invented_render_verified.jsonl` | 53 | Invent rows that passed Tier 1 in the first audit (53/100). | history |
| `invented_render_verified_v1fix.jsonl` | 0 | Empty; Invent was not re-audited in the V1 re-audit. | history |
| `invented_render_verified_v2.jsonl` | 0 | Empty; the V2 audit covered adaptation only. | history |
| `paired_results.jsonl` | 116 | Per-row source vs adapted verdicts and fidelity (V1, first audit). | superseded — replaced by paired_results_v1fix.jsonl |
| `paired_results_v1fix.jsonl` | 116 | Per-row source vs adapted verdicts and fidelity (V1, re-audit after verifier fixes (the reported V1 numbers)). | current |
| `paired_results_v2.jsonl` | 116 | Per-row source vs adapted verdicts and fidelity (V2). | current |

## Repair

| File | Rows | What it is | Status |
|---|---:|---|---|
| `adapted_repaired_fallback.jsonl` | 116 | V1 repair experiment: repaired rows plus original fallback, built from the first V1 audit (62 accepted). | history |
| `adapted_repaired_fallback_v2.jsonl` | 116 | V2 repair: 91 accepted + 15 repaired + 10 original fallback. | current |
| `repair_attempts.jsonl` | 82 | Every V1 repair attempt with its verifier outcome. | history |
| `repair_attempts_v2.jsonl` | 37 | Every V2 repair attempt with its verifier outcome. | current |
| `repair_summary.json` | — | V1 repair counts. | history |
| `repair_summary_v2.json` | — | V2 repair counts (15/25 repaired). | current |
| `repair_trajectories.jsonl` | 32 | V1 repair trajectories (failing input → model output). | history |
| `repair_trajectories_v2.jsonl` | 15 | V2 successful repairs as failing-input → verified-output pairs. | current |

## Pools

| File | Rows | What it is | Status |
|---|---:|---|---|
| `pool_e1.jsonl` | 116 | Matched retrieval pool using V1 accepted rows and original fallbacks. | current |
| `pool_e1_finalverifier.jsonl` | 116 | `pool_e1.jsonl` re-checked under the final verifier (116/116 pass). | current |
| `pool_e2.jsonl` | 116 | Matched retrieval pool using V2 accepted rows and original fallbacks. | current |
| `pool_e2_finalverifier.jsonl` | 116 | `pool_e2.jsonl` re-checked under the final verifier (116/116 pass). | current |
| `pool_f.jsonl` | 116 | Released dataset: V2 accepted rows, verified repairs and original fallbacks (91 + 15 + 10). | current |
| `pool_f_finalverifier.jsonl` | 116 | `pool_f.jsonl` re-checked under the final verifier (116/116 pass). | current |
| `pool_g.jsonl` | 116 | Pool F variant reverting drifted SAgoge rows to the original. | current |

## Tier 3

| File | Rows | What it is | Status |
|---|---:|---|---|
| `tier3_calibration.json` | — | Tier 3 calibration rule and human-label evaluation results. | input |
| `tier3_human.jsonl` | 129 | Human-labeled SAgoge rows enriched with Tier 3 results. | input |
| `tier3_human_raw.jsonl` | 129 | Raw Tier 3 judgments for human-labeled SAgoge rows. | input |
| `tier3_input_invent.jsonl` | 53 | Rows sent to the Tier 3 judge: Invent rows that passed Tier 1. | history |
| `tier3_input_v1pool.jsonl` | 68 | Rows sent to the Tier 3 judge: V1 pool rows. | history |
| `tier3_input_v2pool.jsonl` | 77 | Rows sent to the Tier 3 judge: V2 pool rows. | history |
| `tier3_invent.jsonl` | 53 | Tier 3 judgments for Invent rows. | history |
| `tier3_invent_summary.json` | — | Tier 3 summary for Invent rows (exploratory; cited in the README). | current |
| `tier3_v1pool.jsonl` | 68 | Tier 3 judgments for V1 pool rows. | history |
| `tier3_v1pool_summary.json` | — | Tier 3 summary for the V1 pool (exploratory; cited in the README). | current |
| `tier3_v2pool.jsonl` | 77 | Tier 3 judgments for V2 pool rows. | history |
| `tier3_v2pool_summary.json` | — | Tier 3 summary for the V2 pool (exploratory; cited in the README). | current |

## Re-verification

| File | Rows | What it is | Status |
|---|---:|---|---|
| `invented_raw_finalverifier.jsonl` | 100 | Invent rows rechecked under the final verifier. | current |
| `sagoge_tier1_finalverifier.jsonl` | 129 | Human-labeled SAgoge rows rechecked under the final verifier. | current |
| `seed_original_finalverifier.jsonl` | 116 | Seed rows rechecked under the final verifier. | current |
