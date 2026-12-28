"""Changing skills, allowed numbers and the never-claim list in facts.toml, for the dashboard app."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import bulletedit, cli, db, factsedit
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 30, 5, tzinfo=UTC)
GO = {"name": "Go", "depth": "strong", "roles": ["Testco"], "depth_by_role": {}, "years": 3, "aliases": ["Golang"]}


class FactsEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.file = self.home / "facts.toml"

    def facts(self):
        return model.load_facts(self.file)

    def save(self, changes, base=None):
        return factsedit.save(self.home, base or factsedit.current(self.home)["base"], changes, NOW)

    def edit(self, name, **values):
        s = self.facts().skills[name]
        return self.save({"edit_skill": {"name": name, "depth": s.depth, "roles": s.roles, "years": s.years,
                                         "depth_by_role": s.depth_by_role, "aliases": s.aliases, **values}})

    def refused(self, act, pattern="."):
        before = self.file.read_bytes()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            act()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertNotIn("\n", str(e.exception))

    def test_current(self):
        got = factsedit.current(self.home)
        self.assertEqual(got["roles"], ["Examplecorp", "Testco", "Samplesoft"])
        skills = {s["name"]: s for s in got["skills"]}
        self.assertEqual(list(skills), sorted(self.facts().skills, key=str.casefold))
        self.assertEqual(skills["PowerShell"]["depth_by_role"], {"Examplecorp": "strong", "Testco": "working"})
        self.assertEqual((skills["C#"]["years"], skills["Redis"]["years"]), (9, None))
        self.assertEqual(skills["GitHub"]["placement"], ["tech_stack"])
        self.assertTrue(any("Cut the pricing API" in t for t in skills["Redis"]["used"]))
        self.assertEqual(skills["Terraform"]["used"], [])
        self.assertEqual(got["numbers"], [{"scope": "*", "items": ["40%", "12s to 4s", "3x", "9 years", "80%"]}])
        self.assertEqual(got["never"][0], {"name": "Kubernetes", "aliases": ["K8s", "kube"]})
        self.assertEqual(got["never"][2], {"name": "Kafka", "aliases": []})
        self.assertEqual((got["can_undo"], got["last_save"]), (False, ""))

    def test_add_a_skill(self):
        before = self.facts()
        self.assertEqual(self.save({"add_skill": GO}), "added the skill Go")
        after = self.facts()
        self.assertEqual(after.skills.pop("Go"), model.Skill("Go", "strong", ["Testco"], ["Golang"], years=3))
        self.assertEqual(after, before)
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("# added in the dashboard app on 2026-12-22\n[skills.Go]\n", text)
        self.assertNotIn("depth_by_role = {}", text)

    def test_edit_changes_one_skill_and_keeps_comments(self):
        before = self.facts()
        self.edit("GitHub", years=4, aliases=["GH"], roles=["Examplecorp", "Testco"], depth_by_role={"Testco": "working"})
        after = self.facts()
        self.assertEqual(after.skills["GitHub"], model.Skill("GitHub", "strong", ["Examplecorp", "Testco"], ["GH"],
                                                             ["tech_stack"], {"Testco": "working"}, 4))
        after.skills["GitHub"] = before.skills["GitHub"]
        self.assertEqual(after, before)
        self.assertIn("# a tech stack line only", self.file.read_text(encoding="utf-8"))

    def test_clearing_removes_the_key(self):
        self.edit("PowerShell", depth_by_role={}, roles=["Testco"])
        self.edit("Angular", years=None)
        self.assertEqual(self.facts().skills["PowerShell"].depth_by_role, {})
        self.assertIsNone(self.facts().skills["Angular"].years)

    def test_no_roles_and_any_role(self):
        self.save({"add_skill": {**GO, "roles": []}})
        self.edit("Go", roles=["*"], depth_by_role={"Testco": "working"})
        self.assertEqual(self.facts().skills["Go"].roles, ["*"])

    def test_edit_with_nothing_changed(self):
        before = self.file.read_bytes()
        self.assertIn("no changes", self.edit("C#"))
        self.assertEqual(self.file.read_bytes(), before)

    def test_bad_skills_refused(self):
        for change, pattern in (({"name": "redis"}, "Redis"), ({"name": "dotnet"}, r"\.NET"), ({"aliases": ["T SQL"]}, "SQL Server"),
                                ({"name": "Kafka"}, "never-claim"), ({"aliases": ["K8s"]}, "Kubernetes"),
                                ({"name": " "}, "name"), ({"name": "a\nb"}, "."), ({"name": 5}, "."), ({"depth": "expert"}, "strong"),
                                ({"roles": ["Nowhere"]}, "Nowhere"), ({"roles": ["*", "Testco"]}, "any role"), ({"roles": "x"}, "."),
                                ({"years": 0}, "years"), ({"years": 61}, "years"), ({"years": 2.5}, "years"), ({"years": True}, "years"),
                                ({"depth_by_role": {"Examplecorp": "strong"}}, "Examplecorp"),
                                ({"depth_by_role": {"Testco": "x"}}, "."), ({"depth_by_role": []}, "."), ({"extra": 1}, ".")):
            with self.subTest(change):
                self.refused(lambda c=change: self.save({"add_skill": {**GO, **c}}), pattern)
        self.refused(lambda: self.edit("C#", aliases=["Redis"]), "Redis")
        self.refused(lambda: self.save({"edit_skill": GO}), "Go")

    def test_what_was_there_before_does_not_block_an_edit(self):
        text = self.file.read_text(encoding="utf-8")
        self.file.write_text(text.replace('[skills.RabbitMQ]\ndepth = "strong"\nroles = ["Testco"]',
                                          '[skills.RabbitMQ]\ndepth = "strong"\nroles = ["Oldco"]\naliases = ["Kafka"]'), encoding="utf-8")
        self.edit("RabbitMQ", years=2)
        self.assertEqual(self.facts().skills["RabbitMQ"].roles, ["Oldco"])

    def test_a_skill_bullets_use_cannot_be_deleted(self):
        self.refused(lambda: self.save({"delete_skill": "Redis"}), "Examplecorp.*Cut the pricing")
        bullets = self.home / "bullets.toml"
        bullets.write_text(bullets.read_text(encoding="utf-8").replace('skills = ["Redis", "ASP.NET Core"]', "skills = []"),
                           encoding="utf-8")
        self.refused(lambda: self.save({"delete_skill": "Redis"}), "Cut the pricing")   # its text still names it
        self.assertIn("deleted the skill Terraform", self.save({"delete_skill": "Terraform"}))
        self.assertNotIn("Terraform", self.facts().skills)
        self.refused(lambda: self.save({"delete_skill": "Nope"}), "Nope")

    def test_stricter_facts_warn_about_what_they_break(self):
        out = self.edit("Redis", depth="working")
        self.assertRegex(out, r'^changed the skill Redis\nwarning: .*Examplecorp bullet "Cut the pricing')
        self.assertNotIn("ex-1", out)
        self.assertEqual(out.count("Cut the pricing"), 1)   # one bullet, one reason, in plain words
        self.assertNotIn("tracer", out)
        self.assertNotIn("warning", self.edit("Terraform", years=1))
        self.assertRegex(self.save({"add_never": {"name": "nightly batch", "aliases": []}}), "warning: .*nightly batch")

    def test_numbers(self):
        self.save({"numbers": {"scope": "*", "items": ["40%", "3x", "9 years", "80%", " 25 daily users "]}})
        self.assertEqual(self.facts().numbers_allowed, ["40%", "3x", "9 years", "80%", "25 daily users"])
        for items, pattern in ((["40%", "lots"], "number"), ("40%", "."), ([5], ".")):
            self.refused(lambda i=items: self.save({"numbers": {"scope": "*", "items": i}}), pattern)
        self.refused(lambda: self.save({"numbers": {"scope": "Testco", "items": ["5"]}}), "Testco")
        self.assertIn("no changes", self.save({"numbers": {"scope": "*", "items": self.facts().numbers_allowed}}))
        self.save({"numbers": {"scope": "*", "items": []}})
        self.assertEqual(self.facts().numbers_allowed, [])

    def test_numbers_by_role(self):
        text = self.file.read_text(encoding="utf-8")
        self.file.write_text(text.replace('[numbers]', '[numbers.allowed]').replace('allowed = ["40%", "12s to 4s", "3x", "9 years", "80%"]',
                                                                                    '"*" = ["9 years"]\nTestco = ["80%"]'), encoding="utf-8")
        self.assertEqual([n["scope"] for n in factsedit.current(self.home)["numbers"]], ["*", "Testco"])
        self.save({"numbers": {"scope": "Testco", "items": ["80%", "5s"]}})
        self.assertEqual((self.facts().numbers_allowed, self.facts().numbers_by_role), (["9 years"], {"Testco": ["80%", "5s"]}))

    def test_words_that_are_not_skills_can_be_removed(self):
        self.file.write_text(self.file.read_text(encoding="utf-8") + '\n[not_skills]\nitems = ["London", "Canary Wharf"]\n', encoding="utf-8")
        self.assertEqual(factsedit.current(self.home)["words"], ["London", "Canary Wharf"])
        said = factsedit.save(self.home, factsedit.current(self.home)["base"], {"delete_word": "London"}, NOW)
        self.assertEqual(said, "removed London from the words that are not skills")
        now = factsedit.current(self.home)
        self.assertEqual((now["words"], now["last_save"]), (["Canary Wharf"], "This puts London back on your list of words that are not skills."))
        with self.assertRaisesRegex(JobInTheBagError, "Paris is not on"):
            factsedit.save(self.home, now["base"], {"delete_word": "Paris"}, NOW)
        factsedit.undo(self.home, NOW)
        self.assertEqual(self.facts().not_skills, ["London", "Canary Wharf"])

    def test_never_claim(self):
        self.save({"add_never": {"name": "Rust", "aliases": []}})
        self.assertIn('\n  "Rust",\n]', self.file.read_text(encoding="utf-8"))
        self.save({"edit_never": {"name": "Kafka", "aliases": ["Kafka Streams"]}})
        self.save({"edit_never": {"name": "Kubernetes", "aliases": ["K8s"]}})
        facts = self.facts()
        self.assertEqual(facts.never_claim_aliases["Kafka"], ["Kafka Streams"])
        self.assertEqual(facts.never_claim_aliases["Kubernetes"], ["K8s"])
        self.assertIn("deleted Kafka", self.save({"delete_never": "Kafka"}))
        self.assertNotIn("Kafka", self.facts().never_claim)
        for changes, pattern in (({"add_never": {"name": "ph.d", "aliases": []}}, "PhD"), ({"add_never": {"name": "Redis", "aliases": []}}, "Redis"),
                                 ({"add_never": {"name": "x", "aliases": ["dotnet"]}}, r"\.NET"), ({"delete_never": "Nope"}, "Nope"),
                                 ({"edit_never": {"name": "Nope", "aliases": []}}, "Nope"), ({"add_never": {"name": "--", "aliases": []}}, "name"),
                                 ({"edit_never": {"name": "PhD", "aliases": ["C#"]}}, "C#"), ({"add_never": "x"}, ".")):
            with self.subTest(changes):
                self.refused(lambda c=changes: self.save(c), pattern)

    def test_a_blank_never_claim_entry_does_not_shift_the_others(self):
        text = self.file.read_text(encoding="utf-8")
        self.file.write_text(text.replace('items = [\n', 'items = [\n  "",\n'), encoding="utf-8")
        self.save({"delete_never": "Kafka"})
        self.assertNotIn("Kafka", self.facts().never_claim)
        self.assertIn("Kubernetes", self.facts().never_claim)

    def test_the_same_thing_written_another_way_is_refused(self):
        for changes, pattern in (({"add_never": {"name": "CI CD", "aliases": []}}, "CI/CD"), ({"add_never": {"name": "ci-cd", "aliases": []}}, "CI/CD"),
                                 ({"add_skill": {**GO, "name": "CI CD"}}, "CI/CD"), ({"add_skill": {**GO, "name": "K\u0430fka"}}, "Kafka")):
            with self.subTest(changes):
                self.refused(lambda c=changes: self.save(c), pattern)

    def test_a_skill_that_a_never_claim_entry_would_block_warns(self):
        for changes in ({"add_never": {"name": "REST API", "aliases": []}}, {"add_skill": {**GO, "name": "Kafka Streams"}},
                        {"add_skill": {**GO, "name": "Rust", "aliases": ["Apache Kafka"]}}):
            with self.subTest(changes):
                self.assertRegex(self.save(changes), "warning: .*never-claim list")

    def test_a_broken_bullet_bank_does_not_switch_the_checks_off(self):
        bullets = self.home / "bullets.toml"
        text = bullets.read_text(encoding="utf-8")
        bullets.write_text(text.replace('id = "ex-2"\n', ""), encoding="utf-8")
        self.assertFalse(factsedit.current(self.home)["bank_ok"])
        self.refused(lambda: self.save({"delete_skill": "Terraform"}), "bullets.toml")
        self.assertRegex(self.edit("Redis", depth="working"), "warning: .*bullets.toml")
        bullets.unlink()
        self.assertTrue(factsedit.current(self.home)["bank_ok"])
        self.save({"delete_skill": "Terraform"})

    def test_removing_a_name_a_bullet_relies_on_warns(self):
        self.edit("Terraform", aliases=["pricing API"])
        self.assertRegex(self.edit("Terraform", aliases=[]), "warning: .*Cut the pricing.*no longer.*Terraform")

    def test_an_entry_listed_twice(self):
        text = self.file.read_text(encoding="utf-8")
        self.file.write_text(text.replace('  "Kafka",\n', '  "Kafka",\n  { name = "Kafka", aliases = ["KStreams"] },\n'), encoding="utf-8")
        names = [n["name"] for n in factsedit.current(self.home)["never"]]
        self.assertEqual(len(names), len(set(names)))
        for changes in ({"delete_never": "Kafka"}, {"edit_never": {"name": "Kafka", "aliases": ["ksql"]}}):
            self.refused(lambda c=changes: self.save(c), "twice")

    def test_from_an_empty_file(self):
        self.file.write_text("", encoding="utf-8")
        self.assertNotIn("warning", self.save({"add_skill": GO}))
        self.save({"delete_skill": "Go"})
        self.assertEqual(self.facts().skills, {})
        self.assertRegex(self.save({"add_never": {"name": "nightly batch", "aliases": []}}), "warning: .*nightly batch")

    def test_numbers_anywhere_can_join_a_table_by_role(self):
        self.file.write_text('[numbers.allowed]\nTestco = ["80%"]\n', encoding="utf-8")
        self.save({"numbers": {"scope": "*", "items": ["3x"]}})
        self.assertEqual((self.facts().numbers_allowed, self.facts().numbers_by_role), (["3x"], {"Testco": ["80%"]}))

    def test_items_left_alone_stay_as_they_are(self):
        long = "x" * 120
        text = self.file.read_text(encoding="utf-8")
        text = text.replace('allowed = ["40%", "12s to 4s", "3x", "9 years", "80%"]', 'allowed = [\n  " 40% ",  # pricing\n  "80K", "80k",\n]')
        self.file.write_text(text.replace('aliases = ["RESTful APIs"]', f'aliases = ["{long}"]'), encoding="utf-8")
        self.save({"numbers": {"scope": "*", "items": [" 40% ", "80K", "80k", "5s"]}})
        self.assertEqual(self.facts().numbers_allowed, [" 40% ", "80K", "80k", "5s"])
        self.assertIn('" 40% ",  # pricing', self.file.read_text(encoding="utf-8"))
        self.edit("REST APIs", aliases=[long, "RESTful"])
        self.assertEqual(self.facts().skills["REST APIs"].aliases, [long, "RESTful"])

    def test_a_bullet_over_two_lines_is_named_on_one(self):
        bullets = self.home / "bullets.toml"
        text = bullets.read_text(encoding="utf-8")
        i = text.index("Cut the pricing")
        j = text.index('"', i)
        bullets.write_text(text[:i - 1] + '"""Cut the\n' + text[i + 8:j] + '"""' + text[j + 1:], encoding="utf-8")
        self.refused(lambda: self.save({"delete_skill": "Redis"}), "Cut the pricing")

    def test_names_need_a_letter_or_digit(self):
        self.refused(lambda: self.edit("Terraform", aliases=["."]), "letter")
        self.refused(lambda: self.save({"add_never": {"name": "x1", "aliases": ["--"]}}), "letter")

    def test_bad_requests_refused(self):
        for changes in ({}, [], {"add_skill": GO, "delete_skill": "C#"}, {"drop": 1}, {"add_skill": None}, {"delete_skill": None},
                        {"delete_skill": ["C#"]}, {"numbers": []}, {"numbers": {"scope": [], "items": []}}):
            with self.subTest(changes):
                self.refused(lambda c=changes: self.save(c))
        base = factsedit.current(self.home)["base"]
        self.file.write_bytes(self.file.read_bytes() + b"# by hand\n")
        self.refused(lambda: self.save({"add_skill": GO}, base=base), "facts.toml changed.*Refresh")

    def test_undo_says_what_it_does(self):
        before = self.file.read_bytes()
        for changes, said in (({"add_skill": GO}, "takes away the skill Go"), ({"delete_skill": "Terraform"}, "brings back the skill Terraform"),
                              ({"delete_never": "Kafka"}, "Kafka back on your never-claim list"),
                              ({"add_never": {"name": "Rust", "aliases": []}}, "takes Rust off your never-claim list"),
                              ({"edit_never": {"name": "PhD", "aliases": []}}, "PhD"),
                              ({"numbers": {"scope": "*", "items": []}}, "allowed numbers"),
                              ({"edit_skill": {**GO, "name": "Python", "aliases": []}}, "skill Python")):
            with self.subTest(changes):
                self.save(changes)
                self.assertIn(said, factsedit.current(self.home)["last_save"])
                factsedit.undo(self.home, NOW)
                self.assertEqual(self.file.read_bytes(), before)

    def test_refused_while_a_resume_is_being_tailored(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        db.create_action(conn, db.start_run(conn, NOW, NOW), "critique", {}, NOW)
        conn.commit()
        self.refused(lambda: self.save({"add_skill": GO}), "scout run")

    def test_commands(self):
        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict("os.environ", {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out), redirect_stderr(err):
                return cli.main(["facts", *args]), out.getvalue()
        base = json.loads(run("show")[1])["base"]
        self.assertEqual(run("set", "--json", json.dumps({"base": base, "changes": {"add_skill": GO}})), (0, "added the skill Go\n"))
        self.assertEqual(run("undo")[0], 0)
        self.assertNotIn("Go", self.facts().skills)

    def add_go_bullet(self):
        add = {"role": "Testco", "text": "Built billing services in Golang.", "skills": ["Go"], "tags": [], "tracks": ["A"]}
        bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"add": add}, NOW)

    def test_undo_never_takes_a_skill_from_under_a_bullet(self):
        self.save({"add_skill": GO})
        self.add_go_bullet()
        self.refused(lambda: factsedit.undo(self.home, NOW), 'change these first, since they use Go: Testco bullet "Built billing')
        bulletedit.undo(self.home, NOW)
        self.assertEqual(factsedit.undo(self.home, NOW), "undone: your facts are as they were before the last save")
        self.assertNotIn("Go", self.facts().skills)

    def test_undo_says_what_no_longer_fits(self):
        self.save({"add_skill": {**GO, "depth": "working"}})
        self.edit("Go", depth="strong")
        self.add_go_bullet()
        self.assertRegex(factsedit.undo(self.home, NOW), r"^undone: .*\nwarning: this no longer fits: Testco bullet .*Go")
        self.assertEqual(self.facts().skills["Go"].depth, "working")

    def test_undo_with_a_broken_bullet_bank(self):
        self.save({"add_skill": GO})
        (self.home / "bullets.toml").write_text("not toml", encoding="utf-8")
        self.refused(lambda: factsedit.undo(self.home, NOW), "bullets.toml cannot be read")

    def test_undo_can_always_bring_a_skill_back(self):
        self.save({"delete_skill": "Terraform"})
        (self.home / "bullets.toml").write_text("not toml", encoding="utf-8")
        factsedit.undo(self.home, NOW)
        self.assertIn("Terraform", self.facts().skills)


if __name__ == "__main__":
    unittest.main()
