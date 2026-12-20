import copy
import json
import tempfile
import unittest
from pathlib import Path

from jobinthebag.errors import ResumeError
from jobinthebag.resume import build
from tests.resume_fixtures import load_example, mutated


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, self.bad = load_example()

    def test_build_uses_plan_for_generated_fields(self):
        r = build.build_resume(self.track, self.plan, self.bullets, "A")
        self.assertEqual(r["basics"]["label"], self.plan["headline"])
        self.assertEqual(r["basics"]["summary"], self.plan["summary"])
        self.assertEqual([s["name"] for s in r["skills"]], list(self.plan["skills"]))
        ex = r["work"][0]
        self.assertEqual(len(ex["highlights"]), 5)
        self.assertIn("12s to 4s", ex["highlights"][2])           # the reworded bullet
        self.assertIn("nightly batch", ex["highlights"][0])         # a bank bullet, untouched

    def test_fixed_fields_are_copied_from_the_track(self):
        r = build.build_resume(self.track, self.plan, self.bullets)
        self.assertEqual(build.fixed_parts(r), build.fixed_parts(self.track))
        self.assertEqual([w["name"] for w in r["work"]], ["Examplecorp", "Testco", "Samplesoft"])

    def test_plan_cannot_change_fixed_fields(self):
        plan = copy.deepcopy(self.plan)
        plan.update(basics={"name": "Someone Else"}, work=[{"name": "Fakeco"}], education=[], projects=[],
                    dates={"Examplecorp": "1999"})
        r = build.build_resume(self.track, plan, self.bullets)
        self.assertEqual(r["basics"]["name"], "Sam Example")
        self.assertEqual(r["basics"]["email"], "sam@example.com")
        self.assertEqual(build.fixed_parts(r), build.fixed_parts(self.track))

    def test_role_order_comes_from_the_track(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"] = dict(reversed(list(plan["roles"].items())))
        r = build.build_resume(self.track, plan, self.bullets)
        self.assertEqual([w["name"] for w in r["work"]], ["Examplecorp", "Testco", "Samplesoft"])

    def test_unplanned_role_keeps_its_track_highlights(self):
        plan = copy.deepcopy(self.plan)
        del plan["roles"]["Samplesoft"]
        r = build.build_resume(self.track, plan, self.bullets)
        self.assertEqual(r["work"][2]["highlights"], self.track["work"][2]["highlights"])

    def test_build_does_not_modify_its_inputs(self):
        before = copy.deepcopy(self.track)
        build.build_resume(self.track, self.plan, self.bullets)
        self.assertEqual(self.track, before)

    def test_unknown_bullet_id_fails(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"]["Testco"].append({"id": "te-99"})
        with self.assertRaises(ResumeError) as cm:
            build.build_resume(self.track, plan, self.bullets)
        self.assertIn("te-99", str(cm.exception))
        self.assertIn("not in bullets.toml", str(cm.exception))

    def test_unknown_role_fails(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"]["Fakeco"] = [{"id": "ss-2"}]
        with self.assertRaises(ResumeError) as cm:
            build.build_resume(self.track, plan, self.bullets)
        self.assertIn("Fakeco", str(cm.exception))

    def test_wrong_track_fails(self):
        with self.assertRaises(ResumeError) as cm:
            build.build_resume(self.track, self.plan, self.bullets, "B")
        self.assertIn("track", str(cm.exception))

    def test_plan_shape_problems(self):
        cases = {
            "headline": mutated(self.plan, headline=""),
            "skills": mutated(self.plan, skills={"Backend": []}),
            "roles": mutated(self.plan, roles=[]),
            "id": mutated(self.plan, roles={"Testco": [{"text": "x"}]}),
            "twice": mutated(self.plan, roles={"Testco": [{"id": "te-1"}, {"id": "te-1"}]}),
            "unknown keys": mutated(self.plan, roles={"Testco": [{"id": "te-1", "bullet": "x"}]}),
            "home": mutated(self.plan, keywords=[{"phrase": "x", "home": "nowhere"}]),
        }
        for part, plan in cases.items():
            problems = build.plan_problems(plan)
            self.assertTrue(any(part in p for p in problems), (part, problems))
        self.assertEqual(build.plan_problems([]), ["the plan must be a JSON object"])

    def test_load_plan_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "plan.json"
            p.write_text(json.dumps({"track": "A"}), encoding="utf-8")
            with self.assertRaises(ResumeError) as cm:
                build.load_plan(p)
            self.assertIn("plan is invalid", str(cm.exception))
            with self.assertRaises(ResumeError):
                build.load_plan(Path(d) / "missing.json")


if __name__ == "__main__":
    unittest.main()
