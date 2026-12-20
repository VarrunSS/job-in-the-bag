import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

from jobinthebag import cli, db, outcomes, stats
from jobinthebag.config import db_path
from jobinthebag.errors import WorkflowError
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


class StatsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.n = 0

    def applied(self, score, replies=(), track="A", source="email_alerts", date="2026-12-01", tailored=True,
                fix=False, review=False):
        """A job that was applied to, with the later outcomes in `replies`."""
        self.n += 1
        key = f"mn:{self.n}"
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key=key, source=source, company=f"Co{self.n}", role="Engineer", track=track,
                                 score=score), NOW)
        if tailored:
            for st in ("tailored", "needs_review" if review else "ready", "exported"):
                db.set_status(conn, key, st, "t", 1, NOW)
        if fix:
            db.create_action(conn, 1, "fix", {"key": key}, NOW)
        conn.commit()
        conn.close()
        outcomes.mark(self.home, key, "applied", date, now=NOW)
        for r in replies:
            outcomes.mark(self.home, key, r, now=NOW)
        return key

    def band(self, data, label):
        return next(b for b in data["by_band"] if b["label"] == label)


class RatesAndGroups(StatsCase):
    def test_compute_from_matches_compute(self):
        from jobinthebag.config import load_profile
        self.applied(90, ["replied"])
        self.applied(75)
        conn = db.connect(db_path(self.home))
        try:
            got = stats.compute_from(conn, load_profile(self.home))
        finally:
            conn.close()
        self.assertEqual(got, stats.compute(self.home))

    def test_rates_and_breakdowns(self):
        self.applied(90, ["replied", "interview"])
        self.applied(90, ["rejected"])
        self.applied(75, ["replied", "rejected"], track="B", source="greenhouse")
        self.applied(75)
        self.applied(60, ["interview", "offer"], fix=True)
        self.applied(30, tailored=False)
        d = stats.compute(self.home)
        t = d["totals"]
        self.assertEqual((t["applied"], t["responded"], t["interviews"]), (6, 3, 2))
        self.assertEqual(t["response_rate"], 0.5)
        self.assertEqual([b["label"] for b in d["by_band"]], ["under 55", "55 to 69", "70 to 84", "85 and up"])
        self.assertEqual([b["applied"] for b in d["by_band"]], [1, 1, 2, 2])
        top = self.band(d, "85 and up")
        self.assertEqual((top["responded"], top["interviews"], top["response_rate"]), (1, 1, 0.5))
        # a reply then a rejection still counts as a reply
        self.assertEqual(self.band(d, "70 to 84")["responded"], 1)
        self.assertEqual({r["name"]: r["applied"] for r in d["by_track"]}, {"A": 5, "B": 1})
        self.assertEqual({r["name"]: r["applied"] for r in d["by_source"]}, {"email_alerts": 5, "greenhouse": 1})
        paths = {r["name"]: r["applied"] for r in d["by_path"]}
        self.assertEqual(paths, {"send first time": 4, "after a fix round": 1, "not tailored here": 1})

    def test_needs_review_then_sent_anyway_path(self):
        self.applied(80, review=True)
        paths = {r["name"]: r["applied"] for r in stats.compute(self.home)["by_path"]}
        self.assertEqual(paths, {"needs_review, sent anyway": 1})

    def test_unscored_band_and_since(self):
        self.applied(None)
        self.applied(80, date="2026-11-01")
        self.assertEqual(stats.compute(self.home)["totals"]["applied"], 2)
        d = stats.compute(self.home, stats.parse_since("2026-12-01"))
        self.assertEqual(d["totals"]["applied"], 1)
        self.assertEqual(d["by_band"][-1]["label"], "unscored")

    def test_funnel(self):
        self.applied(80)
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:x", source="manual", company="Zed", role="Intern"), NOW)
        db.set_status(conn, "mn:x", "dropped", "excluded title word (intern)", 1, NOW)
        db.insert_job(conn, dict(key="mn:y", source="manual", company="Yco", role="QA"), NOW)
        db.set_status(conn, "mn:y", "judge", "title has qa", 1, NOW)
        db.set_status(conn, "mn:y", "dropped", "mostly test automation", 1, NOW)
        db.insert_job(conn, dict(key="mn:z", source="manual", company="Zed", role="Intern"), NOW)
        db.set_status(conn, "mn:z", "dropped", "duplicate of mn:x", 1, NOW)
        conn.commit()
        conn.close()
        f = stats.compute(self.home)["funnel"]
        self.assertEqual((f["collected"], f["dropped_total"], f["scored"], f["tailored"], f["ready"],
                          f["exported"], f["applied"]), (4, 3, 1, 1, 1, 1, 1))
        self.assertEqual(f["dropped"], {"excluded title word": 1, "judge": 1, "duplicate": 1})

    def test_text_and_json_output(self):
        self.applied(80, ["replied"])
        d = stats.compute(self.home)
        text = stats.render_text(d)
        for part in ("Applications: 1, replied 1 (100%)", "Score band", "Verdict path", "Funnel", "Suggestions",
                     "never changes your profile"):
            self.assertIn(part, text)
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        try:
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.main(["stats", "--json", "--since", "2026-01-01"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["totals"]["applied"], 1)
            with self.assertRaises(WorkflowError):
                stats.parse_since("yesterday")
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME")
            else:
                os.environ["JOBINTHEBAG_HOME"] = old

    def test_empty_database(self):
        d = stats.compute(self.home)
        self.assertEqual(d["totals"]["applied"], 0)
        self.assertIn("No applications are recorded yet", stats.render_text(d))


class Suggestions(StatsCase):
    def fill(self, score, n, replies):
        for i in range(n):
            self.applied(score, ["replied"] if i < replies else [])

    def test_suggests_raising_the_tailor_threshold_for_a_weak_slice(self):
        self.fill(72, 18, 1)       # 70 to 74: 1 reply in 18
        self.fill(80, 20, 8)       # 75 to 84: strong enough
        self.fill(90, 16, 8)       # best band, 50%
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [
            "Consider raising thresholds.tailor from 70 to 75: jobs scoring 70 to 74 got 1 reply from 18 applications."])
        self.assertIn("Consider raising thresholds.tailor", stats.render_text(d))

    def test_whole_band_when_the_weak_part_is_not_just_the_bottom_slice(self):
        self.fill(72, 15, 5)       # the bottom slice alone is not weak enough (33%)
        self.fill(80, 16, 1)
        self.fill(90, 16, 8)       # best band, 50%
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [
            "Consider raising thresholds.tailor from 70 to 85: jobs scoring 70 to 84 got 6 replies from 31 applications."])

    def test_shortlist_band(self):
        self.fill(57, 15, 0)
        self.fill(90, 15, 6)
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [
            "Consider raising thresholds.shortlist from 55 to 60: jobs scoring 55 to 59 got 0 replies from 15 applications."])

    def test_no_suggestion_when_bands_are_close(self):
        self.fill(72, 15, 5)
        self.fill(90, 15, 6)
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [])
        self.assertIn("No threshold change suggested", d["suggestion_note"])

    def test_too_little_data_says_so(self):
        self.fill(72, 14, 0)
        self.fill(90, 14, 7)
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [])
        self.assertIn("Too little data", d["suggestion_note"])
        self.assertIn("15 applications", d["suggestion_note"])
        self.assertIn("Too little data", stats.render_text(d))

    def test_one_band_with_enough_data_has_nothing_to_compare(self):
        self.fill(72, 15, 0)
        d = stats.compute(self.home)
        self.assertEqual(d["suggestions"], [])
        self.assertIn("nothing to compare", d["suggestion_note"])

    def test_min_sample_comes_from_the_profile(self):
        prof = self.home / "profile.toml"
        prof.write_text(prof.read_text(encoding="utf-8") + "\n[stats]\nmin_sample = 4\n", encoding="utf-8")
        self.fill(72, 4, 0)
        self.fill(90, 4, 2)
        d = stats.compute(self.home)
        self.assertEqual(d["min_sample"], 4)
        self.assertEqual(len(d["suggestions"]), 1)

    def test_profile_is_never_changed(self):
        before = (self.home / "profile.toml").read_text(encoding="utf-8")
        self.fill(72, 18, 0)
        self.fill(90, 16, 8)
        stats.compute(self.home)
        self.assertEqual((self.home / "profile.toml").read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
