"""Fast, browser-independent tests of the extracted verifier and workflow."""
import io
import tempfile
import unittest
from PIL import Image
from copy import deepcopy
from collections import Counter
import xml.etree.ElementTree as ET
from common import digest, write_rows, read_rows
from verify_behavior import (check_behavior_spec, check_tier1_dom, extract_svg, infer_duration,
                             svg_policy, unwrap_angles, image_stats, max_frame_diff)
from pilot_procedural import build_clean_scenes
from build_benchmark import make_case, FAMILIES
from prepare_seed import normalize
from audit_adaption import match_export
from evaluate import make_pools, retrieve
from inspect_seed import card_html, loop_svg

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
        self.assertIn('data-motion="true"',markup)
        self.assertIn('onload="startComet(this)"',markup)
        self.assertIn('M2 2H98V98H2Z',markup)
        self.assertIn('data-motion="false"',card_html({**item,"dom_motion_detected":False},"rejected"))

    def test_seed_inspection_loops_smil_and_css_animations(self):
        svg='<svg xmlns="http://www.w3.org/2000/svg"><style>.x{animation: spin 1s}</style><rect class="x"><animate attributeName="x" from="0" to="10" dur="1s" repeatCount="2" repeatDur="3s" end="5s"/></rect></svg>'
        root=ET.fromstring(loop_svg(svg))
        animate=next(element for element in root.iter() if element.tag.endswith("animate"))
        styles=[element.text or "" for element in root.iter() if element.tag.endswith("style")]
        self.assertEqual(animate.attrib["repeatCount"],"indefinite")
        self.assertNotIn("repeatDur",animate.attrib)
        self.assertNotIn("end",animate.attrib)
        self.assertTrue(any("animation-iteration-count: infinite" in style for style in styles))

if __name__=="__main__":
    unittest.main()
