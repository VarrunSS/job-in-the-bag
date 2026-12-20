import os
import re
import tempfile
import unittest
from pathlib import Path

from jobinthebag import demo
from jobinthebag.errors import JobInTheBagError
from tests.resume_fixtures import FakeRunner, render_kw


class DemoTests(unittest.TestCase):
    def run_demo(self, **kw):
        lines: list[str] = []
        runner = FakeRunner()
        result = demo.run(out=lines.append, render_kw=render_kw(runner), **kw)
        return "\n".join(lines), runner, result

    def test_full_offline_run(self):
        text, runner, result = self.run_demo()
        self.assertIsNone(result)
        for kind in ("judge_titles", "score", "tailor", "critique", "fix", "recheck", "report"):
            self.assertRegex(text, rf"\[\d+\] action {kind}")
        self.assertIn("Collected: 8 (duplicates: 2)", text)
        self.assertIn("Dropped: 4", text)
        self.assertIn("Tailoring: started 1, ready 1", text)
        self.assertIn("Estimated model cost this run: $1.31", text)
        self.assertIn("PDF ", text)
        self.assertEqual(len(runner.calls), 1)       # the fake browser rendered the one ready resume
        folder = re.search(r"Temporary profile folder: (.+)", text).group(1)
        self.assertFalse(Path(folder).exists(), "the temporary folder is deleted")

    def test_keep(self):
        text, _, home = self.run_demo(keep=True)
        try:
            self.assertTrue((home / "jobinthebag.db").is_file())
            self.assertTrue(any((home / "out").rglob("*.pdf")))
            self.assertIn(str(home), text)
        finally:
            import shutil
            shutil.rmtree(home.parent, ignore_errors=True)

    def test_does_not_touch_the_users_profile_folder(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("JOBINTHEBAG_HOME")
            os.environ["JOBINTHEBAG_HOME"] = d
            try:
                self.run_demo()
                self.assertEqual(list(Path(d).iterdir()), [])
            finally:
                if old is None:
                    os.environ.pop("JOBINTHEBAG_HOME")
                else:
                    os.environ["JOBINTHEBAG_HOME"] = old

    def test_missing_demo_files_are_a_clear_error(self):
        saved = demo.EXAMPLE
        demo.EXAMPLE = Path(tempfile.gettempdir()) / "jobinthebag-no-such-example"
        try:
            with self.assertRaises(JobInTheBagError):
                demo.run(out=lambda s: None)
        finally:
            demo.EXAMPLE = saved


if __name__ == "__main__":
    unittest.main()
