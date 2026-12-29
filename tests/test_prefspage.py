"""The Preferences page of the desktop app: a form that asks its parent window to save."""
import json
import re
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import dashboard, prefspage, profileedit
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


class PrefsPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def page(self, **values):
        state = profileedit.current(self.home)
        state["values"].update(values)
        return prefspage.render(state)

    def test_every_field_has_a_labelled_control(self):
        html = self.page()
        for name, (_, _, label) in profileedit.FIELDS.items():
            with self.subTest(name=name):
                self.assertIn(f'for="f-{name}"', html)
                self.assertRegex(html, rf'<input[^>]* id="f-{name}"')
                self.assertIn(f">{dashboard.esc(label)}<", html)

    def test_state_carries_the_values_and_base(self):
        state = profileedit.current(self.home)
        html = prefspage.render(state)
        block = re.search(r'<script type="application/json" id="state">(.*?)</script>', html, re.S).group(1)
        self.assertEqual(json.loads(block), {"base": state["base"], "values": state["values"]})

    def test_hostile_values_are_inert(self):
        bad = '</script><img src=x onerror=alert(1)>"><i>'
        html = self.page(locations=[bad], currency=bad)
        self.assertNotIn("<img", html)
        self.assertNotIn("<i>", html)

    def test_same_content_security_policy_as_the_dashboard(self):
        csp = re.compile(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">')
        dash = csp.search(dashboard.app_payload(self.home, NOW)["html"]).group(1)
        self.assertEqual(csp.search(self.page()).group(1), dash)

    def test_undo_only_when_there_is_something_to_undo(self):
        self.assertNotIn('id="undo"', self.page())
        profileedit.save(self.home, profileedit.current(self.home)["base"], {"tailor": 81}, NOW)
        self.assertIn('id="undo"', self.page())

    def test_empty_locations_are_explained(self):
        self.assertIn("Empty means anywhere", self.page())

    def test_no_en_or_em_dashes(self):
        self.assertIsNone(re.search("[\u2013\u2014]", self.page()))

    def test_saves_without_a_form_submit(self):
        """The app's frame is sandboxed without allow-forms, where the browser never fires a submit."""
        html = self.page()
        self.assertNotIn("<form", html)
        self.assertNotIn('type="submit"', html)
        self.assertNotIn("'submit'", html)

    def test_opening_tag_is_the_one_the_app_themes(self):
        self.assertIn('<html lang="en">', self.page())

    def test_payload(self):
        payload = dashboard.app_payload(self.home, NOW, view="preferences")
        self.assertEqual((payload["version"], payload["view"], payload["out_dir"]),
                         (1, "preferences", str(self.home / "out")))
        self.assertIn('id="f-locations"', payload["html"])
        self.assertEqual(dashboard.app_payload(self.home, NOW)["view"], "jobs")


if __name__ == "__main__":
    unittest.main()
