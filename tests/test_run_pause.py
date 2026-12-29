"""Pausing a run: the open step is put back, nothing is lost, and the run goes on where it was."""
import json
import unittest
from collections import Counter
from datetime import timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import costs, db, fileedit, outcomes, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import WorkflowError
from tests.test_jd_chain_workflow import jobs
from tests.test_tailoring_workflow import FIXED, GOOD, NOW, SEND, TailorCase
from tests.test_workflow import PROFILE, FakeEmail, WorkflowCase, raw

SOON = NOW + timedelta(minutes=5)
FIX = {"score": 55, "verdict": "fix", "fixes": ["Lead with Azure Functions"]}


class Looks:
    def rows(self, sql, *args):
        conn = db.connect(db_path(self.home))
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def counts(self):
        return json.loads(self.rows("SELECT counts FROM runs ORDER BY id DESC LIMIT 1")[0]["counts"])

    def statuses(self):
        return Counter(r["status"] for r in self.rows("SELECT status FROM jobs"))

    def pause(self):
        return workflow.pause(self.home, now=SOON)


class PauseCollecting(Looks, WorkflowCase):
    profile_text = PROFILE.replace('mode = "dir"', 'mode = "agent"') + '\n[jd]\nchain = ["boards", "browser"]\n'

    def again(self, kind, sources, answers=()):
        """Drive to a step of `kind`, pause, and check that the same step comes back."""
        go = lambda: workflow.next_action(self.home, sources=sources, now=NOW, resolvers=[])  # noqa: E731
        a = go()
        for result in answers:
            self.submit(a, result)
            a = go()
        self.assertEqual(a["action"], kind)
        before = self.statuses()
        self.assertEqual(self.pause(), "")
        self.assertEqual(self.statuses(), before)
        self.assertNotIn("skipped", self.statuses())
        self.assertTrue(self.counts()["_paused"])
        with self.assertRaisesRegex(WorkflowError, "already submitted"):
            self.submit(a, {"saved": 0})
        b = go()
        self.assertEqual((b["action"], b["run_id"]), (kind, a["run_id"]))
        self.assertNotEqual(b["id"], a["id"])
        self.assertFalse(self.counts()["_paused"])
        return a, b

    def test_mail(self):
        self.again("save_emails", [])

    def test_titles(self):
        self.again("judge_titles", [FakeEmail([raw("li:2", "QA Engineer", "Qualityco")])], [{"saved": 1}])

    def test_pages(self):
        a, b = self.again("fetch_pages", [FakeEmail(jobs(2))], [{"saved": 2}])
        self.assertEqual([j["key"] for j in a["jobs"]], [j["key"] for j in b["jobs"]])
        self.assertEqual(self.counts()["_jd_chain"].count("browser"), 1)

    def test_scores(self):
        src = FakeEmail([raw("li:1", "Senior Python Engineer", "Examplecorp")], jds={"li:1": "Python job."})
        self.again("score", [src], [{"saved": 1}])

    def test_the_report(self):
        self.again("report", [], [{"saved": 0}])

    def test_nothing_to_pause(self):
        self.assertEqual(self.pause(), "")
        self.assertEqual(self.rows("SELECT * FROM runs"), [])


class PauseTailoring(Looks, TailorCase):
    def limit(self, n):
        path = self.home / "profile.toml"
        text = path.read_text(encoding="utf-8")
        self.assertIn("tailor_per_run = 3", text)
        path.write_text(text.replace("tailor_per_run = 3", f"tailor_per_run = {n}"), encoding="utf-8")

    def reach(self, kind):
        a = self.nxt() if kind == "tailor" else self.tailor_pass()
        if kind in ("fix", "recheck"):
            self.submit(a, FIX)
            a = self.nxt()
        if kind == "recheck":
            self.submit(a, self.plan_result(a, FIXED))
            a = self.nxt()
        self.assertEqual(a["action"], kind)
        return a

    def test_each_resume_step_starts_the_resume_again(self):
        for kind in ("tailor", "critique", "fix", "recheck"):
            with self.subTest(kind=kind):
                key = self.add_job()
                a = self.reach(kind)
                started = self.counts()["tailor_started"]
                self.assertEqual(self.pause(), key)
                self.assertEqual(self.job(key)["status"], "shortlisted")
                self.assertEqual(self.counts()["tailor_started"], started - 1)
                self.assertEqual(self.counts().get("tailored", 0), 0)
                b = self.nxt()
                self.assertEqual((b["action"], b["key"], b["run_id"], b["attempt"]), ("tailor", key, a["run_id"], 1))
                self.pause()
                self.set_status(key, "skipped")

    def test_the_cap_is_given_back_once(self):
        self.limit(1)
        first, second = self.add_job(score=90), self.add_job(score=80)
        self.reach("critique")
        self.pause()
        c = self.tailor_pass()
        self.assertEqual(c["key"], first)
        self.submit(c, SEND)
        self.assertEqual(self.nxt()["action"], "report")
        self.assertEqual(self.job(second)["status"], "shortlisted")

    def test_a_request_is_queued_again(self):
        self.limit(1)
        key = self.add_job(score=40, status="skipped")
        workflow.request_tailor(self.home, key, now=NOW)
        self.nxt()
        self.assertEqual(self.pause(), key)
        self.assertEqual(self.job(key)["status"], "skipped")
        self.assertEqual(self.counts().get("_tailor_started", 0), 0)
        self.assertEqual(self.nxt()["key"], key)

    def test_a_late_result_is_refused(self):
        self.add_job()
        a = self.nxt()
        self.pause()
        with self.assertRaisesRegex(WorkflowError, "already submitted"):
            self.submit(a, self.plan_result(a, FIXED))

    def test_editing_works_while_paused(self):
        self.add_job()
        self.nxt()
        profile = load_profile(self.home)
        with self.assertRaisesRegex(Exception, "scoring or tailoring now"):
            fileedit.check_no_open_step(self.home, profile, NOW)
        self.pause()
        fileedit.check_no_open_step(self.home, profile, NOW)

    def test_a_released_step_still_counts_as_paid(self):
        self.add_job()
        self.nxt()

        def paid():
            conn = db.connect(db_path(self.home))
            try:
                return costs.run_estimate(conn, 1, load_profile(self.home))
            finally:
                conn.close()
        before = paid()
        self.assertGreater(before, 0)
        self.pause()
        self.assertEqual(paid(), before)

    def test_a_job_marked_during_the_step_keeps_the_users_choice(self):
        key = self.add_job()
        self.nxt()
        outcomes.mark(self.home, key, "applied", now=NOW)
        self.assertEqual(self.pause(), "")
        self.assertEqual(self.job(key)["status"], "applied")

    def test_a_result_on_its_way_when_the_run_stops_is_refused(self):
        self.add_job()
        a = self.nxt()
        inside = workflow._HANDLERS["tailor"]

        def slow(**kw):
            workflow.pause(self.home, SOON)
            return inside(**kw)
        with mock.patch.dict(workflow._HANDLERS, tailor=slow), self.assertRaisesRegex(WorkflowError, "stopped"):
            self.submit(a, self.plan_result(a, GOOD))
        self.assertEqual(self.statuses(), {"shortlisted": 1})
        self.assertTrue(self.counts()[workflow._PAUSED])

    def test_a_next_on_its_way_when_the_run_stops_gives_no_step(self):
        self.add_job()

        class Slow(FakeEmail):
            def collect(me, since):
                workflow.pause(self.home, SOON)
                return []
        with self.assertRaisesRegex(WorkflowError, "stopped"):
            workflow.next_action(self.home, sources=[Slow([])], now=NOW)
        self.assertEqual(self.rows("SELECT id FROM actions"), [])
        self.assertEqual(self.statuses(), {"shortlisted": 1})
        self.assertEqual(self.nxt()["action"], "tailor")

    def test_the_driver_is_the_last_one_that_asked(self):
        self.add_job()
        workflow.next_action(self.home, sources=[], now=NOW, driver="app")
        self.assertEqual(self.counts()["_driver"], "app")
        self.pause()
        self.nxt()
        self.assertEqual(self.counts()["_driver"], "chat")
        self.assertTrue(Path(self.home).is_dir())


if __name__ == "__main__":
    unittest.main()
