import io
import os
import json
import math
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

JS_PROBE = r"""
({ ids, t }) => {
  const svg = document.querySelector("svg");
  if (!svg) return { has_svg: false };

  // Deterministic SMIL and CSS/WAAPI seeking
  if (typeof svg.pauseAnimations === "function") {
    try {
      svg.pauseAnimations();
      svg.setCurrentTime(t);
    } catch (e) {}
  }
  if (typeof document.getAnimations === "function") {
    for (const anim of document.getAnimations()) {
      try {
        anim.pause();
        anim.currentTime = t * 1000;
      } catch (e) {}
    }
  }

  // Force layout & style flush
  svg.getBoundingClientRect();

  const vbBase = svg.viewBox && svg.viewBox.baseVal;
  const vb = (vbBase && vbBase.width > 0 && vbBase.height > 0)
    ? { x: vbBase.x, y: vbBase.y, w: vbBase.width, h: vbBase.height }
    : {
        x: 0,
        y: 0,
        w: parseFloat(svg.getAttribute("width")) || svg.clientWidth || 400,
        h: parseFloat(svg.getAttribute("height")) || svg.clientHeight || 400,
      };

  const svgScreen = svg.getScreenCTM();
  const invSvg = svgScreen ? svgScreen.inverse() : null;

  function toViewBoxPt(mat, lx, ly) {
    return {
      x: mat.a * lx + mat.c * ly + mat.e,
      y: mat.b * lx + mat.d * ly + mat.f,
    };
  }

  function inspectEl(el) {
    if (!el) return { found: false, has_geometry: false };
    const style = window.getComputedStyle(el);
    let opacity = parseFloat(style.opacity || "1");
    for (let p = el.parentElement; p && p !== svg.parentElement; p = p.parentElement) {
      opacity *= parseFloat(getComputedStyle(p).opacity || "1");
    }
    const display = style.display;
    const visibility = style.visibility;
    const fill = style.fill || "";
    const stroke = style.stroke || "";
    const elScreen = el.getScreenCTM ? el.getScreenCTM() : null;

    if (!elScreen || !invSvg || display === "none") {
      return {
        found: true,
        has_geometry: false,
        visible: false,
        opacity,
        display,
        visibility,
        fill,
        stroke,
      };
    }

    let bbox = { x: 0, y: 0, width: 0, height: 0 };
    let bboxOk = false;
    try {
      const b = el.getBBox();
      bbox = { x: b.x, y: b.y, width: b.width, height: b.height };
      bboxOk = true;
    } catch (e) {}

    if (!bboxOk) {
      return {
        found: true,
        has_geometry: false,
        visible: false,
        opacity,
        display,
        visibility,
        fill,
        stroke,
      };
    }

    const rel = invSvg.multiply(elScreen);
    const corners = [
      toViewBoxPt(rel, bbox.x, bbox.y),
      toViewBoxPt(rel, bbox.x + bbox.width, bbox.y),
      toViewBoxPt(rel, bbox.x, bbox.y + bbox.height),
      toViewBoxPt(rel, bbox.x + bbox.width, bbox.y + bbox.height),
    ];
    const xs = corners.map(p => p.x);
    const ys = corners.map(p => p.y);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);

    const w = maxX - minX;
    const h = maxY - minY;
    const visible = visibility !== "hidden" && opacity > 0.01 && (w > 0 || h > 0);

    return {
      found: true,
      has_geometry: true,
      visible,
      opacity,
      display,
      visibility,
      fill,
      stroke,
      cx: (minX + maxX) / 2,
      cy: (minY + maxY) / 2,
      minX, maxX, minY, maxY,
      w, h,
      scaleX: Math.hypot(rel.a, rel.b),
      scaleY: Math.hypot(rel.c, rel.d),
      angleDeg: Math.atan2(rel.b, rel.a) * (180 / Math.PI),
      mat: { a: rel.a, b: rel.b, c: rel.c, d: rel.d, e: rel.e, f: rel.f },
    };
  }

  const elements = {};
  for (const id of ids) {
    elements[id] = inspectEl(document.getElementById(id));
  }

  // Tier 1 leaf graphics inspection across the whole SVG
  const leafNodes = [];
  const allShapes = svg.querySelectorAll("path, circle, rect, ellipse, polygon, polyline, line, text");
  let idx = 0;
  for (const node of allShapes) {
    if (node.closest("defs, clipPath, mask, pattern, marker")) continue;
    const clipped = Boolean(node.closest("[clip-path]"));
    const info = inspectEl(node);
    info.clipped_ancestor = clipped;
    info.node_key = node.id ? `#${node.id}` : `${node.tagName.toLowerCase()}[${idx}]`;
    leafNodes.push(info);
    idx += 1;
    if (idx >= 120) break;
  }

  return { has_svg: true, viewBox: vb, elements, leaf_nodes: leafNodes };
}
"""


def extract_svg(code: str) -> Optional[str]:
    m = re.search(r"<svg\b[\s\S]*</svg\s*>", code, re.IGNORECASE)
    return m.group(0) if m else None


def wrap_html(code: str) -> str:
    if "<html" in code.lower() or "<!doctype" in code.lower():
        return code
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;background:#ffffff;display:flex;"
        "align-items:center;justify-content:center;width:100vw;height:100vh;overflow:hidden;}"
        "svg{max-width:100%;max-height:100%;}</style></head>"
        f"<body>{code}</body></html>"
    )


def unwrap_angles(angles: List[float]) -> List[float]:
    if not angles:
        return []
    out = [angles[0]]
    for a in angles[1:]:
        diff = (a - out[-1] + 180.0) % 360.0 - 180.0
        out.append(out[-1] + diff)
    return out


def image_stats(png_bytes: bytes, svg_bounds: Optional[Tuple[float, float, float, float]] = None) -> Tuple[bool, float]:
    """Measure foreground within the visible SVG box when its screenshot bounds are known."""
    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    if svg_bounds:
        x, y, width, height = svg_bounds
        left, top = max(0, math.floor(x)), max(0, math.floor(y))
        right = min(im.width, math.ceil(x + width))
        bottom = min(im.height, math.ceil(y + height))
        if right > left and bottom > top:
            im = im.crop((left, top, right, bottom))
    extrema = im.getextrema()
    non_uniform = any(lo != hi for lo, hi in extrema)
    dark = ImageChops.darker(ImageChops.darker(*im.split()[:2]), im.split()[2])
    area = max(im.width * im.height, 1)
    fg = sum(dark.histogram()[:250]) / max(area, 1)
    return non_uniform and fg > 0.002, fg


def max_frame_diff(pngs: List[bytes]) -> float:
    if len(pngs) < 2:
        return 0.0
    ims = [Image.open(io.BytesIO(b)).convert("RGB") for b in pngs]
    best = 0.0
    for i in range(len(ims) - 1):
        diff = ImageChops.difference(ims[i], ims[i + 1])
        hist = diff.histogram()
        total_px = ims[i].width * ims[i].height * 3
        weighted = sum((idx % 256) * cnt for idx, cnt in enumerate(hist))
        best = max(best, weighted / max(total_px, 1))
    return best


def state_changed(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if bool(a.get("has_geometry")) != bool(b.get("has_geometry")):
        return True
    if abs(a.get("opacity", 1.0) - b.get("opacity", 1.0)) > 0.03:
        return True
    if not a.get("has_geometry") or not b.get("has_geometry"):
        return False
    if abs(a.get("cx", 0.0) - b.get("cx", 0.0)) > 1.0:
        return True
    if abs(a.get("cy", 0.0) - b.get("cy", 0.0)) > 1.0:
        return True
    if abs(a.get("w", 0.0) - b.get("w", 0.0)) > 1.0 or abs(a.get("h", 0.0) - b.get("h", 0.0)) > 1.0:
        return True
    da = abs(((a.get("angleDeg", 0.0) - b.get("angleDeg", 0.0) + 180.0) % 360.0) - 180.0)
    if da > 1.5:
        return True
    if a.get("fill") != b.get("fill") or a.get("stroke") != b.get("stroke"):
        return True
    return False


def eval_element_activity(series: List[Dict[str, Any]], times: List[float]) -> Tuple[Optional[float], Optional[float]]:
    """Return (first_active_t, last_active_t) based on state transitions."""
    if len(series) < 2 or not series[0].get("found"):
        return None, None
    first_t = None
    last_t = None
    for i in range(1, len(series)):
        if state_changed(series[i - 1], series[i]):
            if first_t is None:
                # Midpoint interpolation gives better boundary accuracy
                first_t = 0.5 * (times[i - 1] + times[i]) if i > 1 else times[0]
            last_t = times[i]
    return first_t, last_t


def sample_times(duration: float, boundary_times: List[float]) -> List[float]:
    """Build a deterministic timeline grid with at most 0.1s between samples."""
    n_steps = max(25, math.ceil(duration * 10) + 1)
    base_times = [(duration * 0.99) * i / (n_steps - 1) for i in range(n_steps)]
    extra_times = [max(0.0, bt + offset) for bt in boundary_times for offset in (-0.03, 0.03)]
    return sorted({round(t, 4) for t in base_times + [min(duration * 0.99, t) for t in extra_times]})


def check_tier1_dom(samples: List[Dict[str, Any]], allow_clip: bool = False) -> Tuple[bool, bool, List[str]]:
    """Return (dom_in_bounds, dom_motion_detected, tier1_dom_issues)."""
    issues: List[str] = []
    if not samples or not samples[0].get("has_svg"):
        return False, False, ["No SVG root element found"]

    vb = samples[0]["viewBox"]
    in_bounds = True
    if not allow_clip:
        for snap in samples:
            for node in snap.get("leaf_nodes", []):
                if node.get("clipped_ancestor"):
                    continue
                if node.get("has_geometry") and node.get("opacity", 1.0) > 0.05 and node.get("visibility") != "hidden":
                    if (
                        node["minX"] < vb["x"] - 3.0
                        or node["maxX"] > vb["x"] + vb["w"] + 3.0
                        or node["minY"] < vb["y"] - 3.0
                        or node["maxY"] > vb["y"] + vb["h"] + 3.0
                    ):
                        in_bounds = False
                        issues.append(
                            f"Tier 1 containment failed: {node['node_key']} outside viewBox "
                            f"({node['minX']:.1f},{node['minY']:.1f})-({node['maxX']:.1f},{node['maxY']:.1f})"
                        )
                        break
            if not in_bounds:
                break

    dom_motion = False
    n_nodes = len(samples[0].get("leaf_nodes", []))
    for idx in range(n_nodes):
        base = samples[0]["leaf_nodes"][idx]
        for snap in samples[1:]:
            nodes = snap.get("leaf_nodes", [])
            if idx < len(nodes) and state_changed(base, nodes[idx]):
                dom_motion = True
                break
        if dom_motion:
            break

    return in_bounds, dom_motion, issues


def extract_static_refs(page, code: str, static_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Capture immutable ground-truth reference states for unaffected elements."""
    svg = extract_svg(code)
    if not svg or svg_policy(svg):
        raise ValueError("Invalid reference SVG")
    page.set_content(wrap_html(svg), wait_until="domcontentloaded", timeout=5000)
    snap = page.evaluate(JS_PROBE, {"ids": static_ids, "t": 0.0})
    refs = {}
    for sid in static_ids:
        st = snap.get("elements", {}).get(sid, {})
        if st.get("found") and st.get("has_geometry"):
            refs[sid] = {
                "cx": round(st["cx"], 3),
                "cy": round(st["cy"], 3),
                "w": round(st["w"], 3),
                "h": round(st["h"], 3),
                "opacity": round(st["opacity"], 3),
                "angleDeg": round(st["angleDeg"], 3),
                "fill": st.get("fill", ""),
                "stroke": st.get("stroke", ""),
            }
    return refs


def check_behavior_spec(
    samples: List[Dict[str, Any]],
    times: List[float],
    spec: Dict[str, Any],
    timing_mode: str = "default",
) -> Tuple[bool, List[str]]:
    if timing_mode not in ("default", "arrival"):
        raise ValueError(f"Unsupported timing_mode: {timing_mode}")
    failures: List[str] = []
    if not samples or len(samples) != len(times) or any(not snap.get("has_svg") for snap in samples):
        return False, ["Missing root <svg> or incomplete frame telemetry"]

    vb = samples[0]["viewBox"]
    allow_clip = bool(spec.get("allow_clip", False))
    if "viewBox" in spec:
        expected = spec["viewBox"]
        if len(expected) != 4 or any(abs(vb[k] - expected[i]) > 1 for i,k in enumerate(("x","y","w","h"))):
            return False, ["Unexpected viewBox dimensions"]

    reveal_ids = {cid for rule in spec.get("rules", []) if rule["type"] == "stagger_reveal" for cid in rule["order_ids"]}
    # 1. Required elements existence, geometry, and containment
    for t, snap in zip(times, samples):
        for cid in spec.get("required_ids", []):
            st = snap["elements"].get(cid, {})
            if not st.get("found"):
                failures.append(f"Missing required element #{cid} at t={t:.2f}s")
                return False, failures
            if st.get("display") == "none" or st.get("visibility") == "hidden":
                failures.append(f"Required element #{cid} hidden ({st.get('display')}/{st.get('visibility')}) at t={t:.2f}s")
                return False, failures
            if not st.get("has_geometry"):
                failures.append(f"Required element #{cid} has no renderable geometry at t={t:.2f}s")
                return False, failures
            if cid not in reveal_ids and not st.get("visible"):
                return False, [f"Required element #{cid} invisible at t={t:.2f}s"]
            if not allow_clip and st.get("opacity", 1.0) > 0.05:
                if (
                    st["minX"] < vb["x"] - 2.0
                    or st["maxX"] > vb["x"] + vb["w"] + 2.0
                    or st["minY"] < vb["y"] - 2.0
                    or st["maxY"] > vb["y"] + vb["h"] + 2.0
                ):
                    failures.append(
                        f"#{cid} clipped outside viewBox at t={t:.2f}s "
                        f"({st['minX']:.1f},{st['minY']:.1f})-({st['maxX']:.1f},{st['maxY']:.1f})"
                    )
                    return False, failures

    # 2. Non-regression on static elements (checks BOTH playback invariance AND immutable reference match)
    static_refs = spec.get("static_refs", {})
    for aid in spec.get("static_ids", []):
        series = [s["elements"].get(aid, {}) for s in samples]
        if not all(st.get("found") and st.get("has_geometry") for st in series):
            failures.append(f"Static element #{aid} missing or non-renderable")
            continue
        drift_t = next((times[i] for i in range(1, len(series)) if state_changed(series[0], series[i])), None)
        if drift_t is not None:
            failures.append(f"Static element #{aid} moved/changed during playback at t={drift_t:.2f}s")
        ref = static_refs.get(aid)
        if ref:
            st0 = series[0]
            changed = [f"{k} expected {ref[k]:.1f} got {st0[k]:.1f}" for k in ("cx", "cy", "w", "h") if abs(st0[k] - ref[k]) > 2.0]
            if abs(st0["opacity"] - ref["opacity"]) > 0.05:
                changed.append(f"opacity expected {ref['opacity']:.2f} got {st0['opacity']:.2f}")
            if abs(((st0["angleDeg"] - ref.get("angleDeg", 0) + 180) % 360) - 180) > 2.0:
                changed.append(f"angle expected {ref.get('angleDeg', 0):.1f} got {st0['angleDeg']:.1f}")
            changed += [f"{k} expected {ref.get(k)} got {st0.get(k)}" for k in ("fill", "stroke") if st0.get(k) != ref.get(k)]
            if changed:
                # Name the drifted attributes so a repair can restore them.
                failures.append(f"Static element #{aid} tampered vs immutable reference state ({', '.join(changed)})")

    # 3. Rule-specific behavioral predicates
    for rule in spec.get("rules", []):
        rtype = rule["type"]

        if rtype == "translation":
            tid = rule["id"]
            series = [s["elements"].get(tid, {}) for s in samples]
            if not all(st.get("found") and st.get("has_geometry") for st in series):
                failures.append(f"[translation] #{tid} incomplete geometry")
                continue
            pts = [(st["cx"], st["cy"]) for st in series]
            dx = pts[-1][0] - pts[0][0]
            dy = pts[-1][1] - pts[0][1]
            exp_dx, exp_dy = float(rule["dx"]), float(rule["dy"])
            tol = float(rule.get("tol", 8.0))
            if abs(dx - exp_dx) > tol or abs(dy - exp_dy) > tol:
                failures.append(
                    f"[translation] #{tid} endpoint delta=({dx:.1f},{dy:.1f}), expected=({exp_dx:.1f},{exp_dy:.1f})"
                )
                continue
            dist = math.hypot(exp_dx, exp_dy)
            if dist > 1.0:
                ux, uy = exp_dx / dist, exp_dy / dist
                # Trajectory linearity & forward monotonicity check (catches detours / zig-zags)
                projs = []
                max_perp = 0.0
                path_len = 0.0
                for idx, (px, py) in enumerate(pts):
                    vx, vy = px - pts[0][0], py - pts[0][1]
                    proj = vx * ux + vy * uy
                    perp = abs(-vx * uy + vy * ux)
                    max_perp = max(max_perp, perp)
                    projs.append(proj)
                    if idx > 0:
                        path_len += math.hypot(px - pts[idx - 1][0], py - pts[idx - 1][1])
                if max_perp > rule.get("path_tol", 8.0):
                    failures.append(f"[translation] #{tid} deviated {max_perp:.1f}px from straight trajectory")
                if any(projs[k] < projs[k - 1] - 2.0 for k in range(1, len(projs))):
                    failures.append(f"[translation] #{tid} reversed direction mid-trajectory")
                if path_len > dist + 6.0:
                    failures.append(f"[translation] #{tid} path length {path_len:.1f} > straight distance {dist:.1f}")
                if "duration_s" in rule:
                    expected_start = float(rule.get("begin", 0.0))
                    expected_end = float(rule["end"]) if "end" in rule else expected_start + float(rule["duration_s"])
                    time_tol = float(rule.get("time_tol", 0.15))
                    if timing_mode == "arrival":
                        start_px_tol = min(1.0, max(0.25, dist * 0.015))
                        pre_start = [projs[k] for k, tt in enumerate(times) if tt < expected_start - time_tol]
                        if pre_start and max(abs(p) for p in pre_start) > start_px_tol:
                            failures.append(
                                f"[translation] #{tid} started moving before begin={expected_start:.2f}s-{time_tol:.2f}s"
                            )
                        arrive_thresh = min(max(dist - 2.0, dist * 0.98), dist * 0.99) - max(0.05, dist * 0.0005)
                        by_end = [
                            times[k]
                            for k, p in enumerate(projs)
                            if times[k] <= expected_end + time_tol and p >= arrive_thresh
                        ]
                        settle_eps = min(0.05, dist * 0.001)
                        early_settled = next(
                            (
                                times[k]
                                for k, p in enumerate(projs)
                                if times[k] < expected_end - time_tol
                                and p >= arrive_thresh
                                and abs(projs[-1] - p) <= settle_eps
                            ),
                            None,
                        )
                        if early_settled is not None:
                            failures.append(
                                f"[translation] #{tid} arrived early at {early_settled:.2f}s, "
                                f"expected {expected_end:.2f}s±{time_tol:.2f}s"
                            )
                        elif not by_end:
                            failures.append(
                                f"[translation] #{tid} did not arrive by {expected_end + time_tol:.2f}s "
                                f"(expected {expected_end:.2f}s±{time_tol:.2f}s)"
                            )
                        post_end = [projs[k] for k, tt in enumerate(times) if tt > expected_end + time_tol]
                        if post_end and max(abs(p - dist) for p in post_end) > max(2.0, dist * 0.02):
                            failures.append(
                                f"[translation] #{tid} continued moving after end={expected_end:.2f}s+{time_tol:.2f}s"
                            )
                    else:
                        threshold = max(3.0, dist * 0.95)
                        reached = next((times[k] for k, progress in enumerate(projs) if progress >= threshold), None)
                        if reached is None or abs(reached - expected_end) > time_tol:
                            failures.append(
                                f"[translation] #{tid} reached 95% at {reached if reached is not None else 'never'}s, "
                                f"expected {expected_end:.2f}s±{time_tol:.2f}s"
                            )
                # Optional temporal bounds if specified (arrival mode enforces start/end with time_tol above)
                if "begin" in rule and "end" in rule and not (timing_mode == "arrival" and "duration_s" in rule):
                    b_t, e_t = float(rule["begin"]), float(rule["end"])
                    pre = [projs[k] for k, tt in enumerate(times) if tt < b_t - 0.05]
                    post = [projs[k] for k, tt in enumerate(times) if tt > e_t + 0.05]
                    if pre and max(abs(p) for p in pre) > 3.0:
                        failures.append(f"[translation] #{tid} moved before begin={b_t}s")
                    if post and max(abs(p - dist) for p in post) > 4.0:
                        failures.append(f"[translation] #{tid} continued moving after end={e_t}s")

        elif rtype == "orbit":
            tid = rule["id"]
            hub_id = rule["hub_id"]
            series = [s["elements"].get(tid, {}) for s in samples]
            hub_series = [s["elements"].get(hub_id, {}) for s in samples]
            if not all(st.get("found") and st.get("has_geometry") for st in series + hub_series):
                failures.append(f"[orbit] #{tid} or #{hub_id} incomplete geometry")
                continue
            hx, hy = hub_series[0]["cx"], hub_series[0]["cy"]
            angles = [math.degrees(math.atan2(st["cy"] - hy, st["cx"] - hx)) for st in series]
            unwrapped = unwrap_angles(angles)
            d_ang = unwrapped[-1] - unwrapped[0]
            radii = [math.hypot(st["cx"] - hx, st["cy"] - hy) for st in series]
            exp_deg = float(rule["degrees"])
            exp_r = float(rule["radius"])
            if abs(d_ang - exp_deg) > rule.get("deg_tol", 20.0):
                failures.append(f"[orbit] #{tid} swept {d_ang:.1f} deg, expected {exp_deg:.1f} deg")
            # Monotonic angular sign check
            step_deltas = [unwrapped[i] - unwrapped[i - 1] for i in range(1, len(unwrapped))]
            sign = 1.0 if exp_deg >= 0 else -1.0
            if any(sd * sign < -3.0 for sd in step_deltas):
                failures.append(f"[orbit] #{tid} reversed angular direction mid-orbit")
            if max(abs(r - exp_r) for r in radii) > rule.get("rad_tol", 8.0):
                failures.append(f"[orbit] #{tid} radius drifted outside {exp_r}±8px")

        elif rtype == "rotation":
            tid = rule["id"]
            series = [s["elements"].get(tid, {}) for s in samples]
            if not all(st.get("found") and st.get("has_geometry") for st in series):
                failures.append(f"[rotation] #{tid} incomplete geometry")
                continue
            angles = unwrap_angles([st["angleDeg"] for st in series])
            d_ang = angles[-1] - angles[0]
            exp_deg = float(rule["degrees"])
            if abs(d_ang - exp_deg) > rule.get("deg_tol", 15.0):
                failures.append(f"[rotation] #{tid} rotated {d_ang:.1f} deg, expected {exp_deg:.1f} deg")
            step_deltas = [angles[i] - angles[i - 1] for i in range(1, len(angles))]
            sign = 1.0 if exp_deg >= 0 else -1.0
            if any(sd * sign < -3.0 for sd in step_deltas):
                failures.append(f"[rotation] #{tid} reversed rotation mid-motion")
            px, py = rule["pivot"]
            pts = [
                (
                    st["mat"]["a"] * px + st["mat"]["c"] * py + st["mat"]["e"],
                    st["mat"]["b"] * px + st["mat"]["d"] * py + st["mat"]["f"],
                )
                for st in series
            ]
            drift = max(math.hypot(x - pts[0][0], y - pts[0][1]) for x, y in pts)
            if drift > rule.get("pivot_tol", 5.0):
                failures.append(f"[rotation] #{tid} pivot drifted {drift:.1f}px from ({px},{py})")

        elif rtype == "scale":
            tid = rule["id"]
            series = [s["elements"].get(tid, {}) for s in samples]
            if not all(st.get("found") and st.get("has_geometry") for st in series):
                failures.append(f"[scale] #{tid} incomplete geometry")
                continue
            if not all(st.get("visible") for st in series):
                failures.append(f"[scale] #{tid} became invisible during scale")
                continue
            w0, h0 = series[0]["w"], series[0]["h"]
            w1, h1 = series[-1]["w"], series[-1]["h"]
            ratio_w = w1 / max(w0, 1e-3)
            ratio_h = h1 / max(h0, 1e-3)
            if abs(ratio_w - rule["scale_x"]) > 0.15 or abs(ratio_h - rule["scale_y"]) > 0.15:
                failures.append(
                    f"[scale] #{tid} ratio=({ratio_w:.2f},{ratio_h:.2f}), "
                    f"expected=({rule['scale_x']:.2f},{rule['scale_y']:.2f})"
                )
            if rule.get("monotonic"):
                for dimension, values in (("width", [st["w"] for st in series]),
                                          ("height", [st["h"] for st in series])):
                    direction = 1 if values[-1] >= values[0] else -1
                    if any((values[k] - values[k - 1]) * direction < -1.0 for k in range(1, len(values))):
                        failures.append(f"[scale] #{tid} {dimension} changed direction during monotonic scale")
                        break

        elif rtype == "sequence":
            id1, id2 = rule["first_id"], rule["second_id"]
            s1 = [s["elements"].get(id1, {}) for s in samples]
            s2 = [s["elements"].get(id2, {}) for s in samples]
            if not all(st.get("found") and st.get("has_geometry") for st in s1 + s2):
                failures.append(f"[sequence] #{id1} or #{id2} incomplete geometry")
                continue
            f1, l1 = eval_element_activity(s1, times)
            f2, l2 = eval_element_activity(s2, times)
            if f1 is None or l1 is None or f2 is None or l2 is None:
                failures.append(f"[sequence] missing motion in #{id1} or #{id2}")
            elif f2 < l1 - rule.get("time_tol", 0.12):
                failures.append(
                    f"[sequence] #{id2} started at {f2:.2f}s before #{id1} ended at {l1:.2f}s"
                )

        elif rtype == "stagger_reveal":
            order_ids = rule["order_ids"]
            expected_gap = rule.get("gap_s")
            gap_tol = float(rule.get("gap_tol", 0.22))
            start_at = float(rule.get("start_s", 0.0))
            start_tol = float(rule.get("start_tol", 0.15))
            start_times: List[float] = []
            for cid in order_ids:
                cs = [s["elements"].get(cid, {}) for s in samples]
                if not all(st.get("found") and st.get("has_geometry") for st in cs):
                    failures.append(f"[stagger_reveal] #{cid} missing or non-renderable")
                    continue
                ops = [st.get("opacity", 1.0) for st in cs]
                op0, op_end = ops[0], ops[-1]
                if op0 > 0.15 or op_end < 0.85:
                    failures.append(f"[stagger_reveal] #{cid} opacity {op0:.2f}->{op_end:.2f} invalid")
                    continue
                if any(ops[k] < ops[k - 1] - 0.05 for k in range(1, len(ops))):
                    failures.append(f"[stagger_reveal] #{cid} opacity decreased unexpectedly")
                    continue
                # Find precise onset time when opacity first rises above 0.08
                onset_t = None
                for k in range(len(cs)):
                    if ops[k] > 0.08:
                        if k == 0:
                            onset_t = times[0]
                        else:
                            # Linear interpolate between k-1 and k
                            frac = (0.08 - ops[k - 1]) / max(ops[k] - ops[k - 1], 1e-6)
                            onset_t = times[k - 1] + max(0.0, min(1.0, frac)) * (times[k] - times[k - 1])
                        break
                if onset_t is None:
                    failures.append(f"[stagger_reveal] #{cid} never became visible")
                    continue
                if not start_times and abs(onset_t - start_at) > start_tol:
                    failures.append(
                        f"[stagger_reveal] #{cid} first reveal started at {onset_t:.2f}s, "
                        f"expected {start_at:.2f}s±{start_tol:.2f}s"
                    )
                if start_times and onset_t <= start_times[-1] + 0.05:
                    failures.append(
                        f"[stagger_reveal] #{cid} revealed at {onset_t:.2f}s <= prev {start_times[-1]:.2f}s"
                    )
                    continue
                if start_times and expected_gap is not None:
                    actual_gap = onset_t - start_times[-1]
                    if abs(actual_gap - float(expected_gap)) > gap_tol:
                        failures.append(
                            f"[stagger_reveal] #{cid} stagger gap {actual_gap:.2f}s != expected {expected_gap:.2f}s"
                        )
                        continue
                start_times.append(onset_t)

        else:
            failures.append(f"Unsupported behavioral predicate: {rtype}")

    return len(failures) == 0, failures


def launch_browser(p):
    path = os.environ.get("MOTIONCRAFT_CHROMIUM")
    return p.chromium.launch(**({"executable_path": path} if path else {}))


def new_context(browser):
    context = browser.new_context(viewport={"width": 600, "height": 600}, service_workers="block")
    context.route("**/*", lambda route: route.abort() if route.request.url.startswith(("http:", "https:", "file:")) else route.continue_())
    return context


def svg_policy(svg: str) -> List[str]:
    """Restrict the starter renderer to declarative, self-contained SVG/CSS."""
    try:
        root = ET.fromstring(svg)
    except (ET.ParseError, TypeError):
        return ["Invalid SVG XML"]
    if root.tag.split("}")[-1].lower() != "svg":
        return ["Missing SVG root"]
    issues = []
    for el in root.iter():
        name = el.tag.split("}")[-1].lower()
        if name in {"script", "foreignobject", "iframe", "object", "embed"}:
            issues.append(f"Unsupported active element: {name}")
        for key, value in el.attrib.items():
            key = key.split("}")[-1].lower()
            if key.startswith("on"):
                issues.append(f"Unsupported event handler: {key}")
            if key in {"href", "src"} and not (value.startswith("#") or value.startswith("data:image/")):
                issues.append(f"External dependency: {value[:160]}")
    if re.search(r"@import|url\(\s*['\"]?(?:https?:|//|file:)", svg, re.I):
        issues.append("External CSS dependency")
    return sorted(set(issues))


def infer_duration(svg: str) -> float:
    """Return the verifier's existing bounded observation window."""
    def seconds(value):
        match = re.fullmatch(r"([0-9.]+)(ms|s)?", value.strip())
        return float(match.group(1)) / (1000 if match.group(2) == "ms" else 1) if match else 0.0
    ends = []
    try:
        for element in ET.fromstring(svg).iter():
            if "dur" in element.attrib:
                ends.append(seconds(element.attrib.get("begin", "0")) + seconds(element.attrib["dur"]))
    except (ET.ParseError, ValueError, TypeError):
        pass
    return min(12.0, max([2.0] + ends))


def infer_timeline_duration(svg: str) -> float:
    """Return a bounded SVG timeline length, resolving SMIL end and repeat events."""
    limit = 40.0

    def seconds(value):
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(ms|s)?", value.strip())
        return min(limit, float(match.group(1)) / (1000 if match.group(2) == "ms" else 1)) if match else None

    animations = []
    by_id = {}
    try:
        for element in ET.fromstring(svg).iter():
            if "dur" not in element.attrib:
                continue
            duration = seconds(element.attrib["dur"])
            if duration is None:
                continue
            repeat_count = element.attrib.get("repeatCount", "1")
            try:
                repeats = (limit / duration if duration else 0) if repeat_count == "indefinite" else max(0.0, float(repeat_count))
            except ValueError:
                repeats = 1.0
            active = min(limit, duration * repeats)
            repeat_duration = seconds(element.attrib.get("repeatDur", ""))
            if repeat_duration is not None:
                active = min(active, repeat_duration)
            node = {"id": element.attrib.get("id"), "begin": element.attrib.get("begin", "0"),
                    "duration": duration, "active": active, "start": None}
            animations.append(node)
            if node["id"]:
                by_id[node["id"]] = node
    except (ET.ParseError, ValueError, TypeError):
        pass

    event = re.compile(r"^([\w:.-]+)\.(end|repeat(?:\(([0-9]+)\))?)([+-].+)?$")
    for _ in range(len(animations) + 1):
        changed = False
        for node in animations:
            candidates = []
            for token in node["begin"].split(";"):
                token = token.strip()
                numeric = seconds(token)
                if numeric is not None:
                    candidates.append(numeric)
                    continue
                match = event.fullmatch(token)
                if not match:
                    continue
                source = by_id.get(match.group(1))
                if not source or source["start"] is None:
                    continue
                if match.group(2) == "end":
                    event_time = source["start"] + source["active"]
                else:
                    repeat_index = int(match.group(3) or 1)
                    boundary = source["duration"] * repeat_index
                    if boundary >= source["active"]:
                        continue
                    event_time = source["start"] + boundary
                offset = seconds(match.group(4).lstrip("+-")) if match.group(4) else 0
                if match.group(4) and match.group(4).startswith("-"):
                    offset = -offset
                candidates.append(max(0, min(limit, event_time + (offset or 0))))
            if candidates:
                start = max(candidates)
                if node["start"] != start:
                    node["start"] = start
                    changed = True
        if not changed:
            break
    ends = [node["start"] + node["active"] for node in animations if node["start"] is not None]
    return min(limit, max([2.0] + ends))


def _probe_sample(page, code: str, check_spec: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[float]]:
    svg_only = extract_svg(code)
    xml_ok = False
    if svg_only:
        try:
            ET.fromstring(svg_only)
            xml_ok = True
        except ET.ParseError:
            xml_ok = False

    policy_issues = svg_policy(svg_only) if svg_only else ["Missing SVG"]
    errors: List[str] = list(policy_issues)
    blocked_requests: List[str] = []

    def on_console(msg):
        if msg.type == "error":
            errors.append(msg.text)

    def on_pageerror(err):
        errors.append(str(err))

    def on_req_failed(req):
        if req.url.startswith(("http://", "https://")):
            blocked_requests.append(req.url)

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("requestfailed", on_req_failed)

    duration = float(check_spec.get("duration", 2.0)) if check_spec else infer_duration(svg_only or "")
    allow_clip = bool(check_spec.get("allow_clip", False)) if check_spec else False
    ids = list(dict.fromkeys(
        (check_spec.get("required_ids", []) if check_spec else [])
        + (check_spec.get("static_ids", []) if check_spec else [])
    ))

    # Keep the existing 25-point minimum while resolving short events on long scenes.
    times = sample_times(duration, check_spec.get("boundary_times", []) if check_spec else [])

    png_targets = {0, len(times) // 4, len(times) // 2, (3 * len(times)) // 4, len(times) - 1}
    samples: List[Dict[str, Any]] = []
    pngs: List[bytes] = []
    svg_bounds = None

    try:
        if policy_issues:
            raise ValueError("SVG outside starter renderer policy")
        page.set_content(wrap_html(svg_only), wait_until="domcontentloaded", timeout=5000)
        svg_bounds = page.evaluate("""() => { const s = document.querySelector('svg'); if (!s) return null;
            const r = s.getBoundingClientRect();
            const left = Math.max(r.left, 0), top = Math.max(r.top, 0);
            const right = Math.min(r.right, innerWidth), bottom = Math.min(r.bottom, innerHeight);
            return [left, top, Math.max(0, right - left), Math.max(0, bottom - top)]; }""")
        for idx, t in enumerate(times):
            snap = page.evaluate(JS_PROBE, {"ids": ids, "t": t})
            samples.append(snap)
            if idx in png_targets:
                pngs.append(page.screenshot(type="png", timeout=5000))
    except Exception as e:
        errors.append(f"Playwright exception: {e}")
    finally:
        page.remove_listener("console", on_console)
        page.remove_listener("pageerror", on_pageerror)
        page.remove_listener("requestfailed", on_req_failed)

    has_svg = bool(samples and samples[0].get("has_svg"))
    non_blank = any(image_stats(p, svg_bounds)[0] for p in pngs) if pngs else False
    pixel_diff = max_frame_diff(pngs)
    dom_in_bounds, dom_motion, tier1_dom_issues = check_tier1_dom(samples, allow_clip=allow_clip)
    motion_detected = (pixel_diff > 0.15) or dom_motion

    tier1_issues: List[str] = list(tier1_dom_issues)
    if not xml_ok:
        tier1_issues.append("Invalid or missing XML <svg>")
    if errors:
        tier1_issues.append(f"Runtime/JS errors: {errors}")
    if blocked_requests:
        tier1_issues.append(f"External network blocked: {blocked_requests}")
    if not non_blank:
        tier1_issues.append("Rendered frames are blank")
    if not motion_detected:
        tier1_issues.append(f"No visual or DOM motion detected (pixel_diff={pixel_diff:.3f})")

    tier1_pass = (
        xml_ok
        and has_svg
        and len(samples) == len(times)
        and len(errors) == 0
        and len(blocked_requests) == 0
        and non_blank
        and dom_in_bounds
        and motion_detected
    )
    base = {
        "xml_ok": xml_ok,
        "has_svg": has_svg,
        "js_errors": errors,
        "external_requests_blocked": blocked_requests,
        "non_blank": non_blank,
        "dom_in_bounds": dom_in_bounds,
        "dom_motion_detected": dom_motion,
        "pixel_diff": round(pixel_diff, 4),
        "tier1_pass": tier1_pass,
        "tier1_issues": tier1_issues,
    }
    return base, samples, times


def _grade_sample(
    base: Dict[str, Any],
    samples: List[Dict[str, Any]],
    times: List[float],
    check_spec: Optional[Dict[str, Any]] = None,
    timing_mode: str = "default",
) -> Dict[str, Any]:
    if timing_mode not in ("default", "arrival"):
        raise ValueError(f"Unsupported timing_mode: {timing_mode}")
    tier1_pass = base["tier1_pass"]
    tier1_issues = base["tier1_issues"]
    tier2_pass: Optional[bool] = None
    behavior_failures: List[str] = []
    if check_spec is not None:
        if not base["xml_ok"] or not base["has_svg"]:
            tier2_pass = False
            behavior_failures = list(tier1_issues)
        else:
            try:
                tier2_pass, behavior_failures = check_behavior_spec(
                    samples, times, check_spec, timing_mode=timing_mode
                )
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                tier2_pass, behavior_failures = False, [f"Invalid check spec or telemetry: {exc}"]
            if not tier1_pass:
                tier2_pass = False
                for issue in tier1_issues:
                    if issue not in behavior_failures:
                        behavior_failures.append(issue)

    verification_level = "tier2_behavior" if check_spec is not None else "tier1_render"
    passed = bool(tier2_pass) if check_spec is not None else tier1_pass
    verification_status = (
        ("behavior_verified_pass" if passed else "failed")
        if check_spec is not None
        else ("render_verified_pass" if passed else "failed")
    )

    return {
        "verification_level": verification_level,
        "verification_status": verification_status,
        "passed": passed,
        **base,
        "tier2_pass": tier2_pass,
        "behavior_failures": behavior_failures,
    }


def verify_sample(
    page,
    code: str,
    check_spec: Optional[Dict[str, Any]] = None,
    timing_mode: str = "default",
) -> Dict[str, Any]:
    if timing_mode not in ("default", "arrival"):
        raise ValueError(f"Unsupported timing_mode: {timing_mode}")
    base, samples, times = _probe_sample(page, code, check_spec)
    return _grade_sample(base, samples, times, check_spec, timing_mode=timing_mode)


def verify_jsonl(path: str) -> List[Dict[str, Any]]:
    results = []
    with sync_playwright() as p:
        browser = launch_browser(p)
        context = new_context(browser)
        page = context.new_page()
        with open(path) as f:
            for line in f:
                row = json.loads(line)
                res = verify_sample(page, row["completion"], row.get("check_spec"))
                res["scene_id"] = row["scene_id"]
                res["task_type"] = row["task_type"]
                results.append(res)
        browser.close()
    return results


if __name__ == "__main__":
    import sys
    out = verify_jsonl(sys.argv[1])
    passed_cnt = sum(1 for r in out if r["passed"])
    t1 = sum(1 for r in out if r["tier1_pass"])
    t2_rows = [r for r in out if r["tier2_pass"] is not None]
    t2 = sum(1 for r in t2_rows if r["tier2_pass"])
    print(f"Verified {len(out)} rows | Overall pass: {passed_cnt}/{len(out)} | Tier1: {t1}/{len(out)} | Tier2: {t2}/{len(t2_rows)}")
    for r in out:
        if not r["passed"]:
            print(f"  FAIL {r['scene_id']} ({r['task_type']}): {r['behavior_failures'] or r['tier1_issues']}")
