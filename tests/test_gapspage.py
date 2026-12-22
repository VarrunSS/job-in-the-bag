"""The Gaps page of the desktop app: one topic to answer, and the rest. It asks its parent window to save."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import dashboard, db, gaps, gapsedit, gapspage
from jobinthebag.config import db_path
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


class GapsPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, {"key": "t:1", "source": "test", "company": "Acme", "role": "Dev", "status": "ready"}, NOW)
        gaps.collect(conn, "t:1", [{"topic": "RxJS", "text": "RxJS missing"}, {"topic": "Go", "text": "Go is core"}], NOW)
        conn.close()

    def page(self):
        return gapspage.render(gapsedit.current(self.home, NOW))

    def test_state_reaches_the_page(self):
        state = gapsedit.current(self.home, NOW)
        block = re.search(r'<script type="application/json" id="state">(.*?)</script>', self.page(), re.S).group(1)
        self.assertEqual(json.loads(block), {k: v for k, v in state.items() if k != "can_undo"})
        self.assertIn("2 topics to answer", self.page())

    def test_hostile_text_is_inert(self):
        state = gapsedit.current(self.home, NOW)
        bad = '</script><img src=x onerror=alert(1)>"><i>'
        topic = state["topics"][0]
        topic["name"] = topic["key"] = state["roles"][0] = state["skills"][0]["name"] = state["last_save"] = bad
        topic["companies"] = topic["texts"] = [bad]
        html = gapspage.render(state)
        self.assertNotIn("<img", html)
        self.assertNotIn("<i>", html)
        self.assertNotIn("innerHTML", html)

    def test_undo_only_when_there_is_something_to_undo(self):
        self.assertNotIn('id="undo"', self.page())
        gapsedit.save(self.home, "", {"topic": "go", "answer": "no"}, NOW)
        self.assertIn('id="undo"', self.page())
        self.assertIn("1 topic to answer", self.page())

    def test_safe_in_the_apps_frame(self):
        """The frame has no allow-forms or allow-modals: submits, confirm() and alert() do nothing there."""
        html = self.page()
        for no in ("<form", 'type="submit"', "confirm(", "alert(", "prompt("):
            self.assertNotIn(no, html)
        self.assertIn('<html lang="en">', html)
        self.assertIn(dashboard.CSP, html)
        self.assertIsNone(re.search("[\u2013\u2014]", html))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_form(self):
        state = gapsedit.current(self.home, NOW)
        state["skills"].append({**state["skills"][0], "name": "CI/CD", "aliases": [], "roles": ["Examplecorp"]})
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("gaps_page.mjs"))], input=gapspage.render(state),
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_payload(self):
        payload = dashboard.app_payload(self.home, NOW, view="gaps")
        self.assertEqual((payload["version"], payload["view"]), (1, "gaps"))
        self.assertIn("RxJS missing", payload["html"])


if __name__ == "__main__":
    unittest.main()
