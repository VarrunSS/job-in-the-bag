"""Pasting a job description in the app: what is saved, what is refused, and the button and box for it."""
import contextlib
import io
import os
import re
import unittest
from unittest import mock

from jobinthebag import cli, dashboard, db, workflow
from jobinthebag.config import db_path
from tests.test_dashboard import NOW, DashboardCase

TEXT = "About the role. We need an engineer who writes tests and ships small changes. " * 8


class DescribeTests(DashboardCase):
    def row(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return dict(db.get_job(conn, key))
        finally:
            conn.close()

    def refused(self, text, why, key="li:1"):
        with self.assertRaisesRegex(workflow.WorkflowError, why):
            workflow.describe(self.home, key, text, NOW)

    def test_a_pasted_description_is_scored_by_the_next_run(self):
        key = self.add("needs_jd", key="li:1")
        self.assertIn("The next run scores it", workflow.describe(self.home, key, TEXT, NOW))
        job = self.row(key)
        self.assertEqual(job["status"], "fetched")
        self.assertIn("ships small changes", (self.home / job["jd_path"]).read_text(encoding="utf-8"))

    def test_it_can_be_replaced_until_it_is_scored(self):
        key = self.add("needs_jd", key="li:1")
        workflow.describe(self.home, key, TEXT, NOW)
        workflow.describe(self.home, key, TEXT.replace("engineer", "gardener"), NOW)
        job = self.row(key)
        self.assertIn("gardener", (self.home / job["jd_path"]).read_text(encoding="utf-8"))
        self.add("shortlisted", key="li:2")
        self.refused(TEXT, "already been scored", "li:2")
        self.add("dropped", key="li:3")
        self.refused(TEXT, "no longer waits", "li:3")
        self.refused(TEXT, "no job li:9", "li:9")

    def test_what_is_not_a_description_is_refused(self):
        self.add("needs_jd", key="li:1")
        self.refused("  ", "Paste the job description first")
        self.refused("https://example.com/jobs/1", "only a link")
        self.refused("Senior engineer, London", "only 23 characters")
        self.refused("Sign in to see who you know. Join now. " * 8, "sign-in page")
        self.refused("x" * 60001, "too long")
        self.assertEqual(self.row("li:1")["status"], "needs_jd")

    def test_a_whole_page_with_a_sign_in_link_at_its_top_is_fine(self):
        self.add("needs_jd", key="li:1")
        workflow.describe(self.home, "li:1", "Example Jobs. Sign in. Register. " + TEXT * 3, NOW)
        self.assertEqual(self.row("li:1")["status"], "fetched")

    def test_the_command_reads_the_text_from_stdin(self):
        self.add("needs_jd", key="li:1")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), mock.patch("sys.stdin", io.StringIO(TEXT)), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["describe", "li:1"]), 0)
        self.assertIn("The next run scores it", out.getvalue())


class BoxTests(DashboardCase):
    def page(self, app=True):
        return dashboard.render(self.collect(), app=app)

    def li(self, key, app=True):
        return re.search(r'<li class="job[^"]*"[^>]*data-key="' + key + '".*?</li>', self.page(app), re.S).group(0)

    def test_the_app_pastes_in_a_box_and_the_file_page_copies_a_command(self):
        self.add("needs_jd", key="li:1")
        self.assertRegex(self.li("li:1"), r'<button[^>]*primary[^>]*data-paste="li:1"[^>]*>.*?Paste description</button>')
        self.assertNotIn("--jd-file", self.li("li:1"))
        self.assertEqual(self.page().count('<template id="pastebox">'), 1)
        self.assertIn("--jd-file", self.li("li:1", app=False))
        self.assertNotIn("<template", self.page(app=False))

    def test_a_pasted_one_can_be_changed_until_the_next_run(self):
        self.add("needs_jd", key="li:1")
        workflow.describe(self.home, "li:1", TEXT, NOW)
        self.add("fetched", key="li:2", reason="JD from the board")
        self.assertIn("Change description</button>", self.li("li:1"))
        self.assertIn("description added, scored in the next run", self.li("li:1"))
        self.assertNotIn("primary", self.li("li:1"))
        self.assertNotIn("data-paste", self.li("li:2"))
        self.assertNotIn("data-paste", self.li("li:1", app=False))


if __name__ == "__main__":
    unittest.main()
