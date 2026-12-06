"""Grade the confirmatory Compound V2 rerun with both timing predicates (no inference)."""
import json
from collections import defaultdict
from pathlib import Path

import rescore_timingalt as rt


def main():
    bench = list(rt.read_rows("eval/heldout_compound_v2.jsonl"))
    tasks = {row["scene_id"]: row["check_spec"] for row in bench}
    counts = defaultdict(lambda: {"n": 0, "default": 0, "arrival": 0, "stored_mismatch": 0})
    per_run = defaultdict(lambda: {"n": 0, "default": 0, "arrival": 0})
    with rt.sync_playwright() as pw:
        page = rt.new_context(rt.launch_browser(pw)).new_page()
        for run_num in (1, 2, 3):
            path = Path(f"eval/compound_results_v2_confirm_r{run_num}.jsonl")
            if not path.exists():
                continue
            out = []
            for row in rt.read_rows(path):
                spec = tasks[row["scene_id"]]
                base, samples, times = rt._probe_sample(page, row["completion"], spec)
                d = rt._grade_sample(base, samples, times, spec, timing_mode="default")["passed"]
                a = rt._grade_sample(base, samples, times, spec, timing_mode="arrival")["passed"]
                c = counts[row["condition"]]
                c["n"] += 1; c["default"] += int(d); c["arrival"] += int(a)
                c["stored_mismatch"] += int(d != row["passed"])
                pr = per_run[f"r{run_num}:{row['condition']}"]
                pr["n"] += 1; pr["default"] += int(d); pr["arrival"] += int(a)
                out.append({**row, "run": run_num, "default_passed": d, "arrival_passed": a})
            rt.write_rows(Path(f"eval/compound_results_v2_confirm_r{run_num}_graded.jsonl"), out)
    summary = {"pooled": dict(counts), "per_run": dict(per_run)}
    Path("eval/compound_confirm_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for cond in ["A", "B", "E1", "E2", "F", "G"]:
        c = counts.get(cond)
        if c and c["n"]:
            print(f"{cond}: n={c['n']} default={c['default']/c['n']:.0%} arrival={c['arrival']/c['n']:.0%}")


if __name__ == "__main__":
    main()
