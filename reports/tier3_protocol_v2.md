# Tier-3 calibration protocol v2 (declared 2026-12-06 15:18 IST, before viewing any frames-run result)

History: run v1 (video input, 2,002-candidate grid) was fitted and its validation split viewed.
Its per-clip token counts showed short clips reach the judge as ~2 frames; input changed to 12
timestamped low-resolution stills. Because v1 validation was seen, v2 validation is not a fully
blind holdout; this is disclosed.

The following v2 choices were fixed before the frames-run results were inspected:
- Candidate rules: features {communicates_concept, mean_all, min_all, p_issue_none}
  x thresholds {0.35, 0.50, 0.65} x combine {tier3_only, tier1_and_tier3} = 24 candidates.
- Selection: highest balanced accuracy on the calibration split (same hash split as v1);
  ties broken by the order listed above.
- Reported on validation: accuracy, balanced accuracy, precision, recall, specificity of the
  frozen rule; Tier-1-only baseline on the same rows; threshold-free ROC-AUC of every feature.
- Labels are provisional (collected with a preview that modified repeatCount).
