import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from jobinthebag import cli, db, workflow
from jobinthebag.config import db_path, job_out_dir, job_work_dir
from tests.resume_fixtures import EXAMPLE, copy_home

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


class TailoringCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name), renderer="html")
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("JOBINTHEBAG_HOME", old) if old is not None
                        else os.environ.pop("JOBINTHEBAG_HOME", None))
        self.good, self.bad = str(EXAMPLE / "plan.json"), str(EXAMPLE / "plan-bad.json")
        self.assertEqual(self.run_cli("add", "--url", "https://example.com/jobs/senior-dotnet", "--company",
                                      "Examplecorp", "--role", "Senior .NET Engineer", "--jd-file",
                                      str(EXAMPLE / "jd" / "examplecorp-senior-dotnet.txt"))[0], 0)
        self.key = workflow.manual_key("https://example.com/jobs/senior-dotnet")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def set_status(self, status):
        conn = db.connect(db_path(self.home))
        db.set_status(conn, self.key, status, "test", None, NOW, score=80.0, track="A")
        conn.commit()
        conn.close()

    def put_plan(self, plan_file):
        """The job's own plan, as if a tailor action had produced it."""
        wd = job_work_dir(self.home, self.key)
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "plan.json").write_text(Path(plan_file).read_text(encoding="utf-8"), encoding="utf-8")

    def status(self):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_job(conn, self.key)["status"]
        finally:
            conn.close()

    def test_validate_profile_data(self):
        code, out, _ = self.run_cli("validate-profile-data")
        self.assertEqual(code, 0, out)
        self.assertIn("bullets.toml: 15 bullets", out)
        self.assertTrue(out.rstrip().endswith("RESULT: PASS"))
        (self.home / "bullets.toml").write_text('[[bullet]]\nid = "x"\nrole = "Nowhere"\ntext = "t"\n', encoding="utf-8")
        code, out, _ = self.run_cli("validate-profile-data")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertTrue(out.rstrip().endswith("RESULT: FAIL"))

    def test_check_passes_and_fails(self):
        code, out, _ = self.run_cli("check", self.key, "--plan", self.good, "--track", "A")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS bullet-ids", out)
        self.assertTrue(out.rstrip().splitlines()[-1].startswith("RESULT: PASS"))
        wd = job_work_dir(self.home, self.key)
        # a plan given with --plan is ad hoc: it never becomes the job's own plan.json
        self.assertEqual(json.loads((wd / "check-adhoc.json").read_text(encoding="utf-8"))["result"], "PASS")
        self.assertTrue((wd / "resume-adhoc.txt").is_file())
        self.assertFalse((wd / "plan.json").exists() or (wd / "check.json").exists())
        code, out, _ = self.run_cli("check", self.key, "--plan", self.bad)
        self.assertEqual(code, 1)
        self.assertIn("FAIL never-claim", out)
        self.assertTrue(out.rstrip().splitlines()[-1].startswith("RESULT: FAIL"))
        # without --plan the job's own plan is checked
        code, _, err = self.run_cli("check", self.key)
        self.assertEqual(code, 1)
        self.assertIn("no plan", err)
        self.put_plan(self.bad)
        code, out, _ = self.run_cli("check", self.key)
        self.assertEqual(code, 1)
        self.assertIn("FAIL never-claim", out)
        self.assertEqual(json.loads((wd / "check.json").read_text(encoding="utf-8"))["result"], "FAIL")

    def test_check_errors(self):
        code, _, err = self.run_cli("check", "mn:nope", "--plan", self.good)
        self.assertEqual(code, 1)
        self.assertIn("no job", err)
        code, _, err = self.run_cli("check", self.key)
        self.assertEqual(code, 1)
        self.assertIn("no plan", err)
        code, _, err = self.run_cli("check", self.key, "--plan", str(self.home / "missing.json"))
        self.assertEqual(code, 1)

    def test_render_writes_html(self):
        code, out, _ = self.run_cli("render", self.key, "--plan", self.good, "--track", "A")
        self.assertEqual(code, 0, out)
        folder = job_out_dir(self.home, self.key + "-adhoc")   # an ad-hoc plan renders beside the real output
        self.assertTrue((folder / "resume.html").is_file())
        self.assertFalse(job_out_dir(self.home, self.key).exists())
        self.assertIn("html: ", out)
        self.assertIn("pdf: none", out)
        self.assertIn("<h1>Sam Example</h1>", (folder / "resume.html").read_text(encoding="utf-8"))

    def test_render_notes_check_fails_and_cannot_render_a_broken_plan(self):
        code, out, _ = self.run_cli("render", self.key, "--plan", self.bad)
        self.assertEqual(code, 0)
        self.assertIn("FAIL(s)", out)
        broken = self.home / "broken.json"
        broken.write_text(json.dumps({"track": "A", "headline": "h", "summary": "s", "skills": {"B": ["C#"]},
                                      "roles": {"Testco": [{"id": "nope"}]}}), encoding="utf-8")
        code, _, err = self.run_cli("render", self.key, "--plan", str(broken))
        self.assertEqual(code, 1)
        self.assertIn("cannot render", err)

    def test_export_needs_ready_or_force(self):
        self.put_plan(self.good)
        code, _, err = self.run_cli("export", self.key)
        self.assertEqual(code, 1)
        self.assertIn("not ready", err)
        self.set_status("ready")
        code, out, _ = self.run_cli("export", self.key)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status(), "exported")
        self.assertIn("resume.html", out)

    def test_export_force_after_a_passing_check(self):
        self.set_status("needs_review")
        self.put_plan(self.good)
        self.assertEqual(self.run_cli("export", self.key)[0], 1)
        self.assertEqual(self.run_cli("export", self.key, "--force")[0], 0)
        self.assertEqual(self.status(), "exported")

    def test_export_force_refused_after_a_failing_check(self):
        self.set_status("needs_review")
        self.put_plan(self.bad)
        code, _, err = self.run_cli("export", self.key, "--force")
        self.assertEqual(code, 1)
        self.assertIn("check fails", err)
        self.assertEqual(self.status(), "needs_review")

    def test_tailor_queues_a_job(self):
        self.set_status("skipped")
        code, out, _ = self.run_cli("tailor", self.key)
        self.assertEqual(code, 0, out)
        self.assertIn("queued", out)
        code, out, _ = self.run_cli("next", "--json")
        action = json.loads(out)
        self.assertEqual((action["action"], action["key"]), ("tailor", self.key))
        code, _, err = self.run_cli("tailor", "mn:nope")
        self.assertEqual(code, 1)

    def test_doctor_mentions_the_renderer(self):
        code, out, _ = self.run_cli("doctor")
        self.assertIn("PDF renderer:", out)


if __name__ == "__main__":
    unittest.main()
