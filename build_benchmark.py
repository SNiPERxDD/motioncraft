"""Build an independent, frozen synthetic benchmark (distinct compositions from the pilot)."""
import argparse
from copy import deepcopy
from pathlib import Path
from common import write_rows, write_json, digest
from verify_behavior import verify_sample, extract_static_refs, new_context, launch_browser
from playwright.sync_api import sync_playwright

FAMILIES = ["translation", "orbit", "rotation", "scale", "sequence", "stagger_reveal"]

def make_case(family, i):
    dur = 2.0 + 0.2*i
    base = '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="320" viewBox="0 0 480 320">'
    backdrop = '<rect width="480" height="320" fill="#f1f5f9"/><rect x="18" y="18" width="444" height="284" rx="18" fill="#ffffff"/>'
    ids, static, rules = [], [], []
    btimes = []
    if family == "translation":
        dx, dy = 100+15*i, (-1)**i * (30+5*i)
        body = f'<path id="guide" d="M70 150L410 150" stroke="#94a3b8" stroke-dasharray="5 6"/><g id="packet"><rect x="90" y="120" width="46" height="42" rx="8" fill="#0891b2"/><path d="M102 140L124 140" stroke="white" stroke-width="3"/><animateTransform attributeName="transform" type="translate" from="0 0" to="{dx} {dy}" dur="{dur}s" fill="freeze"/></g>'
        broken = body.replace(f'to="{dx} {dy}"', f'to="{-dx} {dy}"')
        brief = f"Animate a cyan rounded packet (#packet) in a straight line: {dx} units right and {dy} units vertically (SVG coordinates) over {dur:.1f}s; keep the gray dashed guide (#guide) stationary."
        ids, static = ["packet","guide"], ["guide"]
        rules = [{"type":"translation","id":"packet","dx":dx,"dy":dy}]
    elif family == "orbit":
        r, deg = 55+5*i, (180 if i%2 else -270)
        body = f'<circle cx="240" cy="160" r="{r}" fill="none" stroke="#cbd5e1" stroke-dasharray="4 5"/><circle id="star" cx="240" cy="160" r="19" fill="#d97706"/><rect id="satellite" x="{231+r}" y="151" width="18" height="18" rx="3" fill="#4f46e5"><animateTransform attributeName="transform" type="rotate" from="0 240 160" to="{deg} 240 160" dur="{dur}s" fill="freeze"/></rect>'
        broken = body.replace(f'to="{deg} 240 160"', f'to="{-deg} 240 160"')
        brief = f"Draw an amber star (#star) centered at (240,160) with a dashed circular orbit of radius {r}. Animate a violet square satellite (#satellite) along that orbit through {abs(deg)} degrees {'clockwise' if deg>0 else 'counterclockwise'} over {dur:.1f}s, with the star fixed."
        ids, static = ["star","satellite"], ["star"]
        rules = [{"type":"orbit","id":"satellite","hub_id":"star","degrees":deg,"radius":r}]
    elif family == "rotation":
        deg = (45+15*i)*(-1)**i
        body = f'<circle id="axle" cx="240" cy="160" r="9" fill="#334155"/><path id="lever" d="M234 160L234 80L246 80L246 160Z" fill="#be185d"><animateTransform attributeName="transform" type="rotate" from="0 240 160" to="{deg} 240 160" dur="{dur}s" fill="freeze"/></path>'
        broken = body.replace(f'to="{deg} 240 160"', f'to="{deg} 234 80"')
        brief = f"Rotate a magenta lever (#lever) by {abs(deg)} degrees {'clockwise' if deg>0 else 'counterclockwise'} over {dur:.1f}s around its hinge at (240,160). Keep a dark axle (#axle) centered there."
        ids, static = ["lever","axle"], ["axle"]
        rules = [{"type":"rotation","id":"lever","degrees":deg,"pivot":[240,160]}]
    elif family == "scale":
        sx, sy = 1.4+i*.15, 1.0+i*.1
        body = f'<path id="baseline" d="M80 260H400" stroke="#475569" stroke-width="2"/><g transform="translate(110 75)"><ellipse id="bubble" cx="45" cy="35" rx="45" ry="35" fill="#0d9488"><animateTransform attributeName="transform" type="scale" from="1 1" to="{sx:.2f} {sy:.2f}" dur="{dur}s" fill="freeze"/></ellipse></g>'
        broken = body.replace(f'to="{sx:.2f} {sy:.2f}"','to="1 1"')
        brief = f"Animate a teal ellipse (#bubble) from original size to {sx:.2f}x width and {sy:.2f}x height over {dur:.1f}s; leave the horizontal baseline (#baseline) stationary."
        ids, static = ["bubble","baseline"], ["baseline"]
        rules = [{"type":"scale","id":"bubble","scale_x":sx,"scale_y":sy}]
    elif family == "sequence":
        half, dist = round(dur/2,1), 90+i*10
        body = f'<g id="input"><path d="M65 70H115V112H65Z" fill="#0369a1"/><animateTransform attributeName="transform" type="translate" from="0 0" to="{dist} 0" dur="{half}s" fill="freeze"/></g><g id="output"><path d="M65 200H115L135 222L115 244H65Z" fill="#c2410c"/><animateTransform attributeName="transform" type="translate" from="0 0" to="{dist} 0" begin="{half}s" dur="{half}s" fill="freeze"/></g>'
        broken = body.replace(f'begin="{half}s"', 'begin="0s"')
        brief = f"Animate a blue input box (#input) right by {dist} units over {half:.1f}s, then an orange output arrow (#output) right by {dist} units over the next {half:.1f}s without overlap."
        ids = ["input","output"]
        rules = [{"type":"translation","id":"input","dx":dist,"dy":0,"begin":0,"end":half},
                 {"type":"translation","id":"output","dx":dist,"dy":0,"begin":half,"end":2*half},
                 {"type":"sequence","first_id":"input","second_id":"output"}]
        dur = 2*half
        btimes = [half]
    else:
        gap = round(.45+i*.12,2)
        dur = 2*gap+.65
        ids = ["node-a","node-b","node-c"]
        body = "".join(f'<g id="{cid}" opacity="0"><circle cx="{100+j*140}" cy="160" r="35" fill="{color}"/><animate attributeName="opacity" from="0" to="1" begin="{j*gap:.2f}s" dur=".35s" fill="freeze"/></g>' for j,(cid,color) in enumerate(zip(ids,["#0f766e","#0369a1","#a21caf"])))
        broken = body.replace(f'begin="{gap:.2f}s"','begin="0.00s"')
        brief = f"Reveal three colored circular nodes (#node-a, #node-b, #node-c) in that order from opacity zero to one, starting at 0s with {gap:.2f}s between onset times."
        rules = [{"type":"stagger_reveal","order_ids":ids,"gap_s":gap,"gap_tol":0.12}]
        btimes = [gap,2*gap]
    spec = {"duration": dur, "required_ids": ids, "static_ids": static, "rules": rules, "boundary_times": btimes,
            "viewBox": [0,0,480,320]}
    return {"scene_id":f"heldout_{family}_{i}", "family":family, "split":"test", "task_type":"generate" if i<3 else "repair",
            "prompt":f"Create a self-contained 480×320 SVG animation. {brief}", "completion":base+backdrop+body+"</svg>",
            "broken":base+backdrop+broken+"</svg>", "check_spec":spec, "source":"original held-out templates"}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="eval/heldout.jsonl")
    args = parser.parse_args()
    if Path(args.out).exists():
        raise SystemExit("Held-out file already exists. Use a new output path to create a separate benchmark.")
    rows, logs = [], []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        page = new_context(browser).new_page()
        for family in FAMILIES:
            for i in range(5):
                row = make_case(family,i)
                spec=row["check_spec"]
                spec["static_refs"]=extract_static_refs(page,row["completion"],spec["static_ids"]) if row["task_type"]=="repair" else {}
                good=verify_sample(page,row["completion"],spec)
                if not good["passed"]:
                    raise AssertionError(f"Reference failed: {row['scene_id']}: {good}")
                log = {"scene_id":row["scene_id"], "reference":good}
                if row["task_type"]=="repair":
                    bad=verify_sample(page,row["broken"],spec)
                    if bad["passed"]:
                        raise AssertionError(f"Mutation passed: {row['scene_id']}")
                    row["prompt"] = "Repair the SVG to satisfy the target while preserving unrelated artwork.\nTarget: "+row["prompt"]+"\nDiagnostic: "+"; ".join(bad["behavior_failures"] or bad["tier1_issues"])+"\nBroken SVG:\n"+row["broken"]
                    log["broken"]=bad
                log["spec_digest"]=digest(spec)
                row.pop("broken")
                rows.append(row)
                logs.append(log)
                print(row["scene_id"], "verified", flush=True)
        browser.close()
    write_rows(args.out,rows)
    write_json(str(args.out)+".manifest.json",{"sha256":digest(rows),"tasks":len(rows),"verification":logs})
    print("Frozen held-out tasks:",len(rows))

if __name__=="__main__":
    main()
