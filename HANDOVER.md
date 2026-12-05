# HANDOVER — MotionCraft

## Current state

- **State 2026-12-05.** `.venv` and its matching Playwright Chromium build are ready. `.env` was populated from Keychain, verified without displaying its value, and set to owner-only permissions; keep it ignored and uncommitted.
- **Validation.** 19 unit tests passed. The 30-row pilot and every adversarial control passed expectations; all 30 pilot rows passed Tier 1 and Tier 2. The 30-task held-out benchmark verified. Preflight reported `Readiness: OK`; no billable jobs were launched.
- **Local outputs.** `pilot_data/` and `eval/` contain generated results and remain untracked.

## Next steps

- Follow `README.md`; start with `./.venv/bin/python prepare_seed.py --sagoge 0` for a procedural-only seed.
- Review estimates before adding `--run` to adaptation or inference commands; that flag launches platform jobs.
- Use `./.venv/bin/python`; the system Python lacks `python-dotenv`.
