"""The My resume page of the desktop app: the main resume, edited part by part. resume_page.mjs runs its script."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import bulletedit, dashboard, resumeedit, resumepage
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


class ResumePageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.file = self.home / "tracks" / "a.json"
        data = json.loads(self.file.read_text(encoding="utf-8"))
        data["work"][1]["highlights"].insert(0, "Ran the help desk.")
        data["projects"] = [{"name": "Planner", "description": "A planning tool.", "highlights": ["Built it."]}, {"name": "Second"}]
        data["education"] = [{"institution": "Example University", "studyType": "BSc", "area": "Computing", "startDate": "2010", "endDate": "2013"}]
        data["sections"] = [{"name": "Languages", "lines": ["French"]}]
        data["meta"] = {"hidden": ["education"]}
        self.file.write_text(json.dumps(data), encoding="utf-8")
        old = next(b for b in bulletedit.current(self.home)["bullets"] if b["id"] == "ex-6")
        bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"add": {   # another wording of ex-6, which the resume does not show
            **{k: old[k] for k in ("role", "skills", "tags")}, "tracks": ["A"], "text": old["text"][:-1] + " (every release)."}}, NOW)

    def state(self):
        return resumeedit.current(self.home)

    def page(self):
        return resumepage.render(self.state(), {"bullets": 3, "facts": 4})

    def test_hostile_text_is_inert(self):
        state, bad = self.state(), '</script><img src=x onerror=alert(1)>"><i>'
        state["headline"] = state["contact"]["name"] = state["jobs"][0]["company"] = state["track"] = bad
        page = resumepage.render(state, {})
        self.assertNotIn("<img", page)
        self.assertNotIn("<i>", page)
        self.assertNotIn("innerHTML", page)

    def test_safe_in_the_apps_frame(self):
        page = self.page()
        for no in ("<form", 'type="submit"', "confirm(", "alert(", "prompt("):
            self.assertNotIn(no, page)
        self.assertIn('<html lang="en">', page)
        self.assertIn(dashboard.CSP, page)
        self.assertIsNone(re.search("[\u2013\u2014]", page))

    def test_edit_buttons_show_without_a_mouse(self):
        self.assertIn("@media (hover:none)", self.page())
        self.assertRegex(self.page(), r"\.part:focus-within")

    def test_payload(self):
        payload = dashboard.app_payload(self.home, NOW, view="resume")
        self.assertEqual((payload["version"], payload["view"]), (1, "resume"))
        self.assertIn('aria-current=page data-view="resume">My resume<', payload["html"])
        self.assertRegex(payload["html"], r'<button type="button" data-view="facts">Facts <span class="n">\d+<')

    def test_other_pages_link_here_only_in_an_app_that_has_this_view(self):
        page = dashboard.app_payload(self.home, NOW, view="bullets")["html"]
        self.assertIn('<button type="button" data-view="resume">My resume</button>', page)
        self.assertIn(":root:not([data-resume]) .sections button[data-view=resume]:not([aria-current]){display:none}", page)

    def test_a_resume_that_cannot_be_read_still_leads_to_bullets_and_facts(self):
        self.file.write_text("{", encoding="utf-8")
        page = dashboard.app_payload(self.home, NOW, view="resume")["html"]
        self.assertIn("a.json", page)
        self.assertIn('data-view="bullets">', page)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("resume_page.mjs"))], input=self.page(),
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
