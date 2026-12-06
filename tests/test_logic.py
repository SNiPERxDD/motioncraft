"""Fast, browser-independent tests of the extracted verifier and workflow."""
import io
import json
import tempfile
import unittest
from html import unescape
from PIL import Image
from copy import deepcopy
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
from common import digest, write_rows, read_rows
from verify_behavior import (check_behavior_spec, check_tier1_dom, extract_svg, infer_duration,
                             infer_timeline_duration, sample_times, svg_policy, unwrap_angles, image_stats, max_frame_diff)
from pilot_procedural import build_clean_scenes
from build_benchmark import make_case, FAMILIES
from prepare_seed import normalize
from audit_adaption import build_adapted_row, fidelity, match_export, root_frame, shape_count
from adaption_pipeline import export_status, invent_dataset_id, wait_evaluation
from evaluate import make_pools, request_and_verify, retrieve
from evaluate_compound import (eligible_pools, input_prompt, matched_examples, summarize,
                               token_estimate, retrieval_audit, retrieved_content)
from build_compound import COMPOSITIONS, make_case as make_compound_case
from build_compound_pools import build_adapted_pool, build_fixed_pool, build_fidelity_pool
from repair_adaptations import element as svg_element, repaired_pool_row, restore_static
from tier3_judge import resume_key, tier1_status
from inspect_seed import card_html
from triage_server import HTML_PAGE, save_labels
from reverify_finalverifier import agreement
from render_clips import human_labeled_items
from rescore_timingalt import fmt_p, render_timingalt_markdown, two_sided_sign_test

def snap(x=10, y=10, opacity=1, fill="red", angle=0, visible=True):
    return {"found":True,"has_geometry":True,"visible":visible,"opacity":opacity,"fill":fill,"stroke":"none",
            "display":"inline","visibility":"visible","cx":x,"cy":y,"w":10,"h":10,
            "minX":x-5,"maxX":x+5,"minY":y-5,"maxY":y+5,"angleDeg":angle,
            "mat":{"a":1,"b":0,"c":0,"d":1,"e":0,"f":0},"node_key":"#target"}

def frame(**els):
    return {"has_svg":True,"viewBox":{"x":0,"y":0,"w":400,"h":400},"elements":els,"leaf_nodes":list(els.values())}

def translated(x):
    return frame(target=snap(x=x))

class LogicTests(unittest.TestCase):
    def test_nested_svg(self):
        self.assertEqual(extract_svg('text <svg><svg></svg></svg>'),'<svg><svg></svg></svg>')
    def test_svg_policy(self):
        self.assertFalse(svg_policy('<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>'))
        for code in ('<svg><script>1</script></svg>','<svg><image href="https://example.com/x"/></svg>',
                     '<svg onclick="alert(1)"/>','<svg><foreignObject/></svg>'):
            self.assertTrue(svg_policy(code))
    def test_duration(self):
        self.assertEqual(infer_duration('<svg><animate begin="1s" dur="3s"/></svg>'),4)
    def test_duration_resolves_dependent_event_chains_to_40_seconds(self):
        chained='<svg><animate id="a" dur="5s" repeatCount="2"/><animate id="b" begin="a.end" dur="3s" repeatCount="3"/><animate id="c" begin="b.repeat(2)" dur="1s"/></svg>'
        self.assertEqual(infer_timeline_duration(chained),19)
        self.assertEqual(infer_timeline_duration('<svg><animate begin="35s" dur="10s"/></svg>'),40)
        self.assertEqual(infer_duration(chained),5)
    def test_angle_unwrap(self):
        self.assertEqual(unwrap_angles([170,-170,-150]),[170,190,210])
    def test_translation_pass(self):
        spec={"required_ids":["target"],"rules":[{"type":"translation","id":"target","dx":100,"dy":0}]}
        self.assertTrue(check_behavior_spec([translated(20),translated(70),translated(120)],[0,.5,1],spec)[0])
    def test_translation_detour(self):
        spec={"required_ids":["target"],"rules":[{"type":"translation","id":"target","dx":100,"dy":0}]}
        self.assertFalse(check_behavior_spec([translated(20),frame(target=snap(70,70)),translated(120)],[0,.5,1],spec)[0])
    def test_translation_finishing_too_early_fails_duration_tolerance(self):
        times=[0,.25,.5,1,1.5,2]
        frames=[translated(x) for x in (20,70,120,120,120,120)]
        spec={"required_ids":["target"],"rules":[{"type":"translation","id":"target","dx":100,"dy":0,"duration_s":2}]}
        passed, failures=check_behavior_spec(frames,times,spec)
        self.assertFalse(passed)
        self.assertTrue(any("reached 95%" in failure for failure in failures))
        self.assertFalse(any("endpoint delta" in failure for failure in failures))

    def test_translation_arrival_timing_predicate(self):
        def cubic_bezier_y(t, p1x=0.42, p1y=0.0, p2x=0.58, p2y=1.0):
            lo, hi = 0.0, 1.0
            for _ in range(40):
                u = 0.5 * (lo + hi)
                x = 3*(1-u)**2*u*p1x + 3*(1-u)*u**2*p2x + u**3
                if x < t: lo = u
                else: hi = u
            u = 0.5 * (lo + hi)
            return 3*(1-u)**2*u*p1y + 3*(1-u)*u**2*p2y + u**3

        def move_frames(ts, begin, end, dist=35.0, ease=False):
            out = []
            for t in ts:
                if t <= begin:
                    u = 0.0
                elif t >= end:
                    u = 1.0
                else:
                    f = (t - begin) / (end - begin)
                    u = cubic_bezier_y(f) if ease else f
                out.append(translated(250.0 + dist * u))
            return out

        spec = {"required_ids": ["target"], "rules": [
            {"type": "translation", "id": "target", "dx": 35, "dy": 0,
             "begin": 2.0, "end": 4.0, "duration_s": 2.0, "time_tol": 0.15}
        ]}
        ts = sample_times(4.0, [2.0])
        # Linear and ease-in-out moves with correct begin/end both pass arrival mode
        self.assertTrue(check_behavior_spec(move_frames(ts, 2.0, 4.0, ease=False), ts, spec, timing_mode="arrival")[0])
        ease_frames = move_frames(ts, 2.0, 4.0, ease=True)
        self.assertFalse(check_behavior_spec(ease_frames, ts, spec)[0])  # default 95% predicate stays frozen
        self.assertTrue(check_behavior_spec(ease_frames, ts, spec, timing_mode="arrival")[0])

        # Ends 0.6s late (with timeline covering past expected end) fails
        ts_long = sample_times(5.0, [2.0, 4.0])
        self.assertFalse(check_behavior_spec(move_frames(ts_long, 2.0, 4.6, ease=False), ts_long, spec, timing_mode="arrival")[0])
        self.assertFalse(check_behavior_spec(move_frames(ts_long, 2.0, 4.6, ease=True), ts_long, spec, timing_mode="arrival")[0])

        # Starts 0.5s early fails
        self.assertFalse(check_behavior_spec(move_frames(ts, 1.5, 4.0, ease=False), ts, spec, timing_mode="arrival")[0])
        self.assertFalse(check_behavior_spec(move_frames(ts, 1.5, 4.0, ease=True), ts, spec, timing_mode="arrival")[0])

        # Finishes early fails
        self.assertFalse(check_behavior_spec(move_frames(ts, 2.0, 2.5, ease=False), ts, spec, timing_mode="arrival")[0])

        # Float32 SVG telemetry rounding at sample_times end (0.99 * duration) passes
        f32_crane = move_frames(ts, 2.0, 4.0, ease=False)
        f32_crane[-1] = translated(250.0 + 34.299999)
        self.assertTrue(check_behavior_spec(f32_crane, ts, spec, timing_mode="arrival")[0])

        with self.assertRaises(ValueError):
            check_behavior_spec(ease_frames, ts, spec, timing_mode="unknown")
    def test_hidden_target(self):
        spec={"required_ids":["target"],"rules":[{"type":"translation","id":"target","dx":100,"dy":0}]}
        self.assertFalse(check_behavior_spec([translated(20),frame(target=snap(120,opacity=0,visible=False))],[0,1],spec)[0])
    def test_static_changed(self):
        ref=snap(30,30)
        spec={"required_ids":["anchor"],"static_ids":["anchor"],"static_refs":{"anchor":ref},"rules":[]}
        self.assertFalse(check_behavior_spec([frame(anchor=snap(30,30,fill="blue"))],[0],spec)[0])
    def test_cumulative_static_drift_compares_every_sample_to_initial(self):
        times=[i*.1 for i in range(51)]
        samples=[frame(anchor=snap(x=10+i*.5)) for i in range(51)]
        spec={"required_ids":["anchor"],"static_ids":["anchor"],"rules":[]}
        passed, failures=check_behavior_spec(samples,times,spec)
        self.assertFalse(passed)
        self.assertTrue(any("Static element #anchor moved" in failure for failure in failures))
    def test_frozen_secondary_animation_fails_orbit_rule(self):
        frames=[]
        for x,y in ((240,200),(200+40/2**.5,200+40/2**.5),(200,240)):
            frames.append(frame(hub=snap(200,200),primary=snap(x,y),secondary=snap(260,200)))
        spec={"required_ids":["hub","primary","secondary"],"rules":[
            {"type":"orbit","id":"primary","hub_id":"hub","degrees":90,"radius":40},
            {"type":"orbit","id":"secondary","hub_id":"hub","degrees":90,"radius":60}]}
        passed, failures=check_behavior_spec(frames,[0,.5,1],spec)
        self.assertFalse(passed)
        self.assertTrue(any("[orbit] #secondary swept" in failure for failure in failures))
    def test_wrong_orbit_radius_fails_even_with_correct_sweep(self):
        frames=[frame(hub=snap(200,200),planet=snap(x,y)) for x,y in
                ((240,200),(200+40/2**.5,200+40/2**.5),(200,240))]
        spec={"required_ids":["hub","planet"],"rules":[
            {"type":"orbit","id":"planet","hub_id":"hub","degrees":90,"radius":60}]}
        passed, failures=check_behavior_spec(frames,[0,.5,1],spec)
        self.assertFalse(passed)
        self.assertTrue(any("radius drifted" in failure for failure in failures))
    def test_repair_damaged_unrelated_artwork_fails_static_reference(self):
        samples=[frame(art=snap(30,30,fill="blue")) for _ in range(3)]
        spec={"required_ids":["art"],"static_ids":["art"],"static_refs":{"art":{
            "cx":30,"cy":30,"w":10,"h":10,"opacity":1,"angleDeg":0,"fill":"red","stroke":"none"}},"rules":[]}
        passed, failures=check_behavior_spec(samples,[0,.5,1],spec)
        self.assertFalse(passed)
        self.assertTrue(any("tampered vs immutable" in failure for failure in failures))
    def test_missing_frame(self):
        self.assertFalse(check_behavior_spec([translated(20)],[0,1],{"rules":[]})[0])
    def test_sequence_no_keyerror(self):
        spec={"required_ids":["first","second"],"rules":[{"type":"sequence","first_id":"first","second_id":"second"}]}
        ts=[0,.25,.5,.75,1]
        f=[frame(first=snap(x=a),second=snap(x=b)) for a,b in [(10,10),(20,10),(30,10),(30,20),(30,30)]]
        self.assertTrue(check_behavior_spec(f,ts,spec)[0])
        f=[frame(first=snap(x=a),second=snap(x=a)) for a in [10,15,20,25,30]]
        self.assertFalse(check_behavior_spec(f,ts,spec)[0])
    def test_stagger_no_keyerror(self):
        ts=[0,.25,.5,.75,1,1.25,1.5]
        fs=[frame(a=snap(opacity=min(1,4*t),visible=t>0),b=snap(opacity=max(0,min(1,4*(t-.5))),visible=t>.5)) for t in ts]
        spec={"required_ids":["a","b"],"rules":[{"type":"stagger_reveal","order_ids":["a","b"],"gap_s":.5,"gap_tol":.10}]}
        self.assertTrue(check_behavior_spec(fs,ts,spec)[0])
        spec["rules"][0]["gap_s"]=1
        self.assertFalse(check_behavior_spec(fs,ts,spec)[0])
    def test_stagger_delayed_as_a_whole_fails_start_tolerance(self):
        ts=[0,.5,1,1.1,1.5,2,2.1,2.2,2.5]
        fs=[frame(a=snap(opacity=max(0,min(1,(t-1)/.2)),visible=t>=1),
                  b=snap(opacity=max(0,min(1,(t-1.5)/.2)),visible=t>=1.5)) for t in ts]
        spec={"required_ids":["a","b"],"rules":[{"type":"stagger_reveal","order_ids":["a","b"],"gap_s":.5,"gap_tol":.1,"start_s":0,"start_tol":.15}]}
        passed, failures=check_behavior_spec(fs,ts,spec)
        self.assertFalse(passed)
        self.assertTrue(any("first reveal started" in failure for failure in failures))
    def test_monotonic_scale_rejects_oscillation_with_correct_endpoint(self):
        ts=[0,.5,1,1.5]
        frames=[]
        for width in (10,16,12,20):
            state=snap()
            state.update(w=width,h=10,minX=10-width/2,maxX=10+width/2,minY=5,maxY=15)
            frames.append(frame(target=state))
        spec={"required_ids":["target"],"rules":[{"type":"scale","id":"target","scale_x":2,"scale_y":1,"monotonic":True}]}
        passed, failures=check_behavior_spec(frames,ts,spec)
        self.assertFalse(passed)
        self.assertTrue(any("changed direction" in failure for failure in failures))
    def test_six_second_sample_grid_is_dense(self):
        times=sample_times(6,[])
        self.assertEqual(len(times),61)
        self.assertLessEqual(max(b-a for a,b in zip(times,times[1:])),.1)
    def test_tier1(self):
        self.assertEqual(check_tier1_dom([translated(20),translated(100)])[:2],(True,True))
        self.assertFalse(check_tier1_dom([translated(20),translated(450)])[0])
        self.assertFalse(check_tier1_dom([translated(20),translated(20)])[1])
    def test_pixel_difference(self):
        def png(im):
            b=io.BytesIO();im.save(b,format="PNG");return b.getvalue()
        a=Image.new("RGB",(100,100),"white");b=a.copy()
        b.paste("blue",(20,20,80,80))
        self.assertFalse(image_stats(png(a))[0])
        self.assertTrue(image_stats(png(b))[0])
        self.assertGreater(max_frame_diff([png(a),png(b)]),0)
    def test_image_stats_crops_to_visible_svg_bounds(self):
        image=Image.new("RGB",(100,100),"white")
        for x in range(48,51):
            for y in range(48,51): image.putpixel((x,y),(0,0,0))
        out=io.BytesIO();image.save(out,format="PNG")
        self.assertFalse(image_stats(out.getvalue())[0])
        self.assertTrue(image_stats(out.getvalue(),(45,45,10,10))[0])
    def test_pilot_balance_and_mutations(self):
        rows=build_clean_scenes(); self.assertEqual(len(rows),12)
        self.assertEqual(set(Counter(r["family"] for r in rows).values()),{2})
        for row in rows:
            self.assertFalse(svg_policy(row["completion"]))
            for _,broken in row["defects"]:
                self.assertNotEqual(row["completion"],broken)
        picks=[(rows[i],rows[i]["defects"][0]) for i in range(0,12,2)]
        self.assertEqual(len(picks)*3+len(rows),30)
    def test_benchmark(self):
        cases=[make_case(f,i) for f in FAMILIES for i in range(5)]
        self.assertEqual(len({r["scene_id"] for r in cases}),30)
        self.assertEqual(Counter(r["task_type"] for r in cases),{"generate":18,"repair":12})
        self.assertFalse({r["scene_id"] for r in cases}&{r["scene_id"] for r in build_clean_scenes()})
        for r in cases:
            self.assertFalse(svg_policy(r["completion"]))
            self.assertNotEqual(r["completion"],r["broken"])
    def test_sagoge_normalization(self):
        r=normalize({"instruction":"Move circle","input":"","output":"<svg><circle r='5'/></svg>"},1,"revision")
        self.assertTrue(r["scene_id"].startswith("sagoge_"))
        self.assertIsNone(normalize({"instruction":"<image>","output":"<svg></svg>"},2,"revision"))
    def test_lineage(self):
        original={"scene_id":"s","prompt":"p","completion":"c","check_spec":{"duration":2}}
        by_id={"s":original};by_pair={digest(["p","c"]):[original]}
        self.assertEqual(match_export({"scene_id":"s","prompt":"p","completion":"c"},by_id,by_pair),original)
        self.assertIsNone(match_export({"scene_id":"s","prompt":"wrong"},by_id,by_pair))
        self.assertIsNone(match_export({"enhanced_prompt":"p","enhanced_completion":"c"},by_id,by_pair))
        self.assertEqual(match_export({"original_prompt":"p","original_completion":"c"},by_id,by_pair),original)
    def test_fidelity_parses_single_quoted_root_attributes(self):
        source="<svg viewBox='0 0 100 100' width='100' height='100'><g><circle r='2'/></g></svg>"
        adapted="<svg height='100.0' width='100.0' viewBox='0,0,100,100'><g><circle r='2'/></g></svg>"
        drift="<svg viewBox='0 0 20 20' width='100' height='100'><g><circle r='2'/></g></svg>"
        self.assertEqual(root_frame(source),root_frame(adapted))
        self.assertEqual(shape_count(source),shape_count(adapted))
        self.assertTrue(fidelity(source,adapted)["viewbox_preserved"])
        self.assertFalse(fidelity(source,drift)["viewbox_preserved"])
    def test_restore_static_preserves_nested_group(self):
        source='<svg xmlns="http://www.w3.org/2000/svg"><g id="outer"><g id="inner"><rect x="1"/></g></g></svg>'
        candidate='<svg xmlns="http://www.w3.org/2000/svg"><g id="outer"><g id="inner"><rect x="9"/></g></g></svg>'
        fragment=svg_element(source,"outer")
        self.assertIn("inner",fragment)
        restored=ET.fromstring(restore_static(candidate,{"outer":fragment}))
        inner=next(node for node in restored.iter() if node.get("id")=="inner")
        self.assertEqual(next(node for node in inner.iter() if node.tag.endswith("rect")).get("x"),"1")
    def test_repaired_pool_row_uses_original_source_prompt(self):
        row=repaired_pool_row({"prompt":"source prompt"},{"prompt":"adapted prompt","completion":"bad","reasoning_trace":"drop"},
                              {"svg":"fixed","method":"model","round":1,"result":{"verification_status":"behavior_verified_pass","verification_level":"tier2_behavior"}})
        self.assertEqual(row["prompt"],"source prompt")
        self.assertEqual(row["completion"],"fixed")
        self.assertNotIn("reasoning_trace",row)
    def test_adapted_rows_reset_verification_and_preserve_source_label(self):
        original={"scene_id":"s","prompt":"p","completion":"old","human_verified":True}
        adapted=build_adapted_row(original,{"enhanced_prompt":"new"},"new svg")
        self.assertNotIn("human_verified",adapted)
        self.assertTrue(adapted["source_human_verified"])
        self.assertFalse(adapted["adapted_human_verified"])
    def test_equal_retrieval_pools(self):
        a=[{"scene_id":str(i),"prompt":"orbit" if i==0 else "scale","completion":"svg"} for i in range(5)]
        pools=make_pools(a,a,a[:3],1000)
        self.assertEqual({len(p) for p in pools.values()},{3})
        self.assertEqual(len(retrieve("orbit",pools["D"],2)),2)
    def test_compound_retrieval_reuses_ids_and_substitutes_pool_text(self):
        b=[{"scene_id":"one","prompt":"planet orbit","completion":"base"},
           {"scene_id":"two","prompt":"stepper progress","completion":"base2"}]
        e1=[{"scene_id":"one","prompt":"adapted planet orbit","completion":"adapted"},
            {"scene_id":"two","prompt":"adapted stepper","completion":"adapted2"}]
        with tempfile.TemporaryDirectory() as directory:
            paths=[]
            for index, rows in enumerate((b,e1)):
                path=Path(directory)/f"pool{index}.jsonl"
                write_rows(path,rows); paths.append(path)
            pools, ids=eligible_pools({"B":paths[0],"E1":paths[1]},1000)
            examples, chosen_ids=matched_examples({"prompt":"planet orbit"},pools,ids,1)
        self.assertEqual(chosen_ids,["one"])
        self.assertEqual([row["scene_id"] for row in examples["B"]],chosen_ids)
        self.assertEqual([row["scene_id"] for row in examples["E1"]],chosen_ids)
        self.assertEqual(examples["E1"][0]["completion"],"adapted")
        prompt, chars=input_prompt({"prompt":"task"},examples["B"])
        self.assertGreater(chars,0)
        self.assertIn("base",prompt)
        self.assertGreater(token_estimate(prompt),0)
    def test_compound_summary_uses_usage_and_counts_pool_origins(self):
        rows=[{"scene_id":"x","condition":"F","task_type":"repair","composition":"crane","passed":True,
               "usage":{"input_tokens":42},"retrieved_origin_counts":{"adapted":1,"repaired":1,"fallback":1,"original":0}}]
        report=summarize(rows,["F"])["F"]
        self.assertEqual(report["pass_rate"],1)
        self.assertEqual(report["mean_actual_input_tokens"],42)
        self.assertEqual(report["retrieved_examples"]["repaired"],1)
        self.assertEqual(report["by_composition"]["crane"]["retrieved_examples"]["fallback"],1)
    def test_retrieval_audit_tracks_content_differences_and_source_mix(self):
        examples={
            "E1":[{"scene_id":"p","source":"procedural_original","prompt":"x","completion":"a"},
                  {"scene_id":"s","source":"InternSVG/SAgoge","prompt":"y","completion":"a"}],
            "E2":[{"scene_id":"p","source":"procedural_original","prompt":"x","completion":"b"},
                  {"scene_id":"s","source":"InternSVG/SAgoge","prompt":"y","completion":"a"}],
            "F":[{"scene_id":"p","source":"procedural_original","prompt":"x","completion":"a"},
                 {"scene_id":"s","source":"InternSVG/SAgoge","prompt":"y","completion":"a"}],
            "G":[{"scene_id":"p","source":"procedural_original","prompt":"x","completion":"a"},
                 {"scene_id":"s","source":"InternSVG/SAgoge","prompt":"y","completion":"a"}],
        }
        rows=[]
        for condition, items in examples.items():
            source_counts, content_digests=retrieved_content(items)
            rows.append({"scene_id":"task","condition":condition,"retrieved_ids":["p","s"],
                         "retrieved_source_counts":source_counts,
                         "retrieved_content_digests":content_digests})
        report=retrieval_audit(rows, ["E1","E2","F","G"])
        self.assertEqual(report["content_comparisons"]["E1_vs_E2"]["different_content_scene_ids"],1)
        self.assertEqual(report["content_comparisons"]["F_vs_G"]["different_content_scene_ids"],0)
        self.assertEqual(report["by_condition"]["F"]["retrieved_source_fractions"]["procedural"],.5)
        self.assertEqual(report["by_condition"]["F"]["retrieved_source_fractions"]["sagoge"],.5)
    def test_human_triage_source_has_all_129_original_svgs(self):
        rows=human_labeled_items()
        self.assertEqual(len(rows),129)
        self.assertEqual(len({row["scene_id"] for row in rows}),129)
        self.assertTrue(all(row["completion"] for row in rows))
    def test_human_agreement_includes_balanced_accuracy(self):
        rows=[{"human_label":"good","pass":True},{"human_label":"bad","pass":False},
              {"human_label":"bad","pass":True}]
        report=agreement(rows,"pass")
        self.assertEqual((report["tp"],report["tn"],report["fp"],report["fn"]),(1,1,1,0))
        self.assertEqual(report["balanced_accuracy"],.75)
    def test_tier3_cache_binds_prompt_and_completion_and_derives_tier1(self):
        row={"prompt":"old","completion":"svg"}
        self.assertNotEqual(resume_key(row),resume_key({**row,"prompt":"new"}))
        self.assertNotEqual(resume_key(row),resume_key({**row,"completion":"new svg"}))
        self.assertTrue(tier1_status({"verification_status":"behavior_verified_pass"}))
        self.assertTrue(tier1_status({"verification_status":"render_verified_pass"}))
        self.assertFalse(tier1_status({"verification_status":"failed"}))
        self.assertIsNone(tier1_status({}))
    def test_compound_v2_prompts_name_every_required_id_and_motion(self):
        for composition in COMPOSITIONS:
            for index in range(6):
                row=make_compound_case(composition,index)
                prompt=row["prompt"].split("\nBroken SVG:")[0]
                for element_id in row["check_spec"]["required_ids"]:
                    self.assertIn(f"#{element_id}",prompt,row["scene_id"])
                self.assertIn("500×360",prompt)
        self.assertIn("clockwise",make_compound_case("planetary",0)["prompt"])
        self.assertIn("counterclockwise",make_compound_case("planetary",0)["prompt"])
        self.assertIn("clockwise",make_compound_case("crane",0)["prompt"])
        self.assertIn("(250,75)",make_compound_case("crane",0)["prompt"])
    def test_compound_pools_fallback_and_restore_repair_prompt(self):
        seed=[{"scene_id":"sagoge_one","source":"InternSVG/SAgoge","prompt":"source intent",
               "completion":"<svg viewBox='0 0 100 100' width='100' height='100'><rect/></svg>"},
              {"scene_id":"proc_two","source":"procedural","prompt":"other intent","completion":"<svg/>"}]
        adapted=[{"scene_id":"sagoge_one","prompt":"rewritten intent","completion":seed[0]["completion"]}]
        e1=build_adapted_pool(seed,adapted)
        self.assertEqual([row["pool_origin"] for row in e1],["adapted_verified","original_fallback"])
        repaired=[{"scene_id":"sagoge_one","prompt":"rewritten repair prompt","completion":seed[0]["completion"],"pool_origin":"adapted_repaired"},
                  {**seed[1],"pool_origin":"original_fallback"}]
        pool_f=build_fixed_pool(seed,repaired)
        self.assertEqual(pool_f[0]["prompt"],"source intent")
        drifted=[{**pool_f[0],"completion":"<svg viewBox='0 0 20 20' width='100' height='100'><rect/></svg>"},pool_f[1]]
        pool_g=build_fidelity_pool(seed,drifted)
        self.assertEqual(pool_g[0]["pool_origin"],"original_fallback")
        self.assertEqual(pool_g[0]["completion"],seed[0]["completion"])
    def test_jsonl_roundtrip(self):
        with tempfile.TemporaryDirectory() as t:
            path=t+"/rows.jsonl"; data=[{"x":"é"},{"x":1}]
            write_rows(path,data);self.assertEqual(list(read_rows(path)),data)

    def test_seed_inspection_comet_uses_motion_duration(self):
        item={"passed":True,"scene_id":"scene","prompt":"move","svg":"<svg/>",
              "duration":3.5,"dom_motion_detected":True}
        markup=card_html(item,"accepted")
        self.assertIn('data-duration="3.5"',markup)
        self.assertIn('onload="setupTimeline(this)"',markup)
        self.assertIn('M2 2H98V98H2Z',markup)
        self.assertIn('onload="setupTimeline(this)"',card_html({**item,"dom_motion_detected":False},"rejected"))

    def test_seed_preview_preserves_original_smil_timing(self):
        svg='<svg><animate attributeName="x" dur="1s" repeatCount="2" repeatDur="3s" end="5s"/></svg>'
        item={"passed":True,"scene_id":"scene","prompt":"move","svg":svg,"duration":5}
        preview=unescape(card_html(item,"accepted"))
        self.assertIn(svg,preview)
        self.assertIn('repeatCount="2"',preview)
        self.assertIn('repeatDur="3s"',preview)
        self.assertIn('end="5s"',preview)
        self.assertIn('sandbox="allow-same-origin"',preview)
        self.assertNotIn('allow-scripts',preview)
        for control in ('class="timeline"','Play','Pause','Replay','scrubTimeline(this)'):
            self.assertIn(control,preview)

    def test_adaption_invent_id_export_gate_and_evaluation_poll(self):
        self.assertEqual(invent_dataset_id(SimpleNamespace(id="official",dataset_id="legacy")),"official")
        self.assertEqual(invent_dataset_id(SimpleNamespace(dataset_id="legacy")),"legacy")
        with self.assertRaisesRegex(RuntimeError,"no dataset ID"):
            invent_dataset_id(SimpleNamespace())
        for state in ("running","failed"):
            client=SimpleNamespace(datasets=SimpleNamespace(get=lambda _id,s=state:SimpleNamespace(status=s)))
            with self.assertRaisesRegex(RuntimeError,state):
                export_status(client,"dataset")
        client=SimpleNamespace(datasets=SimpleNamespace(get=lambda _id:SimpleNamespace(status="succeeded")))
        self.assertEqual(export_status(client,"dataset").status,"succeeded")
        evaluations=iter([SimpleNamespace(status="running"),SimpleNamespace(status="succeeded",score=1)])
        client=SimpleNamespace(datasets=SimpleNamespace(get_evaluation=lambda _id:next(evaluations)))
        with patch("adaption_pipeline.time.sleep"):
            self.assertEqual(wait_evaluation(client,"dataset").status,"succeeded")

    def test_evaluation_verifier_errors_are_not_api_errors(self):
        client=SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=SimpleNamespace(
            id="response",output_text="tricky",usage=None))))
        with patch("evaluate.verify_sample",side_effect=ValueError("invalid SVG")):
            result=request_and_verify(client,None,"model","prompt",100,None)
        self.assertNotIn("api_error",result)
        self.assertIn("verifier_error",result)
        self.assertFalse(result["passed"])

    def test_triage_controls_saves_and_filter_are_wired(self):
        for token in ('pauseAnimations()','setCurrentTime(','getAnimations()','Play','Pause','Replay',
                      'sceneLoop','timelineSlider','has_dependent_events','sagoge_accepted_chains',
                      'labelSaveQueue = labelSaveQueue.then','if (e.repeat) return;',
                      'sandbox="allow-same-origin"'):
            self.assertIn(token,HTML_PAGE)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"labels.json"
            with patch("triage_server.STATE_PATH",path), patch("triage_server.os.replace",wraps=__import__('os').replace) as replace:
                save_labels({"scene":{"label":"good"}})
                replace.assert_called_once()
            self.assertEqual(json.loads(path.read_text()),{"scene":{"label":"good"}})

    def test_seed_provenance_is_restored_and_agreement_is_preserved(self):
        backup={row['scene_id']:row for row in read_rows('data/seed_auto_130_backup.jsonl')}
        seed=list(read_rows('data/seed_original.jsonl'))
        self.assertEqual(len(seed),116)
        self.assertEqual(len({row['scene_id'] for row in seed}),116)
        for filename in ('seed_original.jsonl','seed_human_good_all.jsonl','seed_human_and_tier1.jsonl'):
            rows=list(read_rows(Path('data')/filename))
            self.assertFalse(any('/blob/cached/' in str(row.get('source_url','')) for row in rows))
            for row in rows:
                if row.get('scene_id') in backup and backup[row['scene_id']].get('source_revision'):
                    self.assertEqual(row['source_revision'],backup[row['scene_id']]['source_revision'])
                    self.assertEqual(row['source_url'],backup[row['scene_id']]['source_url'])
        self.assertEqual(Path('data/tier1_human_agreement.json').read_bytes(),
                         Path('data/tier1_human_agreement_provisional.json').read_bytes())

    def test_rescore_timingalt_markdown_and_sign_test(self):
        self.assertEqual(fmt_p(two_sided_sign_test(7, 4)), "0.549")
        self.assertEqual(fmt_p(two_sided_sign_test(4, 1)), "0.375")
        self.assertEqual(fmt_p(two_sided_sign_test(3, 3)), "1")
        rows = []
        for run in (1, 2, 3):
            for cond in ("A", "B", "E1", "E2", "F", "G"):
                passed = cond in ("E2", "F")
                rows.append({
                    "scene_id": "compound_crane_0",
                    "composition": "crane",
                    "task_type": "generate",
                    "condition": cond,
                    "run": run,
                    "usage": {"input_tokens": 100},
                    "default_passed": cond == "E2",
                    "timingalt_passed": passed,
                    "verdict_changed": cond == "F",
                    "default_verifier": {"behavior_failures": ["[translation] #payload reached 95%"]},
                })
        md = render_timingalt_markdown(rows, ["compound_crane_0"], [])
        self.assertIn("| F | 1 | 1 | 1 | 100% | 100 |", md)
        self.assertIn("| compound_crane_0 | F | 1 | FAIL | [translation] #payload reached 95% | PASS |", md)

if __name__=="__main__":
    unittest.main()
