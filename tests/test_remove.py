import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

from jobinthebag import cli, db, outcomes, stats, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import WorkflowError
from tests.resume_fixtures import copy_home
from tests.test_tailoring_workflow import NOW


class RemoveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def add(self, key, status, score=None, reason=""):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key=key, source="manual", company="Northwind", role="Dev", score=score), NOW)
        db.set_status(conn, key, status, reason, None, NOW)
        conn.commit()
        conn.close()
        return key

    def conn(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        return conn

    def test_remove_keeps_status_and_unremove_brings_it_back(self):
        self.add("rm:a", "shortlisted", score=80)
        line = workflow.remove(self.home, "rm:a", now=NOW)
        self.assertIn("rm:a: removed", line)
        self.assertIn("jobinthebag unremove rm:a", line)
        j = db.get_job(self.conn(), "rm:a")
        self.assertEqual(j["status"], "shortlisted")
        self.assertIn(db.REMOVED_FLAG, db.job_flags(j))
        self.assertIn("rm:a: back", workflow.unremove(self.home, "rm:a", now=NOW))
        j = db.get_job(self.conn(), "rm:a")
        self.assertNotIn(db.REMOVED_FLAG, db.job_flags(j))
        kinds = [r["kind"] for r in self.conn().execute("SELECT kind FROM events WHERE key = 'rm:a' ORDER BY id")]
        self.assertEqual(kinds[-2:], ["removed", "unremoved"])

    def test_refusals(self):
        with self.assertRaisesRegex(WorkflowError, "no job rm:zz"):
            workflow.remove(self.home, "rm:zz", now=NOW)
        self.add("rm:d", "dropped", reason="title")
        with self.assertRaisesRegex(WorkflowError, "already filtered out"):
            workflow.remove(self.home, "rm:d", now=NOW)
        self.add("rm:b", "ready")
        workflow.remove(self.home, "rm:b", now=NOW)
        with self.assertRaisesRegex(WorkflowError, "already removed"):
            workflow.remove(self.home, "rm:b", now=NOW)
        self.add("rm:c", "ready")
        with self.assertRaisesRegex(WorkflowError, "not removed"):
            workflow.unremove(self.home, "rm:c", now=NOW)

    def test_runs_skip_removed_jobs(self):
        self.add("rm:s", "shortlisted", score=90)
        self.add("rm:t", "shortlisted", score=85)
        workflow.remove(self.home, "rm:s", now=NOW)
        keys = [j["key"] for j in db.jobs_by_status(self.conn(), "shortlisted")]
        self.assertEqual(keys, ["rm:t"])

    def test_stats_leave_removed_jobs_out(self):
        self.add("rm:k", "exported", score=80)
        self.add("rm:x", "exported", score=80)
        outcomes.mark(self.home, "rm:k", "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, "rm:x", "applied", "2026-12-01", now=NOW)
        workflow.remove(self.home, "rm:x", now=NOW)
        st = stats.compute_from(self.conn(), load_profile(self.home))
        self.assertEqual(st["totals"]["applied"], 1)
        self.assertEqual(st["funnel"]["collected"], 1)
        self.assertEqual(st["funnel"]["applied"], 1)

    def test_cli_remove_and_unremove(self):
        self.add("rm:f", "ready")
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        try:
            for cmd, said in (("remove", "rm:f: removed"), ("unremove", "rm:f: back")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cli.main([cmd, "rm:f"]), 0)
                self.assertIn(said, out.getvalue())
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME", None)
            else:
                os.environ["JOBINTHEBAG_HOME"] = old
        self.assertTrue((self.home / "out" / "dashboard.html").is_file())


if __name__ == "__main__":
    unittest.main()
