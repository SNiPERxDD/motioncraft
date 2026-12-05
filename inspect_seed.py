import json
from collections import Counter
from html import escape
from pathlib import Path
from common import read_rows
from prepare_seed import normalize
from verify_behavior import infer_timeline_duration, wrap_html


def find_cached_sagoge():
    hits = sorted(Path("cache/hf").rglob("text2sani_alpaca.jsonl"))
    if not hits:
        raise FileNotFoundError("Cached text2sani_alpaca.jsonl not found under cache/hf")
    return hits[0]


def card_html(item, kind):
    badge_cls = "pass" if item["passed"] else "fail"
    badge_txt = "ACCEPTED" if item["passed"] else "REJECTED"
    duration = float(item.get("duration", 2.0))
    issues = item.get("issues") or []
    issue_str = "; ".join(issues) if issues else "Passed all checks"
    srcdoc = escape(wrap_html(item["svg"]), quote=True)
    meta = (
        f"tier={escape(item.get('level', ''))} | "
        f"pixel_diff={item.get('pixel_diff', '-')} | "
        f"in_bounds={item.get('dom_in_bounds', '-')} | "
        f"dom_motion={item.get('dom_motion_detected', '-')}"
    )
    return f"""
    <div class="card {kind}" data-kind="{kind}">
      <div class="top">
        <span class="badge {badge_cls}">{badge_txt}</span>
        <strong>{escape(item['scene_id'])}</strong>
        <span class="meta">{meta}</span>
      </div>
      <div class="reason"><b>Reason:</b> {escape(issue_str)}</div>
      <div class="grid">
        <div class="preview" data-duration="{duration:g}">
          <div class="frame-wrap">
            <iframe sandbox="allow-same-origin" srcdoc="{srcdoc}" loading="lazy" onload="setupTimeline(this)"></iframe>
            <svg class="comet-track" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <path class="comet-line" d="M2 2H98V98H2Z" pathLength="1000" />
            </svg>
          </div>
          <div class="timeline" data-duration="{duration:g}">
            <button onclick="playTimeline(this)">Play</button>
            <button onclick="pauseTimeline(this)">Pause</button>
            <button onclick="replayTimeline(this)">Replay</button>
            <label><input type="checkbox" checked> Loop</label>
            <input type="range" min="0" max="{duration:g}" step="0.01" value="0" oninput="scrubTimeline(this)">
            <output>0.00 / {duration:.2f}s</output>
          </div>
        </div>
        <div class="info">
          <div class="prompt"><b>Prompt:</b><pre>{escape(item['prompt'])}</pre></div>
          <details><summary>SVG Source ({len(item['svg'])} chars)</summary><pre>{escape(item['svg'])}</pre></details>
        </div>
      </div>
    </div>"""


def main():
    seed_rows = list(read_rows("data/seed_original.jsonl"))
    audit_rows = list(read_rows("data/sagoge_render_audit.jsonl"))
    sagoge_path = find_cached_sagoge()

    # Recover prompt + SVG for every audited SAgoge line
    needed_lines = {r["source_line"]: r for r in audit_rows}
    recovered = {}
    for idx, raw in enumerate(read_rows(sagoge_path), 1):
        if idx in needed_lines:
            norm = normalize(raw, idx, "cached")
            if norm:
                recovered[needed_lines[idx]["scene_id"]] = norm

    reason_counts = Counter()
    rejected_items, accepted_sagoge, procedural_items = [], [], []

    for r in audit_rows:
        src = recovered.get(r["scene_id"], {"prompt": "(unavailable)", "completion": "<svg/>"})
        item = {
            "scene_id": f"{r['scene_id']} (line {r['source_line']})",
            "passed": r["passed"],
            "issues": r.get("tier1_issues", []),
            "level": r.get("verification_level", "tier1_render"),
            "pixel_diff": r.get("pixel_diff"),
            "dom_in_bounds": r.get("dom_in_bounds"),
            "dom_motion_detected": r.get("dom_motion_detected"),
            "prompt": src["prompt"],
            "svg": src["completion"],
            "duration": infer_timeline_duration(src["completion"]),
        }
        if not r["passed"]:
            for iss in item["issues"]:
                reason_counts[iss.split(":")[0]] += 1
            rejected_items.append(item)
        else:
            accepted_sagoge.append(item)

    for r in seed_rows:
        if r["source"].startswith("procedural"):
            procedural_items.append({
                "scene_id": f"{r['scene_id']} ({r['family']} / {r['task_type']})",
                "passed": True,
                "issues": [],
                "level": r.get("verification_level", "tier2_behavior"),
                "pixel_diff": "-",
                "dom_in_bounds": True,
                "dom_motion_detected": True,
                "prompt": r["prompt"],
                "svg": r["completion"],
                "duration": r["check_spec"]["duration"],
            })

    print("Rejection reason summary (29 rejected SAgoge rows):")
    for k, v in reason_counts.most_common():
        print(f"  {v:3d}x  {k}")

    cards = (
        "".join(card_html(x, "rejected") for x in rejected_items)
        + "".join(card_html(x, "accepted") for x in accepted_sagoge)
        + "".join(card_html(x, "procedural") for x in procedural_items)
    )

    html = f"""<!doctype html><meta charset="utf-8"><title>Seed Inspection</title>
<style>
  body{{font:14px system-ui;margin:24px auto;max-width:1100px;background:#f8fafc;color:#0f172a;padding:0 16px}}
  .tabs{{display:flex;gap:10px;margin:16px 0;position:sticky;top:0;background:#f8fafc;padding:10px 0;z-index:10;border-bottom:1px solid #cbd5e1}}
  .tabs button{{padding:8px 14px;border:1px solid #94a3b8;background:#fff;border-radius:8px;cursor:pointer;font-weight:600}}
  .tabs button.active{{background:#0f172a;color:#fff;border-color:#0f172a}}
  .card{{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:16px;margin:14px 0}}
  .top{{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:8px}}
  .badge{{padding:2px 8px;border-radius:6px;font-size:12px;font-weight:700}}
  .badge.pass{{background:#dcfce7;color:#166534}}
  .badge.fail{{background:#fee2e2;color:#991b1b}}
  .meta{{color:#475569;font-size:12px}}
  .reason{{background:#f1f5f9;padding:8px 10px;border-radius:6px;margin-bottom:12px;font-size:13px}}
  .grid{{display:grid;grid-template-columns:280px 1fr;gap:16px;align-items:start}}
  .frame-wrap{{position:relative;width:260px;height:260px}}
  .preview iframe{{width:260px;height:260px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;display:block}}
  .comet-track{{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}}
  .comet-line{{fill:none;stroke:#22d3ee;stroke-width:2;stroke-linecap:round;stroke-dasharray:80 920;stroke-dashoffset:0;filter:drop-shadow(0 0 4px #06b6d4);opacity:0}}
  .preview button{{margin-top:6px;padding:4px 10px;cursor:pointer}}
  .timeline{{display:flex;gap:4px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px}}
  .timeline input[type=range]{{width:100%}}
  pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f8fafc;padding:8px;border-radius:6px;max-height:220px;overflow:auto;font-size:12px}}
  .hidden{{display:none}}
</style>
<script>
function setupTimeline(frame) {{
  const doc = frame.contentDocument;
  const svg = doc && doc.querySelector('svg');
  if (!svg) return;
  const timeline = frame.closest('.preview').querySelector('.timeline');
  const player = {{doc, svg, timeline, frame, duration:Number(timeline.dataset.duration), time:0, playing:false, last:0}};
  frame._player = player;
  setTimeline(player, 0);
  playTimeline(frame);
}}
function setTimeline(player, time) {{
  player.time = Math.max(0, Math.min(player.duration, time));
  player.svg.pauseAnimations();
  player.svg.setCurrentTime(player.time);
  player.doc.getAnimations().forEach(animation => {{ animation.pause(); animation.currentTime = player.time * 1000; }});
  const slider = player.timeline.querySelector('input[type=range]');
  slider.value = player.time;
  player.timeline.querySelector('output').value = player.time.toFixed(2) + ' / ' + player.duration.toFixed(2) + 's';
  const comet = player.frame.parentElement.querySelector('.comet-line');
  comet.style.strokeDashoffset = -1000 * player.time / player.duration;
  comet.style.opacity = '1';
}}
function playTimeline(button) {{
  const frame = button.tagName === 'IFRAME' ? button : button.closest('.preview').querySelector('iframe');
  const player = frame._player;
  if (!player || player.playing) return;
  player.playing = true;
  player.last = performance.now();
  requestAnimationFrame(now => tickTimeline(player, now));
}}
function tickTimeline(player, now) {{
  if (!player.playing) return;
  let time = player.time + (now - player.last) / 1000;
  player.last = now;
  if (time >= player.duration) {{
    if (player.timeline.querySelector('input[type=checkbox]').checked) time = 0;
    else {{ time = player.duration; player.playing = false; }}
  }}
  setTimeline(player, time);
  if (player.playing) requestAnimationFrame(next => tickTimeline(player, next));
}}
function pauseTimeline(button) {{
  const player = button.closest('.preview').querySelector('iframe')._player;
  if (player) player.playing = false;
}}
function replayTimeline(button) {{
  const player = button.closest('.preview').querySelector('iframe')._player;
  if (player) {{ player.playing = false; setTimeline(player, 0); playTimeline(button); }}
}}
function scrubTimeline(slider) {{
  const player = slider.closest('.timeline').parentElement.querySelector('iframe')._player;
  if (player) {{ player.playing = false; setTimeline(player, Number(slider.value)); }}
}}
</script>
<h1>MotionCraft Seed Inspection</h1>
<p>Procedural Pilot: <b>{len(procedural_items)}</b> | SAgoge Accepted: <b>{len(accepted_sagoge)}</b> | SAgoge Rejected: <b>{len(rejected_items)}</b></p>
<div class="tabs">
  <button class="active" onclick="show('rejected', this)">Rejected SAgoge ({len(rejected_items)})</button>
  <button onclick="show('accepted', this)">Accepted SAgoge ({len(accepted_sagoge)})</button>
  <button onclick="show('procedural', this)">Procedural Pilot ({len(procedural_items)})</button>
  <button onclick="show('all', this)">All ({len(rejected_items)+len(accepted_sagoge)+len(procedural_items)})</button>
</div>
{cards}
<script>
function show(kind, btn) {{
  document.querySelectorAll('.tabs button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.card').forEach(c => {{
    c.classList.toggle('hidden', kind !== 'all' && c.dataset.kind !== kind);
  }});
}}
show('rejected', document.querySelector('.tabs button'));
</script>"""

    out = Path("runs/seed_inspection.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    print("Wrote", out)


if __name__ == "__main__":
    main()
