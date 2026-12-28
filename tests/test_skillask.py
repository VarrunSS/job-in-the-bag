"""A bullet that names a skill the facts do not have: the save says what to ask, and a yes saves both files or neither."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import bulletedit, cli, db, factsedit, gaps, gapsedit, skillask
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 28, 9, 30, 5, tzinfo=UTC)
TEXT = "Traced production issues with kibana."
YES = {"word": "kibana", "name": "Kibana", "roles": ["Testco"]}


class SkillAskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.files = [self.home / "facts.toml", self.home / "bullets.toml"]

    def read(self):
        return [f.read_bytes() for f in self.files]

    def facts(self):
        return model.load_facts(self.files[0])

    def bank(self):
        return {b.id: b for b in model.load_bullets(self.files[1])}

    def save(self, changes, now=NOW):
        return bulletedit.save(self.home, bulletedit.current(self.home)["base"], changes, now)

    def add(self, text=TEXT, learn=None, role="Testco", skills=()):
        value = {"role": role, "text": text, "skills": list(skills), "tags": [], "tracks": ["A"]}
        return self.save({"add": value, **({"learn": learn} if learn else {})})

    def asked(self, act):
        before = self.read()
        with self.assertRaises(skillask.NeedsSkill) as e:
            act()
        self.assertEqual(self.read(), before)
        return e.exception.ask

    def refused(self, act, pattern):
        before = self.read()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            act()
        self.assertNotIsInstance(e.exception, skillask.NeedsSkill)
        self.assertEqual(self.read(), before)

    def test_an_unknown_skill_is_asked_about(self):
        self.assertEqual(self.asked(self.add), [{"word": "kibana", "name": "Kibana", "kind": "new", "role": "Testco", "at": [], "can_skip": False}])

    def test_words_of_one_name_are_one_question(self):
        self.add("Cut PR review time for two teams.")   # saved, with nothing to ask
        got = self.asked(lambda: self.add("Set up Google Analytics and kibana for the site."))
        self.assertEqual([a["name"] for a in got], ["Google Analytics", "Kibana"])

    def test_a_skill_of_another_company_or_only_working(self):
        [redis] = self.asked(lambda: self.add("Cached lookups in Redis."))
        self.assertEqual((redis["kind"], redis["name"], redis["at"]), ("role", "Redis", ["Examplecorp"]))
        [ps] = self.asked(lambda: self.add("Wrote PowerShell scripts for releases."))
        self.assertEqual((ps["kind"], ps["name"]), ("depth", "PowerShell"))

    def test_a_skill_label_is_asked_about_too(self):
        [got] = self.asked(lambda: self.add("Traced production issues.", skills=["kibana"]))
        self.assertEqual((got["word"], got["kind"]), ("kibana", "new"))
        self.add("Traced production issues.", [YES], skills=["kibana"])
        self.assertIn(["Kibana"], [b.skills for b in self.bank().values()])

    def test_what_a_yes_cannot_fix_is_said_first(self):
        self.refused(lambda: self.add("Traced issues with kibana \u2014 daily."), "dash")
        never = self.facts().never_claim_terms()[0][0]
        self.refused(lambda: self.add(f"Traced issues with kibana and {never}."), "never-claim list")

    def test_yes_saves_the_skill_and_the_bullet(self):
        said = self.add(learn=[{**YES, "roles": ["Testco", "Examplecorp"]}])
        self.assertIn("added Kibana to your skills", said)
        skill = self.facts().skills["Kibana"]
        self.assertEqual((skill.depth, skill.roles), ("strong", ["Testco", "Examplecorp"]))
        new = list(self.bank().values())[-1]
        self.assertEqual((new.text, new.skills), ("Traced production issues with Kibana.", ["Kibana"]))

    def test_the_bullets_company_is_always_included(self):
        self.add(learn=[{**YES, "roles": []}])
        self.assertEqual(self.facts().skills["Kibana"].roles, ["Testco"])

    def test_yes_for_another_company_and_for_working_knowledge(self):
        self.add("Cached lookups in Redis.", [{"word": "Redis", "name": "Redis", "roles": []}])
        self.assertEqual(self.facts().skills["Redis"].roles, ["Examplecorp", "Testco"])
        self.add("Wrote PowerShell scripts for releases.", [{"word": "PowerShell", "name": "PowerShell", "roles": []}])
        self.assertEqual(self.facts().skills["PowerShell"].depth_in("Testco"), "strong")

    def test_a_name_that_holds_the_word_is_not_doubled(self):
        self.add("Set up Elastic Kibana for support.", [{"word": "Elastic Kibana", "name": "Elastic Kibana", "roles": []}])
        self.assertIn("Set up Elastic Kibana for support.", [b.text for b in self.bank().values()])
        self.assertEqual(skillask.respell("Used Elastic kibana.", "kibana", "Elastic Kibana"), "Used Elastic Kibana.")
        self.assertEqual(skillask.respell("Used kibana, not kibanas.", "kibana", "Kibana"), "Used Kibana, not kibanas.")

    def test_editing_and_merging_ask_too(self):
        b = self.bank()["te-1"]
        value = {"id": b.id, "text": b.text[:-1] + ", watched in kibana.", "skills": b.skills, "tags": b.tags, "tracks": b.tracks}
        self.assertEqual([a["name"] for a in self.asked(lambda: self.save({"edit": value}))], ["Kibana"])
        self.assertIn("changed a bullet of Testco", self.save({"edit": value, "learn": [YES]}))
        self.assertEqual(self.bank()["te-1"].skills, [*b.skills, "Kibana"])
        two = {k: v for k, v in value.items() if k != "id"} | {"ids": ["te-2", "te-3"], "text": "Tuned reports with grafana."}
        self.assertEqual([a["name"] for a in self.asked(lambda: self.save({"merge": two}))], ["Grafana"])

    def test_a_bad_yes_is_refused(self):
        for learn, why in (([{**YES, "name": " "}], "name"), ([{**YES, "roles": ["Nowhere"]}], "Nowhere"), ("x", "skills to add"),
                           ([{"word": "kibana"}], "skills to add"), ([{"word": "kibana", "skill": True}], "skills to add"),
                           ([{**YES, "name": self.facts().never_claim_terms()[0][0]}], "never-claim")):
            with self.subTest(learn=learn):
                self.refused(lambda learn=learn: self.add(learn=learn), why)
        self.refused(lambda: self.save({"delete": "te-1", "learn": [YES]}), "send one")

    NOT = {"word": "London", "skill": False}
    PLACE = "Moved the booking site with the London team."

    def test_only_a_word_that_is_no_known_technology_can_be_marked_as_not_a_skill(self):
        got = self.asked(lambda: self.add("Moved Canary Wharf sites to kibana."))
        self.assertEqual([(a["word"], a["can_skip"]) for a in got], [("Canary Wharf", True), ("kibana", False)])
        self.refused(lambda: self.add(learn=[{"word": "kibana", "skill": False}]), "kibana is a known technology")
        self.refused(lambda: self.add("Cached lookups in Redis.", [{"word": "Redis", "skill": False}]), "Redis")

    def test_not_a_skill_saves_the_bullet_as_it_is_and_keeps_the_word(self):
        skills = self.facts().skills
        self.assertTrue(self.asked(lambda: self.add(self.PLACE))[0]["can_skip"])
        said = self.add(self.PLACE, [self.NOT])
        self.assertIn("London will not be asked about again", said)
        self.assertNotIn("to your skills", said)
        new = list(self.bank().values())[-1]
        self.assertEqual((new.text, new.skills), (self.PLACE, []))
        self.assertEqual((self.facts().not_skills, self.facts().skills), (["London"], skills))
        self.save({"delete": new.id})
        self.add("Trained the London team.")   # not in any bullet now, and still not asked about
        self.assertEqual(self.facts().not_skills, ["London"])

    def test_a_yes_and_not_a_skill_in_one_save(self):
        self.add("Moved the London team to kibana.", [self.NOT, YES])
        self.assertEqual(list(self.bank().values())[-1].skills, ["Kibana"])
        self.assertEqual(self.facts().not_skills, ["London"])

    def test_a_label_that_is_not_a_skill_is_left_out(self):
        self.add("Traced production issues.", [{"word": "Teamwork", "skill": False}], skills=["Teamwork"])
        self.assertEqual(list(self.bank().values())[-1].skills, [])

    def test_undo_forgets_the_word_too(self):
        before = self.read()
        self.add(self.PLACE, [self.NOT])
        self.assertIn("asks about London again", bulletedit.current(self.home)["last_save"])
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.read(), before)

    def test_not_a_skill_in_a_gap_answer(self):
        self.topic()
        before = self.read()
        said = self.gap({"role": "Testco", "text": "Built live search with RxJS for the London team."}, learn=[self.NOT])
        self.assertIn("London marked as not a skill", said)
        self.assertIn("London", gapsedit.current(self.home, NOW)["last_save"])
        self.assertEqual((self.facts().not_skills, list(self.bank().values())[-1].skills), (["London"], ["RxJS"]))
        gapsedit.undo(self.home, NOW + timedelta(minutes=1))
        self.assertEqual(self.read(), before)

    def test_undo_takes_back_both(self):
        before = self.read()
        self.add(learn=[YES])
        now = bulletedit.current(self.home)
        self.assertTrue(now["can_undo"])
        self.assertIn("Kibana", now["last_save"])
        self.assertFalse(factsedit.current(self.home)["can_undo"])
        self.assertIn("undone", bulletedit.undo(self.home, NOW))
        self.assertEqual(self.read(), before)

    def test_undo_is_not_offered_once_the_facts_changed(self):
        self.add(learn=[YES])
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"add_never": {"name": "Cobol", "aliases": []}}, NOW)
        self.assertFalse(bulletedit.current(self.home)["can_undo"])
        with self.assertRaisesRegex(JobInTheBagError, "facts.toml changed after"):
            bulletedit.undo(self.home, NOW)

    def test_the_last_changed_bullet_is_named(self):
        self.assertEqual(bulletedit.current(self.home)["fresh"], "")
        self.add(learn=[YES])
        self.assertEqual(bulletedit.current(self.home)["fresh"], list(self.bank())[-1])

    def gap(self, bullet, **more):
        return gapsedit.save(self.home, gapsedit.current(self.home, NOW)["base"], {
            "topic": "rxjs", "answer": "yes", "skill": {"name": "RxJS", "roles": ["Testco"], "depth": "strong"}, "bullet": bullet, **more}, NOW)

    def topic(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, {"key": "t:1", "source": "test", "company": "Acme", "role": "Dev", "status": "ready"}, NOW)
        gaps.collect(conn, "t:1", [{"topic": "RxJS", "text": "RxJS missing"}], NOW)
        conn.close()

    def test_a_gap_answer_asks_saves_and_undoes_the_same_way(self):
        self.topic()
        before = self.read()
        new = {"role": "Testco", "text": "Built live search with RxJS and watched it in kibana."}
        self.assertEqual([a["name"] for a in self.asked(lambda: self.gap(new))], ["Kibana"])
        said = self.gap(new, learn=[YES])
        self.assertIn("Kibana", said)
        self.assertEqual(list(self.bank().values())[-1].skills, ["RxJS", "Kibana"])
        now = gapsedit.current(self.home, NOW)
        self.assertEqual((now["saw"], now["saw_role"]), (list(self.bank())[-1], "Testco"))
        self.assertIn("Kibana", now["last_save"])
        self.assertEqual(bulletedit.current(self.home)["fresh"], now["saw"])
        gapsedit.undo(self.home, NOW + timedelta(minutes=1))
        self.assertEqual(self.read(), before)

    def test_a_gap_answer_that_changes_a_bullet_asks(self):
        self.topic()
        change = {"id": "te-1", "text": self.bank()["te-1"].text[:-1] + ", with RxJS and kibana."}
        self.asked(lambda: self.gap(change))
        self.gap(change, learn=[YES])
        self.assertTrue({"RxJS", "Kibana"} <= set(self.bank()["te-1"].skills))
        self.assertIn("RxJS and Kibana.", self.bank()["te-1"].text)

    def test_the_command_prints_the_question_after_the_error(self):
        out, err = io.StringIO(), io.StringIO()
        data = {"base": bulletedit.current(self.home)["base"],
                "changes": {"add": {"role": "Testco", "text": TEXT, "skills": [], "tags": [], "tracks": ["A"]}}}
        with mock.patch.dict("os.environ", {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["bullets", "set", "--json", json.dumps(data)])
        lines = err.getvalue().splitlines()
        self.assertEqual((code, out.getvalue(), len(lines)), (1, "", 2))
        self.assertTrue(lines[0].startswith("error: 'kibana' is not in facts.toml"))
        self.assertEqual(json.loads(lines[1].removeprefix("ask: "))[0]["name"], "Kibana")


if __name__ == "__main__":
    unittest.main()
