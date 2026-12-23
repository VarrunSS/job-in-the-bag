"""A tailored resume keeps the bullets it was built from, so a later change to the bank is for new resumes only."""
import json
import unittest

from jobinthebag import bulletedit, config, db, workflow
from jobinthebag.config import job_work_dir
from jobinthebag.errors import WorkflowError
from jobinthebag.resume import picked
from tests.resume_fixtures import FakeRunner, mutated, render_kw
from tests.test_tailoring_workflow import GOOD, NOW, SEND, TailorCase


class PickedTest(TailorCase):
    def plan_ids(self, key):
        plan = json.loads((job_work_dir(self.home, key) / "plan.json").read_text(encoding="utf-8"))
        return [e["id"] for entries in plan["roles"].values() for e in entries if "text" not in e]

    def resume(self, key):
        workflow.check_job(self.home, key)
        return (job_work_dir(self.home, key) / "resume.txt").read_text(encoding="utf-8")

    def change(self, changes):
        return bulletedit.save(self.home, bulletedit.current(self.home)["base"], changes, NOW)

    def reword(self, bullet_id):
        b = next(b for b in bulletedit.current(self.home)["bullets"] if b["id"] == bullet_id)
        self.change({"edit": {**{k: b[k] for k in ("id", "skills", "tags", "tracks")}, "text": b["text"][:-1] + " in the team."}})

    def export(self, key):
        return workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=1)))

    def test_a_tailored_resume_is_not_changed_by_the_bank(self):
        key = self.to_ready()
        before, ids = self.resume(key), self.plan_ids(key)
        self.reword(ids[0])
        self.change({"delete": ids[1]})
        self.assertEqual(self.resume(key), before)
        self.assertNotIn("bullets.toml", self.export(key))
        self.assertEqual(self.job(key)["status"], "exported")

    def test_a_resume_from_before_this_keeps_its_bullets_too(self):
        key = self.to_ready()
        before, ids = self.resume(key), self.plan_ids(key)
        (job_work_dir(self.home, key) / picked.NAME).unlink()
        self.change({"delete": ids[0]})
        self.assertEqual(self.resume(key), before)

    def test_tailoring_again_uses_the_bank_as_it_is_now(self):
        key = self.to_ready()
        first = self.plan_ids(key)[0]
        self.reword(first)
        self.assertNotIn("in the team.", self.resume(key))
        workflow.request_tailor(self.home, key, NOW)
        self.submit(self.tailor_pass(), SEND)
        self.assertIn("in the team.", self.resume(key))

    def test_kept_bullets_cannot_be_changed_by_hand(self):
        key = self.to_ready()
        file = job_work_dir(self.home, key) / picked.NAME
        file.write_text(file.read_text(encoding="utf-8").replace("by ", "BY ", 1), encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, "critic approved"):
            self.export(key)

    def test_skipping_a_new_tailoring_leaves_the_old_resume(self):
        key = self.to_ready()
        before = self.resume(key)
        self.reword(self.plan_ids(key)[0])
        workflow.request_tailor(self.home, key, NOW)
        workflow.skip(self.home, self.nxt()["id"], now=NOW)
        self.assertEqual(self.resume(key), before)

    def test_a_plan_that_was_never_submitted_reads_the_bank(self):
        key = self.to_ready()
        first = self.plan_ids(key)[0]
        self.reword(first)
        workflow.request_tailor(self.home, key, NOW)
        a = self.nxt()
        self.plan_result(a, mutated(GOOD, headline=GOOD["headline"] + " "))   # written, never submitted
        workflow.skip(self.home, a["id"], now=NOW)
        self.assertIn("in the team.", self.resume(key))
        self.reword(first)   # and the copy kept before this change is of the new plan
        self.assertEqual(self.resume(key).count("in the team in the team"), 0)

    def old_approval(self, key):
        """The job as an older version left it: its approval names the whole bank, and no bullets are kept."""
        conn = db.connect(config.db_path(self.home))
        self.addCleanup(conn.close)
        row = conn.execute("SELECT id, data FROM events WHERE key = ? AND kind = 'ready' ORDER BY id DESC", (key,)).fetchone()
        data = json.loads(row["data"])
        del data["picked"]
        data["bullets"] = workflow._sha(config.bullets_path(self.home))
        conn.execute("UPDATE events SET data = ? WHERE id = ?", (json.dumps(data), row["id"]))
        conn.commit()
        (job_work_dir(self.home, key) / picked.NAME).unlink()

    def test_an_old_approval_warns_only_about_changes_it_could_not_keep(self):
        key = self.to_ready()
        self.old_approval(key)
        self.reword(self.plan_ids(key)[0])
        self.assertNotIn("warning", self.export(key))

        key = self.to_ready()
        self.old_approval(key)
        with open(config.bullets_path(self.home), "a", encoding="utf-8") as f:
            f.write("\n# changed by hand\n")
        self.assertIn("bullets.toml changed", self.export(key))

    def test_a_new_plan_tells_an_achievement_once(self):
        bank = {b["id"]: b for b in bulletedit.current(self.home)["bullets"]}
        first = next(e for e in GOOD["roles"]["Testco"])["id"]
        b = bank[first]
        self.change({"add": {**{k: b[k] for k in ("role", "skills", "tags", "tracks")}, "text": b["text"][:-1] + " in the team."}})
        other = next(x["id"] for x in bulletedit.current(self.home)["bullets"] if x["id"] not in bank)
        self.add_job()
        a = self.nxt()
        plan = mutated(GOOD, roles={**GOOD["roles"], "Testco": [*GOOD["roles"]["Testco"], {"id": other}]})
        with self.assertRaisesRegex(WorkflowError, "two wordings of one achievement"):
            self.submit(a, self.plan_result(a, plan))


if __name__ == "__main__":
    unittest.main()
