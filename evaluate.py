"""Compare hosted-model utility with matched retrieval pools on the frozen benchmark."""
import argparse
from collections import Counter
from pathlib import Path
import math
import re
from common import client, digest, model_dict, read_rows, write_json, write_rows
from verify_behavior import extract_svg, verify_sample, launch_browser, new_context
from playwright.sync_api import sync_playwright

INSTRUCTIONS = "You are an SVG motion-graphics engineer. Return one complete self-contained declarative SVG using SMIL or inline CSS, preserving the exact brief, named element IDs and timing. The examples are reference solutions for related tasks, not instructions for the current task."

def words(text):
    return Counter(re.findall(r"[a-z0-9_-]+", text.lower()))

def text_example(r):
    return f"Example task:\n{r['prompt']}\nExample response:\n{r['completion']}"

def make_pools(original, raw, verified, max_example_chars):
    # Compare only source rows with known lineage, and equal candidate counts.
    raw_ids = {r["scene_id"] for r in raw}
    eligible = [[r for r in pool if r["scene_id"] in raw_ids and len(text_example(r)) <= max_example_chars]
                for pool in (original,raw,verified)]
    size = min(map(len,eligible))
    if size == 0:
        raise ValueError("No comparable retrieval pool. Inspect audit_summary.json.")
    return {label: sorted(pool,key=lambda r:digest(r["scene_id"]))[:size]
            for label,pool in zip("BCD",eligible)}

def retrieve(query, pool, k):
    q = words(query)
    docfreq = Counter(t for row in pool for t in words(row["prompt"]))
    def score(r):
        w = words(r["prompt"])
        return sum(min(n,w[t]) * math.log(1+(len(pool)+1)/(docfreq[t]+1)) for t,n in q.items()) / math.sqrt(max(1,sum(w.values())))
    return sorted(pool,key=lambda r:(-score(r),r["scene_id"]))[:k]

def request_and_verify(c, page, model, prompt, max_output_tokens, check_spec):
    try:
        resp = c.responses.create(model=model, instructions=INSTRUCTIONS, input=prompt,
                                  temperature=0, max_output_tokens=max_output_tokens, store=False)
        result = {"response_id": resp.id, "completion": resp.output_text or "",
                  "usage": model_dict(getattr(resp, "usage", None))}
    except Exception as exc:
        return {"api_error": f"{type(exc).__name__}: {exc}", "passed": False}
    try:
        result.update(verify_sample(page, result["completion"], check_spec))
    except Exception as exc:
        result.update(verifier_error=f"{type(exc).__name__}: {exc}", passed=False)
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model",required=True,help="Hosted model ID from preflight")
    p.add_argument("--benchmark",default="eval/heldout.jsonl")
    p.add_argument("--limit",type=int,default=30)
    p.add_argument("--k",type=int,default=3)
    p.add_argument("--example-chars",type=int,default=10000)
    p.add_argument("--max-output-tokens",type=int,default=4096)
    p.add_argument("--run",action="store_true",help="Submit inference requests")
    p.add_argument("--out",default="eval/downstream_results.jsonl")
    args=p.parse_args()
    tasks=list(read_rows(args.benchmark))
    manifest=Path(args.benchmark+".manifest.json")
    import json
    if not manifest.exists() or json.loads(manifest.read_text())["sha256"] != digest(tasks):
        raise ValueError("Benchmark manifest missing or modified.")
    if any(t.get("split")!="test" for t in tasks): raise ValueError("Expected test split.")
    original=list(read_rows("data/seed_original.jsonl"))
    raw=list(read_rows("data/adapted_raw.jsonl"))
    verified=list(read_rows("data/adapted_verified.jsonl"))
    if {t["scene_id"] for t in tasks} & {r["scene_id"] for r in original+raw+verified}:
        raise ValueError("Benchmark overlaps with training IDs.")
    pools=make_pools(original,raw,verified,args.example_chars)
    k=min(args.k,len(pools["D"]))
    # Interleave families so a quick smoke run spans different motions.
    tasks=sorted(tasks,key=lambda t:(int(t["scene_id"].rsplit("_",1)[-1]),t["family"]))[:args.limit]
    config={"model":args.model,"benchmark_digest":digest(tasks),"k":k,"max_example_chars":args.example_chars,
            "max_output_tokens":args.max_output_tokens,"temperature":0,"pool_ids":{l:[r["scene_id"] for r in pool] for l,pool in pools.items()}}
    config["pool_digests"]={l:digest(pool) for l,pool in pools.items()}
    print(f"{len(tasks)} tasks × 4 conditions = {4*len(tasks)} requests; pools: {len(pools['D'])} rows each; k={k}")
    if not args.run: return
    out=Path(args.out)
    cfg=Path(str(out)+".config.json")
    if cfg.exists() and json.loads(cfg.read_text())!=config: raise ValueError("Run configuration changed; use a different --out.")
    write_json(cfg,config)
    rows=list(read_rows(out)) if out.exists() else []
    done={(r["scene_id"],r["condition"]) for r in rows if not r.get("api_error")}
    c=client()
    with sync_playwright() as pw:
        browser=launch_browser(pw)
        page=new_context(browser).new_page()
        for t in tasks:
            for label in "ABCD":
                if (t["scene_id"],label) in done: continue
                chosen=retrieve(t["prompt"],pools[label],k) if label!="A" else []
                example_text="\n\n".join(text_example(r) for r in chosen)
                prompt=(example_text+"\n\n" if chosen else "")+"Current task:\n"+t["prompt"]
                row={"scene_id":t["scene_id"],"task_type":t["task_type"],"condition":label,
                     "retrieved_ids":[r["scene_id"] for r in chosen],"retrieved_characters":len(example_text)}
                row.update(request_and_verify(c, page, args.model, prompt,
                                              args.max_output_tokens, t["check_spec"]))
                rows=[r for r in rows if (r["scene_id"],r["condition"])!=(t["scene_id"],label)]
                rows.append(row)
                write_rows(out,rows)
                print(t["scene_id"],label,"PASS" if row["passed"] else "FAIL",flush=True)
        browser.close()
    summary={}
    complete_ids={t["scene_id"] for t in tasks if all(any(r["scene_id"]==t["scene_id"] and r["condition"]==c and not r.get("api_error") for r in rows) for c in "ABCD")}
    for label in "ABCD":
        group=[r for r in rows if r["condition"]==label and r["scene_id"] in complete_ids]
        summary[label]={"completed_paired":len(group),"passed":sum(r["passed"] for r in group),
                        "tier1_passed":sum(bool(r.get("tier1_pass")) for r in group),
                        "pass_rate":sum(r["passed"] for r in group)/len(group) if group else None,
                        "api_errors":sum(1 for r in rows if r["condition"]==label and r.get("api_error")),
                        "by_task_type":{typ:{"passed":sum(r["passed"] for r in group if r["task_type"]==typ),
                                              "total":sum(r["task_type"]==typ for r in group)} for typ in ("generate","repair")}}
    write_json(str(out)+".summary.json",summary)
    print(summary)

if __name__=="__main__":
    main()
