"""The Facts page of the desktop app: it lists the facts and asks its parent window to save."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import dashboard, factsedit, factspage
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


class FactsPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def page(self):
        return factspage.render(factsedit.current(self.home))

    def test_state_reaches_the_page(self):
        state = factsedit.current(self.home)
        block = re.search(r'<script type="application/json" id="state">(.*?)</script>', self.page(), re.S).group(1)
        self.assertEqual(json.loads(block), {k: v for k, v in state.items() if k != "can_undo"})

    def test_hostile_text_is_inert(self):
        state = factsedit.current(self.home)
        bad = '</script><img src=x onerror=alert(1)>"><i>'
        state["roles"][0] = state["skills"][0]["name"] = state["never"][0]["name"] = bad
        state["numbers"][0]["items"] = state["skills"][0]["used"] = [bad]
        html = factspage.render(state)
        self.assertNotIn("<img", html)
        self.assertNotIn("<i>", html)
        self.assertNotIn("innerHTML", html)

    def test_undo_only_when_there_is_something_to_undo(self):
        self.assertNotIn('id="undo"', self.page())
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"delete_skill": "Terraform"}, NOW)
        self.assertIn('id="undo"', self.page())

    def test_safe_in_the_apps_frame(self):
        """The frame has no allow-forms or allow-modals: submits, confirm() and alert() do nothing there."""
        html = self.page()
        for no in ("<form", 'type="submit"', "confirm(", "alert(", "prompt("):
            self.assertNotIn(no, html)
        self.assertIn('<html lang="en">', html)
        self.assertIn(dashboard.CSP, html)
        self.assertIsNone(re.search("[\u2013\u2014]", html))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("facts_page.mjs"))], input=self.page(),
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_payload(self):
        payload = dashboard.app_payload(self.home, NOW, view="facts")
        self.assertEqual((payload["version"], payload["view"], payload["gaps"]), (1, "facts", 0))
        self.assertRegex(payload["html"], r'aria-current=page data-view="facts">Facts <span class="n">\d+<')
        self.assertRegex(payload["html"], r'<button type="button" data-view="bullets">Bullets <span class="n">\d+<')
        self.assertIn('id="search"', payload["html"])


if __name__ == "__main__":
    unittest.main()
