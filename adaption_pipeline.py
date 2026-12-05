"""Launch, resume and export Adaption jobs. Launches require --run; estimates are default."""
import argparse
import time
from pathlib import Path
from common import client, digest, model_dict, read_rows, write_rows, write_json
import json

BLUEPRINT = """Produce a complete, editable, self-contained declarative SVG animation using SVG SMIL or inline CSS.
Preserve the original brief, SVG element IDs needed by the task, viewBox, colors, direction, timeline, and intended motion.
For repairs, change the defective behavior while preserving unaffected elements.
Use clear prompts and valid XML. Prefer named elements and explicit durations and timing.
Return the complete SVG, optionally with a concise explanation. Keep resources local to the SVG."""
INVENT_PROMPT = """Instruction-response examples for small code models creating editable SVG motion graphics for educators and developers.
Cover diagram transitions, scientific and UI micro-explainers, translations, rotations, orbits, scale and staggered reveals.
Use declarative SVG SMIL or inline CSS. Specify meaningful IDs, viewport, direction, displacement, timing, and appearance.
Include generation and defect-repair examples. The response contains a complete self-contained SVG, no external resources.
Offer varied, useful visual compositions rather than cosmetic variants of the same prompt."""

STATE = Path("runs/adaption_jobs.json")

def state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}

def save_job(key, value):
    data = state()
    data[key] = value
    write_json(STATE, data)

def wait_import(c, dataset_id, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        status = c.datasets.get_status(dataset_id)
        if status.status == "failed":
            raise RuntimeError(str(status.error_data))
        if status.row_count is not None:
            return
        time.sleep(5)
    raise TimeoutError("Import pending; resume using the saved dataset ID.")

def export_status(c, dataset_id, wait=False, timeout=1800):
    deadline = time.monotonic() + timeout
    while True:
        status = c.datasets.get(dataset_id)
        state = getattr(status, "status", None)
        if state == "succeeded":
            return status
        if state == "failed":
            raise RuntimeError(f"Dataset export unavailable: job {dataset_id} failed.")
        if state not in {"pending", "running"}:
            raise RuntimeError(f"Dataset export unavailable: unexpected status {state!r}.")
        if not wait:
            raise RuntimeError(f"Dataset export unavailable: job is {state}; pass --wait to poll.")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Dataset export still {state} after {timeout}s.")
        time.sleep(min(5, max(0, deadline - time.monotonic())))

def invent_dataset_id(job):
    dataset_id = getattr(job, "id", None) or getattr(job, "dataset_id", None)
    if dataset_id is None:
        raise RuntimeError("Invent launched but the SDK response contained no dataset ID.")
    return dataset_id

def wait_evaluation(c, dataset_id, timeout=120, interval=5):
    deadline = time.monotonic() + timeout
    while True:
        evaluation = c.datasets.get_evaluation(dataset_id)
        if getattr(evaluation, "status", None) in {"succeeded", "failed", "skipped"}:
            return model_dict(evaluation)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Evaluation for {dataset_id} did not finish within {timeout}s.")
        time.sleep(min(interval, max(0, deadline - time.monotonic())))

def quote_guard(quote, max_credits):
    info = model_dict(quote)
    print("Estimate:", info, flush=True)
    cost = info.get("estimated_credits_consumed", info.get("estimated_credits"))
    balance = info.get("available_credits")
    if cost is None:
        raise RuntimeError("Estimate did not report a cost; inspect the response.")
    if cost > max_credits or (balance is not None and cost > balance):
        raise RuntimeError("Estimate exceeds credit limit or available balance.")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["adapt", "invent", "export", "status"])
    p.add_argument("--seed", default="data/seed_original.jsonl")
    p.add_argument("--rows", type=int, default=100)
    p.add_argument("--run", action="store_true", help="Launch a billable job after the credit estimate")
    p.add_argument("--max-credits", type=float, default=50)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--dataset-id", help="Resume or inspect a specific job")
    p.add_argument("--kind", choices=["adapt", "invent"], default="adapt")
    p.add_argument("--wait", action="store_true", help="Wait for a pending export job")
    a = p.parse_args()
    c = client()
    if a.action in {"export", "status"}:
        key = a.kind
        dataset_id = a.dataset_id or state().get(key, {}).get("dataset_id")
        if not dataset_id:
            raise ValueError("Provide --dataset-id or launch a job first.")
        status = c.datasets.get(dataset_id)
        print(model_dict(status))
        if a.action == "export":
            export_status(c, dataset_id, wait=a.wait, timeout=a.timeout)
            path = Path(f"data/adaption_{key}_export.jsonl")
            path.parent.mkdir(parents=True, exist_ok=True)
            c.datasets.download(dataset_id, file_format="jsonl").write_to_file(str(path))
            print("Exported", path)
        if a.action == "export" and key == "adapt":
            try:
                evaluation = wait_evaluation(c, dataset_id)
                write_json("data/adaption_platform_evaluation.json", evaluation)
            except Exception as exc:
                print("Evaluation unavailable:", exc)
        return
    if a.action == "invent":
        params = {"dataset_prompt": INVENT_PROMPT, "rows": a.rows,
                  "training_type": "instruction_dataset", "name": "MotionCraft Invent"}
        quote_guard(c.datasets.invent(**params, estimate=True), a.max_credits)
        if a.run:
            existing = state().get("invent")
            launch_key = digest(params)
            if existing and existing.get("launch_key") == launch_key:
                print("Existing Invent job:", existing["dataset_id"])
                return
            job = c.datasets.invent(**params, idempotency_key="motioncraft-invent-" + launch_key)
            dataset_id = invent_dataset_id(job)
            save_job("invent", {"dataset_id": dataset_id, "launch_key": launch_key,
                                "params": params, "response": model_dict(job)})
            print("Invent job:", dataset_id)
        return
    rows = list(read_rows(a.seed))
    if not rows or any(r.get("split") != "train" for r in rows):
        raise ValueError("Seed must contain only prepared training rows.")
    # Only text columns enter the platform; verification ground truth stays local.
    upload = [{"scene_id": r["scene_id"], "prompt": r["prompt"], "completion": r["completion"]} for r in rows]
    seed_hash = digest(upload)
    write_rows("runs/adaption_upload.jsonl", upload)
    saved = state().get("adapt", {})
    if a.dataset_id:
        dataset_id = a.dataset_id
        if saved and saved.get("dataset_id") == dataset_id and saved.get("seed_hash") != seed_hash:
            raise ValueError("Seed changed since this dataset was imported.")
    elif saved.get("seed_hash") == seed_hash:
        dataset_id = saved["dataset_id"]
    else:
        imported = c.datasets.upload_file("runs/adaption_upload.jsonl")
        dataset_id = imported.dataset_id
        save_job("adapt", {"dataset_id": dataset_id, "seed_hash": seed_hash})
    wait_import(c, dataset_id, a.timeout)
    params = {"column_mapping": {"prompt": "prompt", "completion": "completion"},
              "recipe_specification": {"recipes": {"deduplication": False, "prompt_rephrase": True,
                                                   "reasoning_traces": True}},
              "brand_controls": {"blueprint": BLUEPRINT, "length": "extensive"},
              "training_type": "instruction_dataset",
              "job_specification": {"max_rows": len(rows)}}
    quote_guard(c.datasets.adapt(dataset_id, **params, estimate=True), a.max_credits)
    if a.run:
        key = digest([dataset_id, params, seed_hash])
        existing = state().get("adapt", {})
        if existing.get("launch_key") == key:
            print("Existing Adaptive Data run:", existing)
            return
        run = c.datasets.adapt(dataset_id, **params, idempotency_key="motioncraft-adapt-" + key)
        save_job("adapt", {"dataset_id": dataset_id, "seed_hash": seed_hash, "launch_key": key,
                           "params": params, "response": model_dict(run)})
        print("Adaptive Data run:", model_dict(run))

if __name__ == "__main__":
    main()
