"""A tailored resume keeps the main resume it was built from, so a later change to that is for new resumes only."""
import json
import unittest
from pathlib import Path

from jobinthebag import config, db, workflow
from jobinthebag.config import job_work_dir
from jobinthebag.errors import WorkflowError
from jobinthebag.resume import picked
from tests.resume_fixtures import FakeRunner, render_kw
from tests.test_tailoring_workflow import GOOD, NOW, SEND, TailorCase


class KeptTest(TailorCase):
    def setUp(self):
        super().setUp()
        self.track = self.home / "tracks" / "a.json"

    def edit(self, change):
        """A change to the main resume the way the app makes one: what was tailored keeps the old one first."""
        workflow.keep_all(self.home)
        self.by_hand(change)

    def by_hand(self, change):
        data = json.loads(self.track.read_text(encoding="utf-8"))
        change(data)
        self.track.write_text(json.dumps(data), encoding="utf-8")

    def text(self, key):
        workflow.check_job(self.home, key)
        return (job_work_dir(self.home, key) / "resume.txt").read_text(encoding="utf-8")

    def export(self, key):
        return workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=1)))

    @staticmethod
    def new_phone(data):
        data["basics"]["phone"] = "+44 20 7946 0999"
        data["work"][0]["startDate"] = "2011-01"

    def test_an_edit_does_not_reach_a_ready_resume(self):
        key = self.to_ready()
        before = self.text(key)
        self.edit(self.new_phone)
        self.assertEqual(self.text(key), before)
        self.assertNotIn("warning", self.export(key))
        self.assertEqual(self.text(key), before)

    def test_removing_a_job_does_not_stop_the_export(self):
        key = self.to_ready()
        before = self.text(key)
        self.edit(lambda d: d["work"].pop())
        self.assertNotIn("warning", self.export(key))
        self.assertEqual(self.text(key), before)

    def from_before(self, key):
        """The job as the version before this one left it."""
        conn = db.connect(config.db_path(self.home))
        self.addCleanup(conn.close)
        row = conn.execute("SELECT id, data FROM events WHERE key = ? AND kind = 'ready' ORDER BY id DESC", (key,)).fetchone()
        data = json.loads(row["data"])
        del data["base"]
        conn.execute("UPDATE events SET data = ? WHERE id = ?", (json.dumps(data), row["id"]))
        conn.commit()
        (job_work_dir(self.home, key) / picked.BASE).unlink()

    def test_a_job_from_before_this_is_kept_first(self):
        key = self.to_ready()
        before = self.text(key)
        self.from_before(key)
        self.edit(self.new_phone)
        self.assertEqual(self.text(key), before)
        self.assertNotIn("warning", self.export(key))

    def test_an_old_approval_still_warns_about_a_change_by_hand(self):
        key = self.to_ready()
        self.from_before(key)
        self.by_hand(self.new_phone)
        self.assertIn("a.json changed", self.export(key))

    def test_a_changed_copy_is_refused(self):
        key = self.to_ready()
        file = job_work_dir(self.home, key) / picked.BASE
        file.write_text(file.read_text(encoding="utf-8").replace("Sam Example", "Sam Sample"), encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "critic approved.*tailor"):
            self.export(key)

    def test_a_copy_that_cannot_be_read_is_named(self):
        key = self.to_ready()
        (job_work_dir(self.home, key) / picked.BASE).write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(Exception, "tailor this job again"):
            self.export(key)
        workflow.keep_all(self.home)   # and it stops no change to the resume

    def test_tailoring_again_uses_the_new_resume(self):
        key = self.to_ready()
        self.edit(self.new_phone)
        workflow.request_tailor(self.home, key, NOW)
        self.assertNotIn("7946 0999", self.text(key))
        self.submit(self.tailor_pass(), SEND)
        self.assertIn("7946 0999", self.text(key))

    def test_each_plan_keeps_the_resume_of_its_own_track(self):
        key = self.to_ready()
        (job_work_dir(self.home, key) / picked.BASE).unlink()
        workflow.keep_all(self.home)
        kept = picked.base_for(job_work_dir(self.home, key))
        self.assertEqual(kept["basics"]["name"], "Sam Example")

    def test_the_agent_reads_the_filled_resume(self):
        def change(d):
            d["work"][0]["bullets"] = ["ex-3"]
            d.setdefault("meta", {})["hidden"] = ["education"]
        self.by_hand(change)
        key = self.add_job()
        a = self.nxt()
        read = json.loads(Path(a["track_path"]).read_text(encoding="utf-8"))
        self.assertEqual(len(read["work"][0]["highlights"]), 1)
        self.assertTrue(read["work"][0]["highlights"][0].startswith("Led the move"))
        self.assertNotIn("education", read)
        self.submit(a, self.plan_result(a, GOOD))
        self.submit(self.nxt(), {"score": 78, "verdict": "fix", "fixes": ["Shorten it"], "gaps": []})
        self.assertEqual(json.loads(Path(self.nxt()["track_path"]).read_text(encoding="utf-8")), read)
        self.assertNotIn("EDUCATION", self.text(key))


if __name__ == "__main__":
    unittest.main()
