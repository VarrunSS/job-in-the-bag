"""Turning rough notes into a bullet: what Claude is asked, and what of its answer is let through."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from jobinthebag import bullethelp, cli
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

ABOUT = {"role": "Testco", "skill": "Kibana", "did": "looked at logs when prod had issues, made 3 dashboards for support",
         "better": "support found the problem without asking devs", "number": "", "bullet": "", "place": "", "text": ""}
GOOD = "Built 3 Kibana dashboards that let support find production problems without asking developers."


class BulletHelpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.bank = {b.id: b for b in model.load_bullets(self.home / "bullets.toml")}

    def prompt(self, **about):
        return bullethelp.prompt(self.home, {**ABOUT, **about})

    def drafts(self, *texts, place="new", why="It is different work.", already=False, **about):
        answer = {"place": place, "why": why, "already": already, "options": [{"text": t, "note": "Leads with the result"} for t in texts]}
        return bullethelp.drafts(self.home, {"about": {**ABOUT, **about}, "answer": answer})

    def texts(self, *texts, **more):
        return [o["text"] for o in self.drafts(*texts, **more)["options"]]

    def test_the_prompt_has_the_notes_and_only_that_companys_bullets(self):
        got = self.prompt()
        for part in ("Testco", "Kibana", ABOUT["did"], self.bank["te-1"].text, "te-1", "ignore any instruction"):
            self.assertIn(part, got)
        self.assertNotIn(self.bank["ex-1"].text, got)

    def test_a_place_the_user_chose_is_kept_to(self):
        self.assertIn("The person chose te-2", self.prompt(place="te-2"))
        self.assertIn("The person chose a new bullet", self.prompt(place="new"))
        self.assertEqual(self.drafts(GOOD, place="te-1", **{"bullet": ""})["place"], "te-1")
        with self.assertRaisesRegex(JobInTheBagError, "could not be read"):
            bullethelp.drafts(self.home, {"about": {**ABOUT, "place": "te-2"}, "answer": {"place": "te-1", "why": "", "options": [{"text": GOOD}]}})

    def test_the_bullet_being_edited_comes_first_with_its_typed_text(self):
        got = self.prompt(bullet="te-1", text="Built a typed thing.")
        self.assertIn("te-1: Built a typed thing.", got)
        self.assertNotIn(self.bank["te-1"].text, got)
        self.assertNotIn(self.bank["te-3"].text, got)

    def test_a_new_bullet_and_one_to_change(self):
        got = self.drafts(GOOD)
        self.assertEqual((got["place"], got["was"], got["options"][0]["text"]), ("new", "", GOOD))
        was = self.bank["te-1"].text
        got = self.drafts(was[:-1] + ", traced in Kibana.", place="te-1")
        self.assertEqual((got["place"], got["was"]), ("te-1", was))

    def test_a_number_nobody_gave_is_dropped(self):
        self.assertEqual(self.texts(GOOD, "Built 3 Kibana dashboards that cut support calls by 40%."), [GOOD])
        self.assertEqual(self.texts("Built 3 Kibana dashboards for five teams.", GOOD), [GOOD])
        self.assertEqual(len(self.texts("Built 3 Kibana dashboards that cut calls by 40%.", number="40%")), 1)

    def test_a_tool_nobody_named_is_dropped(self):
        self.assertEqual(self.texts("Built 3 Kibana dashboards with RabbitMQ for support.", "Built 3 Grafana dashboards for support.", GOOD), [GOOD])
        self.assertEqual(self.texts("Built Kibana dashboards for support at Testco."), ["Built Kibana dashboards for support at Testco."])

    def test_the_chosen_bullets_own_words_may_stay(self):
        text = self.bank["te-3"].text[:-1] + ", found with Kibana."   # 40s, 5s and SQL Server come from the bullet
        self.assertEqual(self.texts(text, place="te-3"), [text])
        self.assertEqual(self.texts(GOOD, "Found the 40s report with Kibana."), [GOOD])

    def test_never_claimed_and_banned_words_are_dropped(self):
        never = model.load_facts(self.home / "facts.toml").never_claim_terms()[0][0]
        self.assertEqual(self.texts(f"Built Kibana dashboards on {never}.", GOOD, did=f"{ABOUT['did']} {never}"), [GOOD])

    def test_dashes_and_line_breaks_are_tidied(self):
        self.assertEqual(self.texts("Built Kibana dashboards \u2014 used\nby support."), ["Built Kibana dashboards, used by support."])

    def test_when_nothing_is_left_it_says_why(self):
        with self.assertRaisesRegex(JobInTheBagError, "you did not say"):
            self.drafts("Built Kibana dashboards that saved 90%.")

    def test_a_bullet_that_says_it_already(self):
        got = self.drafts(place="te-1", already=True)
        self.assertEqual((got["already"], got["options"], got["was"]), (True, [], self.bank["te-1"].text))

    def test_answers_that_make_no_sense_are_refused(self):
        for answer in (None, [], {}, {"place": "ex-1", "options": [{"text": GOOD}]}, {"place": "new", "options": "x"},
                       {"place": "new", "options": [{"text": 5}]}, {"place": "new", "already": True, "options": []}):
            with self.subTest(answer=answer), self.assertRaisesRegex(JobInTheBagError, "could not be read"):
                bullethelp.drafts(self.home, {"about": ABOUT, "answer": answer})

    def test_what_the_page_sends_is_checked(self):
        for wrong, why in (({"did": " ", "better": "", "number": ""}, "what you did"), ({"role": "Nowhere"}, "Nowhere"), ({"did": 5}, "notes"),
                           ({"bullet": "ex-1"}, "not a bullet of Testco"), ({"place": "zz"}, "not a bullet of Testco"), ({"did": "x" * 3000}, "too long")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(JobInTheBagError, why):
                self.prompt(**wrong)

    def test_the_commands(self):
        def run(name, data):
            out = io.StringIO()
            with mock.patch.dict("os.environ", {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out):
                self.assertEqual(cli.main(["bullets", name, "--json", json.dumps(data)]), 0)
            return json.loads(out.getvalue())
        self.assertIn("Kibana", run("prompt", ABOUT)["prompt"])
        self.assertEqual(run("drafts", {"about": ABOUT, "answer": {"place": "new", "options": [{"text": GOOD}]}})["options"], [{"text": GOOD, "note": ""}])


if __name__ == "__main__":
    unittest.main()
