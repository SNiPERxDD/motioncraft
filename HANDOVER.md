# HANDOVER — MotionCraft

## Current state

- **State 2026-12-06.** `.venv` and its matching Playwright Chromium build are ready. `.env` remains ignored and uncommitted.
- **Validation.** 27 unit tests pass. Chromium smoke covered original-SVG playback, pause, scrub, replay, whole-scene loop, chain-first filtering, and serialized label saves. No billable jobs were launched.
- **Triage playback.** Previews retain original SVG timing. `infer_timeline_duration` resolves SMIL `.end` and `.repeat(n)` begin chains and caps the whole-scene timeline at 40 seconds; verifier sampling keeps its prior 12-second cap. The accepted-chain filter shows all accepted SAgoge items and sorts dependent-event rows first.
- **Provenance.** `seed_original.jsonl` has 116 unique IDs and no `/blob/cached/` URLs. The three requested seed files have restored provenance; ten good-all rows absent from the backup use its single consistent SAgoge revision and source URL. The prior agreement metrics are preserved in `data/tier1_human_agreement_provisional.json`.
- **Preserved inputs.** The requested `pilot_data/`, benchmark files, backup/audit JSONL, human triage labels, and `.env` were left untouched.
- **Local outputs.** `pilot_data/` and `eval/` contain generated results and remain untracked.

## Next steps

- Follow `README.md`; start with `./.venv/bin/python prepare_seed.py --sagoge 0` for a procedural-only seed.
- Review estimates before adding `--run` to adaptation or inference commands; that flag launches platform jobs.
- Use `./.venv/bin/python`; the system Python lacks `python-dotenv`.
