import json
import os
import re
import socket
import tempfile
import threading
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from common import read_rows, write_json, write_rows
from prepare_seed import normalize
from verify_behavior import infer_timeline_duration, wrap_html

STATE_PATH = Path("data/human_triage.json")


def find_cached_sagoge():
    hits = sorted(Path("cache/hf").rglob("text2sani_alpaca.jsonl"))
    if not hits:
        raise FileNotFoundError("Cached text2sani_alpaca.jsonl not found under cache/hf")
    return hits[0]


def load_items():
    seed_rows = list(read_rows("data/seed_original.jsonl"))
    audit_rows = list(read_rows("data/sagoge_render_audit.jsonl"))
    source_by_id = {row["scene_id"]: row for row in read_rows("data/seed_auto_130_backup.jsonl")}
    source_metadata = {(row.get("source_revision"), row.get("source_url"))
                       for row in source_by_id.values() if row.get("source_revision") and row.get("source_url")}
    if len(source_metadata) != 1:
        raise ValueError("Expected one SAgoge source revision in data/seed_auto_130_backup.jsonl")
    fallback_revision, fallback_url = next(iter(source_metadata))
    sagoge_path = find_cached_sagoge()

    needed_lines = {r["source_line"]: r for r in audit_rows}
    recovered = {}
    for idx, raw in enumerate(read_rows(sagoge_path), 1):
        if idx in needed_lines:
            scene_id = needed_lines[idx]["scene_id"]
            source = source_by_id.get(scene_id)
            revision = source.get("source_revision") if source else fallback_revision
            norm = normalize(raw, idx, revision)
            if norm:
                norm["source_revision"] = revision
                norm["source_url"] = source.get("source_url") if source else fallback_url
                recovered[needed_lines[idx]["scene_id"]] = norm

    items = []
    # 1. All 129 audited SAgoge items first (rejected first, then accepted, or mixed — keeping rejected/accepted clear)
    for r in audit_rows:
        src = recovered.get(r["scene_id"])
        if not src:
            continue
        svg = src["completion"]
        items.append({
            "id": r["scene_id"],
            "group": "sagoge",
            "source_line": r["source_line"],
            "tier1_passed": bool(r["passed"]),
            "issues": r.get("tier1_issues", []),
            "pixel_diff": r.get("pixel_diff"),
            "dom_in_bounds": r.get("dom_in_bounds"),
            "dom_motion_detected": r.get("dom_motion_detected"),
            "duration": float(infer_timeline_duration(svg)),
            "prompt": src["prompt"],
            "svg_orig": svg,
            "srcdoc_orig": wrap_html(svg),
            "has_dependent_events": bool(re.search(r"\b[\w:.-]+\.(?:end|repeat(?:\(\d+\))?)", svg)),
            "row_data": {**src, "split": "train", "verification_level": r.get("verification_level", "tier1_render"), "verification_status": r.get("verification_status")},
        })

    # 2. Procedural 30 items at the end (optional spot-check)
    for r in seed_rows:
        if r["source"].startswith("procedural"):
            svg = r["completion"]
            items.append({
                "id": r["scene_id"],
                "group": "procedural",
                "source_line": None,
                "tier1_passed": True,
                "issues": [],
                "pixel_diff": "-",
                "dom_in_bounds": True,
                "dom_motion_detected": True,
                "duration": float(r["check_spec"]["duration"]),
                "prompt": r["prompt"],
                "svg_orig": svg,
                "srcdoc_orig": wrap_html(svg),
                "has_dependent_events": False,
                "row_data": r,
            })
    return items


def load_labels():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {}


def save_labels(labels):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=f".{STATE_PATH.name}.", suffix=".tmp", dir=STATE_PATH.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(labels, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, STATE_PATH)
    except BaseException:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        raise


def export_summary(items, labels):
    sagoge_items = [it for it in items if it["group"] == "sagoge"]
    cm = Counter()
    human_counts = Counter()
    fp_examples, fn_examples = [], []

    for it in sagoge_items:
        lbl = labels.get(it["id"], {}).get("label")
        if not lbl:
            continue
        human_counts[lbl] += 1
        h_good = (lbl == "good")
        t_pass = it["tier1_passed"]
        cm[f"tier1_{t_pass}__human_{'good' if h_good else 'bad'}"] += 1
        if t_pass and not h_good:
            fp_examples.append({"scene_id": it["id"], "source_line": it["source_line"], "human_label": lbl, "prompt": it["prompt"][:160]})
        elif not t_pass and h_good:
            fn_examples.append({"scene_id": it["id"], "source_line": it["source_line"], "tier1_issues": it["issues"], "prompt": it["prompt"][:160]})

    tp = cm["tier1_True__human_good"]
    fp = cm["tier1_True__human_bad"]
    fn = cm["tier1_False__human_good"]
    tn = cm["tier1_False__human_bad"]
    total = tp + fp + fn + tn

    summary = {
        "sagoge_total": len(sagoge_items),
        "sagoge_labeled": total,
        "human_label_counts": dict(human_counts),
        "confusion_matrix": {
            "true_positive_tier1_pass_human_good": tp,
            "false_positive_tier1_pass_human_bad": fp,
            "false_negative_tier1_fail_human_good": fn,
            "true_negative_tier1_fail_human_bad": tn,
        },
        "agreement_rate": round((tp + tn) / total, 4) if total else None,
        "tier1_precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
        "tier1_recall": round(tp / (tp + fn), 4) if (tp + fn) else None,
        "false_positive_examples": fp_examples[:15],
        "false_negative_examples": fn_examples[:15],
    }
    write_json("data/tier1_human_agreement.json", summary)

    # Export curated seed files (keeping procedural 30 intact)
    proc_rows = [it["row_data"] for it in items if it["group"] == "procedural"]
    good_all = []
    good_tier1 = []
    for it in sagoge_items:
        lbl = labels.get(it["id"], {}).get("label")
        if lbl == "good":
            row = {**it["row_data"], "human_verified": True}
            good_all.append(row)
            if it["tier1_passed"]:
                good_tier1.append(row)

    write_rows("data/seed_human_good_all.jsonl", proc_rows + good_all)
    write_rows("data/seed_human_and_tier1.jsonl", proc_rows + good_tier1)
    summary["seed_human_good_all_count"] = len(proc_rows) + len(good_all)
    summary["seed_human_and_tier1_count"] = len(proc_rows) + len(good_tier1)
    write_json("data/tier1_human_agreement.json", summary)
    return summary


HTML_PAGE = r"""<!doctype html>
<meta charset="utf-8">
<title>MotionCraft Rapid Keyboard Triage</title>
<style>
  * { box-sizing: border-box; }
  body { font: 14px system-ui, -apple-system, sans-serif; margin: 0; background: #0f172a; color: #e2e8f0; }
  .bar { display: flex; justify-content: space-between; align-items: center; padding: 12px 20px; background: #1e293b; border-bottom: 1px solid #334155; gap: 12px; flex-wrap: wrap; }
  .stats { display: flex; gap: 14px; font-size: 13px; align-items: center; }
  .pill { padding: 3px 10px; border-radius: 999px; background: #334155; font-weight: 600; }
  .pill.good { background: #166534; color: #dcfce7; }
  .pill.bad { background: #991b1b; color: #fee2e2; }
  .controls { display: flex; gap: 8px; flex-wrap: wrap; }
  select, button { background: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 7px; padding: 6px 12px; cursor: pointer; font-weight: 600; }
  button:hover { background: #475569; }
  button.primary { background: #0284c7; border-color: #0ea5e9; }
  .main { max-width: 1120px; margin: 20px auto; padding: 0 20px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; display: grid; grid-template-columns: 440px 1fr; gap: 24px; }
  .frame-wrap { position: relative; width: 420px; height: 420px; }
  iframe { width: 420px; height: 420px; border: 1px solid #475569; border-radius: 8px; background: #ffffff; display: block; }
  .comet-track { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .comet-line { fill: none; stroke: #22d3ee; stroke-width: 2.5; stroke-linecap: round; stroke-dasharray: 80 920; stroke-dashoffset: 0; filter: drop-shadow(0 0 4px #06b6d4); opacity: 0; }
  .preview-tools { display: flex; gap: 8px; margin-top: 10px; align-items: center; }
  .meta-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }
  .badge { padding: 3px 9px; border-radius: 6px; font-size: 12px; font-weight: 700; }
  .t-pass { background: #14532d; color: #86efac; }
  .t-fail { background: #7f1d1d; color: #fca5a5; }
  .lbl-good { background: #16a34a; color: #fff; }
  .lbl-broken { background: #dc2626; color: #fff; }
  .lbl-mismatch { background: #d97706; color: #fff; }
  .lbl-clipped { background: #9333ea; color: #fff; }
  .lbl-none { background: #475569; color: #cbd5e1; }
  .issue-box { background: #0f172a; border: 1px solid #334155; padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 13px; color: #fca5a5; }
  .issue-box.ok { color: #86efac; }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; background: #0f172a; border: 1px solid #334155; padding: 12px; border-radius: 8px; max-height: 220px; overflow: auto; font-size: 13px; line-height: 1.45; }
  .keys { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 14px; }
  .kbtn { padding: 11px 12px; text-align: left; font-size: 13px; border-radius: 8px; border: 1px solid #475569; }
  .kbtn kbd { background: #0f172a; border: 1px solid #64748b; padding: 2px 7px; border-radius: 5px; margin-right: 8px; font-family: monospace; }
  .k1 { background: #14532d; border-color: #22c55e; }
  .k2 { background: #7f1d1d; border-color: #ef4444; }
  .k3 { background: #78350f; border-color: #f59e0b; }
  .k4 { background: #581c87; border-color: #a855f7; }
  .footer-keys { margin-top: 10px; color: #94a3b8; font-size: 12px; }
  #exportOut { margin-top: 14px; display: none; }
</style>

<div class="bar">
  <div class="stats">
    <strong>MotionCraft Triage</strong>
    <span class="pill" id="progPill">0 / 0</span>
    <span class="pill good" id="goodPill">Good: 0</span>
    <span class="pill bad" id="badPill">Bad: 0</span>
    <span id="saveState" style="color:#94a3b8">Ready</span>
  </div>
  <div class="controls">
    <select id="filterSel" onchange="applyFilter()">
      <option value="sagoge_unlabeled">SAgoge Unlabeled</option>
      <option value="sagoge_all" selected>All SAgoge (129)</option>
      <option value="sagoge_accepted">Tier-1 Accepted SAgoge</option>
      <option value="sagoge_accepted_chains">Tier-1 Accepted (100) + .end/.repeat chains</option>
      <option value="sagoge_rejected">Tier-1 Rejected SAgoge</option>
      <option value="all">All (SAgoge + Procedural)</option>
    </select>
    <button onclick="prevItem()">&larr; Prev [J]</button>
    <button onclick="nextItem()">Next [K] &rarr;</button>
    <button onclick="nextUnlabeled()">Next Unlabeled [Space]</button>
    <button class="primary" onclick="doExport()">Export Matrix &amp; Seed [S]</button>
  </div>
</div>

<div class="main">
  <div class="card">
    <div>
      <div class="frame-wrap">
        <iframe id="svgFrame" sandbox="allow-same-origin"></iframe>
        <svg class="comet-track" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <path id="cometLine" class="comet-line" d="M2 2H98V98H2Z" pathLength="1000" />
        </svg>
      </div>
      <div class="preview-tools">
        <button onclick="playTimeline()">Play</button>
        <button onclick="pauseTimeline()">Pause</button>
        <button onclick="replayFrame()">Replay [R]</button>
        <label><input id="sceneLoop" type="checkbox" checked> Loop whole scene</label>
        <span id="durBadge" style="color:#94a3b8;font-size:12px"></span>
      </div>
      <input id="timelineSlider" type="range" min="0" max="2" step="0.01" value="0" oninput="scrubTimeline(this.value)" style="width:420px">
      <output id="timelineTime">0.00s</output>
    </div>

    <div>
      <div class="meta-row">
        <strong id="sceneTitle"></strong>
        <span class="badge" id="tierBadge"></span>
        <span class="badge" id="humanBadge"></span>
      </div>
      <div id="metaLine" style="font-size:12px;color:#94a3b8;margin-bottom:10px"></div>
      <div class="issue-box" id="issueBox"></div>
      <div><b>Prompt:</b></div>
      <pre id="promptBox"></pre>

      <div class="keys">
        <button class="kbtn k1" onclick="classify('good')"><kbd>1</kbd> Good (Keep in Seed)</button>
        <button class="kbtn k2" onclick="classify('broken')"><kbd>2</kbd> Broken / Frozen / Blank</button>
        <button class="kbtn k3" onclick="classify('mismatch')"><kbd>3</kbd> Animates, Wrong vs Prompt</button>
        <button class="kbtn k4" onclick="classify('clipped')"><kbd>4</kbd> Clipped / Overlapping / Ugly</button>
      </div>
      <div class="footer-keys">
        Keys: <b>1-4</b> label &amp; auto-advance | <b>J / &larr;</b> prev | <b>K / &rarr;</b> next | <b>Space</b> next unlabeled | <b>R</b> replay | <b>O</b> toggle scene loop | <b>Backspace</b> clear | <b>S</b> export
      </div>

      <details style="margin-top:12px">
        <summary style="cursor:pointer;color:#94a3b8">SVG Source</summary>
        <pre id="svgSrc"></pre>
      </details>
    </div>
  </div>
  <pre id="exportOut"></pre>
</div>

<script>
let ALL_ITEMS = [];
let LABELS = {};
let VIEW = [];
let idx = 0;
let player = null;
let labelSaveQueue = Promise.resolve();

async function init() {
  const res = await fetch('/api/init');
  const data = await res.json();
  ALL_ITEMS = data.items;
  LABELS = data.labels;
  applyFilter();
}

function applyFilter() {
  const mode = document.getElementById('filterSel').value;
  VIEW = ALL_ITEMS.filter(it => {
    const lbl = LABELS[it.id]?.label;
    if (mode === 'sagoge_unlabeled') return it.group === 'sagoge' && !lbl;
    if (mode === 'sagoge_all') return it.group === 'sagoge';
    if (mode === 'sagoge_accepted') return it.group === 'sagoge' && it.tier1_passed;
    if (mode === 'sagoge_accepted_chains') return it.group === 'sagoge' && it.tier1_passed;
    if (mode === 'sagoge_rejected') return it.group === 'sagoge' && !it.tier1_passed;
    return true;
  });
  if (mode === 'sagoge_accepted_chains') VIEW.sort((a, b) => Number(b.has_dependent_events) - Number(a.has_dependent_events));
  idx = 0;
  render();
}

function updateCounts() {
  const sagoge = ALL_ITEMS.filter(it => it.group === 'sagoge');
  let labeled = 0, good = 0, bad = 0;
  for (const it of sagoge) {
    const l = LABELS[it.id]?.label;
    if (l) {
      labeled++;
      if (l === 'good') good++; else bad++;
    }
  }
  document.getElementById('progPill').textContent = `SAgoge Labeled: ${labeled} / ${sagoge.length}`;
  document.getElementById('goodPill').textContent = `Good: ${good}`;
  document.getElementById('badPill').textContent = `Rejected: ${bad}`;
}

function setTimeline(time) {
  if (!player) return;
  player.time = Math.max(0, Math.min(player.duration, time));
  player.svg.pauseAnimations();
  player.svg.setCurrentTime(player.time);
  player.doc.getAnimations().forEach(animation => { animation.pause(); animation.currentTime = player.time * 1000; });
  document.getElementById('timelineSlider').value = player.time;
  document.getElementById('timelineTime').value = `${player.time.toFixed(2)} / ${player.duration.toFixed(2)}s`;
  const comet = document.getElementById('cometLine');
  comet.style.strokeDashoffset = -1000 * player.time / player.duration;
  comet.style.opacity = '1';
}

function playTimeline() {
  if (!player || player.playing) return;
  player.playing = true;
  player.last = performance.now();
  requestAnimationFrame(tickTimeline);
}

function tickTimeline(now) {
  if (!player || !player.playing) return;
  let time = player.time + (now - player.last) / 1000;
  player.last = now;
  if (time >= player.duration) {
    if (document.getElementById('sceneLoop').checked) time = 0;
    else { time = player.duration; player.playing = false; }
  }
  setTimeline(time);
  if (player.playing) requestAnimationFrame(tickTimeline);
}

function pauseTimeline() { if (player) player.playing = false; }
function scrubTimeline(time) { pauseTimeline(); setTimeline(Number(time)); }

function render() {
  updateCounts();
  if (!VIEW.length) {
    document.getElementById('sceneTitle').textContent = 'No items in current filter (all labeled!)';
    pauseTimeline();
    player = null;
    document.getElementById('svgFrame').srcdoc = '';
    return;
  }
  if (idx >= VIEW.length) idx = VIEW.length - 1;
  if (idx < 0) idx = 0;
  pauseTimeline();
  player = null;
  const it = VIEW[idx];
  const lbl = LABELS[it.id]?.label || null;

  document.getElementById('sceneTitle').textContent = `[${idx + 1}/${VIEW.length}] ${it.id}` + (it.source_line ? ` (line ${it.source_line})` : '');
  const tb = document.getElementById('tierBadge');
  tb.textContent = it.tier1_passed ? 'Tier-1: PASS' : 'Tier-1: FAIL';
  tb.className = 'badge ' + (it.tier1_passed ? 't-pass' : 't-fail');

  const hb = document.getElementById('humanBadge');
  hb.textContent = lbl ? `Human: ${lbl.toUpperCase()}` : 'Human: UNLABELED';
  hb.className = 'badge ' + (lbl ? `lbl-${lbl}` : 'lbl-none');

  document.getElementById('metaLine').textContent =
    `group=${it.group} | pixel_diff=${it.pixel_diff} | in_bounds=${it.dom_in_bounds} | dom_motion=${it.dom_motion_detected}`;
  const ib = document.getElementById('issueBox');
  ib.textContent = it.issues.length ? 'Tier-1 Issues: ' + it.issues.join('; ') : 'Tier-1 Issues: None';
  ib.className = 'issue-box' + (it.issues.length ? '' : ' ok');

  document.getElementById('promptBox').textContent = it.prompt;
  document.getElementById('svgSrc').textContent = it.svg_orig;
  document.getElementById('durBadge').textContent = `dur ~ ${it.duration.toFixed(1)}s`;
  const frame = document.getElementById('svgFrame');
  frame.onload = () => setupTimeline(it);
  frame.srcdoc = it.srcdoc_orig;
}

function setupTimeline(it) {
  const frame = document.getElementById('svgFrame');
  const doc = frame.contentDocument;
  const svg = doc && doc.querySelector('svg');
  if (!svg) return;
  player = {doc, svg, duration:it.duration, time:0, playing:false, last:0};
  document.getElementById('timelineSlider').max = it.duration;
  setTimeline(0);
  playTimeline();
}

function replayFrame() {
  if (!VIEW.length) return;
  pauseTimeline();
  setTimeline(0);
  playTimeline();
}
function saveLabel(payload) {
  labelSaveQueue = labelSaveQueue.then(async () => {
    document.getElementById('saveState').textContent = 'Saving...';
    const response = await fetch('/api/label', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(`Save failed: ${response.status}`);
    document.getElementById('saveState').textContent = 'Saved';
  }).catch(error => {
    document.getElementById('saveState').textContent = `Save failed: ${error.message}`;
  });
}

function classify(label) {
  if (!VIEW.length) return;
  const it = VIEW[idx];
  if (label === null) {
    delete LABELS[it.id];
  } else {
    LABELS[it.id] = { label, tier1_passed: it.tier1_passed, group: it.group };
  }
  saveLabel({ id: it.id, label, tier1_passed: it.tier1_passed, group: it.group });
  if (document.getElementById('filterSel').value === 'sagoge_unlabeled' && label !== null) {
    applyFilter();
  } else {
    if (idx < VIEW.length - 1) idx++;
    render();
  }
}

function prevItem() { if (idx > 0) { idx--; render(); } }
function nextItem() { if (idx < VIEW.length - 1) { idx++; render(); } }
function nextUnlabeled() {
  for (let offset = 1; offset <= VIEW.length; offset++) {
    const j = (idx + offset) % VIEW.length;
    if (!LABELS[VIEW[j].id]?.label) { idx = j; render(); return; }
  }
}

async function doExport() {
  const res = await fetch('/api/export', { method: 'POST' });
  const data = await res.json();
  const el = document.getElementById('exportOut');
  el.style.display = 'block';
  el.textContent = JSON.stringify(data, null, 2);
}

document.addEventListener('keydown', (e) => {
  if (e.repeat) return;
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
  const k = e.key.toLowerCase();
  if (k === '1') classify('good');
  else if (k === '2') classify('broken');
  else if (k === '3') classify('mismatch');
  else if (k === '4') classify('clipped');
  else if (k === 'backspace') { e.preventDefault(); classify(null); }
  else if (k === 'arrowleft' || k === 'j') prevItem();
  else if (k === 'arrowright' || k === 'k') nextItem();
  else if (k === ' ') { e.preventDefault(); nextUnlabeled(); }
  else if (k === 'r') replayFrame();
  else if (k === 'o') {
    const loop = document.getElementById('sceneLoop');
    loop.checked = !loop.checked;
  }
  else if (k === 's') doExport();
});

init();
</script>
"""


def run_server():
    items = load_items()
    labels = load_labels()
    label_lock = threading.Lock()
    lite_items = [{k: v for k, v in it.items() if k != "row_data"} for it in items]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, code, body, ctype="application/json"):
            raw = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                self._send(200, HTML_PAGE, "text/html; charset=utf-8")
            elif path == "/api/init":
                self._send(200, {"items": lite_items, "labels": labels})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if path == "/api/label":
                sid = payload["id"]
                lbl = payload.get("label")
                with label_lock:
                    if lbl is None:
                        labels.pop(sid, None)
                    else:
                        labels[sid] = {"label": lbl, "tier1_passed": payload.get("tier1_passed"), "group": payload.get("group")}
                    save_labels(labels)
                    count = len(labels)
                self._send(200, {"ok": True, "count": count})
            elif path == "/api/export":
                summary = export_summary(items, labels)
                print("\nExported Tier-1 vs Human summary:", json.dumps(summary, indent=2), flush=True)
                self._send(200, summary)
            else:
                self._send(404, {"error": "not found"})

    port = 8765
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            port = 0
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Triage server running at {url} ({len(items)} items). Ctrl+C to stop.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        summary = export_summary(items, labels)
        print("\nSaved final export to data/tier1_human_agreement.json")
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    run_server()
