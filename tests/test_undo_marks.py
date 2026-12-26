"""Taking a mark back, remembering that a posting was opened to apply, and hiding the gap prompt until something new."""
import contextlib
import io
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import cli, db, gaps, outcomes, stats, workflow
from jobinthebag.config import db_path
from jobinthebag.errors import WorkflowError
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def conn(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        return conn

    def add(self, key, status="exported", **more):
        conn = self.conn()
        db.insert_job(conn, {"key": key, "source": "manual", "company": f"Co {key}", "role": "Dev", **more}, NOW)
        db.set_status(conn, key, status, "why it is here", None, NOW)
        conn.commit()
        return key

    def mark(self, key, status, date=None):
        outcomes.mark(self.home, key, status, date, "", NOW)

    def state(self, key):
        conn = self.conn()
        job, app = db.get_job(conn, key), outcomes.get_application(conn, key)
        return job["status"], job["reason"], app and (app["applied_at"], app["outcome"])


class UnmarkTests(Case):
    def test_the_first_mark_is_taken_back_whole(self):
        key = self.add("mn:1")
        before = self.state(key)
        self.mark(key, "applied")
        self.assertEqual(outcomes.unmark(self.home, [key], NOW), ["mn:1: back to exported"])
        self.assertEqual(self.state(key), before)

    def test_a_later_mark_goes_back_to_the_one_before_and_so_on(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        applied = self.state(key)
        self.mark(key, "replied")
        outcomes.unmark(self.home, [key], NOW)
        self.assertEqual(self.state(key), applied)
        outcomes.unmark(self.home, [key], NOW)
        self.assertEqual(self.state(key)[0], "exported")
        with self.assertRaisesRegex(WorkflowError, "no mark to take back"):
            outcomes.unmark(self.home, [key], NOW)

    def test_a_reply_marked_by_mistake_does_not_stay_in_the_stats(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        self.mark(key, "interview")
        self.assertEqual(stats.compute(self.home)["totals"]["interviews"], 1)
        outcomes.unmark(self.home, [key], NOW)
        totals = stats.compute(self.home)["totals"]
        self.assertEqual((totals["interviews"], totals["responded"], totals["applied"]), (0, 0, 1))

    def test_a_queued_tailor_request_comes_back(self):
        key = self.add("mn:1", "shortlisted", flags=["remote"])
        conn = self.conn()
        db.update_job(conn, key, now=NOW, flags=["remote", "tailor-requested"])
        conn.commit()
        self.mark(key, "applied")
        self.assertEqual(db.job_flags(db.get_job(self.conn(), key)), ["remote"])
        outcomes.unmark(self.home, [key], NOW)
        self.assertEqual(db.job_flags(db.get_job(self.conn(), key)), ["remote", "tailor-requested"])

    def test_several_are_taken_back_together_or_not_at_all(self):
        old = [self.add(f"mn:{i}") for i in range(3)]
        for key in old:
            self.mark(key, "applied", "2026-12-01")
        outcomes.mark_stale(self.home, 14, NOW)
        never = self.add("mn:never")
        with self.assertRaisesRegex(WorkflowError, "mn:never"):
            outcomes.unmark(self.home, [*old, never], NOW)
        self.assertEqual({self.state(k)[0] for k in old}, {"no-reply"})
        self.assertEqual(len(outcomes.unmark(self.home, old, NOW)), 3)
        self.assertEqual({self.state(k)[0] for k in old}, {"applied"})

    def test_what_an_email_said_is_not_taken_back(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        outcomes.sync_apply(self.home, {"updates": [{"key": key, "status": "rejected", "evidence": "sorry"}]}, now=NOW)
        with self.assertRaisesRegex(WorkflowError, "came from an email"):
            outcomes.unmark(self.home, [key], NOW)
        self.assertEqual(self.state(key)[0], "rejected")

    def test_a_job_that_moved_on_is_left_alone(self):
        key = self.add("mn:1")
        self.mark(key, "applied")
        conn = self.conn()
        db.set_status(conn, key, "exported", "", None, NOW)
        conn.commit()
        with self.assertRaisesRegex(WorkflowError, "changed since"):
            outcomes.unmark(self.home, [key], NOW)

    def test_a_mark_made_before_this_was_kept_cannot_be_taken_back(self):
        key = self.add("mn:1")
        conn = self.conn()
        db.set_status(conn, key, "applied", "", None, NOW)
        db.add_event(conn, key, "outcome", {"status": "applied", "date": "2026-12-01"}, NOW)
        conn.commit()
        with self.assertRaisesRegex(WorkflowError, "older version"):
            outcomes.unmark(self.home, [key], NOW)


class OpenedTests(Case):
    def test_it_is_remembered_once_and_the_status_stays(self):
        key = self.add("mn:1", flags=["remote"])
        for _ in range(2):
            outcomes.opened(self.home, key, NOW)
        job = db.get_job(self.conn(), key)
        self.assertEqual((db.job_flags(job), job["status"]), (["remote", db.OPENED_FLAG], "exported"))

    def test_an_unknown_job_is_refused(self):
        with self.assertRaisesRegex(WorkflowError, "no job mn:x"):
            outcomes.opened(self.home, "mn:x", NOW)


class LaterTests(Case):
    def gap(self, key, *topics):
        conn = self.conn()
        if db.get_job(conn, key) is None:
            self.add(key)
        gaps.collect(conn, key, [{"topic": t, "text": f"No {t}"} for t in topics], NOW)

    def prompt(self):
        return gaps.prompt(self.conn())

    def test_counts_open_topics_and_the_jobs_that_ask(self):
        self.assertEqual(self.prompt(), {"open": 0, "topics": 0, "jobs": 0, "show": False})
        self.gap("mn:1", "Go", "Kubernetes")
        self.gap("mn:2", "Go", "Rust")
        self.assertEqual(self.prompt(), {"open": 3, "topics": 3, "jobs": 2, "show": True})
        gaps.set_status(self.conn(), "Rust", "skipped", NOW)
        self.assertEqual(self.prompt()["topics"], 2)

    def test_only_jobs_that_are_still_in_the_list_count(self):
        self.gap("mn:1", "Kafka")
        self.gap("mn:2", "Kafka")
        workflow.remove(self.home, "mn:1", now=NOW)
        self.assertEqual(gaps.prompt(self.conn()), {"open": 1, "topics": 1, "jobs": 1, "show": True})
        conn = self.conn()
        db.set_status(conn, "mn:2", "dropped", "", None, NOW)
        conn.commit()
        self.assertEqual(gaps.prompt(conn), {"open": 1, "topics": 0, "jobs": 0, "show": False})

    def test_a_topic_that_was_forgotten_and_comes_back_is_new(self):
        self.gap("mn:1", "Kafka")
        gaps.later(self.home)
        conn = self.conn()
        gaps.forget_job(conn, "mn:1")
        conn.commit()
        self.gap("mn:2", "Kafka")
        self.assertTrue(gaps.prompt(self.conn())["show"])

    def test_later_hides_it_until_a_new_topic_turns_up(self):
        self.gap("mn:1", "Go")
        gaps.later(self.home)
        self.assertEqual(self.prompt(), {"open": 1, "topics": 1, "jobs": 1, "show": False})
        self.gap("mn:2", "Go")
        self.assertFalse(self.prompt()["show"])   # another job, but nothing new to ask
        self.gap("mn:2", "Rust")
        self.assertTrue(self.prompt()["show"])

    def test_clearing_the_profile_forgets_it(self):
        self.gap("mn:1", "Go")
        gaps.later(self.home)
        conn = self.conn()
        gaps.clear_answers(conn)
        conn.commit()
        self.assertTrue(self.prompt()["show"])


class CommandTests(Case):
    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            return cli.main(list(args)), out.getvalue()

    def test_the_commands_behind_the_buttons(self):
        key = self.add("mn:1")
        self.assertEqual(self.run_cli("opened", key)[0], 0)
        self.assertEqual(self.run_cli("mark", key, "applied", "--date", (NOW - timedelta(days=3)).date().isoformat())[0], 0)
        code, text = self.run_cli("unmark", key)
        self.assertEqual((code, text.splitlines()[0]), (0, "mn:1: back to exported"))
        self.assertEqual(self.run_cli("gaps", "later")[0], 0)
        self.assertNotEqual(self.run_cli("unmark", key)[0], 0)


if __name__ == "__main__":
    unittest.main()
