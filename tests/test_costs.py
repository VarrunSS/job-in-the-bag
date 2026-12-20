import tomllib
import unittest
from datetime import timedelta
from pathlib import Path

from jobinthebag import config, db, workflow
from jobinthebag.config import db_path
from jobinthebag.errors import ProfileError
from tests.test_tailoring_workflow import GOOD, NOW, SEND, TailorCase

ROOT = Path(__file__).resolve().parent.parent
LINE = "Estimated model cost this run: ${} (estimates from [costs]; tune them in profile.toml)"


class CostConfig(unittest.TestCase):
    def test_defaults(self):
        c = config.parse_profile({}).costs
        self.assertEqual((c.judge_titles, c.score, c.tailor, c.critique, c.fix, c.recheck, c.max_per_run),
                         (0.01, 0.05, 0.60, 0.15, 0.30, 0.15, 0.0))
        self.assertEqual(config.parse_profile({}).stats.min_sample, 15)

    def test_example_file_matches_defaults(self):
        example = tomllib.loads((ROOT / "src" / "jobinthebag" / "data" / "profile.example.toml").read_text(encoding="utf-8"))
        p = config.parse_profile(example)
        self.assertEqual(p.costs, config.Costs())
        self.assertEqual(p.stats, config.Stats())
        self.assertEqual(p.warnings, [])

    def test_values_and_errors(self):
        p = config.parse_profile({"costs": {"tailor": 1, "max_per_run": 2.5}, "stats": {"min_sample": 5}})
        self.assertEqual((p.costs.tailor, p.costs.max_per_run, p.stats.min_sample), (1.0, 2.5, 5))
        for bad in ({"costs": {"score": -1}}, {"costs": {"fix": "free"}}, {"stats": {"min_sample": 0}}):
            with self.assertRaises(ProfileError):
                config.parse_profile(bad)


class CostReport(TailorCase):
    def test_report_ends_with_the_estimate(self):
        self.to_ready()
        r = self.nxt()
        self.assertEqual(r["action"], "report")
        self.assertTrue(r["text"].rstrip().endswith(LINE.format("0.75")), r["text"][-200:])
        self.assertNotIn("Budget reached", r["text"])

    def test_empty_run_costs_nothing(self):
        self.assertTrue(self.nxt()["text"].endswith(LINE.format("0.00")))

    def test_every_action_kind_is_counted_and_skipped_ones_are_not(self):
        self.add_job()
        a = self.nxt()
        self.submit(a, self.plan_result(a, GOOD))
        c = self.nxt()
        self.submit(c, {"score": 70, "verdict": "fix", "fixes": ["x"], "gaps": []})
        f = self.nxt()
        self.assertEqual(f["action"], "fix")
        self.submit(f, self.plan_result(f, GOOD))
        rc = self.nxt()
        self.assertEqual(rc["action"], "recheck")
        self.submit(rc, SEND)
        r = self.nxt()
        self.assertTrue(r["text"].endswith(LINE.format("1.20")))     # 0.60 + 0.15 + 0.30 + 0.15

    def test_skipped_actions_are_not_counted(self):
        self.add_job()
        t = self.nxt()
        self.assertEqual(t["action"], "tailor")
        workflow.skip(self.home, t["id"], now=NOW)
        self.assertTrue(self.nxt()["text"].endswith(LINE.format("0.00")))

    def test_tuned_costs_are_used(self):
        self.extra = ""
        self.home.joinpath("profile.toml").write_text(
            self.home.joinpath("profile.toml").read_text(encoding="utf-8")
            + "\n[costs]\ntailor = 1.00\ncritique = 0.25\n", encoding="utf-8")
        self.to_ready()
        self.assertTrue(self.nxt()["text"].endswith(LINE.format("1.25")))


class BudgetStop(TailorCase):
    def limit(self, amount):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8") + f"\n[costs]\nmax_per_run = {amount}\n", encoding="utf-8")

    def test_tailoring_stops_and_jobs_carry_over(self):
        self.limit(0.7)
        first, second, third = self.add_job(95), self.add_job(90), self.add_job(85)
        a = self.nxt()
        self.assertEqual((a["action"], a["key"]), ("tailor", first))
        self.submit(a, self.plan_result(a, GOOD))
        c = self.nxt()
        self.assertEqual(c["action"], "critique")            # a started job may finish
        self.submit(c, SEND)
        r = self.nxt()
        self.assertEqual(r["action"], "report")              # 0.75 spent: the next tailor would pass 0.7
        self.assertIn("Budget reached: 2 jobs left for the next run", r["text"])
        self.assertLess(r["text"].index("Budget reached"), r["text"].index("Estimated model cost"))
        self.assertTrue(r["text"].endswith(LINE.format("0.75")))
        for k in (second, third):
            self.assertEqual(self.job(k)["status"], "shortlisted")      # unchanged
        self.submit(r, {})
        later = workflow.next_action(self.home, sources=[], now=NOW + timedelta(hours=3))
        self.assertEqual((later["action"], later["key"]), ("tailor", second))   # the next run picks it up
        self.assertEqual(later["run_id"], 2)

    def test_the_cap_is_inclusive(self):
        self.limit(0.6)
        self.add_job()
        self.assertEqual(self.nxt()["action"], "tailor")

    def test_manual_tailor_requests_wait_too(self):
        self.limit(0.5)
        key = self.add_job(score=40, status="skipped")
        workflow.request_tailor(self.home, key, now=NOW)
        r = self.nxt()
        self.assertEqual(r["action"], "report")
        self.assertIn("Budget reached: 1 jobs left", r["text"])
        self.assertIn("tailor-requested", self.job(key)["flags"])

    def test_scoring_is_trimmed_to_what_fits(self):
        self.limit(0.10)
        keys = []
        for i in range(3):
            url = f"https://example.com/jobs/s{i}"
            workflow.add_manual(self.home, url=url, company=f"Co{i}", role="Engineer", jd_text=self.jd, now=NOW)
            keys.append(workflow.manual_key(url))
        a = self.nxt()
        self.assertEqual(a["action"], "score")
        self.assertEqual(len(a["jobs"]), 2)
        self.submit(a, [{"key": j["key"], "score": 50, "band": "weak", "track": "A", "reason": "r", "flags": []}
                        for j in a["jobs"]])
        r = self.nxt()
        self.assertEqual(r["action"], "report")
        self.assertIn("Budget reached: 1 jobs left for the next run", r["text"])
        left = [k for k in keys if k not in {j["key"] for j in a["jobs"]}]
        self.assertEqual(self.job(left[0])["status"], "fetched")
        self.assertTrue(r["text"].endswith(LINE.format("0.10")))

    def test_judging_waits(self):
        self.limit(0.005)
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:j", source="manual", company="Testco", role="QA Engineer"), NOW)
        db.set_status(conn, "mn:j", "judge", "title has qa", None, NOW)
        conn.commit()
        conn.close()
        r = self.nxt()
        self.assertEqual(r["action"], "report")
        self.assertIn("Budget reached: 1 jobs left", r["text"])
        self.assertEqual(self.job("mn:j")["status"], "judge")

    def test_no_limit_means_no_stop(self):
        for _ in range(3):
            self.add_job()
        kinds = []
        for _ in range(3):
            a = self.nxt()
            kinds.append(a["action"])
            workflow.skip(self.home, a["id"], now=NOW)
        self.assertEqual(kinds, ["tailor"] * 3)
        self.assertNotIn("Budget reached", self.nxt()["text"])


if __name__ == "__main__":
    unittest.main()
