"""The optional recheck: [review] recheck = "always" | "low_score" | "never"."""
import json
import unittest

from jobinthebag import config, db
from jobinthebag.config import db_path, job_work_dir
from jobinthebag.errors import ProfileError
from tests.test_tailoring_workflow import FIXED, SEND, TailorCase


class ReviewConfig(unittest.TestCase):
    def test_missing_table_means_low_score(self):
        self.assertEqual(config.parse_profile({}).review.recheck, "low_score")
        self.assertEqual(config.Review().recheck, "low_score")

    def test_each_value_is_accepted(self):
        for mode in ("always", "low_score", "never"):
            self.assertEqual(config.parse_profile({"review": {"recheck": mode}}).review.recheck, mode)

    def test_invalid_value_is_a_clear_error(self):
        for bad in ("sometimes", "", "Always"):
            with self.assertRaises(ProfileError) as cm:
                config.parse_profile({"review": {"recheck": bad}})
            self.assertIn("review.recheck must be one of", str(cm.exception))
            self.assertIn("low_score", str(cm.exception))
        for bad in (3, True):
            with self.assertRaises(ProfileError):
                config.parse_profile({"review": {"recheck": bad}})


class RecheckModes(TailorCase):
    def set_mode(self, mode):
        p = self.home / "profile.toml"
        text = p.read_text(encoding="utf-8")
        if mode is None:                      # no [review] table at all
            text = text.replace('[review]\nrecheck = "always"', "")
        else:
            text = text.replace('recheck = "always"', f'recheck = "{mode}"')
        p.write_text(text, encoding="utf-8")

    def events(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return [(r["kind"], json.loads(r["data"])) for r in
                    conn.execute("SELECT kind, data FROM events WHERE key = ? ORDER BY id", (key,))]
        finally:
            conn.close()

    def after_fix(self, score, mode, tailor_threshold=None):
        """Run tailor, a critique with `score` asking for a fix, and the fix. Returns (key, message)."""
        self.setUp()                           # a fresh profile folder for every call
        self.set_mode(mode)
        if tailor_threshold:
            p = self.home / "profile.toml"
            p.write_text(p.read_text(encoding="utf-8").replace("tailor = 70", f"tailor = {tailor_threshold}"),
                         encoding="utf-8")
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": score, "verdict": "fix", "fixes": ["Shorten the summary"], "gaps": []})
        f = self.nxt()
        self.assertEqual(f["action"], "fix")
        return key, self.submit(f, self.plan_result(f, FIXED))

    def assert_rechecked(self, key):
        self.assertEqual(self.job(key)["status"], "tailored")
        self.assertEqual(self.nxt()["action"], "recheck")

    def assert_skipped(self, key, score, mode):
        j = self.job(key)
        self.assertEqual(j["status"], "ready")
        self.assertIn(f"recheck skipped: first critique score {score}", j["reason"])
        self.assertIn(f"(review.recheck = {mode})", j["reason"])
        self.assertEqual(self.nxt()["action"], "report")      # no recheck action was opened
        notes = json.loads((job_work_dir(self.home, key) / "ready-notes.json").read_text(encoding="utf-8"))
        self.assertTrue(any("recheck skipped" in n for n in notes["notes"]))

    def test_always_rechecks_above_and_below(self):
        for score in (90, 40):
            with self.subTest(score=score):
                key, msg = self.after_fix(score, "always")
                self.assertIn("recheck next", msg)
                self.assert_rechecked(key)
                self.submit(self.nxt(), SEND)
                self.assertEqual(self.job(key)["status"], "ready")

    def test_low_score_skips_at_or_above_the_threshold(self):
        for score in (70, 78):
            with self.subTest(score=score):
                key, msg = self.after_fix(score, "low_score")
                self.assertIn("recheck skipped", msg)
                self.assert_skipped(key, score, "low_score")
                self.assertIn(f"{score} >= 70", self.job(key)["reason"])

    def test_low_score_rechecks_below_the_threshold(self):
        key, msg = self.after_fix(69, "low_score")
        self.assertIn("recheck next", msg)
        self.assert_rechecked(key)

    def test_missing_review_table_is_low_score(self):
        key, _ = self.after_fix(85, None)
        self.assert_skipped(key, 85, "low_score")
        key2, _ = self.after_fix(50, None)
        self.assert_rechecked(key2)

    def test_never_skips_above_and_below(self):
        for score in (95, 30):
            with self.subTest(score=score):
                key, msg = self.after_fix(score, "never")
                self.assertIn("recheck skipped", msg)
                self.assert_skipped(key, score, "never")

    def test_threshold_follows_the_profile(self):
        key, _ = self.after_fix(75, "low_score", 80)         # 75 is below the raised threshold of 80
        self.assert_rechecked(key)

    def test_skipped_recheck_costs_nothing_and_is_reported(self):
        key, _ = self.after_fix(80, "low_score")
        rep = self.nxt()
        self.assertEqual(rep["action"], "report")
        self.assertIn("Tailoring: started 1, ready 1, needs review 0, exported 0, recheck skipped 1", rep["text"])
        self.assertIn("note: recheck skipped", rep["text"])
        self.assertIn("Estimated model cost this run: $1.05", rep["text"])   # 0.60 + 0.15 + 0.30, no recheck
        self.assertEqual(self.job(key)["status"], "ready")

    def test_skipped_recheck_still_renders_with_auto_export(self):
        self.auto_export = True
        self.setUp()
        self.set_mode("never")
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": 80, "verdict": "fix", "fixes": ["x"], "gaps": []})
        f = self.nxt()
        msg = self.submit(f, self.plan_result(f, FIXED), render_kw=_kw())
        self.assertIn("exported", msg)
        self.assertEqual(self.job(key)["status"], "exported")


def _kw():
    from tests.resume_fixtures import FakeRunner, render_kw
    return render_kw(FakeRunner())


if __name__ == "__main__":
    unittest.main()
