"""Normalize platform exports, preserve lineage, compare source and adapted render results."""
import argparse
import re
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET
from common import digest, read_rows, write_rows, write_json
from verify_behavior import verify_sample, launch_browser, new_context
from playwright.sync_api import sync_playwright


def nonempty(row, *fields):
    return next((row[f] for f in fields if isinstance(row.get(f), str) and row[f].strip()), None)


def match_export(row, by_id, by_pair):
    # Export columns vary by recipe; source columns, not rewritten text, identify the original.
    prompt = nonempty(row, "original_prompt", "prompt")
    completion = nonempty(row, "original_completion", "completion")
    source_id = row.get("scene_id")
    if isinstance(source_id, str) and source_id in by_id:
        candidate = by_id[source_id]
        if (prompt is None or prompt == candidate["prompt"]) and (completion is None or completion == candidate["completion"]):
            return candidate
    if prompt is not None and completion is not None:
        matches = by_pair.get(digest([prompt, completion]), [])
        if len(matches) == 1:
            return matches[0]
    return None


FAILURE_CATEGORIES = [
    ("keysplines_out_of_range", ("keySplines",)),
    ("invalid_xml_or_missing_svg", ("Invalid SVG XML", "Invalid or missing XML", "No SVG root")),
    ("static_element_tampered", ("tampered vs immutable",)),
    ("broken_event_chain", ("#step2", "#step1")),
    ("no_motion", ("No visual or DOM motion",)),
    ("blank_render", ("frames are blank",)),
    ("out_of_bounds", ("outside viewBox",)),
]


def failure_categories(result):
    """Group one failed verification into named categories, once per category."""
    text = " ".join(str(x) for x in (result.get("tier1_issues") or []) + (result.get("behavior_failures") or []))
    found = [name for name, needles in FAILURE_CATEGORIES if any(n in text for n in needles)]
    return found or ["other"]


def root_frame(svg):
    """The root viewBox (as numbers) and width/height; adaptation should leave these unchanged."""
    def values(root):
        raw = root.attrib.get("viewBox")
        try:
            viewbox = tuple(float(value) for value in re.split(r"[\s,]+", raw.strip())) if raw else None
            if viewbox and len(viewbox) != 4:
                viewbox = None
        except ValueError:
            viewbox = None
        size = tuple(_normalize_dimension(root.attrib.get(key)) for key in ("width", "height"))
        return viewbox, size

    try:
        root = ET.fromstring(svg or "")
        return values(root) if root.tag.split("}")[-1] == "svg" else (None, (None, None))
    except (ET.ParseError, TypeError):
        tag = re.search(r"<svg\b[^>]*>", svg or "", re.I)
        attrs = dict((key, value) for key, _, value in re.findall(r"([\w:-]+)\s*=\s*(['\"])(.*?)\2", tag.group(0))) if tag else {}
        class Root:
            attrib = attrs
        return values(Root())


def _normalize_dimension(value):
    if value is None:
        return None
    match = re.fullmatch(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z%]*)\s*", value)
    return (float(match.group(1)), match.group(2).lower()) if match else value.strip()


def shape_count(svg):
    names = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "use"}
    try:
        return sum(element.tag.split("}")[-1] in names for element in ET.fromstring(svg or "").iter())
    except (ET.ParseError, TypeError):
        return len(re.findall(r"<(?:path|rect|circle|ellipse|line|polyline|polygon|text|use)\b", svg or "", re.I))


def fidelity(source_svg, adapted_svg):
    """Structural faithfulness to the source artwork; Tier 1 and Tier 2 do not check this."""
    (vb_s, size_s), (vb_a, size_a) = root_frame(source_svg), root_frame(adapted_svg)
    return {"viewbox_preserved": vb_s == vb_a, "size_preserved": size_s == size_a,
            "shape_count_preserved": shape_count(source_svg) == shape_count(adapted_svg)}


def build_adapted_row(original, export, completion):
    row = {k: v for k, v in original.items() if k != "human_verified"}
    row.update(prompt=nonempty(export, "enhanced_prompt") or original["prompt"],
               completion=completion, adapted_from=original["scene_id"],
               source_human_verified=bool(original.get("human_verified")),
               adapted_human_verified=False)
    if nonempty(export, "reasoning_trace"):
        row["reasoning_trace"] = export["reasoning_trace"]
    return row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", default="data/seed_original.jsonl")
    p.add_argument("--adapted", default="data/adaption_adapt_export.jsonl")
    p.add_argument("--invented", default="data/adaption_invent_export.jsonl")
    p.add_argument("--tag", default="", help="Suffix for output files, e.g. v2; skips Invent unless --invented is given")
    args = p.parse_args()
    suffix = f"_{args.tag}" if args.tag else ""
    if args.tag and args.invented == p.get_default("invented"):
        args.invented = ""
    seed = list(read_rows(args.seed))
    by_id = {r["scene_id"]: r for r in seed}
    by_pair = {}
    for r in seed:
        by_pair.setdefault(digest([r["prompt"], r["completion"]]), []).append(r)
    raw, verified, diagnostics, unmatched, paired, invent_raw, invent_verified = [], [], [], [], [], [], []
    seen = set()
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        for index, export in enumerate(read_rows(args.adapted), 1):
            original = match_export(export, by_id, by_pair)
            completion = nonempty(export, "enhanced_completion")
            if not original or not completion or original["scene_id"] in seen:
                unmatched.append({"export_line": index, "reason": "Missing enhancement, ambiguous lineage, or duplicate source ID", "row": export})
                continue
            seen.add(original["scene_id"])
            row = build_adapted_row(original, export, completion)
            # The source check_spec is retained from the local manifest, not from the export.
            before = verify_sample(page, original["completion"], original.get("check_spec"))
            after = verify_sample(page, completion, original.get("check_spec"))
            row.update(verification_status=after["verification_status"], verification_level=after["verification_level"])
            raw.append(row)
            if after["passed"]:
                verified.append(row)
            paired.append({"scene_id": row["scene_id"], "before": before["passed"], "after": after["passed"],
                           **fidelity(original["completion"], completion),
                           "level": after["verification_level"], "prompt_changed": row["prompt"] != original["prompt"]})
            diagnostics.append({"scene_id": row["scene_id"], "before": before, "after": after})
            if len(raw) % 10 == 0:
                print(f"Paired audits: {len(raw)}; accepted {len(verified)}", flush=True)
        if args.invented and Path(args.invented).exists():
            for index, export in enumerate(read_rows(args.invented), 1):
                prompt = nonempty(export, "enhanced_prompt")
                completion = nonempty(export, "enhanced_completion")
                if not prompt or not completion:
                    unmatched.append({"export_line": index, "reason": "Invalid Invent row", "row": export})
                    continue
                row = {"scene_id": "invent_" + digest([prompt, completion])[:20],
                       "prompt": prompt, "completion": completion, "task_type": "unspecified",
                       "family": "invent", "split": "train", "source": "Adaption Invent",
                       "license": "Review platform output rights before publishing", "check_spec": None}
                result = verify_sample(page, completion)
                row.update(verification_status=result["verification_status"], verification_level=result["verification_level"])
                invent_raw.append(row)
                if result["passed"]:
                    invent_verified.append(row)
                diagnostics.append({"scene_id": row["scene_id"], "after": result})
        browser.close()
    for name, rows in [("adapted_raw", raw), ("adapted_verified", verified), ("invented_raw", invent_raw),
                       ("invented_render_verified", invent_verified), ("adaption_audit", diagnostics),
                       ("adaption_unmatched", unmatched), ("paired_results", paired)]:
        write_rows(f"data/{name}{suffix}.jsonl", rows)
    write_rows(f"data/combined_verified{suffix}.jsonl", verified + invent_verified)
    transitions = Counter(f"{r['before']}->{r['after']}" for r in paired)
    summary = {"source_rows": len(seed), "paired_rows": len(paired), "unmatched_rows": len(unmatched),
               "paired_transitions": dict(transitions), "adapted_accepted": len(verified),
               "adapted_behavior_verified": sum(r["verification_status"] == "behavior_verified_pass" for r in verified),
               "invented_rows": len(invent_raw), "invented_render_verified": len(invent_verified),
               "adapted_failure_categories": dict(Counter(
                   c for d in diagnostics if "before" in d and not d["after"]["passed"]
                   for c in failure_categories(d["after"]))),
               "fidelity": {group: {key: sum(r[key] for r in rows_) for key in ("viewbox_preserved", "size_preserved", "shape_count_preserved")}
                            | {"n": len(rows_)}
                            for group, rows_ in (("all_adapted", paired), ("accepted", [r for r in paired if r["after"]]),
                                                 ("accepted_sagoge", [r for r in paired if r["after"] and r["scene_id"].startswith("sagoge")]))},
               "median_completion_chars": sorted(len(r["completion"]) for r in raw)[len(raw) // 2] if raw else None}
    write_json(f"data/audit_summary{suffix}.json", summary)
    print(summary)

if __name__ == "__main__":
    main()
