"""The desktop app's page: what it lets the framed page ask for. app_page.mjs runs its script."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from jobinthebag import dashboard

PAGE = (Path(__file__).resolve().parent.parent / "app" / "dashboard-app.html").read_text(encoding="utf-8")


class AppPageTest(unittest.TestCase):
    def listed(self, name):
        return re.findall(r'"([^"]+)"', re.search(rf"const {name} = \[([^\]]*)\];", PAGE).group(1))

    def test_tabs_match_the_engine(self):
        self.assertEqual(tuple(self.listed("VIEWS")), dashboard.APP_VIEWS)
        shown = dict(re.findall(r'data-view="([a-z]+)"[^>]*>(\w+)', PAGE))
        self.assertEqual(shown, {"jobs": "Jobs", "resume": "Resume", "gaps": "Gaps", "preferences": "Preferences"})

    def test_the_follow_up_days_match_the_engine(self):
        self.assertIn(f'["mark-stale", "--days", "{dashboard.FOLLOW_UP_DAYS}"]', PAGE)
        self.assertIn(f"more than {dashboard.FOLLOW_UP_DAYS} days", PAGE)

    def test_what_can_be_saved(self):
        table = re.search(r"const SAVES = \{([^}]*)\};", PAGE).group(1)
        self.assertEqual(dict(re.findall(r'(\w+): "(\w+)"', table)), {"preferences": "profile", "resume": "resume", "bullets": "bullets", "facts": "facts", "gaps": "gaps", "setup": "setup"})

    def test_runs_no_shell_and_never_accepts_changed_data(self):
        code = re.sub(r"^\s*//.*$", "", PAGE, flags=re.M)
        self.assertNotRegex(code, r"shell:\s*true\s*[,}]")
        self.assertNotIn("accept-data-change", PAGE)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_behaviour(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("app_page.mjs"))],
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_no_en_or_em_dashes(self):
        self.assertIsNone(re.search("[\u2013\u2014]", PAGE))


if __name__ == "__main__":
    unittest.main()
