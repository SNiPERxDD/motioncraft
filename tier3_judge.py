"""Tier 3: judge rendered animation clips with the Gemini Decisions API (gemini-decision-1).

Each clip gets separate yes/no checks plus a primary-issue choice; answers are calibrated
probabilities, kept per check so failures can drive repair. The accept rule is fitted on a
calibration half of the human SAgoge labels and reported on the untouched validation half.

  python tier3_judge.py human              # judge the 129 human-labeled clips, then calibrate
  python tier3_judge.py score FILE --tag T # judge any JSONL with scene_id, prompt, completion
"""
import argparse
import base64
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import httpx
from common import digest, read_rows, write_json, write_rows
from render_clips import clip_name

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-1"

# (key, instructions, True means the "yes" answer is the good outcome)
CHECKS = [
    ("communicates_concept", "Does the animation clearly depict what the brief asks for?", True),
    ("visible_motion", "Does something visibly move or change during the clip?", True),
    ("unintended_overlap", "Do shapes or text overlap in a way that looks unintended or messy?", False),
    ("labels_readable", "Is all text in the animation readable? Answer yes if there is no text.", True),
    ("abrupt_jumps", "Does anything jump, flicker or teleport abruptly in a way that looks unintended?", False),
    ("event_order_clear", "Is the order of events easy to follow? Answer yes if there is a single simple motion.", True),
    ("important_content_clipped", "Is any important content cut off at the frame edges at any point?", False),
    ("visual_consistency", "Do objects keep a consistent shape, color and style throughout the clip?", True),
]
ISSUES = {
    "none": "No significant problem; the animation is usable as is",
    "broken_render": "Blank, garbled or visibly broken rendering",
    "no_visible_motion": "Nothing meaningful moves",
    "clipped": "Important content is cut off by the frame",
    "does_not_match_brief": "Renders fine but does not show what the brief asks for",
    "unintended_overlap": "Elements collide or overlap messily",
    "abrupt_jump": "Unintended jumps, flicker or discontinuities",
    "unreadable_labels": "Text is unreadable",
    "inconsistent_objects": "Objects change shape, color or style unexpectedly",
}


def questions():
    q = {key: {"type": "noul", "instructions": text} for key, text, _ in CHECKS}
    q["primary_issue"] = {"type": "choice", "instructions": "What is the single most important problem with this animation?",
                          "criteria": ISSUES}
    return q


def clip_frames(clip, count):
    """Evenly spaced PNG frames (bytes, seconds) decoded from a clip rendered by render_clips."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(clip), f"{tmp}/%04d.png"], check=True)
        files = sorted(Path(tmp).glob("*.png"))
        fps = 8  # render_clips default
        picks = sorted({round(i * (len(files) - 1) / (count - 1)) for i in range(count)}) if len(files) > 1 else [0]
        return [(files[i].read_bytes(), i / fps) for i in picks]


def clip_input(clip, brief, mode, resolution):
    head = {"type": "text", "text": f"Brief for this SVG animation:\n{brief[:4000]}\n\n"}
    if mode == "video":
        return [head, {"type": "text", "text": "Rendered animation clip:\n"},
                {"type": "video", "data": base64.b64encode(Path(clip).read_bytes()).decode(),
                 "mime_type": "video/mp4", "resolution": resolution}]
    # Video input is sampled at about one frame per second, so a 2 s clip shows the model only
    # 2-3 frames. Timestamped stills give every clip the same, explicit temporal coverage.
    blocks = [head, {"type": "text", "text": "Frames of the rendered animation in time order:\n"}]
    for png, t in clip_frames(clip, FRAMES):
        blocks += [{"type": "text", "text": f"\nt={t:.2f}s\n"},
                   {"type": "image", "data": base64.b64encode(png).decode(), "mime_type": "image/png",
                    "resolution": resolution}]
    return blocks


FRAMES = 12
# Free tier: 50k input tokens per minute. A 12-frame low-resolution request is about 4k tokens,
# so space requests at least 5.5 s apart across all threads.
MIN_INTERVAL = 5.5
_pace = {"lock": threading.Lock(), "next": 0.0}


def pace():
    with _pace["lock"]:
        wait = _pace["next"] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _pace["next"] = time.monotonic() + MIN_INTERVAL


def judge_clip(clip, brief, mode="frames", resolution="low", retries=8):
    body = {"model": MODEL, "questions": questions(), "input": clip_input(clip, brief, mode, resolution)}
    headers = {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}
    for attempt in range(retries):
        try:
            pace()
            r = httpx.post(URL, json=body, headers=headers, timeout=120)
            if r.status_code in (429, 500, 503) and attempt < retries - 1:
                # Free tier allows 50k input tokens per minute; wait out the window.
                time.sleep(15 if r.status_code == 429 else 2 ** attempt * 3)
                continue
            data = r.json()
            if r.status_code != 200:
                return {"api_error": f"HTTP {r.status_code}: {json.dumps(data)[:300]}"}
            a = data["answers"]
            out = {key: a[key]["noul"] for key, _, _ in CHECKS}
            out["primary_issue"] = a["primary_issue"]["choice"]
            out["primary_issue_probs"] = a["primary_issue"]["probabilities"]
            out["usage_tokens"] = data.get("usage", {}).get("total_input_tokens")
            return out
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            if attempt == retries - 1:
                return {"api_error": f"{type(exc).__name__}: {exc}"}
            time.sleep(2 ** attempt * 3)


def good_probs(row):
    """Each check as P(good outcome), so higher is always better."""
    return {key: (row[key] if yes_good else 1 - row[key]) for key, _, yes_good in CHECKS}


def features(row):
    f = good_probs(row)
    f["mean_all"] = sum(f.values()) / len(CHECKS)
    f["min_all"] = min(good_probs(row).values())
    f["p_issue_none"] = row["primary_issue_probs"].get("none", 0.0)
    return f


def resume_key(row):
    """Bind a cached visual judgment to both its task brief and rendered source."""
    return digest([row.get("prompt", ""), row.get("completion", "")])


def tier1_status(row):
    """Use an explicit Tier-1 verdict or derive it from a saved verification status."""
    if row.get("tier1_passed") is not None:
        return bool(row["tier1_passed"])
    status = row.get("verification_status")
    if status is None:
        return None
    return status in {"render_verified_pass", "behavior_verified_pass"}


def judge_rows(rows, clip_dir, workers, done=None):
    """Render missing clips, then judge every row not already in done (scene_id -> earlier result)."""
    from render_clips import render_clip, clip_seconds
    from verify_behavior import launch_browser, new_context
    from playwright.sync_api import sync_playwright
    clip_dir, done = Path(clip_dir), done or {}
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        page.set_viewport_size({"width": 480, "height": 480})
        for r in rows:
            clip = clip_dir / clip_name(r)
            if not clip.exists() and r["scene_id"] not in done:
                try:
                    render_clip(page, r["completion"], clip)
                except Exception as exc:
                    print(r["scene_id"], "render failed:", type(exc).__name__, flush=True)
        browser.close()

    def one(r):
        if r["scene_id"] in done:
            return done[r["scene_id"]]
        clip = clip_dir / clip_name(r)
        if not clip.exists():
            return {"scene_id": r["scene_id"], "clip": None, "renderable": False,
                    "cache_key": resume_key(r)}
        return {"scene_id": r["scene_id"], "clip": clip.name, "renderable": True,
                "cache_key": resume_key(r),
                "observed_seconds": clip_seconds(clip), **judge_clip(clip, r["prompt"])}

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, rows))


def split_of(scene_id):
    return "calibration" if int(digest(["tier3-split", scene_id])[:8], 16) % 2 == 0 else "validation"


def agreement(pairs):
    """pairs of (predicted_accept, human_good)."""
    tp = sum(p and h for p, h in pairs); tn = sum((not p) and (not h) for p, h in pairs)
    fp = sum(p and not h for p, h in pairs); fn = sum((not p) and h for p, h in pairs)
    pos, neg = tp + fn, tn + fp

    def ratio(a, b):
        return round(a / b, 4) if b else None
    return {"n": len(pairs), "accuracy": ratio(tp + tn, len(pairs)),
            "balanced_accuracy": round(((tp / pos if pos else 0) + (tn / neg if neg else 0)) / 2, 4),
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, pos), "specificity": ratio(tn, neg),
            "tp": tp, "tn": tn, "fp": fp, "fn": fn}


def roc_auc(scores_good, scores_bad):
    """Probability that a random human-good clip outscores a random human-bad clip (ties count half)."""
    if not scores_good or not scores_bad:
        return None
    wins = sum((g > b) + 0.5 * (g == b) for g in scores_good for b in scores_bad)
    return round(wins / (len(scores_good) * len(scores_bad)), 4)


# Declared in runs/tier3_protocol_v2.md before the frames run was viewed; order breaks ties.
CANDIDATE_FEATURES = ("communicates_concept", "mean_all", "min_all", "p_issue_none")
CANDIDATE_THRESHOLDS = (0.35, 0.50, 0.65)
COMBINES = ("tier3_only", "tier1_and_tier3")


def accepts(rule, feature_value, tier1_passed):
    return feature_value >= rule["threshold"] and (tier1_passed or rule["combine"] == "tier3_only")


def calibrate(judged, labels):
    rows = [r for r in judged if r["scene_id"] in labels and r.get("renderable") and "api_error" not in r]
    for r in rows:
        r["split"] = split_of(r["scene_id"])
        r["human_good"] = labels[r["scene_id"]]["label"] == "good"
        r["tier1_passed"] = bool(labels[r["scene_id"]]["tier1_passed"])
        r["features"] = features(r)
    cal = [r for r in rows if r["split"] == "calibration"]
    val = [r for r in rows if r["split"] == "validation"]
    # Fit on calibration only, over the small declared candidate set, by balanced accuracy.
    best = None
    for feat in CANDIDATE_FEATURES:
        for th in CANDIDATE_THRESHOLDS:
            for combine in COMBINES:
                rule = {"feature": feat, "threshold": th, "combine": combine}
                score = agreement([(accepts(rule, r["features"][feat], r["tier1_passed"]), r["human_good"])
                                   for r in cal])["balanced_accuracy"]
                if best is None or score > best[0]:
                    best = (score, rule)
    rule = best[1]

    def accept(r):
        return accepts(rule, r["features"][rule["feature"]], r["tier1_passed"])

    report = {"model": MODEL, "protocol": "runs/tier3_protocol_v2.md",
              "input": f"{FRAMES} timestamped low-resolution frames per clip",
              "candidates": len(CANDIDATE_FEATURES) * len(CANDIDATE_THRESHOLDS) * len(COMBINES),
              "rule": {**rule, "fitted_on": "calibration split only"},
              "labels": "provisional human triage (preview modified repeatCount)",
              "split_sizes": {"calibration": len(cal), "validation": len(val)},
              "split_negatives": {"calibration": sum(not r["human_good"] for r in cal),
                                  "validation": sum(not r["human_good"] for r in val)},
              "results": {}}
    for name, group in (("calibration", cal), ("validation", val), ("all", rows)):
        report["results"][name] = {
            "tier1_only": agreement([(r["tier1_passed"], r["human_good"]) for r in group]),
            "tier3_rule": agreement([(accept(r), r["human_good"]) for r in group])}
    # Threshold-free view on validation: per-feature ROC-AUC and mean P(good outcome) by human label.
    report["validation_features"] = {
        key: {"roc_auc": roc_auc([r["features"][key] for r in val if r["human_good"]],
                                 [r["features"][key] for r in val if not r["human_good"]]),
              "mean_human_good": round(sum(r["features"][key] for r in val if r["human_good"]) / max(1, sum(r["human_good"] for r in val)), 3),
              "mean_human_bad": round(sum(r["features"][key] for r in val if not r["human_good"]) / max(1, sum(not r["human_good"] for r in val)), 3)}
        for key in list(cal[0]["features"]) if cal}
    for r in rows:
        r["tier3_accept"] = accept(r)
    return report, rows


def human_report(judged):
    labels = json.loads(Path("data/human_triage.json").read_text())
    report, rows = calibrate(judged, labels)
    report["api_errors"] = sum("api_error" in r for r in judged)
    write_rows("data/tier3_human.jsonl", rows)
    write_json("data/tier3_calibration.json", report)
    print(json.dumps(report, indent=1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["human", "recalibrate", "score"])
    p.add_argument("source", nargs="?", help="JSONL for score mode (scene_id, prompt, completion; "
                                             "tier1_passed if known)")
    p.add_argument("--tag", default="")
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    if a.mode == "recalibrate":  # refit from data/tier3_human_raw.jsonl without new requests
        human_report(list(read_rows("data/tier3_human_raw.jsonl")))
        return
    if a.mode == "human":
        from render_clips import human_labeled_items
        judged = judge_rows(human_labeled_items(), "cache/clips/human", a.workers)
        write_rows("data/tier3_human_raw.jsonl", judged)
        human_report(judged)
        return
    if not a.source or not a.tag:
        raise SystemExit("score mode needs a JSONL source and --tag")
    rule = json.loads(Path("data/tier3_calibration.json").read_text())["rule"]
    rows = list(read_rows(a.source))
    out = Path(f"data/tier3_{a.tag}.jsonl")
    # Resume: keep earlier results for unchanged completions.
    current = {r["scene_id"]: r for r in rows}
    done = {j["scene_id"]: j for j in (read_rows(out) if out.exists() else [])
            if j.get("scene_id") in current and j.get("renderable") is not None and "api_error" not in j
            and j.get("cache_key") == resume_key(current.get(j["scene_id"], {}))
            and j.get("clip") in (None, clip_name(current[j["scene_id"]]))}
    judged = judge_rows(rows, f"cache/clips/{a.tag}", a.workers, done)
    tier1 = {r["scene_id"]: tier1_status(r) for r in rows}
    for j in judged:
        if j.get("renderable") and "api_error" not in j:
            j["tier3_feature_value"] = features(j)[rule["feature"]]
            j["tier3_pass"] = j["tier3_feature_value"] >= rule["threshold"]  # Tier 3 alone
            t1 = tier1.get(j["scene_id"])
            # The calibrated verdict, with the same combination the rule was fitted with.
            j["final_accept"] = accepts(rule, j["tier3_feature_value"], bool(t1)) if t1 is not None \
                else (j["tier3_pass"] if rule["combine"] == "tier3_only" else None)
    write_rows(out, judged)
    ok = [j for j in judged if "tier3_pass" in j]
    summary = {"rows": len(rows), "judged": len(ok), "tier3_pass": sum(j["tier3_pass"] for j in ok),
               "final_accept": sum(bool(j.get("final_accept")) for j in ok),
               "final_accept_unknown_tier1": sum(j.get("final_accept") is None for j in ok),
               "not_renderable": sum(j.get("renderable") is False for j in judged),
               "api_errors": sum("api_error" in j for j in judged), "rule": rule,
               "primary_issues": {k: sum(j.get("primary_issue") == k for j in ok) for k in ISSUES}}
    write_json(f"data/tier3_{a.tag}_summary.json", summary)
    print(summary)


if __name__ == "__main__":
    main()
