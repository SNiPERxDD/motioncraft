# MotionCraft

**Render-grounded animation engineering for small coding models.**

## Vision

MotionCraft explores whether specialized instruction data can help coding models generate, animate and repair expressive, editable graphics. The starting point is declarative SVG motion graphics for educators, independent creators and web developers. The longer-term direction is a general-purpose code-to-video model that learns from rendered outcomes and correction trajectories.

## Problem

Valid code is not necessarily a correct animation. A scene can render while the wrong object moves, a transition starts early, a rotation uses the wrong pivot, or a repair damages unrelated artwork. Code-only or pixel-motion scores miss many of these failures.

## Approach

- Build original procedural scenes with known spatial and temporal requirements. Introduce controlled defects and retain real diagnostics and verified repairs.
- Supplement the corpus with a targeted InternSVG/SAgoge training slice; use source attribution and distinguish render verification from behavioral verification.
- Improve instruction data with Adaption Adaptive Data and Invent, retaining raw exports and locally verified versions.
- Evaluate fixed held-out prompts across zero-shot, original retrieval, raw adapted retrieval and verified adapted retrieval. Compare behavioral success and failure modes; retain visual evidence. A later fine-tuning experiment can compare the base and specialized models directly.

The initial experiment focuses on six motion families: translation, orbit, rotation, scale, sequential motion and staggered reveals.

## Quick start (macOS / Linux)

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
```

Set your Adaption API key in `.env` when available. The first two steps below can run offline after dependencies and Chromium are installed.

```bash
python -m unittest discover -s tests -v
python pilot_procedural.py
python verify_behavior.py pilot_data/pilot_30.jsonl
python build_benchmark.py
```

The pilot is intended to produce 12 generation and 18 repair rows, with verification logs and adversarial controls. Pilot and benchmark reference cases are validated at runtime; generated files are not pre-populated with hypothetical results.

## Dataset and Adaption workflow

```bash
# Account, hosted models, cost estimate and dataset file availability
python preflight.py

# Prepare original seed; use --sagoge 0 for the procedural-only pilot
python prepare_seed.py --sagoge 100

# Estimate before launching; adjust max credits to your available budget
python adaption_pipeline.py adapt --max-credits 50
python adaption_pipeline.py adapt --max-credits 50 --run
python adaption_pipeline.py invent --rows 100 --max-credits 50 --run

# Check jobs while they process, then export completed results
python adaption_pipeline.py status --kind adapt
python adaption_pipeline.py status --kind invent
python adaption_pipeline.py export --kind adapt
python adaption_pipeline.py export --kind invent

# Reproduce paired verification and retain raw + verified datasets
python audit_adaption.py
```

The adaptation estimate may import the seed to obtain a dataset ID, but does not start adaptation. Job IDs are saved in `runs/adaption_jobs.json` for resuming. Invent is a separate synthetic dataset; its rows receive Tier 1 checks unless an independent behavioral spec is available. The paired experiment uses only source-matched adapted rows, isolating Invent as additional corpus material.

## Evaluate

Use a hosted model ID printed by preflight. Inspect the request count first, then run when ready.

```bash
python evaluate.py --model YOUR_HOSTED_MODEL --limit 6
python evaluate.py --model YOUR_HOSTED_MODEL --limit 6 --run --out eval/smoke.jsonl
python evaluate.py --model YOUR_HOSTED_MODEL --run
python make_gallery.py
```

The evaluation saves responses, retrieved example IDs, usage when available, per-task diagnostics and paired metrics. The gallery renders raster contact sheets at sampled animation times. Review both successful and failed examples for visual craft; behavioral tests complement rather than replace human visual judgment.

## Repository map

| File | Purpose |
|---|---|
| `verify_behavior.py` | Browser renderer, Tier 1 render checks and Tier 2 behavioral predicates |
| `pilot_procedural.py` | Original scenes, deterministic corruptions, repairs and control tests |
| `build_benchmark.py` | Independent synthetic held-out templates and frozen manifest |
| `prepare_seed.py` | Targeted SAgoge import and seed construction |
| `adaption_pipeline.py` | Estimates, job launch, status, export and platform evaluation |
| `audit_adaption.py` | Immutable source-spec matching, raw/verified exports and transition counts |
| `evaluate.py` | Matched-size retrieval experiment on fixed tasks |
| `make_gallery.py` | Static visual comparison gallery |
| `tests/` | Browser-independent regression tests |

## Sources, evaluation and status

- [InternSVG/SAgoge](https://huggingface.co/datasets/InternSVG/SAgoge) — source training data, Apache-2.0 dataset-card license; descriptions may be model-synthesized. Per-row source revision and original location are retained. Individual asset rights warrant review before redistribution.
- [InternSVG/SArena](https://huggingface.co/datasets/InternSVG/SArena) — independent public benchmark reserved for future external validation; the starter's held-out benchmark is locally constructed.
- [Figma MotionGraphicsBench](https://huggingface.co/datasets/figma-ai/motion-graphics-bench) — inspiration for spatial-temporal predicates, not included as training data.
- [Adaption documentation](https://docs.adaptionlabs.ai/adaptive-data/overview/) and [Hackyard submission requirements](https://hackyard.org/events/adaption-labs/submit).

Tier 1 checks SVG validity, external dependencies, visible rendering, observed motion and approximate containment. Tier 2 additionally checks independent task-specific geometry, timing and unaffected elements. Sampling, geometry tolerances, CSS timing detection and synthetic benchmark breadth are limitations; arbitrary SVG behavior and aesthetic quality are not fully captured. The first implementation supports declarative SVG/CSS instead of arbitrary JavaScript animation programs. Retrieval controls use matched corpus sizes, example counts and approximate character budgets, with actual token usage recorded where available.

The repository is a starter, not a completed experimental result. Browser-independent tests passed during preparation; live browser and Adaption runs await local execution. See [VALIDATION.md](VALIDATION.md).
