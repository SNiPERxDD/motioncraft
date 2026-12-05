# Validation status

## Verified during preparation

- The two source scripts were extracted directly from Gemini's pasted Python code blocks and retained as the basis of the verifier and pilot.
- The repository's Python files compile.
- 19 browser-independent unit tests pass, covering extraction, declarative SVG policy, duration inference, geometry predicates, missing/hidden elements, unchanged anchors, sequence/stagger logic, Tier 1 telemetry, image differences, 30-row pilot allocation, distinct held-out case construction, source normalization, immutable lineage and matched retrieval-pool sizing.
- The Adaption request shapes were checked against the official Python quickstart, Adaptive Data API, Invent guide, dataset export schema and Responses API documentation.

## Pending local integration

The workspace did not have a usable Chromium binary. Installing Playwright Chromium returned HTTP 403 from the download host, so the full render pilot, held-out reference rendering and live end-to-end tests could not be executed here. No Adaption API key was present. Neither source downloads nor billable platform/inference jobs were launched.

Run `python preflight.py` and `python pilot_procedural.py` locally to establish the first actual browser evidence. SDK and export schemas are based on documentation; platform authentication, exact source rows, export lineage and billing remain to be validated with the account. Unmatched export rows are written to a quarantine JSONL rather than silently treated as verified.

The unit test result is not an animation benchmark result. The generated files, platform metrics and gallery represent observations from local runs.
