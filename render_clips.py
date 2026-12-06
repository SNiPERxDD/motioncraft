"""Render SVG animations to deterministic MP4 clips by seeking the timeline frame by frame.

Each frame pauses SMIL and CSS/WAAPI animations at an exact time before the screenshot, so a
clip depends only on the SVG, not on wall-clock timing. Requires ffmpeg on PATH.
"""
import argparse
import subprocess
import tempfile
from pathlib import Path
from common import digest, read_rows
from verify_behavior import extract_svg, infer_timeline_duration, launch_browser, new_context, svg_policy, wrap_html
from playwright.sync_api import sync_playwright

SEEK = """t => {
  const svg = document.querySelector("svg");
  if (svg && typeof svg.pauseAnimations === "function") {
    try { svg.pauseAnimations(); svg.setCurrentTime(t); } catch (e) {}
  }
  for (const a of (document.getAnimations ? document.getAnimations() : [])) {
    try { a.pause(); a.currentTime = t * 1000; } catch (e) {}
  }
  if (svg) svg.getBoundingClientRect();
}"""

CSS_SPAN = """() => {
  let end = 0;
  for (const a of (document.getAnimations ? document.getAnimations() : [])) {
    const t = a.effect && a.effect.getComputedTiming ? a.effect.getComputedTiming() : null;
    if (!t) continue;
    const iters = Number.isFinite(t.iterations) ? t.iterations : 1;
    end = Math.max(end, (t.delay || 0) + (Number(t.duration) || 0) * iters);
  }
  return end / 1000;
}"""


# Fill the frame so small icons stay legible to a vision judge; the viewBox keeps the aspect ratio.
FIT = """() => {
  const svg = document.querySelector("svg");
  if (!svg) return;
  if (!svg.getAttribute("viewBox")) {
    const w = parseFloat(svg.getAttribute("width")) || svg.clientWidth;
    const h = parseFloat(svg.getAttribute("height")) || svg.clientHeight;
    if (w && h) svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  }
  svg.setAttribute("width", "100%");
  svg.setAttribute("height", "100%");
  svg.style.width = "100vw";
  svg.style.height = "100vh";
}"""


def clip_name(row):
    """Clips are keyed by content, so a changed SVG never reuses the clip of an earlier version."""
    return f"{row['scene_id']}_{digest([row['completion'] or ''])[:12]}.mp4"


def clip_seconds(clip):
    """Timeline seconds a clip covers (clips are capped, so long chains may be cut short)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)],
                         capture_output=True, text=True)
    try:
        return round(float(out.stdout.strip()), 2)
    except ValueError:
        return None


def clip_duration(page, svg, max_seconds):
    return max(2.0, min(max_seconds, max(infer_timeline_duration(svg), page.evaluate(CSS_SPAN))))


def render_clip(page, code, out_path, fps=8, max_seconds=10.0):
    """Write an MP4 for one SVG; return its duration in seconds, or None if no SVG renders."""
    svg = extract_svg(code or "")
    if not svg or svg_policy(svg):  # same declarative-only policy as the verifier
        return None
    page.set_content(wrap_html(svg), wait_until="domcontentloaded", timeout=5000)
    page.evaluate(FIT)
    duration = clip_duration(page, svg, max_seconds)
    frames = max(2, int(round(duration * fps)))
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(frames):
            page.evaluate(SEEK, duration * i / (frames - 1))
            page.screenshot(path=f"{tmp}/{i:04d}.png", type="png", timeout=5000)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", f"{tmp}/%04d.png",
                        "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(out_path)],
                       check=True)
    return duration


def human_labeled_items():
    from triage_server import load_items
    return [{"scene_id": it["id"], "prompt": it["prompt"], "completion": it["svg_orig"]}
            for it in load_items() if it["group"] == "sagoge"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", help="'human' for the 129 triaged SAgoge rows, or a JSONL with scene_id and completion")
    p.add_argument("--out-dir", default="cache/clips")
    p.add_argument("--fps", type=int, default=8)
    p.add_argument("--max-seconds", type=float, default=10.0)
    p.add_argument("--size", type=int, default=480)
    a = p.parse_args()
    rows = human_labeled_items() if a.source == "human" else list(read_rows(a.source))
    out_dir = Path(a.out_dir)
    done = failed = 0
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        ctx = new_context(browser)
        page = ctx.new_page()
        page.set_viewport_size({"width": a.size, "height": a.size})
        for row in rows:
            out = out_dir / clip_name(row)
            if out.exists():
                done += 1
                continue
            try:
                if render_clip(page, row["completion"], out, a.fps, a.max_seconds) is None:
                    failed += 1
                else:
                    done += 1
            except Exception as exc:
                failed += 1
                print(row["scene_id"], "render failed:", type(exc).__name__, str(exc)[:160], flush=True)
        browser.close()
    print(f"clips ready: {done}; not renderable: {failed}; dir: {out_dir}")


if __name__ == "__main__":
    main()
