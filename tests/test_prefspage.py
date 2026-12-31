"""The Preferences page of the desktop app: a form that asks its parent window to save."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jobinthebag import dashboard, db, lookcard, prefspage, profileedit, scoreline
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import look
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
        self.assertEqual(json.loads(block), {"base": state["base"], "values": state["values"], "scores": [], "look": state["look"], "sources": state["sources"]})

    def test_the_runs_section(self):
        html = self.page()
        runs = html.split('<section class="card runs">')[1].split("</section>")[0]
        for name in ("shortlist", "tailor", "auto_score", "auto_export", "fetch_per_run", "tailor_per_run"):
            self.assertEqual(html.count(f' id="f-{name}"'), 1, name)
            self.assertIn(f' id="f-{name}"', runs)
        self.assertEqual(runs.count('type="range"'), 5)
        self.assertIn("More resumes per run means higher cost.", runs)
        self.assertNotIn("$", runs)
        self.assertIn('min="40" max="100"', runs)
        self.assertIn('id="f-fetch_per_run" min="1" max="50"', runs)
        self.assertIn('id="f-tailor_per_run" min="1" max="10"', runs)

    def test_the_look_choices(self):
        html = self.page(color="green")
        for name, choices in (("color", look.COLORS), ("font", look.FONTS), ("spacing", look.SPACINGS)):
            self.assertEqual(re.findall(rf'name="look-{name}" value="(\w+)"', html), list(choices))
        self.assertIn('value="green" data-hex="#0F6E56" checked', html)

    def test_a_saved_look_is_in_the_profile(self):
        base = profileedit.current(self.home)["base"]
        self.assertEqual(profileedit.save(self.home, base, {"color": "navy", "spacing": "roomy"}, NOW), "saved: Colour, Spacing")
        values = profileedit.current(self.home)["values"]
        self.assertEqual([values[n] for n in ("color", "font", "spacing")], ["navy", "calibri", "roomy"])
        with self.assertRaisesRegex(JobInTheBagError, "Colour must be one of"):
            profileedit.save(self.home, profileedit.current(self.home)["base"], {"color": "pink"}, NOW)

    def test_no_class_of_the_jobs_list_on_the_line(self):
        self.assertNotIn(".mark{", dashboard._CSS)
        self.assertNotIn("className='job'", scoreline.SCRIPT)

    def test_values_from_the_file_are_never_out_of_reach(self):
        html = self.page(shortlist=30, fetch_per_run=80, tailor_per_run=12)
        self.assertEqual(html.count('min="0" max="100"'), 3)
        self.assertIn('id="f-fetch_per_run" min="1" max="80"', html)
        self.assertIn('id="f-tailor_per_run" min="1" max="12"', html)

    def test_the_scores_of_the_last_jobs(self):
        conn = db.connect(db_path(self.home))
        for n in range(35):
            db.insert_job(conn, dict(key=f"li:{n}", source="x", company="Co", role="Dev", status="skipped", score=float(n) if n else None), NOW + timedelta(minutes=n))
        conn.commit()
        conn.close()
        self.assertEqual(profileedit.current(self.home)["scores"], list(range(34, 4, -1)))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_score_line_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("score_line.mjs"))], input=scoreline.SCRIPT,
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_card_shares_no_id_with_the_jobs_page(self):
        """The styles of the Jobs page are on every page, so a shared id can hide a part of the card."""
        mine = set(re.findall(r' id="([\w-]+)"', lookcard.card(profileedit.current(self.home)["values"], {"word": True, "edits": False})))
        self.assertEqual(mine & set(re.findall(r"#([a-z][\w-]*)[^{};]*\{", dashboard._CSS)), set())

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_look_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("look_card.mjs"))], input=lookcard.SCRIPT,
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_imported_layout_is_a_choice_only_when_there_is_one(self):
        state = profileedit.current(self.home)
        self.assertNotIn("My imported layout", prefspage.render(state))
        state["look"]["word"] = True
        self.assertIn("My imported layout", prefspage.render(state))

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
