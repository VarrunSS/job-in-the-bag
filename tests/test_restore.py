import contextlib
import io
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from jobinthebag import cli, db, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import WorkflowError
from tests.resume_fixtures import copy_home
from tests.test_tailoring_workflow import NOW


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def drop(self, key, reason, jd=False, found=NOW):
        conn = db.connect(db_path(self.home))
        row = dict(key=key, source="manual", company="Northwind", role="Dev", found_at=db.iso(found))
        db.insert_job(conn, row, found)
        if jd:
            path = workflow.save_jd(self.home, row, "A job description.")
            db.update_job(conn, key, now=NOW, jd_path=path)
        db.set_status(conn, key, "dropped", reason, None, NOW)
        conn.commit()
        conn.close()

    def job(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_job(conn, key)
        finally:
            conn.close()

    def test_job_with_a_jd_goes_back_to_scoring(self):
        self.drop("mn:a", "location outside search area (Paris)", jd=True)
        line = workflow.restore(self.home, "mn:a", now=NOW)
        j = self.job("mn:a")
        self.assertEqual((j["status"], j["reason"]), ("fetched", "restored by you"))
        self.assertIn("restored", db.job_flags(j))
        self.assertIn("scored in the next run", line)

    def test_job_without_a_jd_waits_for_one(self):
        self.drop("mn:b", "location outside search area (Paris)")
        line = workflow.restore(self.home, "mn:b", now=NOW)
        self.assertEqual(self.job("mn:b")["status"], "needs_jd")
        self.assertIn("jobinthebag add --key mn:b --jd-file FILE", line)

    def test_restored_job_does_not_age_out(self):
        old = NOW - timedelta(days=60)
        self.drop("mn:c", "aged out, no JD", found=old)
        workflow.restore(self.home, "mn:c", now=NOW)
        conn = db.connect(db_path(self.home))
        try:
            workflow._age_out_needs_jd(conn, load_profile(self.home), 1, NOW)
        finally:
            conn.close()
        self.assertEqual(self.job("mn:c")["status"], "needs_jd")

    def test_only_dropped_jobs_and_no_duplicates(self):
        self.drop("mn:x", "title")
        self.drop("mn:d", "duplicate of mn:x")
        with self.assertRaisesRegex(WorkflowError, "duplicate of mn:x"):
            workflow.restore(self.home, "mn:d", now=NOW)
        with self.assertRaisesRegex(WorkflowError, "no job mn:zz"):
            workflow.restore(self.home, "mn:zz", now=NOW)
        self.drop("mn:e", "title")
        workflow.restore(self.home, "mn:e", now=NOW)
        with self.assertRaisesRegex(WorkflowError, "not filtered out"):
            workflow.restore(self.home, "mn:e", now=NOW)

    def test_cli_restore_prints_the_result_and_refreshes_the_page(self):
        self.drop("mn:f", "title", jd=True)
        out = io.StringIO()
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["restore", "mn:f"])
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME", None)
            else:
                os.environ["JOBINTHEBAG_HOME"] = old
        self.assertEqual(code, 0)
        self.assertIn("mn:f: restored", out.getvalue())
        self.assertTrue((self.home / "out" / "dashboard.html").is_file())


if __name__ == "__main__":
    unittest.main()
