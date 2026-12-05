"""Combine the original verified pilot with a targeted SAgoge training slice."""
import argparse
from pathlib import Path
from common import digest, read_rows, write_rows, write_json
from verify_behavior import extract_svg, svg_policy

REPO = "InternSVG/SAgoge"
SOURCE_FILE = "stage2/animation/text2sani/text2sani_alpaca.jsonl"


def normalize(source, index, revision):
    prompt = source.get("instruction") or source.get("prompt")
    context = source.get("input")
    code = source.get("output") or source.get("completion")
    if not isinstance(prompt, str) or not isinstance(code, str):
        return None
    if isinstance(context, str) and context.strip():
        prompt += "\n" + context
    if "<image>" in prompt or "<video>" in prompt:
        return None
    svg = extract_svg(code)
    if not svg or svg_policy(svg):
        return None
    return {"scene_id": "sagoge_" + digest([prompt, svg])[:20],
            "task_type": "generate", "family": "sourced_animation",
            "prompt": prompt, "completion": svg, "source": REPO,
            "source_url": f"https://huggingface.co/datasets/{REPO}/blob/{revision}/{SOURCE_FILE}",
            "source_line": index, "source_revision": revision,
            "license": "Apache-2.0 (dataset card; verify individual asset provenance)",
            "prompt_origin": "SAgoge source; may be model synthesized",
            "check_spec": None}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pilot", default="pilot_data/pilot_30.jsonl")
    p.add_argument("--sagoge", type=int, default=100, help="Desired verified SAgoge rows (0 for pilot only)")
    p.add_argument("--local-sagoge", help="Use a locally downloaded text2sani JSONL")
    p.add_argument("--revision", default="main")
    p.add_argument("--max-candidates", type=int, default=500)
    args = p.parse_args()
    pilot = list(read_rows(args.pilot))
    if not pilot or any(r.get("verification_status") != "behavior_verified_pass" for r in pilot):
        raise ValueError("Run the procedural pilot first.")
    pilot = [{**r, "split": "train", "license": "Apache-2.0"} for r in pilot]
    selected, logs = [], []
    if args.sagoge:
        revision = args.revision
        if args.local_sagoge:
            path = Path(args.local_sagoge)
            revision = args.revision
        else:
            from huggingface_hub import hf_hub_download, HfApi
            revision = HfApi().repo_info(REPO, repo_type="dataset", revision=revision).sha
            path = hf_hub_download(repo_id=REPO, repo_type="dataset", filename=SOURCE_FILE,
                                   revision=revision, cache_dir="cache/hf")
        from playwright.sync_api import sync_playwright
        from verify_behavior import verify_sample, launch_browser, new_context
        seen = set()
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            context = new_context(browser)
            page = context.new_page()
            for index, source in enumerate(read_rows(path), 1):
                if len(selected) >= args.sagoge or len(logs) >= args.max_candidates:
                    break
                row = normalize(source, index, revision)
                if not row or row["scene_id"] in seen:
                    continue
                seen.add(row["scene_id"])
                result = verify_sample(page, row["completion"])
                logs.append({"scene_id": row["scene_id"], "source_line": index, **result})
                if result["passed"]:
                    selected.append({**row, "split": "train",
                                     "verification_level": result["verification_level"],
                                     "verification_status": result["verification_status"]})
                if len(logs) % 10 == 0:
                    print(f"Audited {len(logs)}, accepted {len(selected)}", flush=True)
            browser.close()
    write_rows("data/seed_original.jsonl", pilot + selected)
    write_rows("data/sagoge_render_audit.jsonl", logs)
    write_json("data/seed_summary.json", {"procedural": len(pilot), "sagoge_accepted": len(selected),
                                         "sagoge_audited": len(logs)})
    print("Original seed:", len(pilot) + len(selected), "rows; SAgoge selected:", len(selected))

if __name__ == "__main__":
    main()
