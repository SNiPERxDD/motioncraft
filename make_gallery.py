"""Create a portable static gallery using raster contact sheets rather than executing model code."""
import argparse
from html import escape
from pathlib import Path
from common import read_rows
from verify_behavior import extract_svg, svg_policy, wrap_html, JS_PROBE, launch_browser, new_context
from playwright.sync_api import sync_playwright

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--results",default="eval/downstream_results.jsonl")
    p.add_argument("--benchmark",default="eval/heldout.jsonl")
    p.add_argument("--limit",type=int,default=10)
    args=p.parse_args()
    rows=list(read_rows(args.results))
    tasks=list(read_rows(args.benchmark))
    lookup={(r["scene_id"],r["condition"]):r for r in rows}
    # Prioritize a mixture of changes and unchanged/failing cases.
    tasks=[t for t in tasks if all((t["scene_id"],c) in lookup for c in "ABCD")]
    tasks.sort(key=lambda t: (lookup[t["scene_id"],"B"]["passed"]==lookup[t["scene_id"],"D"]["passed"],t["scene_id"]))
    out=Path("docs"); img=out/"frames"; img.mkdir(parents=True,exist_ok=True)
    sections=[]
    with sync_playwright() as pw:
        browser=launch_browser(pw); page=new_context(browser).new_page()
        for t in tasks[:args.limit]:
            render=[]
            for cond in "ABCD":
                r=lookup[t["scene_id"],cond]
                code=extract_svg(r.get("completion",""))
                frames=[]
                if code and not svg_policy(code):
                    try:
                        page.set_content(wrap_html(code),wait_until="domcontentloaded",timeout=5000)
                        for j,fraction in enumerate((0,.33,.66,.99)):
                            page.evaluate(JS_PROBE,{"ids":[],"t":fraction*t["check_spec"]["duration"]})
                            filename=f"{t['scene_id']}_{cond}_{j}.png"
                            page.screenshot(path=str(img/filename),timeout=5000)
                            frames.append(f'<img loading="lazy" src="frames/{filename}" alt="frame {j+1}">')
                    except Exception:
                        frames.append("<span>Render unavailable</span>")
                status="pass" if r["passed"] else "fail"
                render.append(f'<div class="row"><b>{cond} · {status}</b><div class="frames">{"".join(frames) or "No render"}</div></div>')
            sections.append(f'<section><h2>{escape(t["scene_id"])}</h2><details><summary>Task</summary><pre>{escape(t["prompt"])}</pre></details>{"".join(render)}</section>')
        browser.close()
    page_html='''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MotionCraft results</title>
<style>body{max-width:1000px;margin:40px auto;padding:0 20px;font:16px system-ui;color:#102332;background:#f5f7f8}section{background:white;padding:24px;margin:20px 0;border:1px solid #e1e6e9;border-radius:10px}.frames{display:grid;grid-template-columns:repeat(4,1fr);gap:5px}.frames img{width:100%;border:1px solid #ddd}pre{white-space:pre-wrap;overflow-wrap:anywhere}.row{margin:16px 0}</style>
<h1>MotionCraft</h1><p>Observed results from the frozen benchmark. A: zero-shot; B: original retrieval; C: raw adapted retrieval; D: verified adapted retrieval. Frames show sampled animation states, rather than a subjective quality score.</p>'''
    (out/"index.html").write_text(page_html+"".join(sections))
    print("Gallery:",out/"index.html")

if __name__=="__main__":
    main()
