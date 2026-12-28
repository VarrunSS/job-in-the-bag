"""Adding, changing and deleting one bullet of bullets.toml, for the dashboard app."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import bulletedit, cli, db, factsedit
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model, tracer
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 30, 5, tzinfo=UTC)
NEW = {"role": "Testco", "text": "Moved nightly imports to RabbitMQ.", "skills": ["RabbitMQ"], "tags": ["backend"],
       "tracks": ["A"]}


class BulletEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.file = self.home / "bullets.toml"

    def bank(self):
        return {b.id: b for b in model.load_bullets(self.file)}

    def save(self, changes, base=None, now=NOW):
        return bulletedit.save(self.home, base or bulletedit.current(self.home)["base"], changes, now)

    def edit(self, bullet_id, **values):
        b = self.bank()[bullet_id]
        return self.save({"edit": {"id": b.id, "text": b.text, "skills": b.skills, "tags": b.tags, "tracks": b.tracks,
                                   **values}})

    def refused(self, act, pattern="."):
        before = self.file.read_bytes()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            act()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertNotIn("\n", str(e.exception))

    def test_current(self):
        got = bulletedit.current(self.home)
        self.assertEqual([r["name"] for r in got["roles"]], ["Examplecorp", "Testco", "Samplesoft"])
        testco = got["roles"][1]
        self.assertEqual(testco["tracks"], ["A"])
        self.assertIn("RabbitMQ", testco["skills"])
        for no in ("Terraform", "Redis", "PowerShell", "GitHub"):   # working, another role's, working here, placement
            self.assertNotIn(no, testco["skills"])
        self.assertEqual([b["id"] for b in got["bullets"]], list(self.bank()))
        self.assertFalse(got["can_undo"])

    def test_a_role_no_track_has_is_still_listed(self):
        self.file.write_text(self.file.read_text(encoding="utf-8").replace('role = "Samplesoft"', 'role = "Oldco"', 1),
                             encoding="utf-8")
        self.assertEqual(bulletedit.current(self.home)["roles"][-1], {"name": "Oldco", "tracks": [], "skills": []})

    def test_add(self):
        before = self.bank()
        self.assertIn("Testco", self.save({"add": NEW}))
        after = self.bank()
        added = after.pop("app-20261222-093005")
        self.assertEqual((added.role, added.text, added.skills, added.tags, added.tracks),
                         tuple(NEW[k] for k in ("role", "text", "skills", "tags", "tracks")))
        self.assertEqual(after, before)
        self.assertIn("# added in the dashboard app on 2026-12-22", self.file.read_text(encoding="utf-8"))
        self.save({"add": {**NEW, "text": "Wrote the NUnit suite for imports."}})
        self.assertIn("app-20261222-093005-2", self.bank())

    def test_pasted_line_breaks_become_spaces(self):
        self.save({"add": {**NEW, "text": " Moved nightly\r\nimports to\u00a0RabbitMQ. "}})
        self.assertEqual(self.bank()["app-20261222-093005"].text, NEW["text"])

    def test_edit_changes_one_bullet(self):
        before = self.bank()
        self.edit("te-1", text="Moved nightly imports to RabbitMQ.", tags=["new"])
        after = self.bank()
        self.assertEqual((after["te-1"].text, after["te-1"].tags), ("Moved nightly imports to RabbitMQ.", ["new"]))
        after["te-1"] = before["te-1"]
        self.assertEqual(after, before)
        self.assertIn("# ---- Testco", self.file.read_text(encoding="utf-8"))

    def test_edit_with_nothing_changed(self):
        before = self.file.read_bytes()
        self.assertIn("no changes", self.edit("te-1"))
        self.assertEqual(self.file.read_bytes(), before)

    def test_delete_keeps_the_role_heading(self):
        self.save({"delete": "ex-1"})
        self.assertNotIn("ex-1", self.bank())
        self.assertIn("# ---- Examplecorp", self.file.read_text(encoding="utf-8"))

    def test_deleting_an_added_bullet_leaves_no_trace(self):
        before = self.file.read_bytes()
        self.save({"add": NEW})
        self.save({"delete": "app-20261222-093005"})
        self.assertEqual(self.file.read_bytes(), before)

    def test_the_last_bullet_stays(self):
        self.file.write_text('[[bullet]]\nid = "a"\nrole = "Testco"\ntext = "Built it."\ntracks = ["A"]\n', encoding="utf-8")
        self.refused(lambda: self.save({"delete": "a"}), "at least one bullet")

    def test_the_gap_interviews_checks_apply(self):
        for change, pattern in (({"text": "Ran Kafka."}, "Kafka"), ({"text": "Wrote Terraform."}, "Terraform"),
                                ({"text": "Fast \u2014 very."}, "dash"), ({"text": "Used Snowflake."}, "Snowflake"),
                                ({"text": "Used Redis."}, "Redis"), ({"text": " "}, "text"), ({"skills": ["Redis"]}, "Redis"),
                                ({"skills": ["Nope"]}, "Nope"), ({"tracks": []}, "track"), ({"tracks": ["Z"]}, "Z")):
            with self.subTest(change):
                self.refused(lambda c=change: self.save({"add": {**NEW, **c}}), pattern)
                self.refused(lambda c=change: self.edit("te-1", **c), pattern)
        self.refused(lambda: self.save({"add": {**NEW, "role": "Nowhere"}}), "Nowhere")
        self.refused(lambda: self.edit("te-1", text=self.bank()["te-2"].text), "already")

    def write(self, **old_new):
        text = self.file.read_text(encoding="utf-8")
        for old, new in old_new.values():
            self.assertIn(old, text)
            text = text.replace(old, new, 1)
        self.file.write_text(text, encoding="utf-8")

    def test_new_text_is_checked_in_full(self):
        """An old problem never excuses the same one in a sentence just written."""
        self.write(a=(self.bank()["te-1"].text, "Read about Kafka."), b=('skills = ["RabbitMQ", "C#"]', 'skills = ["Redis"]'))
        self.assertEqual(self.bank()["te-1"].skills, ["Redis"])
        self.refused(lambda: self.edit("te-1", text="Led Kafka for the company."), "Kafka")
        self.refused(lambda: self.edit("te-1", text="Designed Redis clusters."), "Redis")
        self.assertRegex(self.edit("te-1", text="Rebuilt the imports."), "warning: .*Redis")

    def test_what_did_not_change_is_not_judged_again(self):
        self.write(a=(self.bank()["te-1"].text, "Built it. " * 120), b=('"event-driven", "backend"', f'"{"x" * 150}"'))
        self.assertNotIn("warning", self.edit("te-1", skills=["C#"]))
        self.assertNotIn("warning", self.edit("te-1", text="Rebuilt the imports."))

    def test_a_bullet_without_tracks_is_not_warned_about(self):
        self.assertEqual(self.bank()["ex-5"].tracks, [])
        self.assertNotIn("warning", self.edit("ex-5", tags=["new"]))

    def test_undo_never_brings_back_a_bullet_without_its_skill(self):
        def facts(changes):
            factsedit.save(self.home, factsedit.current(self.home)["base"], changes, NOW)
        go = {"name": "Go", "depth": "strong", "roles": ["Testco"], "depth_by_role": {}, "years": None, "aliases": []}
        facts({"add_skill": go})
        self.save({"add": {"role": "Testco", "text": "Built billing services in Go.", "skills": ["Go"], "tags": [], "tracks": ["A"]}})
        added = next(i for i, b in self.bank().items() if b.skills == ["Go"])
        self.save({"delete": added})
        facts({"delete_skill": "Go"})
        self.refused(lambda: bulletedit.undo(self.home, NOW), "bullet skill 'Go' is not in facts.toml")
        facts({"add_skill": go})
        self.assertNotIn("warning", bulletedit.undo(self.home, NOW))
        self.assertIn(added, self.bank())

    def test_undo_of_an_old_wording_problem_only_warns(self):
        first = next(iter(self.bank().values()))
        text = self.file.read_text(encoding="utf-8").replace(first.text, first.text + " \u2014 fast.")
        self.file.write_text(text, encoding="utf-8")
        self.edit(first.id, text=first.text)
        self.assertIn("\nwarning: ", bulletedit.undo(self.home, NOW))
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)

    def test_undo_says_what_it_takes_away(self):
        def last():
            return bulletedit.current(self.home)["last_save"]
        self.assertEqual(last(), "")
        self.save({"add": NEW})
        self.assertEqual(last(), f"This takes away the bullet you added to Testco: {NEW['text']}")
        self.edit("te-1", text="Rebuilt the imports.")
        self.assertEqual(last(), "This puts back the bullet of Testco you changed. It now says: Rebuilt the imports.")
        self.save({"delete": "te-1"})
        self.assertEqual(last(), "This brings back a bullet of Testco that the last save took out: Rebuilt the imports.")

    def test_an_old_problem_warns_but_does_not_block(self):
        self.write(a=(self.bank()["te-1"].text, "Ran Kafka."))
        self.assertRegex(self.edit("te-1", tags=["x"]), r"\nwarning: .*Kafka")
        self.assertNotIn("warning", self.edit("te-1", text="Ran imports."))

    def test_bad_requests_refused(self):
        for changes in ({}, [], {"add": NEW, "delete": "te-1"}, {"drop": 1}, {"add": None}, {"add": {**NEW, "id": "x"}},
                        {"edit": {"id": "nope", **{k: NEW[k] for k in ("text", "skills", "tags", "tracks")}}},
                        {"edit": {"id": "te-1"}}, {"edit": {"id": "te-1", **NEW}}, {"delete": "nope"}, {"delete": None},
                        {"add": {**NEW, "text": 5}}, {"add": {**NEW, "role": ["Testco"]}}, {"add": {**NEW, "tags": "a"}},
                        {"add": {**NEW, "tags": ["a\nb"]}}, {"add": {**NEW, "text": "bad \ud800"}},
                        {"add": {**NEW, "text": "x " * 600}}):
            with self.subTest(changes):
                self.refused(lambda c=changes: self.save(c))

    def test_file_changed_since_load_refused(self):
        base = bulletedit.current(self.home)["base"]
        self.file.write_bytes(self.file.read_bytes() + b"# by hand\n")
        self.refused(lambda: self.save({"add": NEW}, base=base), "bullets.toml changed.*Refresh")

    def test_undo(self):
        before, profile = self.file.read_bytes(), (self.home / "profile.toml").read_bytes()
        self.save({"delete": "te-1"})
        self.assertTrue(bulletedit.current(self.home)["can_undo"])
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual((self.home / "profile.toml").read_bytes(), profile)
        with self.assertRaisesRegex(JobInTheBagError, "nothing to undo"):
            bulletedit.undo(self.home, NOW)

    def test_refused_while_a_resume_is_being_tailored(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        run = db.start_run(conn, NOW, NOW)
        for kind, blocks in (("score", False), ("tailor", True), ("critique", True), ("fix", True), ("recheck", True)):
            with self.subTest(kind):
                action = db.create_action(conn, run, kind, {"_hashes": {"profile": "x"}} if kind == "score" else {}, NOW)
                conn.commit()
                if blocks:
                    self.refused(lambda: self.save({"add": NEW}), "scout run")
                    self.save({"add": NEW}, now=NOW + timedelta(hours=13))   # stale
                    bulletedit.undo(self.home, NOW + timedelta(hours=13))
                else:
                    self.save({"add": NEW})
                    bulletedit.undo(self.home, NOW)
                db.close_action(conn, action, {}, NOW)
                conn.commit()

    def two_wordings(self):
        """The first bullet of Testco, with a second wording that says more."""
        first = self.bank()["te-1"]
        text = first.text[:-1] + ", with weekly releases."
        self.save({"add": {**NEW, "text": text}})
        return first, next(b for i, b in self.bank().items() if i.startswith("app-"))

    def merge(self, *ids, **values):
        old = self.bank()[ids[-1]]
        return self.save({"merge": {"ids": list(ids), "text": old.text, "skills": old.skills, "tags": old.tags,
                                    "tracks": old.tracks, **values}})

    def test_wordings_of_one_achievement_are_grouped(self):
        self.assertTrue(all(len(g) == 1 for g in bulletedit.current(self.home)["groups"]))
        first, other = self.two_wordings()
        groups = bulletedit.current(self.home)["groups"]
        self.assertIn([other.id, first.id], groups)   # the fullest first
        self.assertEqual(sorted(i for g in groups for i in g), sorted(self.bank()))

    def test_a_new_bullet_like_an_old_one_says_so(self):
        text = self.bank()["te-1"].text[:-1] + ", with weekly releases."
        self.assertIn("another wording", self.save({"add": {**NEW, "text": text}}))
        self.assertNotIn("another wording", self.save({"add": NEW}))

    def test_groups_do_not_chain(self):
        b = {"role": "Testco", "skills": [], "tags": [], "tracks": ["A"]}
        texts = ["Built REST APIs in Angular screens.", "Built REST APIs in Angular screens for claims intake with audit history.",
                 "Built REST APIs in Angular screens for warehouse scanner stock counts nightly."]
        bank = [model.Bullet(id=f"t-{i}", text=t, **b) for i, t in enumerate(texts)]
        self.assertEqual(sorted(sorted(x.id for x in g) for g in tracer.wordings(bank)), [["t-0", "t-2"], ["t-1"]])

    def test_alike_is_not_the_same(self):
        a = "Built REST APIs in C# and .NET Core for the payments team, handling refunds."
        b = "Built REST APIs in C# and .NET Core for the billing team, handling invoices."
        self.assertFalse(tracer.told_twice(a, b))
        self.assertTrue(tracer.told_twice(a, a[:-1] + " and chargebacks."))

    def test_merge(self):
        first, other = self.two_wordings()
        before = self.file.read_text(encoding="utf-8")
        count = len(self.bank())
        self.assertEqual(self.merge(first.id, other.id, tags=["one"]), "merged 2 wordings into one bullet of Testco")
        bank = self.bank()
        self.assertEqual(len(bank), count - 1)
        self.assertEqual((bank[first.id].text, bank[first.id].tags), (other.text, ["one"]))
        self.assertNotIn(other.id, bank)
        self.assertEqual(bulletedit.current(self.home)["last_save"], "This brings back the 2 wordings you merged for Testco.")
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_text(encoding="utf-8"), before)

    def test_merge_keeping_the_first_wording(self):
        first, other = self.two_wordings()
        self.merge(other.id, first.id)
        self.assertEqual(self.bank()[first.id], replace(first, merged=[other.id]))
        self.assertNotIn(other.id, self.bank())
        self.assertNotIn("deleted", bulletedit.current(self.home)["last_save"])

    def test_a_merge_remembers_the_old_ids(self):
        first, other = self.two_wordings()
        self.merge(first.id, other.id)
        self.assertIn(f'merged = ["{other.id}"]', self.file.read_text(encoding="utf-8"))
        self.save({"add": {"role": "Testco", "text": "Wrote the guide for new starters.", "skills": [], "tags": [], "tracks": ["A"]}})
        third = next(b.id for b in self.bank().values() if b.text.startswith("Wrote the guide"))
        before = self.file.read_bytes()
        self.merge(first.id, third)
        self.assertEqual(self.bank()[first.id].merged, [other.id, third])
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), before)

    def test_merge_refusals(self):
        first, other = self.two_wordings()
        for ids, why in (([first.id], "at least two"), ([first.id, first.id], "at least two"), ("te-1", "at least two"),
                         ([first.id, "gone"], "not in your bullet bank"), ([first.id, "ex-1"], "same role")):
            with self.subTest(ids=ids):
                value = {"ids": ids, "text": first.text, "skills": first.skills, "tags": [], "tracks": ["A"]}
                self.refused(lambda value=value: self.save({"merge": value}), why)
        self.refused(lambda: self.merge(first.id, other.id, text="Ran it on Kubernetes."), "Kubernetes")
        self.refused(lambda: self.merge(first.id, other.id, skills=["Nope"]), "not in facts.toml")

    def test_merge_with_an_old_wording_problem_only_warns(self):
        first, other = self.two_wordings()
        text = self.file.read_text(encoding="utf-8").replace(other.text, other.text[:-1] + " \u2014 fast.")
        self.file.write_text(text, encoding="utf-8")
        self.assertIn("\nwarning: ", self.merge(first.id, other.id))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["bullets", *args])
        return code, out.getvalue(), err.getvalue()

    def test_commands(self):
        base = json.loads(self.run_cli("show")[1])["base"]
        code, out, _ = self.run_cli("set", "--json", json.dumps({"base": base, "changes": {"delete": "te-1"}}))
        self.assertEqual((code, out), (0, "deleted a bullet from Testco\n"))
        self.assertEqual(self.run_cli("undo")[0], 0)
        self.assertIn("te-1", self.bank())
        code, _, err = self.run_cli("set", "--json", "[]")
        self.assertNotEqual(code, 0)
        self.assertTrue(err.startswith("error:"))


if __name__ == "__main__":
    unittest.main()
