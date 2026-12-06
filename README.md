# MotionCraft

**An executable data-quality and adaptation-auditing framework for SVG animation training data.**

Training data that scores better is not necessarily more executable. MotionCraft renders every row of an SVG animation dataset in Chromium, checks that the right things move in the right way at the right time, and uses those checks to audit what a data-adaptation platform did to the rows, repair what it broke, and measure whether the result helps a model on unseen tasks. Negative and null results are reported alongside positive ones.

Built for the Adaption Labs hackathon. Visual evidence: [`docs/index.html`](docs/index.html) (GitHub Pages gallery). Detailed reports: [`reports/`](reports/).

## Findings at a glance

1. **The platform score and executability disagree.** Adaption's quality score rose from 7.0 to 8.5 on our first adaptation (V1) and fell from 7.0 to 5.6 on the second (V2). In Chromium, V2 is far better: 91/116 rows render and move correctly vs 63/116 for V1, with SMIL `keySplines` errors 19 → 0 and XML failures 7 → 0.
2. **Behavioural verification catches silent regressions a text score cannot see.** Examples include out-of-range easing curves, "static" anchors that were moved, broken event chains and blank renders. It also catches the fidelity cost of V2, which often redraws the artwork rather than editing it.
3. **Verified repair recovers part of the damage.** 15 of the 25 failed V2 rows were repaired and re-verified; the other 10 fall back to the original row.
4. **Downstream, examples help and adapted examples hold their own at lower cost.** On 24 unseen compound animation tasks (3 runs), retrieved examples beat zero-shot (56%). Original, V1 and V2 examples are effectively tied at 71–72%, and V2 matches V1 with about half the input tokens. No paired difference is statistically significant at n = 24.
5. **The downstream run exposed a false negative in our own verifier.** The verifier rejected correctly timed ease-in-out moves. We document it, fix it as an opt-in predicate, and report it as a disclosed post-hoc sensitivity analysis. The pre-declared numbers remain primary.

## How verification works

| Tier | What it checks | Role |
|---|---|---|
| Tier 1 | Valid SVG, no external or scripted content, visible render, observed motion, approximate containment | Gate for every row |
| Tier 2 | Task-specific behaviour from a spec: translation, orbit, rotation (pivot), scale, sequence and stagger timing, and elements that must stay still (cumulative drift) | Gate where a spec exists (procedural rows, benchmarks) |
| Tier 3 | `gemini-decision-1` answers yes/no checks on 12 timestamped frames, calibrated against human labels | Exploratory only, not used to build any pool |

Animations are sampled at ≥ 25 points (≤ 0.1 s apart) by seeking the SMIL and CSS timelines, so results are deterministic.

## Data

- **Seed (116 rows, `data/seed_original.jsonl`).** 30 procedural rows (original scenes with known behaviour, plus controlled defects and repairs) and 86 rows from [InternSVG/SAgoge](https://huggingface.co/datasets/InternSVG/SAgoge) that pass Tier 1 and a provisional human triage.
- **Adaptations.** Two Adaption Adaptive Data runs on the same 116 rows:
  - **V1:** default settings.
  - **V2:** concise length, plus a blueprint asking the platform to keep easing curves valid and to preserve static elements, geometry and the viewBox.
- **Invent.** 100 platform-generated rows, audited with Tier 1 only.

## Results

### 1. Platform score vs Chromium

| | V1 | V2 |
|---|---:|---:|
| Adaption quality score (before → after) | 7.0 → 8.5 | 7.0 → 5.6 |
| Rows accepted by the verifier (of 116)¹ | 63 | **91** |
| Procedural rows passing Tier 2 (of 30) | 17 | 21 |
| `keySplines` outside [0, 1] | 19 | 0 |
| Invalid XML / missing SVG | 7 | 0 |
| Blank renders | 7 | 0 |
| Static element tampered | 6 | 8 |
| No motion | 15 | 13 |
| Median completion length (characters) | 5,981 | 965 |

Sources: `data/adaption_platform_evaluation*.json`, `data/audit_summary_v1fix.json`, `data/audit_summary_v2.json`.

The platform score rewarded V1's longer, more elaborate rows even though 53 of them no longer worked. It penalised V2's shorter rows even though most of them did.

**Fidelity caveat.** Passing the verifier does not mean the adaptation is faithful to the source. V2 kept the source size in 35/116 rows. Of its 70 accepted SAgoge rows, only 4 kept the source viewBox, and 16 kept the source shape count. V2 is more executable but often redraws the artwork; Tiers 1–2 do not check faithfulness. The audit reports it separately (`audit_adaption.py`).

### 2. Repair

`repair_adaptations.py` sends each failed V2 row to `gemma-4-26b-a4b-it` with its verifier diagnostics, re-verifies the output, and otherwise falls back to the original row.

- 15/25 repaired and re-verified.
- 8 of those were fixed by a deterministic static-element restore. It is guided by ground truth: it copies the untouched elements back from the source.
- 7 were fixed by the model.
- 8 of the 15 also pass the stricter Tier-2 rules.
- Repaired by failure type: static tamper 8/8, no motion 7/13, out of bounds 0/3, other 0/1.

Source: `data/repair_summary_v2.json`.

A repaired row passes the verifier but keeps V2's style. In `proc_rot_1`, the gauge needle is redrawn as a line with ease-in-out timing and an explicit begin (`data/pool_e2.jsonl` vs `data/pool_f.jsonl`).

### 3. How far to trust the verifier

- **Tier 1 vs human labels.** 129 SAgoge rows with provisional labels: 82.2% agreement, balanced accuracy 74.1% (TP 87, TN 19, FP 14, FN 9). Source: `data/tier1_human_agreement_finalverifier.json`.
  - Tier 1 is a good filter for broken rows. It is weaker at rejecting rows a human finds poor: 14 of the 33 human negatives pass it.
- **Tier 3 (exploratory).**
  - The protocol was declared before results were seen: `reports/tier3_protocol_v2.md`. A combined Tier 1 + Tier 3 rule, fitted on a calibration split, raised validation balanced accuracy from 0.692 to 0.740 (n = 63). Source: `reports/tier3_calibration_v2.json`.
  - Its "communicates the concept" check is at chance (ROC-AUC 0.51). Tier 3 is therefore a motion and ordering signal, not a semantic check.
  - It is also lenient. It accepted 71/77 V2 rows but named "no issue" for only 26. The V1 pool shows the same pattern (64/68 accepted, 15 "no issue"), as does Invent (51/53 accepted, 17 "no issue").
- **Invent.** The platform graded the set 9.0/10, but only 56/100 rows pass Tier 1.

### 4. Downstream: Benchmark V2 (30 single-motion tasks)

`eval/heldout.jsonl` was frozen before inference and run on `gemma-4-26b-a4b-it`. The conditions differ in which retrieved examples the model sees:

- A: zero-shot.
- B: original seed.
- C: raw V1 adaptation.
- D: verifier-accepted V1 adaptation².

| | A | B | C | D |
|---|---:|---:|---:|---:|
| All 30 tasks | 19 | **26** | 21 | 24 |
| 24 untouched tasks³ | 15 | **21** | 19 | 18 |

Original examples help clearly. Filtering V1 did not establish a gain over raw V1 or the original on the untouched tasks.

### 5. Downstream: Compound Benchmark V2 (24 unseen multi-part tasks)

**Setup.**

- **Tasks.** Four compositions not present in the seed: a planetary system, an onboarding stepper, a crane and a CI/CD pipeline. Each has 3 generate tasks and 3 repair tasks, and each task checks 2–3 behaviour rules.
- **Freezing.** The tasks were frozen before any inference (SHA-256 in `eval/heldout_compound_v2.jsonl.manifest.json`). Each reference solution passes and each injected corruption fails.
- **Retrieval.** Example IDs are retrieved once from the original prompts. Every condition then sees the same IDs (k = 3), with that condition's version of each row substituted in.
- **Runs.** 3 runs on `gemma-4-26b-a4b-it`, 432 graded outputs, about $0.12 of inference.

**Conditions** (all pools cover the same 116 IDs; each row falls back to the original when its adapted version is unavailable or failed):

- A: zero-shot.
- B: original.
- E1: V1 + fallback.
- E2: V2 + fallback.
- F: V2 + repair + fallback.
- G: F with drifted SAgoge rows reverted to the original.

| Condition | Pre-declared verifier | Arrival-timing sensitivity⁴ | Mean input tokens |
|---|---:|---:|---:|
| A zero-shot | 56% | 56% | 396 |
| B original | 71% | 71% | 1,824 |
| E1 V1 | 72% | 72% | 4,271 |
| E2 V2 | 72% | 72% | 2,127 |
| F V2 + repair | 61% | 74% | 2,145 |
| G | 60% | 72% | 2,145 |

Mean pass rate over 3 runs × 24 tasks. Paired sign tests over tasks find no significant difference for any pair (all p ≥ 0.37; B vs A is 7 tasks to 4).

**Scope.** Every example retrieved in every condition is a procedural row, so this benchmark does **not** test the SAgoge rows or their fidelity drift. G receives byte-identical prompts to F, so the F–G gap serves as a repeatability control. Pipeline tasks are near the floor in every condition.

Full tables, per task: [`reports/compound_v2_results.md`](reports/compound_v2_results.md).

### 6. The false negative the benchmark exposed

Under the pre-declared verifier, F trailed E2 on crane tasks. We first attributed this to late motion; that explanation was wrong.

- **The flaw.** The default translation check requires 95% of the distance to be covered within ±0.15 s of the expected end. F's crane outputs move the payload with a correctly timed ease-in-out curve (`begin="2s" dur="2s"`, `keySplines="0.42 0 0.58 1"`), which passes 95% early.
- **The fix.** An opt-in arrival predicate checks three things, independent of easing:
  - no movement before the start;
  - arrival by the end;
  - no early settling.
- **The re-score.** Rescoring the saved outputs (no new inference) flips 18 of 432 verdicts, all FAIL → PASS and all F/G crane rows. None flips the other way. The default predicate reproduces all 432 stored verdicts.
- **What it means.** Repair did not measurably hurt transfer. The pre-declared numbers stay the primary result; the arrival column is a post-hoc sensitivity analysis, disclosed as such.

Details: [`reports/compound_v2_timing_sensitivity.md`](reports/compound_v2_timing_sensitivity.md).

## Limitations

- The downstream benchmarks are small (24–30 tasks), use one model, and use retrieval rather than fine-tuning. No model was fine-tuned.
- The compound benchmark retrieves only procedural rows; SAgoge adaptations are evaluated only by the audit, not downstream.
- Human labels are provisional. They were collected with a preview that changed `repeatCount`.
- Tier 3 validation is not a fully blind holdout: an earlier video-input run's validation split was viewed before v2 was declared.
- The verifier supports declarative SVG/CSS animation, not arbitrary JavaScript. Sampling and geometry tolerances are approximations. Aesthetic quality is not measured.

## Reproduce

```bash
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m playwright install chromium
cp .env.example .env            # Adaption / Gemini keys, only for billable steps

./.venv/bin/python -m unittest discover -s tests          # 49 tests
./.venv/bin/python audit_adaption.py --adapted data/adaption_adapt_v2_export.jsonl --tag v2
./.venv/bin/python build_compound_pools.py
./.venv/bin/python evaluate_compound.py                    # dry run: prompts, tokens, retrieved IDs
./.venv/bin/python rescore_timingalt.py                    # re-grade saved outputs, no inference
./.venv/bin/python make_gallery.py
```

The audit, pool, rescore and gallery steps rewrite their outputs in `data/`, `eval/` and `docs/`.

Billable steps print an estimate and do nothing until `--run` is added:

- `adaption_pipeline.py adapt|invent`
- `repair_adaptations.py`
- `evaluate_compound.py --model gemma-4-26b-a4b-it`

`tier3_judge.py` has no dry-run gate: it calls the Gemini API as soon as it starts.

## Repository map

| File | Purpose |
|---|---|
| `verify_behavior.py` | Chromium renderer; Tier 1 checks and Tier 2 behaviour predicates (incl. opt-in `timing_mode="arrival"`) |
| `prepare_seed.py`, `pilot_procedural.py` | Seed construction: SAgoge import, procedural scenes, controlled defects and repairs |
| `adaption_pipeline.py` | Adaption estimates, job launch, status, export, platform evaluation |
| `audit_adaption.py` | Pairs source and adapted rows; verdicts, failure categories, fidelity |
| `repair_adaptations.py` | Diagnostic-guided repair with re-verification and original fallback |
| `tier3_judge.py`, `render_clips.py` | Deterministic frame rendering and the exploratory Tier-3 judge |
| `build_benchmark.py`, `evaluate.py` | Benchmark V2 (single-motion) and its evaluator |
| `build_compound.py`, `build_compound_pools.py`, `evaluate_compound.py` | Compound Benchmark V2, matched pools, matched-source evaluator |
| `rescore_timingalt.py`, `reverify_finalverifier.py` | Re-grading saved outputs and datasets under the final verifier |
| `make_gallery.py` | Static GitHub Pages gallery in `docs/` |
| `triage_server.py`, `inspect_seed.py` | Local tools for human triage and seed inspection |
| `reports/` | Public result reports |
| `tests/` | Unit tests, including negative controls for each predicate |

## Sources and licences

- Code: Apache-2.0 (`LICENSE`).
- [InternSVG/SAgoge](https://huggingface.co/datasets/InternSVG/SAgoge): Apache-2.0 per its dataset card. Per-row source revision and location are retained; descriptions may be model-written. Check individual asset rights before redistribution.
- Procedural scenes and benchmarks are original to this project.
- Adapted and Invent rows were produced by the Adaption platform from our seed. They are published here as audit evidence.
- [Figma MotionGraphicsBench](https://huggingface.co/datasets/figma-ai/motion-graphics-bench) inspired the spatial-temporal predicates; none of its data is included.

## Notes

¹ V1 counts use the final V1 audit (63/116). The V1 repair experiment and Benchmark V2 condition D were built from an earlier audit that accepted 62.

² In Benchmark V2, C and D pools were matched in size and character budget.

³ The `*_0` tasks were used for smoke testing during development, so the 24 others are reported separately.

⁴ Post-hoc: see section 6. The pre-declared verifier is the primary result.

The Tier-3 calibration used Tier-1 flags from before the final verifier (human agreement TP 86 / FN 10 rather than 87 / 9). See [VALIDATION.md](VALIDATION.md) for what has been run and re-checked.
