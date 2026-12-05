import json
from pathlib import Path
from playwright.sync_api import sync_playwright
import verify_behavior as verifier


def build_clean_scenes():
    scenes = []

    # 1. Translation (2 scenes)
    for i, (dx, dy, desc) in enumerate([
        (220, 0, "right by 220px"),
        (0, 180, "downward by 180px"),
    ]):
        x0, y0 = (80, 200) if dx else (200, 90)
        dur = 2.0
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#f8fafc"/>'
            f'<rect id="track" x="60" y="60" width="280" height="280" fill="none" stroke="#cbd5e1" stroke-width="2"/>'
            f'<circle id="mover" cx="{x0}" cy="{y0}" r="18" fill="#2563eb">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="{dx} {dy}" dur="{dur}s" fill="freeze"/>'
            f'</circle></svg>'
        )
        scenes.append({
            "scene_id": f"proc_trans_{i+1}",
            "family": "translation",
            "prompt": f"Create a self-contained 400x400 SVG animation where the blue circle (#mover) translates in a straight line {desc} over {dur}s while #track remains stationary.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "required_ids": ["mover", "track"],
                "static_ids": ["track"],
                "rules": [{"type": "translation", "id": "mover", "dx": dx, "dy": dy}],
            },
            "defects": [
                ("wrong_direction", svg.replace(f'to="{dx} {dy}"', f'to="{-dx} {-dy}"')),
                ("clipped_offscreen", svg.replace(f'to="{dx} {dy}"', f'to="{dx + 250} {dy + 250}"')),
                ("detour_path", svg.replace(
                    f'<animateTransform attributeName="transform" type="translate" from="0 0" to="{dx} {dy}" dur="{dur}s" fill="freeze"/>',
                    f'<animateTransform attributeName="transform" type="translate" values="0 0; {dx//2} {60 if dx else -60}; {dx} {dy}" keyTimes="0;0.5;1" dur="{dur}s" fill="freeze"/>',
                )),
            ],
        })

    # 2. Orbit (2 scenes: CW and CCW)
    for i, (deg, label) in enumerate([(360, "clockwise"), (-360, "counterclockwise")]):
        dur = 3.0
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#0f172a"/>'
            f'<circle id="hub" cx="200" cy="200" r="24" fill="#f59e0b"/>'
            f'<circle id="orbiter" cx="200" cy="90" r="14" fill="#ef4444">'
            f'<animateTransform attributeName="transform" type="rotate" from="0 200 200" to="{deg} 200 200" dur="{dur}s" fill="freeze"/>'
            f'</circle></svg>'
        )
        scenes.append({
            "scene_id": f"proc_orbit_{i+1}",
            "family": "orbit",
            "prompt": f"Create a 400x400 SVG animation where the red circle (#orbiter) completes one full {label} orbit (radius 110px) around the centered amber hub (#hub) in {dur}s.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "required_ids": ["orbiter", "hub"],
                "static_ids": ["hub"],
                "rules": [{"type": "orbit", "id": "orbiter", "hub_id": "hub", "degrees": deg, "radius": 110.0}],
            },
            "defects": [
                ("wrong_direction", svg.replace(f'to="{deg} 200 200"', f'to="{-deg} 200 200"')),
                ("incomplete_magnitude", svg.replace(f'to="{deg} 200 200"', f'to="{deg//2} 200 200"')),
                ("wrong_pivot", svg.replace(f'from="0 200 200" to="{deg} 200 200"', f'from="0 0 0" to="{deg} 0 0"')),
            ],
        })

    # 3. Rotation with explicit pivot (2 scenes)
    for i, (deg, label) in enumerate([(90, "90 degrees clockwise"), (-90, "90 degrees counterclockwise")]):
        dur = 1.5
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#ffffff"/>'
            f'<circle id="pivot-dot" cx="200" cy="200" r="8" fill="#0f172a"/>'
            f'<rect id="needle" x="194" y="100" width="12" height="100" rx="4" fill="#10b981">'
            f'<animateTransform attributeName="transform" type="rotate" from="0 200 200" to="{deg} 200 200" dur="{dur}s" fill="freeze"/>'
            f'</rect></svg>'
        )
        scenes.append({
            "scene_id": f"proc_rot_{i+1}",
            "family": "rotation",
            "prompt": f"Create a 400x400 SVG animation where the green needle (#needle) pivots around (200, 200) by {label} over {dur}s while #pivot-dot stays fixed.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "required_ids": ["needle", "pivot-dot"],
                "static_ids": ["pivot-dot"],
                "rules": [{"type": "rotation", "id": "needle", "degrees": deg, "pivot": [200.0, 200.0]}],
            },
            "defects": [
                ("wrong_pivot", svg.replace('from="0 200 200"', 'from="0 194 100"').replace(f'to="{deg} 200 200"', f'to="{deg} 194 100"')),
                ("frozen_motion", svg.replace('type="rotate"', 'type="scale"').replace(f'from="0 200 200" to="{deg} 200 200"', 'from="1" to="1"')),
                ("wrong_direction", svg.replace(f'to="{deg} 200 200"', f'to="{-deg} 200 200"')),
            ],
        })

    # 4. Scale / Bar growth (2 scenes — clean parent <g> translation avoids additive SMIL quirks)
    for i, (sx, sy) in enumerate([(2.0, 1.0), (1.0, 2.5)]):
        dur = 1.6
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#f8fafc"/>'
            f'<line id="axis" x1="50" y1="340" x2="350" y2="340" stroke="#334155" stroke-width="3"/>'
            f'<g transform="translate(100, 100)">'
            f'<rect id="bar" x="0" y="0" width="80" height="80" fill="#8b5cf6">'
            f'<animateTransform attributeName="transform" type="scale" from="1 1" to="{sx} {sy}" dur="{dur}s" fill="freeze"/>'
            f'</rect></g></svg>'
        )
        scenes.append({
            "scene_id": f"proc_scale_{i+1}",
            "family": "scale",
            "prompt": f"Create a 400x400 SVG animation where the purple block (#bar) scales cleanly from (1x, 1x) to ({sx}x, {sy}x) over {dur}s while #axis stays fixed.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "required_ids": ["bar", "axis"],
                "static_ids": ["axis"],
                "rules": [{"type": "scale", "id": "bar", "scale_x": sx, "scale_y": sy}],
            },
            "defects": [
                ("incomplete_magnitude", svg.replace(f'to="{sx} {sy}"', 'to="1.1 1.1"')),
                ("frozen_motion", svg.replace(f'to="{sx} {sy}"', 'to="1 1"')),
                ("clipped_offscreen", svg.replace(f'to="{sx} {sy}"', 'to="6 6"')),
            ],
        })

    # 5. Causal Sequence (2 scenes)
    for i, (t1, t2) in enumerate([(1.0, 1.0), (1.2, 1.2)]):
        dur = t1 + t2
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#ffffff"/>'
            f'<rect id="step1" x="60" y="110" width="48" height="48" rx="8" fill="#0ea5e9">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="180 0" begin="0s" dur="{t1}s" fill="freeze"/>'
            f'</rect>'
            f'<circle id="step2" cx="84" cy="250" r="24" fill="#f97316">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="180 0" begin="{t1}s" dur="{t2}s" fill="freeze"/>'
            f'</circle></svg>'
        )
        scenes.append({
            "scene_id": f"proc_seq_{i+1}",
            "family": "sequence",
            "prompt": f"Create a 400x400 SVG animation where #step1 translates right by 180px in {t1}s, and only after #step1 finishes does #step2 translate right by 180px over the next {t2}s.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "boundary_times": [t1],
                "required_ids": ["step1", "step2"],
                "static_ids": [],
                "rules": [
                    {"type": "translation", "id": "step1", "dx": 180, "dy": 0, "begin": 0.0, "end": t1},
                    {"type": "translation", "id": "step2", "dx": 180, "dy": 0, "begin": t1, "end": dur},
                    {"type": "sequence", "first_id": "step1", "second_id": "step2"},
                ],
            },
            "defects": [
                ("sequence_overlap", svg.replace(f'begin="{t1}s"', 'begin="0s"')),
                ("premature_overlap", svg.replace(f'begin="{t1}s"', f'begin="{t1*0.3:.2f}s"')),
                ("wrong_direction", svg.replace('to="180 0"', 'to="-180 0"', 1)),
            ],
        })

    # 6. Staggered Reveal (2 scenes)
    for i, gap in enumerate([0.6, 0.7]):
        dur = round(gap * 2 + 0.5, 2)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
            f'<rect id="bg" x="0" y="0" width="400" height="400" fill="#0f172a"/>'
            f'<rect id="card1" x="60" y="70" width="280" height="60" rx="8" fill="#38bdf8" opacity="0">'
            f'<animate attributeName="opacity" from="0" to="1" begin="0s" dur="0.4s" fill="freeze"/></rect>'
            f'<rect id="card2" x="60" y="160" width="280" height="60" rx="8" fill="#818cf8" opacity="0">'
            f'<animate attributeName="opacity" from="0" to="1" begin="{gap}s" dur="0.4s" fill="freeze"/></rect>'
            f'<rect id="card3" x="60" y="250" width="280" height="60" rx="8" fill="#c084fc" opacity="0">'
            f'<animate attributeName="opacity" from="0" to="1" begin="{2*gap:.1f}s" dur="0.4s" fill="freeze"/></rect>'
            f'</svg>'
        )
        scenes.append({
            "scene_id": f"proc_stagger_{i+1}",
            "family": "stagger_reveal",
            "prompt": f"Create a 400x400 SVG animation revealing three cards (#card1, #card2, #card3) sequentially from opacity 0 to 1 with a {gap}s stagger interval.",
            "completion": svg,
            "check_spec": {
                "duration": dur,
                "boundary_times": [0.0, gap, 2 * gap],
                "required_ids": ["card1", "card2", "card3"],
                "static_ids": [],
                "rules": [{"type": "stagger_reveal", "order_ids": ["card1", "card2", "card3"], "gap_s": gap}],
            },
            "defects": [
                ("wrong_stagger_interval", svg.replace(f'begin="{gap}s"', 'begin="0.1s"').replace(f'begin="{2*gap:.1f}s"', 'begin="0.2s"')),
                ("wrong_order", svg.replace(f'begin="{2*gap:.1f}s"', 'begin="0.1s"')),
                ("stays_hidden", svg.replace('to="1"', 'to="0"', 1)),
            ],
        })

    for scene in scenes:
        scene["check_spec"]["viewBox"] = [0, 0, 400, 400]
    return scenes


def run_adversarial_controls(page, scenes):
    """Test positive & adversarial negative cases for every predicate and Tier 1 edge case."""
    by_id = {s["scene_id"]: s for s in scenes}
    controls = []

    # 1. Static element recolored (stays stationary during playback, but color tampered!)
    t1 = by_id["proc_trans_1"]
    controls.append((
        "neg_static_recolored",
        t1["completion"].replace('stroke="#cbd5e1"', 'stroke="#ef4444"'),
        t1["check_spec"],
        False,
    ))

    # 2. Static element permanently moved
    controls.append((
        "neg_static_shifted",
        t1["completion"].replace('x="60" y="60"', 'x="75" y="60"'),
        t1["check_spec"],
        False,
    ))

    # 3. Missing required element
    controls.append((
        "neg_missing_element",
        t1["completion"].replace('id="mover"', 'id="other"'),
        t1["check_spec"],
        False,
    ))

    # 4. Hidden required element (display="none")
    controls.append((
        "neg_hidden_element",
        t1["completion"].replace('<circle id="mover"', '<circle id="mover" display="none"'),
        t1["check_spec"],
        False,
    ))

    # 5. External CDN request (must be blocked by Tier 1)
    controls.append((
        "neg_external_cdn",
        t1["completion"].replace('</svg>', '<script href="https://cdn.example.com/gsap.js"/></svg>'),
        None,
        False,
    ))

    # 6. Tier 1 unstructured clipping (no check_spec)
    clipped_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
        '<circle cx="390" cy="200" r="20" fill="#2563eb">'
        '<animate attributeName="cx" from="390" to="450" dur="1.5s" fill="freeze"/></circle></svg>'
    )
    controls.append(("neg_tier1_clipped", clipped_svg, None, False))

    # 7. Tier 1 unstructured static SVG (no motion)
    static_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
        '<circle cx="200" cy="200" r="30" fill="#2563eb"/></svg>'
    )
    controls.append(("neg_tier1_static", static_svg, None, False))

    # 8. Tier 1 unstructured valid animated SVG (positive control)
    valid_t1 = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
        '<circle cx="80" cy="200" r="20" fill="#2563eb">'
        '<animate attributeName="cx" from="80" to="300" dur="1.5s" fill="freeze"/></circle></svg>'
    )
    controls.append(("pos_tier1_valid", valid_t1, None, True))

    # 9..14: Every adversarial defect across all 6 families
    for sid, d_idx in [
        ("proc_trans_1", 2),    # detour path
        ("proc_orbit_1", 0),    # wrong direction
        ("proc_rot_1", 0),      # wrong pivot
        ("proc_scale_1", 1),    # frozen scale
        ("proc_seq_1", 1),      # premature overlap
        ("proc_stagger_1", 0),  # wrong stagger interval (correct order, wrong gap)
    ]:
        sc = by_id[sid]
        d_name, d_svg = sc["defects"][d_idx]
        controls.append((f"neg_{sid}_{d_name}", d_svg, sc["check_spec"], False))

    print("\n--- Running Adversarial & Positive Controls ---")
    logs = []
    for name, code, spec, expected_pass in controls:
        res = verifier.verify_sample(page, code, spec)
        ok = (res["passed"] == expected_pass)
        print(f"  [{'OK' if ok else 'BAD'}] {name}: passed={res['passed']} (expected={expected_pass}) -> {res['behavior_failures'] or res['tier1_issues']}")
        logs.append({"control": name, "expected_pass": expected_pass, **res})
        assert ok, f"Control failed expectation: {name} -> {res}"
    return logs


def main():
    scenes = build_clean_scenes()
    out_dir = Path("pilot_data")
    out_dir.mkdir(exist_ok=True)
    pilot_rows = []
    verification_logs = []

    with sync_playwright() as p:
        browser = verifier.launch_browser(p)
        context = verifier.new_context(browser)
        page = context.new_page()

        # Populate immutable static_refs from verified ground-truth scenes BEFORE creating rows
        for sc in scenes:
            s_ids = sc["check_spec"].get("static_ids", [])
            if s_ids:
                sc["check_spec"]["static_refs"] = verifier.extract_static_refs(page, sc["completion"], s_ids)

        # Run positive + adversarial controls first
        controls = run_adversarial_controls(page, scenes)
        (out_dir / "pilot_controls.json").write_text(json.dumps(controls, indent=2))

        # Build exact 30-row balanced pilot: 12 generate (2 per family) + 18 repair (3 per family)
        for family_idx in range(0, len(scenes), 2):
            pair = scenes[family_idx:family_idx + 2]
            # 2 generation rows for this family
            for sc in pair:
                res = verifier.verify_sample(page, sc["completion"], sc["check_spec"])
                assert res["passed"], f"Clean scene failed: {sc['scene_id']} -> {res}"
                verification_logs.append({"scene_id": sc["scene_id"], **res})
                pilot_rows.append({
                    "scene_id": sc["scene_id"],
                    "task_type": "generate",
                    "family": sc["family"],
                    "source": "procedural_original",
                    "license": "Apache-2.0",
                    "verification_level": res["verification_level"],
                    "verification_status": res["verification_status"],
                    "prompt": sc["prompt"],
                    "completion": sc["completion"],
                    "check_spec": sc["check_spec"],
                })

            # Exactly 3 repair rows for this family (2 from pair[0], 1 from pair[1])
            repair_picks = [
                (pair[0], pair[0]["defects"][0]),
                (pair[0], pair[0]["defects"][1]),
                (pair[1], pair[1]["defects"][2]),
            ]
            for sc, (defect_name, broken_svg) in repair_picks:
                broken_res = verifier.verify_sample(page, broken_svg, sc["check_spec"])
                assert not broken_res["passed"], f"Injected defect passed unexpectedly: {sc['scene_id']} {defect_name}"
                diag = "; ".join(broken_res["behavior_failures"])

                fixed_res = verifier.verify_sample(page, sc["completion"], sc["check_spec"])
                assert fixed_res["passed"], f"Ground-truth repair failed: {sc['scene_id']}"

                row_id = f"{sc['scene_id']}_rep_{defect_name}"
                verification_logs.append({
                    "scene_id": row_id,
                    "broken_passed": broken_res["passed"],
                    "broken_diag": diag,
                    **fixed_res,
                })
                pilot_rows.append({
                    "scene_id": row_id,
                    "parent_scene_id": sc["scene_id"],
                    "task_type": "repair",
                    "defect_type": defect_name,
                    "family": sc["family"],
                    "source": "procedural_repair",
                    "license": "Apache-2.0",
                    "verification_level": fixed_res["verification_level"],
                    "verification_status": fixed_res["verification_status"],
                    "prompt": (
                        "Repair this SVG animation so it satisfies the specification and preserves unaffected elements.\n"
                        f"Target behavior: {sc['prompt']}\n"
                        f"Verifier diagnostic: {diag}\n"
                        f"Broken SVG:\n{broken_svg}"
                    ),
                    "completion": sc["completion"],
                    "check_spec": sc["check_spec"],
                })

        browser.close()

    assert len(pilot_rows) == 30
    assert len({row["scene_id"] for row in pilot_rows}) == 30
    out_path = out_dir / "pilot_30.jsonl"
    log_path = out_dir / "pilot_verification_log.json"
    with open(out_path, "w") as f:
        for r in pilot_rows:
            f.write(json.dumps(r) + "\n")
    with open(log_path, "w") as f:
        json.dump(verification_logs, f, indent=2)

    gen_cnt = sum(1 for r in pilot_rows if r["task_type"] == "generate")
    rep_cnt = sum(1 for r in pilot_rows if r["task_type"] == "repair")
    print(f"\nPilot complete: {len(pilot_rows)} rows ({gen_cnt} generate + {rep_cnt} repair) saved to {out_path}")


if __name__ == "__main__":
    main()
