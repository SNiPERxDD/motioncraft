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
                             infer_timeline_duration, svg_policy, unwrap_angles, image_stats, max_frame_diff)
from pilot_procedural import build_clean_scenes
from build_benchmark import make_case, FAMILIES
from prepare_seed import normalize
from audit_adaption import build_adapted_row, match_export
from adaption_pipeline import export_status, invent_dataset_id, wait_evaluation
from evaluate import make_pools, request_and_verify, retrieve
from inspect_seed import card_html
from triage_server import HTML_PAGE, save_labels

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
    def test_hidden_target(self):
        spec={"required_ids":["target"],"rules":[{"type":"translation","id":"target","dx":100,"dy":0}]}
        self.assertFalse(check_behavior_spec([translated(20),frame(target=snap(120,opacity=0,visible=False))],[0,1],spec)[0])
    def test_static_changed(self):
        ref=snap(30,30)
        spec={"required_ids":["anchor"],"static_ids":["anchor"],"static_refs":{"anchor":ref},"rules":[]}
        self.assertFalse(check_behavior_spec([frame(anchor=snap(30,30,fill="blue"))],[0],spec)[0])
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

if __name__=="__main__":
    unittest.main()
