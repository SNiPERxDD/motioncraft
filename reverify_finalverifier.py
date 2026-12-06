"""Recheck existing local datasets without changing their source files."""
import json
from pathlib import Path

from common import read_rows, write_json, write_rows
from render_clips import human_labeled_items
from verify_behavior import launch_browser, new_context, verify_sample
from playwright.sync_api import sync_playwright

OUTPUTS = (
    Path("data/seed_original_finalverifier.jsonl"),
    Path("data/sagoge_tier1_finalverifier.jsonl"),
    Path("data/invented_raw_finalverifier.jsonl"),
    Path("eval/heldout_finalverifier.jsonl"),
    Path("eval/heldout_compound_v2_finalverifier.jsonl"),
    Path("eval/downstream_results_finalverifier.jsonl"),
    Path("data/tier1_human_agreement_finalverifier.json"),
    Path("runs/reverification_finalverifier_summary.json"),
)
PASS_STATUSES = {"render_verified_pass", "behavior_verified_pass"}


def count_results(rows, key="passed"):
    values = [row.get("finalverifier", row) for row in rows]
    return {"rows": len(rows), "passed": sum(bool(row.get(key)) for row in values),
            "failed": sum(not bool(row.get(key)) for row in values),
            "tier1_passed": sum(bool(row.get("tier1_pass")) for row in values),
            "tier2_passed": sum(bool(row.get("tier2_pass")) for row in values)}


def agreement(rows, verdict_key):
    pairs = [(bool(row[verdict_key]), row["human_label"] == "good") for row in rows]
    tp = sum(verdict and label for verdict, label in pairs)
    tn = sum(not verdict and not label for verdict, label in pairs)
    fp = sum(verdict and not label for verdict, label in pairs)
    fn = sum(not verdict and label for verdict, label in pairs)
    sensitivity = tp / (tp + fn) if tp + fn else None
    specificity = tn / (tn + fp) if tn + fp else None
    return {"n": len(pairs), "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "agreement_rate": round((tp + tn) / len(pairs), 4) if pairs else None,
            "balanced_accuracy": round((sensitivity + specificity) / 2, 4)
            if sensitivity is not None and specificity is not None else None}


def old_pass(row):
    return row.get("verification_status") in PASS_STATUSES


def main():
    seed = list(read_rows("data/seed_original.jsonl"))
    invented = list(read_rows("data/invented_raw.jsonl"))
    heldout = list(read_rows("eval/heldout.jsonl")) if Path("eval/heldout.jsonl").exists() else []
    heldout_v2 = list(read_rows("eval/heldout_compound_v2.jsonl"))
    downstream = list(read_rows("eval/downstream_results.jsonl")) if Path("eval/downstream_results.jsonl").exists() else []
    heldout_specs = {row["scene_id"]: row["check_spec"] for row in heldout}
    heldout_v2_specs = {row["scene_id"]: row["check_spec"] for row in heldout_v2}
    downstream_specs = {**heldout_specs}
    labels = json.loads(Path("data/human_triage.json").read_text())
    old_human = {row["scene_id"]: row for row in read_rows("data/sagoge_render_audit.jsonl")}

    human_rows = {row["scene_id"]: row for row in human_labeled_items()
                  if row["scene_id"] in labels}
    missing_human = set(labels) - human_rows.keys()
    if missing_human or len(human_rows) != len(labels):
        raise ValueError(f"Triage source returned {len(human_rows)}/{len(labels)} labeled SVGs; "
                         f"missing IDs: {', '.join(sorted(missing_human))}")
    human_results = []

    seed_results, invented_results, heldout_results, heldout_v2_results, downstream_results = [], [], [], [], []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        for row in seed:
            result = verify_sample(page, row["completion"], row.get("check_spec"))
            seed_results.append({"scene_id": row["scene_id"], "task_type": row.get("task_type"), **result,
                                 "historical_status": row.get("verification_status")})
        for scene_id, row in human_rows.items():
            result = verify_sample(page, row["completion"])
            old = old_human.get(scene_id, {})
            human_results.append({"scene_id": scene_id, "human_label": labels[scene_id]["label"],
                                  "historical_tier1_pass": old.get("tier1_pass"),
                                  "finalverifier_tier1_pass": result["tier1_pass"],
                                  "verification_status": result["verification_status"]})
        for row in invented:
            result = verify_sample(page, row["completion"], row.get("check_spec"))
            invented_results.append({"scene_id": row["scene_id"], "historical_status": row.get("verification_status"),
                                     **result})
        for row in heldout:
            result = verify_sample(page, row["completion"], row.get("check_spec"))
            heldout_results.append({"scene_id": row["scene_id"], "task_type": row["task_type"], **result})
        for row in heldout_v2:
            result = verify_sample(page, row["completion"], row.get("check_spec"))
            heldout_v2_results.append({"scene_id": row["scene_id"], "task_type": row["task_type"], **result})
        for row in downstream:
            spec = downstream_specs.get(row["scene_id"])
            result = verify_sample(page, row["completion"], spec)
            downstream_results.append({"scene_id": row["scene_id"], "task_type": row.get("task_type"),
                                       "condition": row.get("condition"), "completion": row["completion"],
                                       "historical": {key: row.get(key) for key in
                                                      ("passed", "tier1_pass", "tier2_pass", "verification_status")},
                                       "finalverifier": result})
        browser.close()

    old_agreement = agreement([{"human_label": labels[scene_id]["label"],
                                "old_tier1_pass": bool(old_human[scene_id].get("tier1_pass"))}
                               for scene_id in labels if scene_id in old_human], "old_tier1_pass")
    new_agreement = agreement(human_results, "finalverifier_tier1_pass")
    historical_downstream = {"rows": len(downstream), "passed": sum(bool(row.get("passed")) for row in downstream),
                             "tier1_passed": sum(bool(row.get("tier1_pass")) for row in downstream),
                             "tier2_passed": sum(bool(row.get("tier2_pass")) for row in downstream)}
    current_downstream = count_results(downstream_results)
    downstream_by_condition = {}
    for condition in sorted({row.get("condition") for row in downstream_results}):
        group = [row for row in downstream_results if row.get("condition") == condition]
        downstream_by_condition[condition] = {"historical": {"passed": sum(bool(row["historical"].get("passed")) for row in group),
                                                               "rows": len(group)},
                                              "finalverifier": count_results(group)}
    compound_manifest = json.loads(Path("eval/heldout_compound_v2.jsonl.manifest.json").read_text())
    old_v2_ref = {row["scene_id"]: row["reference_passed"] for row in compound_manifest["verification"]}
    old_heldout_manifest = json.loads(Path("eval/heldout.jsonl.manifest.json").read_text()) if heldout else {"verification": []}
    old_heldout_ref = {row["scene_id"]: row["reference"]["passed"] for row in old_heldout_manifest["verification"]}

    write_rows(OUTPUTS[0], seed_results)
    write_rows(OUTPUTS[1], human_results)
    write_rows(OUTPUTS[2], invented_results)
    write_rows(OUTPUTS[3], heldout_results)
    write_rows(OUTPUTS[4], heldout_v2_results)
    write_rows(OUTPUTS[5], downstream_results)
    write_json(OUTPUTS[6], {"historical_all_129": old_agreement,
                            "finalverifier_all_129": new_agreement,
                            "human_label_rows": len(labels), "completions_available": len(human_results),
                            "completions_missing": len(missing_human),
                            "source": "triage_server.load_items via render_clips.human_labeled_items (group=sagoge)"})
    summary = {
        "seed_original": {"historical_passed": sum(old_pass(row) for row in seed),
                          "finalverifier": count_results(seed_results)},
        "human_sagoge": {"historical": old_agreement, "finalverifier": new_agreement,
                         "labeled_rows": len(labels), "available_rows": len(human_results),
                         "missing_completions": len(missing_human)},
        "invented_v1": {"historical_passed": sum(old_pass(row) for row in invented),
                        "finalverifier": count_results(invented_results)},
        "heldout_v1_reference": {"historical_passed": sum(old_heldout_ref.values()),
                                 "finalverifier": count_results(heldout_results)},
        "heldout_compound_v2_reference": {"historical_passed": sum(old_v2_ref.values()),
                                           "finalverifier": count_results(heldout_v2_results)},
        "downstream_results": {"historical": historical_downstream,
                               "finalverifier": current_downstream,
                               "by_condition": downstream_by_condition},
        "human_sagoge_source": "triage_server.load_items via render_clips.human_labeled_items (group=sagoge)",
    }
    write_json(OUTPUTS[7], summary)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
