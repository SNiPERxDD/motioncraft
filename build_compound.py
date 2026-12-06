"""Build and freeze the compound transfer benchmark."""
import argparse
import hashlib
from pathlib import Path

from common import digest, write_json, write_rows
from verify_behavior import extract_static_refs, launch_browser, new_context, verify_sample
from playwright.sync_api import sync_playwright

COMPOSITIONS = ("planetary", "stepper", "crane", "pipeline")
BASE = '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="360" viewBox="0 0 500 360">'


def direction(degrees):
    return "clockwise" if degrees > 0 else "counterclockwise"


def make_case(composition, index):
    """Return one reference task and one controlled corruption."""
    repair = index >= 3
    suffix = index % 3
    duration = (4.0, 4.5, 5.0)[suffix]
    backdrop = '<rect width="500" height="360" fill="#f8fafc"/>'
    if composition == "planetary":
        inner, outer = 58 + suffix * 4, 112 + suffix * 4
        first, second = (90, -90, 90)[suffix], (-90, 90, -90)[suffix]
        scene = (
            '<circle id="inner-orbit" cx="250" cy="180" r="%s" fill="none" stroke="#cbd5e1"/>'
            '<circle id="outer-orbit" cx="250" cy="180" r="%s" fill="none" stroke="#94a3b8"/>'
            '<circle id="star" cx="250" cy="180" r="22" fill="#f59e0b"/>'
            '<circle id="inner-planet" cx="%s" cy="180" r="9" fill="#0ea5e9"><animateTransform attributeName="transform" type="rotate" from="0 250 180" to="%s 250 180" dur="%ss" fill="freeze"/></circle>'
            '<circle id="outer-planet" cx="%s" cy="180" r="13" fill="#8b5cf6"><animateTransform attributeName="transform" type="rotate" from="0 250 180" to="%s 250 180" dur="%ss" fill="freeze"/></circle>'
        ) % (inner, outer, 250 + inner, first, duration, 250 + outer, second, duration)
        broken = scene.replace(f'to="{first} 250 180"', f'to="{-first} 250 180"', 1)
        brief = (f"On a 500×360 viewBox, keep #star at the centre (250,180), with #inner-orbit and "
                 f"#outer-orbit centred there and fixed. Move #inner-planet from ({250 + inner},180) at radius {inner} "
                 f"through {abs(first)} degrees {direction(first)}; move #outer-planet from ({250 + outer},180) "
                 f"at radius {outer} through {abs(second)} degrees {direction(second)}. Both orbit motions last "
                 f"{duration:.1f}s.")
        required = ["star", "inner-planet", "outer-planet", "inner-orbit", "outer-orbit"]
        static = ["star", "inner-orbit", "outer-orbit"]
        rules = [
            {"type": "orbit", "id": "inner-planet", "hub_id": "star", "degrees": first, "radius": inner},
            {"type": "orbit", "id": "outer-planet", "hub_id": "star", "degrees": second, "radius": outer},
        ]
        expected = "[orbit] #inner-planet swept"
        boundary = []
    elif composition == "stepper":
        gap = (0.85, 0.95, 1.05)[suffix]
        duration = round(2 * gap + 2.0, 2)
        ids = ["step-one", "step-two", "step-three"]
        colors = ["#0284c7", "#7c3aed", "#059669"]
        nodes = "".join(
            f'<g id="{node}" opacity="0"><circle cx="{105 + 145 * i}" cy="135" r="30" fill="{colors[i]}"/>'
            f'<animate attributeName="opacity" from="0" to="1" begin="{i * gap:.2f}s" dur=".4s" fill="freeze"/></g>'
            for i, node in enumerate(ids)
        )
        scene = nodes + (
            '<path d="M75 275H425" stroke="#cbd5e1" stroke-width="10"/>'
            '<rect id="progress" x="75" y="270" width="20" height="10" rx="5" fill="#0f766e">'
            f'<animateTransform attributeName="transform" type="scale" from="1 1" to="{4.0 + suffix * .5} 1" dur="{duration}s" fill="freeze"/></rect>'
        )
        broken = scene.replace(f'begin="{gap:.2f}s"', f'begin="{1 + gap:.2f}s"', 1)
        brief = (f"On a 500×360 viewBox, reveal #step-one at (105,135), #step-two at (250,135), and "
                 f"#step-three at (395,135) in that order, starting at 0s with {gap:.2f}s between reveal onsets. "
                 f"Grow #progress from (75,270), initially 20×10 units, monotonically to "
                 f"{4.0 + suffix * .5:.1f} times its initial width over {duration:.1f}s while keeping its height unchanged.")
        required = ids + ["progress"]
        static = []
        rules = [
            {"type": "stagger_reveal", "order_ids": ids, "gap_s": gap, "gap_tol": .12, "start_s": 0, "start_tol": .15},
            {"type": "scale", "id": "progress", "scale_x": 4.0 + suffix * .5, "scale_y": 1, "monotonic": True},
        ]
        expected = "[stagger_reveal] #step-two stagger gap"
        boundary = [gap, 2 * gap]
    elif composition == "crane":
        angle, travel = 30 + 5 * suffix, (35, 45, 55)[suffix]
        half = duration / 2
        scene = (
            '<circle id="pivot" cx="250" cy="75" r="10" fill="#334155"/>'
            '<path id="arm" d="M250 75L250 245" stroke="#d97706" stroke-width="12" stroke-linecap="round">'
            f'<animateTransform attributeName="transform" type="rotate" from="0 250 75" to="{angle} 250 75" dur="{half}s" fill="freeze"/></path>'
            f'<circle id="payload" cx="250" cy="260" r="20" fill="#dc2626"><animateTransform attributeName="transform" type="translate" from="0 0" to="{travel} 0" begin="{half}s" dur="{half}s" fill="freeze"/></circle>'
        )
        broken = scene.replace(f'dur="{half}s" fill="freeze"/></circle>',
                               f'dur="0.5s" fill="freeze"/></circle>')
        brief = (f"On a 500×360 viewBox, keep #pivot fixed at (250,75). Rotate #arm, which extends from "
                 f"(250,75) to (250,245), {angle} degrees clockwise around that pivot from 0s to {half:.2f}s. "
                 f"Then move #payload from (250,260) right by {travel} units to ({250 + travel},260) from "
                 f"{half:.2f}s to {duration:.2f}s.")
        required = ["pivot", "arm", "payload"]
        static = ["pivot"]
        rules = [
            {"type": "rotation", "id": "arm", "degrees": angle, "pivot": [250, 75]},
            {"type": "translation", "id": "payload", "dx": travel, "dy": 0,
             "begin": half, "end": duration, "duration_s": half, "time_tol": .15},
            {"type": "sequence", "first_id": "arm", "second_id": "payload", "time_tol": .15},
        ]
        expected = "[translation] #payload reached 95%"
        boundary = [half]
    else:
        gap = (0.8, 0.9, 1.0)[suffix]
        duration = round(2 * gap + 2.2, 2)
        ids = ["build", "test", "deploy"]
        colors = ["#2563eb", "#d97706", "#16a34a"]
        nodes = "".join(
            f'<g id="{node}" opacity="0"><rect x="{65 + 140 * i}" y="110" width="100" height="72" rx="12" fill="{colors[i]}"/>'
            f'<animate attributeName="opacity" from="0" to="1" begin="{i * gap:.2f}s" dur=".4s" fill="freeze"/></g>'
            for i, node in enumerate(ids)
        )
        size = 1.5 + suffix * .1
        scene = nodes + (
            '<path d="M80 260H420" stroke="#94a3b8" stroke-width="4"/>'
            '<circle id="release" cx="100" cy="260" r="16" fill="#0f766e">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="320 0" dur="{duration}s" fill="freeze"/></circle>'
            '<g transform="translate(435 260)"><circle id="success" cx="0" cy="0" r="14" fill="#22c55e">'
            f'<animateTransform attributeName="transform" type="scale" from="1 1" to="{size} {size}" dur="{duration}s" fill="freeze"/></circle>'
            '</g>'
        )
        broken = scene.replace(f'to="{size} {size}"', f'values="1 1;1.8 1.8;1.1 1.1;{size} {size}" keyTimes="0;.35;.7;1"')
        brief = (f"On a 500×360 viewBox, run #build at (65,110), #test at (205,110), and #deploy at (345,110) "
                 f"in order, starting at 0s with {gap:.2f}s between reveal onsets. Move #release from (100,260) "
                 f"right to (420,260) over {duration:.1f}s. At (435,260), monotonically enlarge #success to "
                 f"{size:.1f} times its initial size uniformly over {duration:.1f}s.")
        required = ids + ["release", "success"]
        static = []
        rules = [
            {"type": "stagger_reveal", "order_ids": ids, "gap_s": gap, "gap_tol": .12, "start_s": 0, "start_tol": .15},
            {"type": "translation", "id": "release", "dx": 320, "dy": 0, "duration_s": duration, "time_tol": .15},
            {"type": "scale", "id": "success", "scale_x": size, "scale_y": size, "monotonic": True},
        ]
        expected = "[scale] #success"
        boundary = [gap, 2 * gap]

    spec = {"duration": duration, "required_ids": required, "static_ids": static, "rules": rules,
            "boundary_times": boundary, "viewBox": [0, 0, 500, 360]}
    if repair:
        prompt = "Repair the broken animation while preserving unrelated artwork.\n" + brief + "\nBroken SVG:\n" + BASE + backdrop + broken + "</svg>"
    else:
        prompt = "Create a self-contained 500×360 SVG animation. " + brief
    return {
        "scene_id": f"compound_{composition}_{index}", "family": composition, "split": "test",
        "task_type": "repair" if repair else "generate", "prompt": prompt,
        "completion": BASE + backdrop + scene + "</svg>", "check_spec": spec,
        "_broken": BASE + backdrop + broken + "</svg>", "_expected_failure": expected,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="eval/heldout_compound_v2.jsonl")
    args = parser.parse_args()
    out = Path(args.out)
    manifest_path = Path(str(out) + ".manifest.json")
    if out.exists() or manifest_path.exists():
        raise SystemExit("Compound benchmark or manifest already exists; refusing to modify the frozen artifact.")

    rows, checks = [], []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        for composition in COMPOSITIONS:
            for index in range(6):
                row = make_case(composition, index)
                spec = row["check_spec"]
                if row["task_type"] == "repair":
                    spec["static_refs"] = extract_static_refs(page, row["completion"], spec["static_ids"])
                good = verify_sample(page, row["completion"], spec)
                bad = verify_sample(page, row["_broken"], spec)
                expected = row["_expected_failure"]
                if not good["passed"]:
                    raise AssertionError(f"Reference failed: {row['scene_id']}: {good['behavior_failures']}")
                failure_text = "; ".join(bad["behavior_failures"])
                if bad["passed"] or expected not in failure_text:
                    raise AssertionError(f"Corruption missed intended predicate: {row['scene_id']}: {bad}")
                checks.append({"scene_id": row["scene_id"], "reference_passed": good["passed"],
                               "corruption_passed_as_fail": not bad["passed"], "intended_failure": expected,
                               "corruption_failures": bad["behavior_failures"], "spec_digest": digest(spec)})
                del row["_broken"], row["_expected_failure"]
                rows.append(row)
                print(row["scene_id"], "reference PASS; corruption FAIL (intended)", flush=True)
        browser.close()

    write_rows(out, rows)
    task_digest = hashlib.sha256(out.read_bytes()).hexdigest()
    write_json(manifest_path, {"sha256": task_digest, "tasks": len(rows),
                               "revision_reason": "V2 is prompt-audited; no inference had run on V1.",
                               "verification": checks})
    print(f"Frozen compound tasks: {len(rows)}; sha256: {task_digest}")


if __name__ == "__main__":
    main()
