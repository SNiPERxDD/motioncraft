"""Evaluate compound tasks with fixed source-matched retrieval IDs."""
import argparse
from collections import Counter
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path

from common import client, digest, read_rows, write_json, write_rows
from evaluate import INSTRUCTIONS, request_and_verify, retrieve, text_example
from verify_behavior import launch_browser, new_context
from playwright.sync_api import sync_playwright

POOL_FLAGS = ("B", "E1", "E2", "F", "G")
GOOD_ORIGINS = {"adapted_verified": "adapted", "adapted_repaired": "repaired",
                "original_fallback": "fallback", "original": "original"}


def token_estimate(text):
    """Estimate tokens without adding a model-specific tokenizer dependency."""
    return math.ceil(len(text) / 4)


def eligible_pools(paths, max_example_chars):
    """Return length-filtered pools and IDs shared by every supplied pool."""
    pools = {}
    for label, path in paths.items():
        rows = list(read_rows(path))
        pool = {}
        for row in rows:
            scene_id = row.get("scene_id")
            if not scene_id or scene_id in pool:
                raise ValueError(f"{label} has a missing or duplicate scene_id")
            if not row.get("prompt") or not row.get("completion") or len(text_example(row)) > max_example_chars:
                continue
            row = {**row}
            row.setdefault("pool_origin", "original" if label == "B" else "original_fallback")
            pool[scene_id] = row
        pools[label] = pool
    common_ids = set.intersection(*(set(pool) for pool in pools.values()))
    if not common_ids:
        raise ValueError("No shared source IDs remain after the example length filter.")
    return pools, common_ids


def matched_examples(task, pools, common_ids, k):
    """Retrieve using B prompts once, then substitute each pool's matching rows."""
    candidates = [pools["B"][scene_id] for scene_id in common_ids]
    chosen = retrieve(task["prompt"], candidates, min(k, len(candidates)))
    ids = [row["scene_id"] for row in chosen]
    return {label: [pool[scene_id] for scene_id in ids] for label, pool in pools.items()}, ids


def input_prompt(task, examples):
    example_text = "\n\n".join(text_example(row) for row in examples)
    prompt = (example_text + "\n\n" if example_text else "") + "Current task:\n" + task["prompt"]
    return prompt, len(example_text)


def retrieved_origins(examples):
    counts = Counter(GOOD_ORIGINS.get(row.get("pool_origin"), "original") for row in examples)
    return {name: counts[name] for name in ("adapted", "repaired", "fallback", "original")}


def actual_input_tokens(row):
    usage = row.get("usage") or {}
    if not isinstance(usage, dict):
        return None
    for key in ("input_tokens", "prompt_tokens", "total_input_tokens"):
        if isinstance(usage.get(key), (int, float)):
            return usage[key]
    return None


def metrics(rows):
    completed = [row for row in rows if isinstance(row.get("passed"), bool) and not row.get("api_error")]
    tokens = [actual_input_tokens(row) for row in completed]
    tokens = [value for value in tokens if value is not None]
    origins = Counter()
    for row in rows:
        origins.update(row.get("retrieved_origin_counts", {}))
    estimates = [row["input_tokens_estimate"] for row in rows if "input_tokens_estimate" in row]
    chars = [row["retrieved_characters"] for row in rows if "retrieved_characters" in row]
    return {"tasks": len(rows), "passed": sum(row["passed"] for row in completed),
            "evaluated": len(completed),
            "pass_rate": sum(row["passed"] for row in completed) / len(completed) if completed else None,
            "mean_actual_input_tokens": sum(tokens) / len(tokens) if tokens else None,
            "mean_input_tokens_estimate": round(sum(estimates) / len(estimates), 1) if estimates else None,
            "mean_retrieved_chars": round(sum(chars) / len(chars), 1) if chars else None,
            "retrieved_examples": {name: origins[name] for name in ("adapted", "repaired", "fallback", "original")}}


def summarize(rows, conditions):
    summary = {}
    for condition in conditions:
        group = [row for row in rows if row["condition"] == condition]
        summary[condition] = metrics(group)
        summary[condition]["by_task_type"] = {
            task_type: metrics([row for row in group if row.get("task_type") == task_type])
            for task_type in ("generate", "repair")}
        compositions = sorted({row.get("composition") for row in group if row.get("composition")})
        summary[condition]["by_composition"] = {
            composition: metrics([row for row in group if row.get("composition") == composition])
            for composition in compositions}
    summary["retrieval_audit"] = retrieval_audit(rows, conditions)
    return summary


def retrieval_audit(rows, conditions):
    """Summarize retrieved source IDs and compare content across pools."""
    result = {}
    digest_by_condition = {}
    for condition in conditions:
        group = [row for row in rows if row["condition"] == condition]
        result[condition] = {
            "retrieved_scene_ids": [
                {"task_id": row["scene_id"], "scene_ids": row.get("retrieved_ids", [])}
                for row in group
            ]
        }
        source_counts = Counter()
        condition_digests = {}
        for row in group:
            source_counts.update(row.get("retrieved_source_counts", {}))
            condition_digests.update(row.get("retrieved_content_digests", {}))
        total = sum(source_counts.values())
        result[condition]["retrieved_source_counts"] = {
            source: source_counts[source] for source in ("procedural", "sagoge", "other")
        }
        result[condition]["retrieved_source_fractions"] = {
            source: round(source_counts[source] / total, 4) if total else None
            for source in ("procedural", "sagoge", "other")
        }
        digest_by_condition[condition] = condition_digests

    comparisons = {}
    compared_conditions = [name for name in ("E1", "E2", "F", "G") if name in digest_by_condition]
    for left, right in combinations(compared_conditions, 2):
        left_digests, right_digests = digest_by_condition[left], digest_by_condition[right]
        shared_ids = set(left_digests) & set(right_digests)
        different_ids = sorted(scene_id for scene_id in shared_ids
                               if left_digests[scene_id] != right_digests[scene_id])
        comparisons[f"{left}_vs_{right}"] = {
            "shared_scene_ids": len(shared_ids),
            "different_content_scene_ids": len(different_ids),
            "different_content_ids": different_ids,
            "left_only_scene_ids": sorted(set(left_digests) - set(right_digests)),
            "right_only_scene_ids": sorted(set(right_digests) - set(left_digests)),
        }
    return {"by_condition": result, "content_comparisons": comparisons}


def retrieved_content(examples):
    """Return per-source counts and stable prompt/completion digests."""
    source_counts = Counter()
    content_digests = {}
    for row in examples:
        source = str(row.get("source", "")).lower()
        category = "procedural" if source.startswith("procedural") else (
            "sagoge" if "sagoge" in source else "other")
        source_counts[category] += 1
        content_digests[row["scene_id"]] = digest({"prompt": row.get("prompt", ""),
                                                     "completion": row.get("completion", "")})
    return ({source: source_counts[source] for source in ("procedural", "sagoge", "other")},
            content_digests)


def config_path(path):
    path = Path(path)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
        except ValueError:
            return path.name
    return path.as_posix()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="", help="Hosted model ID; required with --run")
    parser.add_argument("--benchmark", default="eval/heldout_compound_v2.jsonl")
    parser.add_argument("--pool-b", default="data/seed_original.jsonl")
    parser.add_argument("--pool-e1", default="data/pool_e1.jsonl")
    parser.add_argument("--pool-e2", default="data/pool_e2.jsonl")
    parser.add_argument("--pool-f", default="data/pool_f.jsonl")
    parser.add_argument("--pool-g", default="data/pool_g.jsonl")
    parser.add_argument("--limit", type=int, default=24)
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--example-chars", type=int, default=10000)
    parser.add_argument("--max-output-tokens", type=int, default=8192)
    parser.add_argument("--run", action="store_true", help="Submit billable inference requests")
    parser.add_argument("--out", default="eval/compound_results_v2.jsonl")
    args = parser.parse_args()

    tasks = list(read_rows(args.benchmark))
    benchmark_path = Path(args.benchmark)
    benchmark_digest = hashlib.sha256(benchmark_path.read_bytes()).hexdigest()
    manifest_path = Path(str(benchmark_path) + ".manifest.json")
    if not manifest_path.exists() or json.loads(manifest_path.read_text()).get("sha256") != benchmark_digest:
        raise ValueError("Compound benchmark manifest missing or modified.")
    if any(task.get("split") != "test" for task in tasks):
        raise ValueError("Expected test split.")
    source_ids = {row["scene_id"] for row in read_rows("data/seed_original.jsonl")}
    if {task["scene_id"] for task in tasks} & source_ids:
        raise ValueError("Benchmark overlaps original seed IDs.")

    paths = {"B": args.pool_b, "E1": args.pool_e1, "E2": args.pool_e2, "F": args.pool_f, "G": args.pool_g}
    pools, common_ids = eligible_pools(paths, args.example_chars)
    conditions = ["A", *POOL_FLAGS]
    tasks = tasks[:args.limit]
    pool_digests = {label: hashlib.sha256(Path(path).read_bytes()).hexdigest() for label, path in paths.items()}
    config = {"model": args.model, "benchmark_path": config_path(benchmark_path),
              "benchmark_sha256": benchmark_digest, "pool_paths": {k: config_path(v) for k, v in paths.items()},
              "pool_sha256": pool_digests, "max_output_tokens": args.max_output_tokens,
              "k": min(args.k, len(common_ids)), "max_example_chars": args.example_chars, "limit": args.limit}
    config_file = Path(str(args.out) + ".config.json")
    if config_file.exists() and json.loads(config_file.read_text()) != config:
        raise ValueError("Run configuration changed; use a different --out.")
    write_json(config_file, config)

    print(f"Dry run: {not args.run}; tasks={len(tasks)}; conditions={','.join(conditions)}; "
          f"shared eligible source IDs={len(common_ids)}; k={config['k']}")
    rows = list(read_rows(args.out)) if args.run and Path(args.out).exists() else []
    done = {(row["scene_id"], row["condition"]) for row in rows if not row.get("api_error")}
    if args.run:
        if not args.model:
            raise ValueError("--model is required with --run")
        api = client()
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = new_context(browser).new_page()
            for task in tasks:
                substituted, ids = matched_examples(task, pools, common_ids, args.k)
                for condition in conditions:
                    if (task["scene_id"], condition) in done:
                        continue
                    examples = [] if condition == "A" else substituted[condition]
                    prompt, chars = input_prompt(task, examples)
                    source_counts, content_digests = retrieved_content(examples)
                    row = {"scene_id": task["scene_id"], "task_type": task["task_type"],
                           "composition": task["family"], "condition": condition,
                           "retrieved_ids": [] if condition == "A" else ids,
                           "retrieved_characters": chars,
                           "retrieved_origin_counts": retrieved_origins(examples),
                           "retrieved_source_counts": source_counts,
                           "retrieved_content_digests": content_digests,
                           "input_tokens_estimate": token_estimate(INSTRUCTIONS + "\n" + prompt)}
                    row.update(request_and_verify(api, page, args.model, prompt, args.max_output_tokens,
                                                  task["check_spec"]))
                    rows = [old for old in rows if (old["scene_id"], old["condition"]) != (task["scene_id"], condition)]
                    rows.append(row)
                    write_rows(args.out, rows)
                    print(task["scene_id"], condition, "PASS" if row.get("passed") else "FAIL", flush=True)
            browser.close()
    else:
        for task in tasks:
            substituted, ids = matched_examples(task, pools, common_ids, args.k)
            for condition in conditions:
                examples = [] if condition == "A" else substituted[condition]
                prompt, chars = input_prompt(task, examples)
                source_counts, content_digests = retrieved_content(examples)
                rows.append({"scene_id": task["scene_id"], "task_type": task["task_type"],
                             "composition": task["family"], "condition": condition,
                             "retrieved_ids": [] if condition == "A" else ids,
                             "retrieved_characters": chars,
                             "retrieved_origin_counts": retrieved_origins(examples),
                             "retrieved_source_counts": source_counts,
                             "retrieved_content_digests": content_digests,
                             "input_tokens_estimate": token_estimate(INSTRUCTIONS + "\n" + prompt)})

    summary = summarize(rows, conditions)
    summary_path = Path(str(args.out) + ".summary.json")
    write_json(summary_path, summary)
    print(json.dumps({"dry_run_summary": summary}, sort_keys=True))


if __name__ == "__main__":
    main()
