"""What the user decides (applied, removed) wins over a step that was already open for the job."""
import unittest
from datetime import timedelta
from unittest import mock

from jobinthebag import db, outcomes, workflow
from jobinthebag.config import db_path, job_work_dir
from tests.test_tailoring_workflow import BAD, FIXED, GOOD, NOW, SEND, TailorCase


class UserDecisionCase(TailorCase):
    def applied(self, key):
        outcomes.mark(self.home, key, "applied", now=NOW)

    def action_row(self, action):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_action(conn, action["id"])
        finally:
            conn.close()

    def critique_then_fix(self):
        c = self.tailor_pass()
        self.submit(c, {"score": 60, "verdict": "fix", "fixes": ["Say more about Azure"], "gaps": []})
        return self.nxt()


class AppliedTests(UserDecisionCase):
    def test_a_tailor_result_does_not_undo_applied(self):
        key = self.add_job()
        a = self.nxt()
        self.applied(key)
        msg = self.submit(a, self.plan_result(a, GOOD))
        self.assertIn(f"{key}: you marked it applied", msg)
        self.assertEqual(self.job(key)["status"], "applied")
        self.assertEqual(self.nxt()["action"], "report")

    def test_a_failing_plan_is_not_sent_back_for_an_applied_job(self):
        key = self.add_job()
        a = self.nxt()
        self.applied(key)
        self.assertIn("you marked it applied", self.submit(a, self.plan_result(a, BAD)))
        self.assertEqual(self.job(key)["status"], "applied")

    def test_a_critique_does_not_make_an_applied_job_ready(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.applied(key)
        self.submit(c, SEND)
        self.assertEqual(self.job(key)["status"], "applied")

    def test_a_fix_does_not_undo_applied(self):
        key = self.add_job()
        f = self.critique_then_fix()
        self.assertEqual(f["action"], "fix")
        self.applied(key)
        self.submit(f, self.plan_result(f, FIXED))
        self.assertEqual(self.job(key)["status"], "applied")

    def test_skipping_the_step_does_not_undo_applied(self):
        key = self.add_job()
        a = self.nxt()
        self.applied(key)
        workflow.skip(self.home, a["id"], now=NOW)
        self.assertEqual(self.job(key)["status"], "applied")
        self.assertFalse((job_work_dir(self.home, key) / "issues.json").exists())

    def test_next_moves_on_to_the_other_job(self):
        first, second = self.add_job(95), self.add_job(90)
        a = self.nxt()
        self.assertEqual(a["key"], first)
        self.applied(first)
        self.assertEqual(self.nxt()["key"], second)
        self.assertIsNotNone(self.action_row(a)["submitted_at"])

    def test_a_result_that_arrives_after_next_moved_on_is_set_aside(self):
        key = self.add_job()
        a = self.nxt()
        self.applied(key)
        self.nxt()
        self.assertIn("you marked it applied", self.submit(a, self.plan_result(a, GOOD)))
        self.assertEqual(self.job(key)["status"], "applied")

    def test_marking_it_applied_during_an_export_wins(self):
        key = self.to_ready()
        real = workflow._render_resume

        def render_while_the_user_marks(*args, **kw):
            self.applied(key)
            return real(*args, **kw)

        with mock.patch("jobinthebag.workflow._render_resume", render_while_the_user_marks):
            workflow.export_job(self.home, key, now=NOW)
        self.assertEqual(self.job(key)["status"], "applied")


class RemovedTests(UserDecisionCase):
    def test_next_drops_the_open_step_of_a_removed_job(self):
        first, second = self.add_job(95), self.add_job(90)
        self.assertEqual(self.nxt()["key"], first)
        workflow.remove(self.home, first, now=NOW)
        self.assertEqual(self.nxt()["key"], second)
        self.assertEqual(self.job(first)["status"], "shortlisted")      # where it was before the step began

    def test_a_result_for_a_removed_job_is_not_used(self):
        key = self.add_job()
        c = self.tailor_pass()
        workflow.remove(self.home, key, now=NOW)
        self.assertIn(f"{key}: you removed it", self.submit(c, SEND))
        self.assertEqual(self.job(key)["status"], "shortlisted")
        self.assertEqual(self.nxt()["action"], "report")

    def test_it_can_be_tailored_again_once_it_is_back(self):
        key = self.add_job()
        self.nxt()
        workflow.remove(self.home, key, now=NOW)
        self.nxt()
        workflow.unremove(self.home, key, now=NOW)
        self.assertIn("queued", workflow.request_tailor(self.home, key, now=NOW))

    def test_a_removal_undone_at_once_changes_nothing(self):
        key = self.add_job()
        a = self.nxt()
        workflow.remove(self.home, key, now=NOW)
        workflow.unremove(self.home, key, now=NOW)
        self.assertEqual(self.nxt(), a)
        self.assertEqual(self.job(key)["status"], "tailoring")

    def test_a_stopped_step_still_counts_in_the_cost_estimate(self):
        from jobinthebag import costs
        from jobinthebag.config import load_profile
        key = self.add_job()
        a = self.nxt()
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        before = costs.run_estimate(conn, a["run_id"], load_profile(self.home))
        workflow.remove(self.home, key, now=NOW)
        self.nxt()
        self.assertEqual(costs.run_estimate(conn, a["run_id"], load_profile(self.home)), before)

    def test_a_batch_leaves_a_removed_job_as_it_was(self):
        gone, kept = self.add_job(None, "fetched"), self.add_job(None, "fetched")
        s = self.nxt()
        self.assertEqual(s["action"], "score")
        workflow.remove(self.home, gone, now=NOW)
        self.submit(s, [{"key": k, "score": 90, "band": "strong", "track": "A", "reason": "fits", "flags": []}
                        for k in (gone, kept)])
        self.assertEqual(self.job(gone)["status"], "fetched")
        self.assertIsNone(self.job(gone)["score"])
        self.assertEqual(self.job(kept)["status"], "shortlisted")

    def test_the_report_does_not_shortlist_a_removed_job(self):
        gone, kept = self.add_job(None, "fetched"), self.add_job(None, "fetched")
        s = self.nxt()
        self.submit(s, [{"key": k, "score": 65, "band": "fair", "track": "A", "reason": f"reason for {k}", "flags": []}
                        for k in (gone, kept)])
        workflow.remove(self.home, gone, now=NOW)
        report = self.nxt()["text"]
        self.assertIn(f"reason for {kept}", report)
        self.assertNotIn(f"reason for {gone}", report)

    def test_the_email_sync_leaves_removed_jobs_out(self):
        gone, kept = self.add_job(status="exported"), self.add_job(status="exported")
        self.applied(gone)
        self.applied(kept)
        workflow.remove(self.home, gone, now=NOW)
        self.assertEqual([j["key"] for j in outcomes.sync_plan(self.home)["jobs"]], [kept])


class TakenBackTests(UserDecisionCase):
    """A mark on a job a run was working on, taken back before or after the run moved on."""

    def unmark(self, key):
        return outcomes.unmark(self.home, [key], NOW)

    def test_after_the_run_moved_on_the_job_goes_back_to_before_the_tailoring(self):
        key = self.add_job()
        self.nxt()
        self.applied(key)
        self.nxt()
        self.assertEqual(self.unmark(key), [f"{key}: back to shortlisted"])
        self.assertIn(key, workflow.request_tailor(self.home, key, NOW))

    def test_a_critique_that_was_set_aside_too(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.applied(key)
        self.submit(c, SEND)
        self.unmark(key)
        self.assertEqual(self.job(key)["status"], "shortlisted")

    def test_a_tailoring_the_user_asked_for_is_asked_for_again(self):
        key = self.add_job(40)
        workflow.request_tailor(self.home, key, NOW)
        self.nxt()
        self.applied(key)
        self.nxt()
        self.unmark(key)
        self.assertIn("tailor-requested", self.job(key)["flags"])
        self.submit(self.nxt(), {})   # the report of the run it was marked in
        self.assertEqual(self.nxt()["key"], key)

    def test_while_the_step_is_open_the_job_goes_back_to_it(self):
        key = self.add_job()
        a = self.nxt()
        self.applied(key)
        self.assertEqual(self.unmark(key), [f"{key}: back to tailoring"])
        self.submit(a, self.plan_result(a, GOOD))
        self.assertEqual(self.job(key)["status"], "tailored")

    def test_a_stale_run_or_a_remove_after_it_does_not_leave_the_job_applied(self):
        stale, removed = self.add_job(95), self.add_job(90)
        self.nxt()
        self.applied(stale)
        self.unmark(stale)
        workflow.next_action(self.home, sources=[], now=NOW + timedelta(days=3))
        self.assertNotEqual(self.job(stale)["status"], "applied")
        for key in (stale, removed):
            if self.job(key)["status"] == "tailoring":
                self.applied(key)
                self.unmark(key)
                workflow.remove(self.home, key, now=NOW)
                workflow.next_action(self.home, sources=[], now=NOW + timedelta(days=3))
                workflow.unremove(self.home, key, now=NOW)
                self.assertEqual(self.job(key)["status"], "shortlisted")

    def test_a_new_resume_is_opened_to_apply_again(self):
        key = self.add_job(status="ready")
        outcomes.opened(self.home, key, NOW)
        workflow.request_tailor(self.home, key, NOW)
        self.nxt()
        self.assertNotIn(db.OPENED_FLAG, self.job(key)["flags"])


if __name__ == "__main__":
    unittest.main()
