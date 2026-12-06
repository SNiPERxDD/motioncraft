"""Repair failed adaptations from their verifier diagnostics, re-verify, and fall back to the original.

Each failed adapted row goes to a hosted model with the brief, the failing SVG and the
verifier's diagnostics. The result is rendered again with the source row's own check_spec.
Verified repairs become defect-repair training rows; rows that stay broken keep the original.
Requests are only sent with --run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from common import client, digest, model_dict, read_rows, write_json, write_rows
from verify_behavior import extract_svg, verify_sample, launch_browser, new_context
from playwright.sync_api import sync_playwright
from copy import deepcopy
import xml.etree.ElementTree as ET

INSTRUCTIONS = ("You repair SVG animations. Return one complete, self-contained SVG document and nothing else: "
                "no Markdown fences and no commentary.")
RULES = """Fix only the reported defects. Keep the root viewBox, width and height, every element ID, and the geometry and colors of elements that do not animate.
Keep the intended motion visible and starting within two seconds; never remove the animation.
With calcMode="spline", give one keySplines entry per keyTimes interval, each with four numbers between 0 and 1.
Every begin reference such as step1.end must name an animation ID in the same SVG. Keep shapes inside the viewBox. Produce well-formed XML."""


def diagnostics(result):
    issues = [str(x) for x in (result.get("tier1_issues") or []) + (result.get("behavior_failures") or [])]
    return issues or ["Verification failed without a specific diagnostic"]


def element(svg, el_id):
    """The full markup of the element with this id (self-closing or with children), or None."""
    try:
        root = ET.fromstring(svg or "")
    except (ET.ParseError, TypeError):
        return None
    node = next((node for node in root.iter() if node.get("id") == el_id), None)
    return ET.tostring(node, encoding="unicode") if node is not None else None


def static_fragments(source_svg, spec, issues):
    """Source markup of the static elements the verifier reported as tampered."""
    ids = [i for i in (spec or {}).get("static_ids", []) if any(f"#{i} tampered" in x for x in issues)]
    return {i: frag for i in ids if (frag := element(source_svg, i))}


def restore_static(candidate_svg, fragments):
    """Deterministically put the source markup of tampered static elements back into the candidate."""
    try:
        root = ET.fromstring(candidate_svg or "")
    except (ET.ParseError, TypeError):
        return None
    for el_id, frag in fragments.items():
        try:
            source = ET.fromstring(frag)
        except (ET.ParseError, TypeError):
            return None
        current = next((node for node in root.iter() if node.get("id") == el_id), None)
        if current is None or source.get("id") != el_id:
            return None
        parent = next((node for node in root.iter() if current in list(node)), None)
        if parent is None:
            root = source
        else:
            parent[list(parent).index(current)] = deepcopy(source)
    return ET.tostring(root, encoding="unicode")


def repaired_pool_row(source, adapted, fix):
    """Build a repaired row with the original brief used to produce the repair."""
    return {**{key: value for key, value in adapted.items() if key != "reasoning_trace"},
            "prompt": source["prompt"], "completion": fix["svg"], "pool_origin": "adapted_repaired",
            "repair_method": fix["method"], "repair_round": fix["round"],
            "verification_status": fix["result"]["verification_status"],
            "verification_level": fix["result"]["verification_level"]}


def repair_prompt(brief, svg, issues, fragments=None):
    """brief is the original source brief: adaptation rewrote every prompt, so it is the intent of record."""
    listed = "\n".join(f"- {i[:400]}" for i in issues)
    refs = "".join(f"\nOriginal markup of static element #{k}; keep it exactly:\n{v}\n" for k, v in (fragments or {}).items())
    return (f"Task brief:\n{brief}\n\nCandidate SVG that failed browser verification:\n{svg}\n\n"
            f"Verifier diagnostics:\n{listed}\n{refs}\n{RULES}\n\nReturn the complete corrected SVG.")


def ask(c, model, prompt, max_output_tokens):
    try:
        resp = c.responses.create(model=model, instructions=INSTRUCTIONS, input=prompt, temperature=0,
                                  max_output_tokens=max_output_tokens, store=False)
        return {"completion": resp.output_text or "", "response_id": resp.id,
                "usage": model_dict(getattr(resp, "usage", None))}
    except Exception as exc:
        return {"api_error": f"{type(exc).__name__}: {exc}", "completion": ""}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tag", default="", help="Adaptation variant suffix, e.g. v2 reads data/adapted_raw_v2.jsonl")
    p.add_argument("--seed", default="data/seed_original.jsonl")
    p.add_argument("--model", default="gemma-4-26b-a4b-it")
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--max-output-tokens", type=int, default=8192)
    p.add_argument("--limit", type=int, default=0, help="Repair at most this many failed rows (0 = all)")
    p.add_argument("--run", action="store_true", help="Send inference requests")
    p.add_argument("--run-id", default="", help="Suffix for outputs, so repeated runs never overwrite each other")
    a = p.parse_args()
    suffix = f"_{a.tag}" if a.tag else ""
    out_sfx = suffix + (f"_{a.run_id}" if a.run_id else "")
    from pathlib import Path
    if a.run and Path(f"data/repair_summary{out_sfx}.json").exists():
        raise SystemExit(f"data/repair_summary{out_sfx}.json exists; pass a new --run-id")
    seed = {r["scene_id"]: r for r in read_rows(a.seed)}
    raw = {r["scene_id"]: r for r in read_rows(f"data/adapted_raw{suffix}.jsonl")}
    audit = {d["scene_id"]: d for d in read_rows(f"data/adaption_audit{suffix}.jsonl") if "before" in d}
    failed = [sid for sid in raw if sid in audit and not audit[sid]["after"]["passed"]]
    if a.limit:
        failed = failed[:a.limit]
    print(f"{len(raw)} adapted rows; {len(failed)} failed; up to {a.rounds} rounds = at most "
          f"{len(failed) * a.rounds} requests to {a.model}")
    if not a.run:
        return

    c = client()
    # state per failed row: the current candidate SVG and its latest diagnostics
    current = {sid: {"svg": raw[sid]["completion"], "issues": diagnostics(audit[sid]["after"])} for sid in failed}
    attempts, repaired = [], {}
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        # Re-diagnose with the current verifier; stored audit messages may predate its detail.
        frags, restored = {}, {}
        for sid in failed:
            spec = seed[sid].get("check_spec")
            fresh = verify_sample(page, current[sid]["svg"], spec)
            if not fresh["passed"]:
                current[sid]["issues"] = diagnostics(fresh)
            frags[sid] = static_fragments(seed[sid]["completion"], spec, current[sid]["issues"])
            # Ground-truth-guided salvage: restore tampered static elements from the source, re-verify.
            fixed = restore_static(extract_svg(current[sid]["svg"]) or "", frags[sid]) if frags[sid] else None
            if fixed:
                result = verify_sample(page, fixed, spec)
                attempts.append({"scene_id": sid, "round": 0, "method": "deterministic_static_restore",
                                 "input_issues": current[sid]["issues"], "passed": result["passed"],
                                 "verification_status": result.get("verification_status"),
                                 "after_issues": [] if result["passed"] else diagnostics(result), "completion": fixed})
                print(f"round 0 {sid} {'PASS' if result['passed'] else 'FAIL'} (static restore)", flush=True)
                if result["passed"]:
                    restored[sid] = {"svg": fixed, "round": 0, "result": result, "method": "deterministic_static_restore",
                                     "defect_svg": current[sid]["svg"], "issues": current[sid]["issues"]}
        repaired.update(restored)
        pending = [sid for sid in failed if sid not in restored]
        for rnd in range(1, a.rounds + 1):
            if not pending:
                break
            prompts = {sid: repair_prompt(seed[sid]["prompt"], current[sid]["svg"], current[sid]["issues"],
                                          static_fragments(seed[sid]["completion"], seed[sid].get("check_spec"),
                                                           current[sid]["issues"]))
                       for sid in pending}
            with ThreadPoolExecutor(a.workers) as pool:
                answers = dict(zip(pending, pool.map(
                    lambda sid: ask(c, a.model, prompts[sid], a.max_output_tokens), pending)))
            still = []
            for sid in pending:
                ans = answers[sid]
                frag_given = bool(static_fragments(seed[sid]["completion"], seed[sid].get("check_spec"), current[sid]["issues"]))
                svg = extract_svg(ans["completion"]) if ans["completion"] else ""
                result = verify_sample(page, svg or ans["completion"], seed[sid].get("check_spec")) \
                    if not ans.get("api_error") else {"passed": False, "tier1_issues": [ans["api_error"]]}
                attempts.append({"scene_id": sid, "round": rnd, "method": "model", "source_fragments_given": frag_given,
                                 "input_issues": current[sid]["issues"],
                                 "prompt_sha": digest(prompts[sid]), "passed": result["passed"],
                                 "verification_status": result.get("verification_status"),
                                 "after_issues": [] if result["passed"] else diagnostics(result),
                                 "completion": svg, **{k: ans[k] for k in ("response_id", "usage", "api_error") if k in ans}})
                if result["passed"]:
                    repaired[sid] = {"svg": svg, "round": rnd, "result": result, "method": "model",
                                     "source_fragments_given": frag_given,
                                     "defect_svg": current[sid]["svg"], "issues": current[sid]["issues"]}
                elif svg and not ans.get("api_error"):
                    current[sid] = {"svg": svg, "issues": diagnostics(result)}
                    still.append(sid)
                else:
                    still.append(sid)
                print(f"round {rnd} {sid} {'PASS' if result['passed'] else 'FAIL'}", flush=True)
            pending = still
        browser.close()

    trajectories, final = [], []
    for sid, src in seed.items():
        adapted = raw.get(sid)
        if adapted and sid in audit and audit[sid]["after"]["passed"]:
            final.append({**adapted, "pool_origin": "adapted_verified"})
        elif sid in repaired:
            fix = repaired[sid]
            # The adapted row's reasoning trace explained the broken completion, so it is dropped.
            final.append(repaired_pool_row(seed[sid], adapted, fix))
            trajectories.append({
                "scene_id": f"{sid}_selfrepair{suffix}", "repaired_from": sid, "task_type": "repair",
                "source_task_type": src.get("task_type"), "repair_method": fix["method"],
                "ground_truth_guided": fix["method"] != "model" or fix.get("source_fragments_given", False),
                "family": src.get("family"), "source": f"Adaption adaptation{suffix or '_v1'} failure + verified repair",
                "license": src.get("license"), "split": "train", "check_spec": src.get("check_spec"),
                "prompt": repair_prompt(src["prompt"], fix["defect_svg"], fix["issues"]),
                "completion": fix["svg"], "diagnostics": fix["issues"],
                "verification_status": fix["result"]["verification_status"],
                "verification_level": fix["result"]["verification_level"]})
        else:
            final.append({**src, "pool_origin": "original_fallback"})
    write_rows(f"data/repair_attempts{out_sfx}.jsonl", attempts)
    write_rows(f"data/repair_trajectories{out_sfx}.jsonl", trajectories)
    write_rows(f"data/adapted_repaired_fallback{out_sfx}.jsonl", final)
    by_issue = Counter()
    from audit_adaption import failure_categories
    for sid in failed:
        for cat in failure_categories(audit[sid]["after"]):
            by_issue[(cat, sid in repaired)] += 1
    summary = {"model": a.model, "rounds": a.rounds, "failed_adaptations": len(failed),
               "repaired_verified": len(repaired),
               "repaired_by_round": dict(Counter(f["round"] for f in repaired.values())),
               "repaired_by_method": dict(Counter(f["method"] for f in repaired.values())),
               "ground_truth_guided": sum(f["method"] != "model" or f.get("source_fragments_given", False)
                                          for f in repaired.values()),
               "brief": "original source brief",
               "repaired_behavior_verified": sum(f["result"]["verification_status"] == "behavior_verified_pass"
                                                 for f in repaired.values()),
               "by_failure_category": {cat: {"repaired": by_issue[(cat, True)],
                                             "total": by_issue[(cat, True)] + by_issue[(cat, False)]}
                                       for cat in sorted({k[0] for k in by_issue})},
               "final_pool": dict(Counter(r["pool_origin"] for r in final)),
               "api_errors": sum(1 for x in attempts if x.get("api_error"))}
    write_json(f"data/repair_summary{out_sfx}.json", summary)
    print(summary)


if __name__ == "__main__":
    main()
