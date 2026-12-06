"""Build a static, raster-only results gallery for GitHub Pages."""
import io
import json
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from common import read_rows
from verify_behavior import (JS_PROBE, extract_svg, infer_timeline_duration,
                             launch_browser, svg_policy)

ROOT = Path(__file__).parent
DOCS = ROOT / "docs"
FRAMES = DOCS / "frames"
STATE_FRACTIONS = (0.0, 0.33, 0.66, 0.99)
CONDITIONS = ("A", "B", "E1", "E2", "F", "G")
SPECIMEN_ID = "sagoge_b9fcdd448e6d3ef9b63f"


def rows_by_id(path):
    """Read a JSONL file into its unique scene rows."""
    return {row["scene_id"]: row for row in read_rows(path)}


def state_images(page, raw_completion, duration, stem):
    """Render a safe SVG at fixed timeline points and save raster frames."""
    code = extract_svg(raw_completion or "")
    if not code:
        raise ValueError(f"No SVG root found for {stem}")
    issues = svg_policy(code)
    if issues:
        raise ValueError(f"Unsafe or invalid SVG in {stem}: {', '.join(issues)}")
    document = ("<!doctype html><meta charset='utf-8'><style>"
                "html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#fff}"
                "body{display:grid;place-items:center}svg{width:100vw;height:100vh;display:block}"
                f"</style>{code}")
    page.set_content(document, wait_until="domcontentloaded", timeout=10000)
    paths = []
    for index, fraction in enumerate(STATE_FRACTIONS):
        page.evaluate(JS_PROBE, {"ids": [], "t": duration * fraction})
        page.wait_for_timeout(25)
        path = FRAMES / f"{stem}_{index}.png"
        page.screenshot(path=str(path), type="png", timeout=10000)
        paths.append(path)
    return [Image.open(path).convert("RGB") for path in paths]


def contact_lanes(path, lanes):
    """Compose unlabeled raster cells; accessible labels live beside the image in HTML."""
    cell_w, cell_h = 250, 176
    image = Image.new("RGB", (4 * cell_w, len(lanes) * cell_h), "#f4f0e7")
    draw = ImageDraw.Draw(image)
    for row_index, (_label, frames) in enumerate(lanes):
        y = row_index * cell_h
        for col_index, frame in enumerate(frames):
            frame = frame.copy()
            frame.thumbnail((cell_w - 8, cell_h - 8), Image.Resampling.LANCZOS)
            x = col_index * cell_w
            draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), fill="#ffffff", outline="#d8d2c7")
            image.paste(frame, (x + (cell_w - frame.width) // 2, y + (cell_h - frame.height) // 2))
    image.save(path, optimize=True, compress_level=8)


def compound_sheet(path, captures):
    """Compose an unlabeled six-condition matrix; labels are HTML for readable type."""
    tile_w, tile_h = 188, 132
    image = Image.new("RGB", (tile_w * len(CONDITIONS), tile_h * 4), "#f4f0e7")
    draw = ImageDraw.Draw(image)
    for row in range(len(STATE_FRACTIONS)):
        for col, condition in enumerate(CONDITIONS):
            frame = captures[condition][row].copy()
            frame.thumbnail((tile_w - 8, tile_h - 8), Image.Resampling.LANCZOS)
            x, y = col * tile_w, row * tile_h
            draw.rectangle((x, y, x + tile_w - 2, y + tile_h - 2), fill="#ffffff", outline="#d8d2c7")
            image.paste(frame, (x + (tile_w - frame.width) // 2, y + (tile_h - frame.height) // 2))
    image.save(path, optimize=True, compress_level=8)


def status_label(status):
    return "PASS" if status else "FAIL"


def compound_result_row(scene_id, default_rows, arrival_rows):
    cells = []
    for condition in CONDITIONS:
        default = default_rows[(scene_id, condition)]["passed"]
        arrival = arrival_rows[(scene_id, condition)]["timingalt_passed"]
        cls = "false-negative" if default is False and arrival is True else ""
        cells.append(f'<span class="condition {cls}"><b>{condition}</b>'
                     f'<i>default {status_label(default)}</i><i>arrival {status_label(arrival)}</i></span>')
    return "".join(cells)


def build_page(specimen, benchmark_rows, default_rows, arrival_rows):
    scene_description = "An incomplete envelope draws shut; its flap darkens and a down arrow appears at the lower right."
    time_labels = ("0% duration", "33% duration", "66% duration", "99% duration")
    time_header = "".join(f"<span>{label}</span>" for label in time_labels)
    specimen_sheet = f'''<div class="sheet-scroll"><div class="row-sheet">
      <div class="sheet-times">{time_header}</div>
      <div class="sheet-names"><span>Source</span><span>V1 adaptation</span><span>V2 adaptation</span></div>
      <img src="frames/adaptation-pair.png" alt="Raster frames of the source, V1 adaptation, and V2 adaptation sampled at four times." loading="lazy">
    </div><p class="scroll-hint">Swipe sideways to inspect all four samples per row.</p></div>'''
    repair_sheet = f'''<div class="sheet-scroll"><div class="row-sheet repair-sheet">
      <div class="sheet-times">{time_header}</div>
      <div class="sheet-names"><span>E2 source fallback</span><span>F repaired</span></div>
      <img src="frames/repair-proc-rot-1.png" alt="Raster frames of the proc_rot_1 source fallback and repaired SVG sampled at four times." loading="lazy">
    </div><p class="scroll-hint">Swipe sideways to inspect all four samples per row.</p></div>'''

    def matrix_sheet(scene_id):
        conditions = "".join(f"<span>{condition}</span>" for condition in CONDITIONS)
        times = "".join(f"<span>{label}</span>" for label in time_labels)
        return f'''<div class="matrix-wrap"><div class="matrix-sheet">
          <div class="matrix-conditions">{conditions}</div><div class="matrix-times">{times}</div>
          <img src="frames/{scene_id}.png" alt="Raster contact sheet for {scene_id}." loading="lazy">
        </div><p class="scroll-hint">Swipe sideways to compare all six conditions.</p></div>'''
    error = "keySplines=0.175 0.885 0.32 1.275"
    default_crane = compound_result_row("compound_crane_0", default_rows, arrival_rows)
    default_pipeline = compound_result_row("compound_pipeline_0", default_rows, arrival_rows)
    sections = []
    for scene_id in ("compound_crane_0", "compound_pipeline_0"):
        task = benchmark_rows[scene_id]
        condition_rows = []
        for condition in CONDITIONS:
            default = default_rows[(scene_id, condition)]["passed"]
            arrival = arrival_rows[(scene_id, condition)]["timingalt_passed"]
            cls = "false-negative" if not default and arrival else ""
            condition_rows.append(
                f'<span class="condition {cls}"><b>{condition}</b>'
                f'<i>default {status_label(default)}</i>'
                f'<i>arrival {status_label(arrival)}</i></span>')
        heading = "The easing false negative" if scene_id == "compound_crane_0" else "A hard floor, in six tries"
        caption = ("F and G arrive on time with ease-in-out motion. The pre-declared 95%-within-window rule marks both FAIL; "
                   "the post-hoc arrival predicate marks them PASS." if scene_id == "compound_crane_0" else
                   "Every condition fails this pipeline task under both predicates.")
        sections.append(f'''<article class="evidence-card">
          <div class="card-heading"><div><p class="kicker">{scene_id}</p><h3>{heading}</h3></div>
          <p>{escape(caption)}</p></div>
          {matrix_sheet(scene_id)}
          <div class="condition-grid">{"".join(condition_rows)}</div>
          <details><summary>Task prompt</summary><p>{escape(task['prompt'])}</p></details>
        </article>''')

    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#f4f0e7"><title>MotionCraft — motion, measured</title>
<style>
:root{{--paper:#f4f0e7;--ink:#172b2b;--muted:#5e6a64;--line:#d6d0c4;--blue:#173b56;--orange:#a53b22;--lime:#cce264;--white:#fffdf8;--mono:ui-monospace,SFMono-Regular,Menlo,monospace}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
a{{color:inherit}}.shell{{max-width:1180px;margin:auto;padding:0 30px}}.masthead{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding:22px 0;font:12px var(--mono);letter-spacing:.08em;text-transform:uppercase}}
.brand{{font-weight:800}}.masthead span:last-child{{color:var(--muted)}}.hero{{padding:74px 0 50px;display:grid;grid-template-columns:1.4fr .6fr;gap:40px;align-items:end}}
.eyebrow,.kicker{{font:11px var(--mono);letter-spacing:.1em;text-transform:uppercase;color:var(--orange)}}h1,h2,h3,p{{margin-top:0}}h1{{font:clamp(52px,8vw,104px)/.91 Georgia,"Times New Roman",serif;letter-spacing:-.055em;margin:20px 0 26px;max-width:760px}}
.hero-copy{{font:20px/1.45 Georgia,"Times New Roman",serif;max-width:630px;color:#3d4b48}}.hero-mark{{border-left:1px solid var(--line);padding:6px 0 6px 26px;font:13px/1.7 var(--mono);color:var(--muted)}}
.hero-mark strong{{display:block;font:42px/1 Georgia,serif;color:var(--blue);letter-spacing:-.04em}}.hero-mark .arrow{{color:var(--orange);font-size:22px}}
.section{{padding:56px 0;border-top:1px solid var(--line)}}.section-head{{display:grid;grid-template-columns:170px 1fr;gap:30px;margin-bottom:30px}}.section-no{{font:12px var(--mono);color:var(--orange);padding-top:9px}}h2{{font:clamp(34px,5vw,58px)/1 Georgia,"Times New Roman",serif;letter-spacing:-.04em;margin-bottom:14px}}.intro{{max-width:660px;color:var(--muted);font-size:17px}}
.score-band{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:32px 0}}.score-card{{background:var(--blue);color:var(--white);padding:25px 28px;min-height:190px;position:relative;overflow:hidden}}.score-card.v2{{background:var(--ink)}}.score-card small{{font:12px var(--mono);text-transform:uppercase;letter-spacing:.1em;color:var(--white)}}.score-card strong{{display:block;font:52px/.95 Georgia,serif;letter-spacing:-.05em;margin:20px 0 13px}}.score-card .accepted{{color:var(--lime);font:14px var(--mono)}}.score-card .platform{{color:var(--white);font:13px var(--mono)}}
.metric-table,.result-table{{border-collapse:collapse;width:100%;font:14px var(--mono);background:var(--white)}}.metric-table th,.metric-table td,.result-table th,.result-table td{{padding:13px 15px;border-bottom:1px solid var(--line);text-align:left}}.metric-table th,.result-table th{{font-size:11px;letter-spacing:.07em;text-transform:uppercase;color:var(--muted)}}.metric-table td:not(:first-child),.result-table td{{text-align:center}}
.specimen{{min-width:0;display:grid;grid-template-columns:1.2fr .8fr;gap:30px;align-items:start}}.specimen>*{{min-width:0}}.image-frame{{min-width:0;background:var(--white);padding:14px;border:1px solid var(--line)}}.image-frame img{{display:block;width:100%;height:auto}}.sheet-scroll{{overflow-x:auto}}.row-sheet{{display:grid;grid-template-columns:126px minmax(0,1fr);grid-template-rows:34px auto;align-items:stretch}}.row-sheet img{{grid-column:2;grid-row:2;width:100%;height:auto;display:block}}.sheet-times{{grid-column:2;display:grid;grid-template-columns:repeat(4,1fr);text-align:center;font:12px/1.2 var(--mono);color:var(--ink);align-items:center}}.sheet-names{{grid-column:1;grid-row:2;display:grid;grid-template-rows:repeat(3,1fr);font:12px/1.3 var(--mono);color:var(--ink);align-items:center;padding-right:8px}}.repair-sheet .sheet-names{{grid-template-rows:repeat(2,1fr)}}.scroll-hint{{display:none;color:var(--ink);font:12px/1.4 var(--mono);margin:8px 0 0}}.specimen-copy{{padding:10px 0}}.specimen-copy h3,.evidence-card h3{{font:31px/1.08 Georgia,"Times New Roman",serif;letter-spacing:-.025em;margin-bottom:12px}}.specimen-copy p{{color:var(--muted)}}.quote{{border-left:3px solid var(--orange);padding:10px 0 10px 16px;color:var(--ink);font:14px/1.5 var(--mono);overflow-wrap:anywhere}}
.tag-row{{display:flex;flex-wrap:wrap;gap:7px;margin:18px 0}}.tag{{font:12px var(--mono);text-transform:uppercase;letter-spacing:.04em;padding:6px 8px;background:#e7e1d6;color:var(--ink)}}.tag.fail{{background:#f4d2c8;color:#8c341f}}.tag.pass{{background:#e5edbd;color:#30450c}}
.caveat{{display:grid;grid-template-columns:160px 1fr;gap:26px;margin-top:34px;padding:24px;background:#e9e3d7;border-top:3px solid var(--orange)}}.caveat strong{{font:12px var(--mono);text-transform:uppercase;color:var(--orange)}}.caveat p{{margin:0;color:#384541}}
.repair-layout{{display:grid;grid-template-columns:1.1fr .9fr;gap:30px;align-items:start}}.repair-layout>*{{min-width:0}}.repair-note{{padding:18px 0;color:var(--muted)}}.repair-note strong{{color:var(--ink)}}
.benchmark-grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}.benchmark-card{{min-width:0;border:1px solid var(--line);background:var(--white);padding:18px}}.benchmark-card h3{{font:24px Georgia,serif}}.benchmark-card .table-wrap{{overflow-x:auto}}.result-table{{font-size:12px}}.result-table th,.result-table td{{padding:10px 8px}}.result-table td:first-child{{text-align:left}}.callout{{padding:18px 20px;background:var(--blue);color:var(--white);font:14px/1.6 var(--mono);margin:20px 0}}.callout b{{color:var(--lime)}}
.false-negative{{background:#fff0d3!important;outline:1px solid #e2ac40}}.condition-grid{{display:grid;grid-template-columns:repeat(6,1fr);gap:6px;margin:14px 0}}.condition{{padding:8px;background:#ebe6dc;text-align:center;font:12px var(--mono);display:grid;gap:3px;color:var(--ink)}}.condition b{{font-size:13px;color:var(--blue)}}.condition i{{font-style:normal}}.card-heading{{display:flex;justify-content:space-between;gap:30px;align-items:start}}.card-heading p:last-child{{max-width:420px;color:var(--muted);font-size:14px}}.matrix-wrap{{overflow-x:auto;background:#e8e2d8;padding:8px}}.matrix-sheet{{min-width:940px;display:grid;grid-template-columns:82px 1fr;grid-template-rows:36px auto;align-items:stretch}}.matrix-conditions{{grid-column:2;display:grid;grid-template-columns:repeat(6,1fr);align-items:center;text-align:center;font:12px var(--mono);color:var(--ink)}}.matrix-times{{grid-column:1;grid-row:2;display:grid;grid-template-rows:repeat(4,1fr);align-items:center;font:12px/1.25 var(--mono);color:var(--ink);padding-right:8px}}.matrix-sheet img{{grid-column:2;grid-row:2;width:100%;height:auto;display:block}}details{{margin-top:12px;color:var(--muted);font-size:13px}}details summary{{cursor:pointer;color:var(--blue);font:12px var(--mono)}}.evidence-card{{padding:22px 0 30px;border-bottom:1px solid var(--line)}}
.limits{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.limit{{padding:19px;background:var(--white);border-top:2px solid var(--blue)}}.limit b{{display:block;font:14px var(--mono);margin-bottom:8px}}.limit p{{margin:0;color:var(--muted);font-size:14px}}
footer{{padding:30px 0 55px;border-top:1px solid var(--line);font:11px/1.7 var(--mono);color:var(--muted)}}.foot-line{{display:flex;justify-content:space-between;gap:20px}}
@media(max-width:760px){{.shell{{padding:0 18px}}.masthead{{align-items:flex-start;gap:12px;font-size:12px;flex-wrap:wrap}}.hero{{padding-top:48px;grid-template-columns:1fr;gap:22px}}.hero-mark{{border-left:0;border-top:1px solid var(--line);padding:17px 0 0;display:flex;gap:12px;align-items:center}}.section-head{{grid-template-columns:1fr;gap:8px}}.score-band,.specimen,.repair-layout,.benchmark-grid,.limits{{grid-template-columns:1fr}}.caveat{{grid-template-columns:1fr;gap:8px}}.card-heading{{display:block}}.condition-grid{{grid-template-columns:repeat(3,1fr)}}.metric-table{{font-size:12px}}.metric-table th,.metric-table td{{padding:9px 7px}}.row-sheet{{min-width:660px}}.scroll-hint{{display:block}}.foot-line{{display:grid}}}}
@media(prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}
</style></head><body><div class="shell">
<nav class="masthead" aria-label="Site header"><span class="brand">MotionCraft / Field report 01</span><span>Executable data quality · SVG animation</span></nav>
<header class="hero"><div><p class="eyebrow">A score is not a render</p><h1>Motion,<br>measured.</h1><p class="hero-copy">A better adaptation score can still hide broken motion. MotionCraft renders every row, checks its behavior, and keeps the evidence visible.</p></div><aside class="hero-mark"><strong>116</strong> source rows audited<br><span class="arrow">↓</span> from prompt to pixels<br>Tier 1 render · Tier 2 behavior · Tier 3 exploratory</aside></header>

<main>
<section class="section" id="adaptation"><div class="section-head"><div class="section-no">01 / ADAPTATION</div><div><h2>Quality scores move.<br>So does the artwork.</h2><p class="intro">Adaption's platform score and Chromium acceptance measure different things. V1 scored higher while producing fewer render-accepted rows. V2 reversed that pattern.</p></div></div>
<div class="score-band"><div class="score-card"><small>V1 · longer, higher platform score</small><strong>7.0 <span style="color:#cce264">→</span> 8.5</strong><span class="platform">Platform quality score</span><br><span class="accepted">Chromium accepted 63 / 116</span></div><div class="score-card v2"><small>V2 · shorter, more executable</small><strong>7.0 <span style="color:#cce264">→</span> 5.6</strong><span class="platform">Platform quality score</span><br><span class="accepted">Chromium accepted 91 / 116 · 78%</span></div></div>
<div class="table-wrap"><table class="metric-table"><thead><tr><th>Signal</th><th>V1</th><th>V2</th><th>What changed</th></tr></thead><tbody><tr><td>SMIL spline errors</td><td>19</td><td>0</td><td>Valid easing controls</td></tr><tr><td>XML failures</td><td>7</td><td>0</td><td>Parsable SVG output</td></tr><tr><td>Median completion</td><td>5,981 chars</td><td>965 chars</td><td>6× shorter median</td></tr><tr><td>Procedural Tier-2 passes</td><td>17 / 30</td><td>21 / 30</td><td>Four more behavioral passes</td></tr></tbody></table></div>
<div class="specimen" style="margin-top:34px"><div><p class="kicker">Specimen · SAgoge animation</p><div class="image-frame">{specimen_sheet}</div></div><div class="specimen-copy"><h3>A platform score missed this fault.</h3><p><strong>Scene:</strong> {escape(scene_description)}</p><div class="tag-row"><span class="tag pass">Source · render pass</span><span class="tag fail">V1 · verifier fail</span><span class="tag pass">V2 · render pass</span></div><p class="quote">{error}</p><p>The source and V2 row render. V1's overshoot control exceeds the SMIL spline range and Chromium reports it as invalid. The platform's aggregate V1 score rose to 8.5 while this row failed rendering checks.</p></div></div>
<div class="caveat"><strong>Fidelity caveat</strong><p>V2 often redraws the artwork instead of preserving it: only 35/116 rows kept the source size, and just 4 of 70 accepted SAgoge rows kept the source viewBox. Higher render acceptance does not mean visual fidelity.</p></div></section>

<section class="section" id="repair"><div class="section-head"><div class="section-no">02 / REPAIR</div><div><h2>Repair can restore motion<br>and change the drawing.</h2><p class="intro">One concrete repair pair, selected from the matched source pool. The fixed row uses a deterministic static restore and clears the behavioral checks.</p></div></div>
<div class="repair-layout"><div class="image-frame">{repair_sheet}</div><div class="repair-note"><p class="kicker">proc_rot_1 · original vs repaired</p><p><strong>E2 source fallback</strong> → <strong>F adapted repair</strong></p><p>Both rows are labeled <code>tier2_behavior</code> and <code>behavior_verified_pass</code> in their pool files. The F row uses <code>deterministic_static_restore</code>. Across the V2 failure set, 15/25 were repaired; 8 of those 15 pass the stricter Tier-2 rules.</p><p>Repair is useful when it preserves the motion contract. It is not evidence that every repaired pool improves downstream performance.</p></div></div></section>

<section class="section" id="benchmark"><div class="section-head"><div class="section-no">03 / DOWNSTREAM</div><div><h2>The benchmark exposed<br>a verifier blind spot.</h2><p class="intro">Twenty-four unseen compound tasks, three runs, matched retrieval, and six conditions. The main table uses the pre-declared predicate; the second is a post-hoc timing sensitivity check.</p></div></div>
<div class="benchmark-grid"><div class="benchmark-card"><p class="kicker">Primary · pre-declared default predicate</p><h3>Pass rate / mean input tokens</h3><div class="table-wrap"><table class="result-table"><thead><tr><th>Condition</th><th>Pass</th><th>Tokens</th></tr></thead><tbody><tr><td>A · zero-shot</td><td>56%</td><td>396</td></tr><tr><td>B · original</td><td>71%</td><td>1,824</td></tr><tr><td>E1 · V1</td><td>72%</td><td>4,271</td></tr><tr><td>E2 · V2</td><td>72%</td><td>2,127</td></tr><tr><td>F · V2 + repair</td><td>61%</td><td>2,145</td></tr><tr><td>G · repeat control</td><td>60%</td><td>2,145</td></tr></tbody></table></div></div>
<div class="benchmark-card"><p class="kicker">Sensitivity · post-hoc arrival timing</p><h3>Same completions, alternate predicate</h3><div class="table-wrap"><table class="result-table"><thead><tr><th>Condition</th><th>Pass</th><th>Tokens</th></tr></thead><tbody><tr><td>A · zero-shot</td><td>56%</td><td>396</td></tr><tr><td>B · original</td><td>71%</td><td>1,824</td></tr><tr><td>E1 · V1</td><td>72%</td><td>4,271</td></tr><tr><td>E2 · V2</td><td>72%</td><td>2,127</td></tr><tr><td>F · V2 + repair</td><td>74%</td><td>2,145</td></tr><tr><td>G · repeat control</td><td>72%</td><td>2,145</td></tr></tbody></table></div></div></div>
<div class="callout"><b>Crane false negative:</b> the default rule asks for 95% progress inside a narrow end-time window. Ease-in-out F/G motion arrives on time but crosses 95% early. Arrival timing flips 18/432 verdicts, all F/G crane rows, and none in the opposite direction.</div>
<div class="evidence-card"><div class="card-heading"><div><p class="kicker">R1 contact sheet · default and arrival verdicts</p><h3>Crane: one move, two readings</h3></div><p>Columns are A, B, E1, E2, F, G; rows sample the same saved completions over time. Highlighted cells change from default FAIL to arrival PASS.</p></div>{matrix_sheet('compound_crane_0')}<div class="condition-grid">{default_crane}</div><details><summary>Task prompt</summary><p>{escape(benchmark_rows['compound_crane_0']['prompt'])}</p></details></div>
<div class="evidence-card"><div class="card-heading"><div><p class="kicker">R1 contact sheet · all conditions</p><h3>Pipeline: every condition fails</h3></div><p>The same task fails under the default and post-hoc predicates in all six conditions.</p></div>{matrix_sheet('compound_pipeline_0')}<div class="condition-grid">{default_pipeline}</div><details><summary>Task prompt</summary><p>{escape(benchmark_rows['compound_pipeline_0']['prompt'])}</p></details></div>
<div class="callout">No paired difference is statistically significant at n=24. Treat each gap as directional; do not read these results as proof that adaptation or repair beats original retrieval.</div></section>

<section class="section" id="limits"><div class="section-head"><div class="section-no">04 / LIMITS</div><div><h2>What this does not show.</h2><p class="intro">A trustworthy result page marks the edges of its evidence.</p></div></div><div class="limits"><div class="limit"><b>Small benchmark</b><p>Only 24 held-out tasks. No paired condition difference is statistically significant.</p></div><div class="limit"><b>Procedural retrieval</b><p>Every retrieved example was procedural. The compound benchmark does not test SAgoge transfer.</p></div><div class="limit"><b>Tier 3 is exploratory</b><p>Validation balanced accuracy is 0.740 at n=63, but concept communication ROC-AUC is 0.51. It is not a semantic verifier.</p></div></div></section>
</main><footer><div class="foot-line"><span>MotionCraft · Executable SVG data quality</span><span>Saved renders, audits, and verdicts · no live inference</span></div><p>Evidence sources: V1/V2 adaptation audits; final-verifier repair pools; three saved compound runs; post-hoc arrival-timing rescoring; Tier-3 validation summary.</p></footer>
</div></body></html>'''


def main():
    DOCS.mkdir(exist_ok=True)
    FRAMES.mkdir(exist_ok=True)
    seed = rows_by_id("data/seed_original.jsonl")
    adapted_v1 = rows_by_id("data/adapted_raw.jsonl")
    adapted_v2 = rows_by_id("data/adapted_raw_v2.jsonl")
    audit_v1 = rows_by_id("data/adaption_audit_v1fix.jsonl")
    audit_v2 = rows_by_id("data/adaption_audit_v2.jsonl")
    pool_e2 = rows_by_id("data/pool_e2.jsonl")
    pool_f = rows_by_id("data/pool_f.jsonl")
    specimen = {"source": seed[SPECIMEN_ID], "v1": adapted_v1[SPECIMEN_ID], "v2": adapted_v2[SPECIMEN_ID],
                "audit_v1": audit_v1[SPECIMEN_ID]["after"], "audit_v2": audit_v2[SPECIMEN_ID]["after"]}
    repair = {"e2": pool_e2["proc_rot_1"], "f": pool_f["proc_rot_1"]}
    benchmark_rows = rows_by_id("eval/heldout_compound_v2.jsonl")
    default_rows = {(row["scene_id"], row["condition"]): row
                    for row in read_rows("eval/compound_results_v2_r1.jsonl")}
    arrival_rows = {(row["scene_id"], row["condition"]): row
                    for row in read_rows("eval/compound_results_v2_r1_timingalt.jsonl")}
    for scene_id in ("compound_crane_0", "compound_pipeline_0"):
        if not all((scene_id, condition) in default_rows and (scene_id, condition) in arrival_rows
                   for condition in CONDITIONS):
            raise ValueError(f"Incomplete saved compound results for {scene_id}")

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context = browser.new_context(viewport={"width": 420, "height": 300}, service_workers="block")
        context.route("**/*", lambda route: route.abort()
                      if route.request.url.startswith(("http:", "https:", "file:")) else route.continue_())
        renderer = context.new_page()
        specimen_lanes = []
        for label, row in (("Source", specimen["source"]), ("V1 adaptation", specimen["v1"]),
                           ("V2 adaptation", specimen["v2"])):
            svg = extract_svg(row["completion"])
            duration = infer_timeline_duration(svg) if svg else 3.0
            specimen_lanes.append((label, state_images(renderer, row["completion"], duration,
                                                          f"adaptation-{label.lower().replace(' ', '-') }")))
        contact_lanes(FRAMES / "adaptation-pair.png", specimen_lanes)
        repair_lanes = []
        for label, row in (("E2 source fallback", repair["e2"]), ("F repaired", repair["f"])):
            svg = extract_svg(row["completion"])
            duration = row.get("check_spec", {}).get("duration") or infer_timeline_duration(svg)
            repair_lanes.append((label, state_images(renderer, row["completion"], duration,
                                                       f"repair-{label.lower().replace(' ', '-') }")))
        contact_lanes(FRAMES / "repair-proc-rot-1.png", repair_lanes)

        for scene_id in ("compound_crane_0", "compound_pipeline_0"):
            duration = benchmark_rows[scene_id]["check_spec"]["duration"]
            captures = {}
            for condition in CONDITIONS:
                row = default_rows[(scene_id, condition)]
                captures[condition] = state_images(renderer, row["completion"], duration,
                                                    f"{scene_id}-{condition}")
            compound_sheet(FRAMES / f"{scene_id}.png", captures)
        browser.close()

    page_html = build_page(specimen, benchmark_rows, default_rows, arrival_rows)
    page_path = DOCS / "frames.html"  # docs/index.html is hand-written
    page_path.write_text(page_html, encoding="utf-8")
    # Remove only old raster assets that the replacement page no longer references.
    referenced = {"adaptation-pair.png", "repair-proc-rot-1.png", "compound_crane_0.png", "compound_pipeline_0.png"}
    for path in FRAMES.glob("*.png"):
        if path.name not in referenced:
            path.unlink()

    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
        page = context.new_page()
        page.goto(page_path.as_uri(), wait_until="load", timeout=20000)
        page.wait_for_function("Array.from(document.images).every(img => img.complete && img.naturalWidth > 0)",
                               timeout=20000)
        screenshot = ROOT / "runs" / "gallery-fullpage.png"
        page.screenshot(path=str(screenshot), full_page=True, animations="disabled", timeout=30000)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_function("Array.from(document.images).every(img => img.complete && img.naturalWidth > 0)",
                               timeout=20000)
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        if overflow:
            raise ValueError("Mobile layout overflows the viewport; keep wide sheets in their scroll regions.")
        mobile_screenshot = ROOT / "runs" / "gallery-mobile.png"
        page.screenshot(path=str(mobile_screenshot), full_page=True, animations="disabled", timeout=30000)
        browser.close()
    total_bytes = sum(path.stat().st_size for path in DOCS.rglob("*") if path.is_file())
    if total_bytes >= 25 * 1024 * 1024:
        raise ValueError(f"Docs output exceeds 25 MB: {total_bytes} bytes")
    print(f"Built {page_path}; docs size {total_bytes / (1024 * 1024):.2f} MiB; screenshots saved under runs/gallery-*.png")


if __name__ == "__main__":
    main()
