"""Long lists on the Bullets, Facts and Gaps pages show ten rows and scroll, so what is below them stays in reach."""
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import bulletedit, bulletspage, db, factsedit, factspage, gaps, gapsedit, gapspage
from jobinthebag.config import db_path
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs Node.js")
class LongListsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def check(self, html):
        r = subprocess.run([NODE, str(Path(__file__).with_name("long_lists.mjs"))], input=html, capture_output=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_facts(self):
        state = factsedit.current(self.home)
        state["skills"] = [{**state["skills"][0], "name": f"Tool {i}"} for i in range(14)]
        self.check(factspage.render(state))

    def test_bullets(self):
        state = bulletedit.current(self.home)
        first, other = state["roles"][0]["name"], state["roles"][1]["name"]
        state["bullets"] = [{**state["bullets"][0], "id": f"b-{i}", "role": first if i < 14 else other} for i in range(16)]
        state["groups"] = [[b["id"]] for b in state["bullets"]]
        self.check(bulletspage.render(state))

    def test_gaps(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, {"key": "t:1", "source": "test", "company": "Acme", "role": "Dev", "status": "ready"}, NOW)
        gaps.collect(conn, "t:1", [{"topic": f"Topic {i}", "text": f"No {i}"} for i in range(17)], NOW)
        for i in range(2):
            gaps.set_status(conn, f"Topic {i}", "skipped", NOW)
        conn.close()
        self.check(gapspage.render(gapsedit.current(self.home, NOW)))


if __name__ == "__main__":
    unittest.main()
