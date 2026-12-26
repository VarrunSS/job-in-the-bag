"""The most bullets of each company on one resume: kept in bullets.toml, recommended for 2 pages, enforced on new plans."""
import copy
import tempfile
import tomllib
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import bulletedit
from jobinthebag.config import load_profile, track_json_path
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import fit, model, tracer
from jobinthebag.resume.model import Bullet
from jobinthebag.resume.validate import validate_profile_data
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 27, 9, 0, tzinfo=UTC)
WORDS = ("billing search login payroll ledger parser mailer router cache queue report export import audit backup "
         "calendar camera catalog checkout invoice pricing shipping stock tickets widgets").split()


def bank(**counts):
    """Bullets of two lines each, no two alike."""
    return [Bullet(id=f"{role}-{i}", role=role, text=" ".join(f"{w}{role}{i}" for w in WORDS)[:150], tracks=["A"])
            for role, n in counts.items() for i in range(n)]


def track(*roles):
    return {"basics": {"name": "Alex", "label": "Engineer", "summary": "Builds things. " * 20},
            "skills": [{"name": "Backend", "keywords": ["C#"] * 20}],
            "work": [{"name": r, "position": "Engineer", "startDate": f"{2024 - 2 * i}-01", "highlights": ["x" * 150]}
                     for i, r in enumerate(roles)]}


class RecommendTest(unittest.TestCase):
    def test_a_long_history_is_cut_to_two_pages_with_the_recent_jobs_first(self):
        roles = ("One", "Two", "Three", "Four", "Five", "Six")
        t, b = track(*roles), bank(**dict.fromkeys(roles, 20))
        most = fit.recommend(t, b, "A")
        self.assertEqual(sorted(most.values(), reverse=True), list(most.values()))
        self.assertGreater(most["One"], most["Six"])
        self.assertLessEqual(fit.longest_pages(t, b, "A", most), 2)
        self.assertGreater(fit.longest_pages(t, b, "A", {r: n + 2 for r, n in most.items()}), 2)

    def test_the_newest_job_comes_first_wherever_it_is_listed(self):
        t = track("Old", "New")
        t["work"][0]["startDate"], t["work"][1]["startDate"] = "2001-01", "2024-01"
        most = fit.recommend(t, bank(Old=30, New=30), "A")
        self.assertGreaterEqual(most["New"], most["Old"])

    def test_no_company_is_recommended_more_than_eight(self):
        self.assertEqual(fit.recommend(track("One"), bank(One=20), "A"), {"One": 8})

    def test_the_longest_bullets_are_what_must_fit(self):
        t, b = track("One", "Two", "Three", "Four"), bank(One=20, Two=20, Three=20, Four=20)
        longer = [Bullet(**{**vars(x), "text": x.text + " " + x.text[::-1] + " more"}) for x in b]
        self.assertLess(sum(fit.recommend(t, longer, "A").values()), sum(fit.recommend(t, b, "A").values()))

    def test_a_short_resume_leaves_room_for_bullets_to_come(self):
        t, b = track("One", "Two", "Three"), bank(One=2, Two=3)
        self.assertEqual(fit.recommend(t, b, "A"), {"One": 6, "Two": 5})
        roles = [f"R{i}" for i in range(7)]
        t, b = track(*roles), bank(**dict.fromkeys(roles, 2))
        most = fit.recommend(t, b, "A")
        self.assertTrue(all(n >= 2 for n in most.values()))
        self.assertLessEqual(fit.longest_pages(t, bank(**most), "A", {}), 2)     # once there are that many

    def test_bullets_of_another_track_do_not_count(self):
        b = bank(One=9, Two=1)
        for x in b[:9]:
            x.tracks = ["B"]
        self.assertEqual(list(fit.recommend(track("One", "Two"), b, "A")), ["Two"])

    def test_wordings_of_one_achievement_count_once(self):
        text = "Cut the median response time of the pricing service by caching tariff lookups in Redis"
        b = [Bullet(id="a", role="One", text=text + "."), Bullet(id="b", role="One", text=text + " and moving reports.")]
        one = fit.longest_pages(track("One"), b[1:], "A", {})
        self.assertEqual(fit.longest_pages(track("One"), b, "A", {}), one)

    def test_every_company_keeps_one(self):
        roles = [f"R{i}" for i in range(30)]
        self.assertEqual(set(fit.recommend(track(*roles), bank(**dict.fromkeys(roles, 3)), "A").values()), {1})


class LimitsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = copy_home(Path(tmp.name))
        self.file = self.home / "bullets.toml"

    def save(self, most):
        return bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"most": most}, NOW)

    def test_save_change_remove_and_undo(self):
        before = self.file.read_bytes()
        self.assertEqual(model.load_most(self.file), {})
        self.assertEqual(self.save({"A": {"Examplecorp": 3}}), "saved: at most 3 bullets for Examplecorp")
        self.assertEqual(model.load_most(self.file), {"A": {"Examplecorp": 3}})
        first = self.file.read_bytes()
        self.assertTrue(first.startswith(before.rstrip()))
        self.assertIn("bullet limits", bulletedit.current(self.home)["last_save"])
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), before)
        self.save({"A": {"Examplecorp": 1, "Testco": 2}})
        self.assertEqual(self.save({"A": {"Examplecorp": None}}), "saved: no limit for Examplecorp")
        self.assertEqual(model.load_most(self.file), {"A": {"Testco": 2}})
        self.assertEqual(self.save({"A": {"Testco": 2}}), "no changes to save")
        self.assertIn("2 companies", self.save({"A": {"Examplecorp": 1, "Testco": 1}}))

    def test_bullets_can_still_be_changed_after_a_limit(self):
        self.save({"A": {"Examplecorp": 3}})
        b = model.load_bullets(self.file)[0]
        bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"delete": b.id}, NOW)
        self.assertEqual(model.load_most(self.file), {"A": {"Examplecorp": 3}})

    def test_refusals(self):
        before = self.file.read_bytes()
        for most in ({}, [], {"A": {}}, {"A": 3}, {"Z": {"Examplecorp": 3}}, {"A": {"Nobody": 3}}, {"A": {"Examplecorp": 0}},
                     {"A": {"Examplecorp": True}}, {"A": {"Examplecorp": 2.5}}, {"A": {"Examplecorp": "3"}}, {"A": {"Examplecorp": 99}}):
            with self.subTest(most=most), self.assertRaises(JobInTheBagError):
                self.save(most)
        self.assertEqual(self.file.read_bytes(), before)

    def test_a_broken_file_says_so(self):
        for bad in ("most = 3", "[most]\nA = 3", "[most.A]\nExamplecorp = 0", "[most.A]\nExamplecorp = true"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ResumeError, "most"):
                model.most_from(tomllib.loads(bad), self.file)

    def test_a_company_that_is_not_there_is_a_warning(self):
        with open(self.file, "a", encoding="utf-8") as f:
            f.write("\n[most.A]\nNobody = 3\n")
        self.assertTrue(any(level == "warn" and "Nobody" in m for level, m in validate_profile_data(self.home)))

    def test_the_page_knows_the_limits_and_what_is_recommended(self):
        self.save({"A": {"Examplecorp": 3}})
        got = bulletedit.current(self.home)["limits"]["A"]
        self.assertEqual(got["most"], {"Examplecorp": 3})
        self.assertEqual(set(got["fits"]), {b.role for b in model.load_bullets(self.file)})
        self.assertLess(got["pages"], 2)


class EnforceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = copy_home(Path(tmp.name))
        self.track = model.load_track(track_json_path(home, load_profile(home).tracks[0]))
        self.bullets, self.facts = model.load_bullets(home / "bullets.toml"), model.load_facts(home / "facts.toml")
        self.plan = {"track": "A", "headline": "Engineer", "summary": "Engineer.", "skills": {"Backend": ["C#"]},
                     "roles": {"Examplecorp": [{"id": b.id} for b in self.bullets if b.role == "Examplecorp"][:3]}, "keywords": []}

    def fails(self, most, plan=None):
        rep = tracer.run_checks(self.track, plan or self.plan, self.bullets, self.facts, most=most)
        return [r.detail for r in rep.results if r.name == "bullet-limit" and r.level == "FAIL"]

    def test_too_many_is_refused(self):
        self.assertEqual(self.fails(None), [])
        self.assertEqual(self.fails({"Examplecorp": 3}), [])
        self.assertIn("Examplecorp has 3 bullets and may have at most 2", self.fails({"Examplecorp": 2})[0])

    def test_the_base_bullets_of_a_role_left_out_count(self):
        t = next(w for w in self.track["work"] if w["name"] == "Testco")
        t["highlights"] = ["One.", "Two.", "Three."]
        self.assertIn("Testco", self.fails({"Testco": 1})[0])

    def test_a_role_the_bank_has_nothing_for_cannot_be_cut(self):
        self.track = copy.deepcopy(self.track)
        self.track["work"].append({"name": "Oldco", "position": "Dev", "startDate": "2001", "highlights": ["One.", "Two."]})
        self.assertEqual(self.fails({"Oldco": 1}), [])


if __name__ == "__main__":
    unittest.main()
