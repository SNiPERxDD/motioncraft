# HANDOVER — MotionCraft

## Current state

- **State 2026-12-05.** Local setup is ready: `.venv` has the project requirements and its matching Playwright Chromium build. `.env` was populated from the Keychain entry for `ADAPTION_API_KEY`, verified without printing the value, and set to owner-only permissions. Keep `.env` out of commits.
- **Validation 2026-12-05.** All 19 unit tests passed. `pilot_procedural.py` generated 30 rows (12 generation, 18 repair) and every positive/negative control matched its expected result. `verify_behavior.py pilot_data/pilot_30.jsonl` passed all 30 rows at Tier 1 and Tier 2. `build_benchmark.py` generated and verified 30 held-out tasks. `preflight.py` reported `Readiness: OK`; Chromium, SAgoge file discovery, Adaption model listing, and the Invent estimate succeeded. No billable generation or inference job was launched.
- **Generated files.** `pilot_data/` and `eval/` contain local outputs and are currently untracked. `.env` is ignored by Git.

## Next steps

- Read `README.md` for the seed and Adaption workflow. The procedural-only seed can be prepared with `./.venv/bin/python prepare_seed.py --sagoge 0`.
- Adaptation and inference commands estimate by default; adding `--run` launches platform jobs. Review the estimate and available credits before using `--run`.

## Setup notes

- Use `./.venv/bin/python`; the system Python does not have `python-dotenv` installed.
- The browser cache initially held Chromium builds for older Playwright versions. `./.venv/bin/python -m playwright install chromium` installed the matching build.
