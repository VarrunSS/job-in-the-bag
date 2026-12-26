"""The setup page of the desktop app, the checklist on the Jobs tab, and what the other tabs show before a resume."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import dashboard, db, mydata, setupedit, setuppage
from jobinthebag.config import db_path
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
PREFS = {"locations": ["York"]}


class SetupPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"

    def view(self, name):
        return dashboard.app_payload(self.home, NOW, name)

    def test_without_a_profile_every_view_is_the_setup(self):
        for name in (*dashboard.APP_VIEWS, "setup"):
            p = self.view(name)
            self.assertEqual((p["view"], p["profile"]), ("setup", False))
            self.assertIn("The resume:", p["prompt"])
        self.assertFalse(self.home.exists())

    def test_tabs_ask_for_a_resume_first(self):
        setupedit.save(self.home, "", {"create": PREFS}, NOW)
        for name in ("bullets", "facts", "gaps"):
            p = self.view(name)
            self.assertEqual(p["view"], name)
            self.assertIn("Add your resume first", p["html"])
        self.assertIn("Finish setting up", self.view("jobs")["html"])
        self.assertNotIn("Add your resume first", self.view("preferences")["html"])

    def test_checklist_moves_on_and_goes_away(self):
        def left(**done):
            return setuppage.checklist({"preferences": True, "resume": False, "sources": False, "jobs": False} | done)
        self.assertEqual(left().count("<button"), 1)
        self.assertIn('data-tab="setup"', left())
        self.assertIn("/jobinthebag:scout", left(resume=True, sources=True))
        self.assertEqual(left(jobs=True), "")   # already in use, however it was set up

    def test_someone_who_already_has_jobs_sees_run_scout_and_no_checklist(self):
        self.home = copy_home(self.home)
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, {"key": "mn:j", "source": "manual", "company": "Testco", "role": "Engineer"}, NOW)
        conn.commit()
        conn.close()
        html = self.view("jobs")["html"]
        self.assertNotIn("Finish setting up", html)
        self.assertIn(">Run scout</button>", html)

    def test_browser_dashboard_has_no_setup(self):
        self.home = copy_home(self.home)
        self.assertNotIn("Finish setting up", dashboard.write(self.home, NOW).read_text(encoding="utf-8"))

    def test_hostile_text_and_frame(self):
        state = setupedit.current(self.home)
        state["senders"] = ["</script><img src=x onerror=alert(1)>"]
        html = setuppage.render(state)
        self.assertNotIn("<img", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotRegex(setuppage.render(setupedit.current(self.home)), r"<form|type=\"submit|\bconfirm\(|\balert\(")
        self.assertNotRegex(html, "[\u2013\u2014]")

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_behaviour(self):
        setupedit.save(self.home, "", {"create": PREFS}, NOW)
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("setup_page.mjs"))], input=self.view("setup")["html"],
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_limits_after_the_resume(self):
        setupedit.save(self.home, "", {"create": PREFS}, NOW)
        state = setupedit.current(self.home)
        state["done"]["resume"], state["backups"] = True, []
        state["limits"] = {"companies": [{"name": "Examplecorp", "fits": 5, "have": 12}, {"name": "Testco", "fits": 1, "have": 1}]}
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("setup_limits.mjs"))], input=setuppage.render(state),
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_a_backup_is_offered(self):
        self.home = copy_home(self.home)
        mydata.clear(self.home, "profile", NOW)
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("backup_page.mjs"))], input=self.view("setup")["html"],
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_no_function_replaces_a_shared_one(self):
        """The page's script and the shared one are one scope, and draw() is the only name a page is meant to define."""
        page = setuppage.render(setupedit.current(self.home) | {"backups": []})
        names = re.findall(r"^function (\w+)", page, re.M)
        for line in re.findall(r"^var (.*)", page, re.M):   # "var a=1,b=f(x);" names a and b
            names += re.findall(r"(?:^|,)([a-zA-Z_]\w*)=(?!=)", re.sub(r"\([^()]*\)|\{[^{}]*\}", "", line))
        self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [])

    def test_state_is_json(self):
        block = re.search(r'id="state">(.*?)</script>', self.view("setup")["html"], re.S).group(1)
        self.assertFalse(json.loads(block)["done"]["preferences"])


if __name__ == "__main__":
    unittest.main()
