import copy
import unittest

from jobinthebag.resume import base, model
from jobinthebag.resume.model import Bullet
from tests.resume_fixtures import load_example

BANK = [Bullet("ex-1", "Examplecorp", "Built the billing API."), Bullet("ex-2", "Examplecorp", "Cut costs by 40%."),
        Bullet("te-1", "Testco", "Ran the help desk.")]


def job(name="Examplecorp", **more):
    return {"name": name, "position": "Engineer", "startDate": "2020"} | more


def track(*work, **more):
    return {"basics": {"name": "Sam Example", "label": "Engineer", "summary": "Builds things."}, "work": list(work), **more}


def texts(work, bank=BANK):
    return base.fill(track(work), bank)["work"][0]["highlights"]


class Fill(unittest.TestCase):
    def test_ids_take_the_text_of_the_bank(self):
        w = job(bullets=["ex-2", "ex-1"], highlights=["Old words."])
        self.assertEqual(texts(w), ["Cut costs by 40%.", "Built the billing API."])
        self.assertNotIn("bullets", base.fill(track(w), BANK)["work"][0])

    def test_a_missing_id_is_skipped(self):
        self.assertEqual(texts(job(bullets=["gone", "ex-1", "te-1"])), ["Built the billing API."])

    def test_a_merged_id_finds_its_bullet(self):
        bank = [Bullet("ex-1", "Examplecorp", "Built the billing API.", merged=["ex-3"])]
        self.assertEqual(texts(job(bullets=["ex-3"]), bank), ["Built the billing API."])
        self.assertEqual(texts(job(bullets=["ex-3", "ex-1"]), bank), ["Built the billing API."])

    def test_old_lines_match_by_text_and_company(self):
        w = job(highlights=["Built the  billing\nAPI.", "Ran the help desk.", "Something else."])
        self.assertEqual([x["id"] for x in base.lines(w, BANK)], ["ex-1", "", ""])
        self.assertEqual([x["text"] for x in base.lines(w, BANK)], w["highlights"])

    def test_a_repeated_old_line_is_not_lost(self):
        w = job(highlights=["Built the billing API.", "Built the billing API."])
        self.assertEqual([x["id"] for x in base.lines(w, BANK)], ["ex-1", ""])

    def test_text_entries_stay(self):
        self.assertEqual(texts(job(bullets=[{"text": "Ran the help desk."}, "ex-1"])), ["Ran the help desk.", "Built the billing API."])

    def test_fill_changes_nothing_else(self):
        example, bank = load_example()[:2]
        before = copy.deepcopy(example)
        self.assertEqual(base.fill(example, bank), before)
        self.assertEqual(example, before)
        self.assertFalse(base.edited(example))

    def test_hidden_sections_go(self):
        t = track(job(), projects=[{"name": "Planner"}], education=[{"institution": "Example University"}],
                  sections=[{"name": "Languages", "lines": ["French"]}, {"name": "Awards", "lines": ["One"]}],
                  meta={"hidden": ["projects", "section:Languages"]})
        got = base.fill(t, BANK)
        self.assertNotIn("projects", got)
        self.assertEqual([s["name"] for s in got["sections"]], ["Awards"])
        self.assertIn("education", got)
        self.assertEqual(len(base.fill(t, BANK, hidden=True)["sections"]), 2)
        self.assertTrue(base.edited(t))


class Problems(unittest.TestCase):
    def test_good_ones_pass(self):
        t = track(job(bullets=["ex-1", {"text": "Ran it."}]), meta={"order": ["summary", "gone"], "hidden": ["education"],
                                                                   "word": {"import": "ab", "parts": ["contact"]}})
        self.assertEqual(model.track_problems(t), [])

    def test_bad_ones_are_named(self):
        for bullets in ("ex-1", [""], [{"text": " "}], [{"words": "x"}], [3]):
            self.assertTrue(any("bullets" in p for p in model.track_problems(track(job(bullets=bullets)))), bullets)
        for meta in ({"order": "summary"}, {"hidden": [1]}, {"hidden": ["summary"]}, {"hidden": ["skills"]}, {"hidden": ["experience"]},
                     {"word": []}, {"word": {"import": 1, "parts": []}}, {"word": {"import": "a"}}):
            self.assertTrue(model.track_problems(track(job(), meta=meta)), meta)


if __name__ == "__main__":
    unittest.main()
