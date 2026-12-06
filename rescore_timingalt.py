"""Rescore compound V2 results under arrival timing and re-verify retrieval pools."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from playwright.sync_api import sync_playwright

from common import read_rows, write_rows
from verify_behavior import _grade_sample, _probe_sample, launch_browser, new_context, verify_sample

CONDITIONS = ("A", "B", "E1", "E2", "F", "G")
COMPOSITIONS = ("crane", "pipeline", "planetary", "stepper")
PAIRS = (("B", "A"), ("E2", "B"), ("E1", "B"), ("E2", "F"), ("F", "G"), ("E1", "E2"))
PASS_STATUSES = {"render_verified_pass", "behavior_verified_pass"}


def two_sided_sign_test(left_wins, right_wins):
    n = left_wins + right_wins
    if n == 0:
        return 1.0
    k = min(left_wins, right_wins)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n))


def fmt_p(p):
    if p >= 0.9995:
        return "1"
    return f"{p:.3f}"


def rescore_runs(page, tasks):
    mismatches = []
    all_rows = []
    for run_num in (1, 2, 3):
        in_path = Path(f"eval/compound_results_v2_r{run_num}.jsonl")
        out_path = Path(f"eval/compound_results_v2_r{run_num}_timingalt.jsonl")
        rescored = []
        for row in read_rows(in_path):
            spec = tasks[row["scene_id"]]
            base, samples, times = _probe_sample(page, row["completion"], spec)
            default_res = _grade_sample(base, samples, times, spec, timing_mode="default")
            alt_res = _grade_sample(base, samples, times, spec, timing_mode="arrival")
            if default_res["passed"] != row["passed"]:
                mismatches.append({
                    "run": run_num,
                    "scene_id": row["scene_id"],
                    "condition": row["condition"],
                    "stored_passed": row["passed"],
                    "default_passed": default_res["passed"],
                    "stored_failures": row.get("behavior_failures", []),
                    "default_failures": default_res["behavior_failures"],
                })
            out_row = {
                **row,
                "run": run_num,
                "stored_passed": row["passed"],
                "default_passed": default_res["passed"],
                "timingalt_passed": alt_res["passed"],
                "verdict_changed": default_res["passed"] != alt_res["passed"],
                "default_verifier": default_res,
                "timingalt_verifier": alt_res,
            }
            rescored.append(out_row)
            all_rows.append(out_row)
        write_rows(out_path, rescored)
    return all_rows, mismatches


def render_timingalt_markdown(all_rows, task_order, mismatches):
    lines = [
        "# Compound Benchmark V2 results — alternative arrival-timing predicate (gemma-4-26b-a4b-it, 3 runs)",
        "",
        "Benchmark: eval/heldout_compound_v2.jsonl (24 tasks, frozen before inference). Matched-source retrieval, k=3.",
        "Rescored from saved completions in eval/compound_results_v2_r{1,2,3}.jsonl (432 rows; no inference calls) into eval/compound_results_v2_r{1,2,3}_timingalt.jsonl.",
        f"Default-verifier reproduction check: {len(all_rows) - len(mismatches)}/{len(all_rows)} matched stored `passed` ({len(mismatches)} mismatches).",
        "",
        "| Condition | Run 1 | Run 2 | Run 3 | Mean pass rate | Mean input tokens |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cond in CONDITIONS:
        r_counts = [
            sum(1 for r in all_rows if r["condition"] == cond and r["run"] == n and r["timingalt_passed"])
            for n in (1, 2, 3)
        ]
        cr = [r for r in all_rows if r["condition"] == cond]
        mean_pct = round(100 * sum(1 for r in cr if r["timingalt_passed"]) / len(cr))
        toks = [r["usage"]["input_tokens"] for r in cr if isinstance(r.get("usage"), dict) and "input_tokens" in r["usage"]]
        mean_tok = round(sum(toks) / len(toks)) if toks else 0
        lines.append(f"| {cond} | {r_counts[0]} | {r_counts[1]} | {r_counts[2]} | {mean_pct}% | {mean_tok} |")

    lines.extend([
        "",
        "## Paired comparisons across the 24 tasks (passes summed over 3 runs; two-sided sign test)",
        "",
        "| Pair | Tasks where left wins | Tasks where right wins | p |",
        "|---|---:|---:|---:|",
    ])
    for left, right in PAIRS:
        lw = rw = 0
        for tid in task_order:
            ls = sum(1 for r in all_rows if r["scene_id"] == tid and r["condition"] == left and r["timingalt_passed"])
            rs = sum(1 for r in all_rows if r["scene_id"] == tid and r["condition"] == right and r["timingalt_passed"])
            if ls > rs:
                lw += 1
            elif rs > ls:
                rw += 1
        p = two_sided_sign_test(lw, rw)
        lines.append(f"| {left} vs {right} | {lw} | {rw} | {fmt_p(p)} |")

    lines.extend([
        "",
        "## By composition (passes out of 18)",
        "",
        "| Composition | A | B | E1 | E2 | F | G |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for comp in COMPOSITIONS:
        vals = [
            sum(1 for r in all_rows if r["composition"] == comp and r["condition"] == cond and r["timingalt_passed"])
            for cond in CONDITIONS
        ]
        lines.append(f"| {comp} | " + " | ".join(str(v) for v in vals) + " |")

    lines.extend([
        "",
        "## By task type (passes out of 36)",
        "",
        "| Task type | A | B | E1 | E2 | F | G |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for ttype in ("generate", "repair"):
        vals = [
            sum(1 for r in all_rows if r["task_type"] == ttype and r["condition"] == cond and r["timingalt_passed"])
            for cond in CONDITIONS
        ]
        lines.append(f"| {ttype} | " + " | ".join(str(v) for v in vals) + " |")

    lines.extend([
        "",
        "## Per task (passes out of 3)",
        "",
        "| Task | A | B | E1 | E2 | F | G |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for tid in task_order:
        vals = [
            sum(1 for r in all_rows if r["scene_id"] == tid and r["condition"] == cond and r["timingalt_passed"])
            for cond in CONDITIONS
        ]
        lines.append(f"| {tid} | " + " | ".join(str(v) for v in vals) + " |")

    changed = [r for r in all_rows if r["verdict_changed"]]
    lines.extend([
        "",
        f"## Verdict changes ({len(changed)} rows out of {len(all_rows)})",
        "",
        "| Task | Condition | Run | Old verdict | Old failure | New verdict |",
        "|---|---|---:|---|---|---|",
    ])
    for r in changed:
        old_v = "PASS" if r["default_passed"] else "FAIL"
        new_v = "PASS" if r["timingalt_passed"] else "FAIL"
        old_fail = "; ".join(r["default_verifier"]["behavior_failures"]) or "none"
        lines.append(f"| {r['scene_id']} | {r['condition']} | {r['run']} | {old_v} | {old_fail} | {new_v} |")

    if not changed:
        lines.append("| (none) | - | - | - | - | - |")

    return "\n".join(lines) + "\n"


def reverify_pools(page):
    pool_specs = (
        ("pool_e1", Path("data/pool_e1.jsonl"), Path("data/pool_e1_finalverifier.jsonl")),
        ("pool_e2", Path("data/pool_e2.jsonl"), Path("data/pool_e2_finalverifier.jsonl")),
        ("pool_f", Path("data/pool_f.jsonl"), Path("data/pool_f_finalverifier.jsonl")),
    )
    summary = {}
    failed_rows = []
    for name, in_path, out_path in pool_specs:
        out_rows = []
        origin_stats = Counter()
        origin_hist_pass = Counter()
        origin_final_pass = Counter()
        origin_tier1_pass = Counter()
        origin_tier2_pass = Counter()
        for row in read_rows(in_path):
            res = verify_sample(page, row["completion"], row.get("check_spec"))
            origin = row.get("pool_origin", "unknown")
            hist_status = row.get("verification_status")
            hist_pass = hist_status in PASS_STATUSES
            origin_stats[origin] += 1
            origin_hist_pass[origin] += int(hist_pass)
            origin_final_pass[origin] += int(res["passed"])
            origin_tier1_pass[origin] += int(bool(res["tier1_pass"]))
            origin_tier2_pass[origin] += int(bool(res["tier2_pass"]))
            out_row = {
                "scene_id": row["scene_id"],
                "task_type": row.get("task_type"),
                "pool_origin": origin,
                "repair_method": row.get("repair_method"),
                "historical_status": hist_status,
                "historical_passed": hist_pass,
                **res,
            }
            out_rows.append(out_row)
            if not res["passed"]:
                failed_rows.append({
                    "pool": name,
                    "scene_id": row["scene_id"],
                    "pool_origin": origin,
                    "historical_status": hist_status,
                    "tier1_pass": res["tier1_pass"],
                    "tier2_pass": res["tier2_pass"],
                    "failures": res["behavior_failures"] or res["tier1_issues"],
                })
        write_rows(out_path, out_rows)
        summary[name] = {
            "total_rows": len(out_rows),
            "historical_passed": sum(origin_hist_pass.values()),
            "finalverifier_passed": sum(origin_final_pass.values()),
            "by_origin": {
                origin: {
                    "rows": origin_stats[origin],
                    "historical_passed": origin_hist_pass[origin],
                    "finalverifier_passed": origin_final_pass[origin],
                    "tier1_passed": origin_tier1_pass[origin],
                    "tier2_passed": origin_tier2_pass[origin],
                }
                for origin in sorted(origin_stats)
            },
        }
    return summary, failed_rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-rescore", action="store_true")
    parser.add_argument("--skip-pools", action="store_true")
    args = parser.parse_args()

    bench = list(read_rows("eval/heldout_compound_v2.jsonl"))
    tasks = {row["scene_id"]: row["check_spec"] for row in bench}
    task_order = [row["scene_id"] for row in bench]

    output = {}
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        if not args.skip_rescore:
            all_rows, mismatches = rescore_runs(page, tasks)
            md = render_timingalt_markdown(all_rows, task_order, mismatches)
            Path("runs/compound_v2_timingalt.md").write_text(md)
            output["rescore"] = {
                "total_rows": len(all_rows),
                "mismatches": mismatches,
                "changed_count": sum(1 for r in all_rows if r["verdict_changed"]),
            }
        if not args.skip_pools:
            pool_summary, failed_rows = reverify_pools(page)
            output["pools"] = pool_summary
            output["pool_failures"] = failed_rows
        browser.close()

    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
