"""Answering gap topics in the dashboard app: what the page shows, the answers, and undoing the last one."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import bulletedit, cli, dashboard, db, factsedit, fileedit, gaps, gapsedit, resumeedit
from jobinthebag.config import db_path, job_work_dir
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 22, 9, 30, 5, tzinfo=UTC)
TEXT = "Built live search in Angular with RxJS streams."
OPEN_STEP = "jobinthebag.gapsedit.fileedit.check_no_open_step"


class GapsEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.files = [self.home / "facts.toml", self.home / "bullets.toml"]
        self.original = self.read()
        self.job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS is not shown"}, {"topic": "Go", "text": "Go is core"}])
        self.job("t:2", "Bolt", "ready", [{"topic": "RxJS", "text": "no RxJS"}])

    def job(self, key, company, status, items):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, {"key": key, "source": "test", "company": company, "role": "Dev", "status": status}, NOW)
        conn.commit()
        conn.close()
        folder = job_work_dir(self.home, key)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "critique.json").write_text(json.dumps({"gaps": items}), encoding="utf-8")

    def read(self):
        return [f.read_bytes() for f in self.files]

    def current(self, now=NOW):
        return gapsedit.current(self.home, now)

    def save(self, changes, now=NOW, base=None):
        return gapsedit.save(self.home, base or self.current(now)["base"], changes, now)

    def yes(self, topic="rxjs", name="RxJS", roles=("Examplecorp",), depth="strong", bullet=TEXT, role="Examplecorp", **kw):
        return self.save({"topic": topic, "answer": "yes", "skill": {"name": name, "roles": list(roles), "depth": depth},
                          "bullet": {"role": role, "text": bullet} if bullet else None}, **kw)

    def waiting(self):
        return [(t["name"], t["status"]) for t in self.current()["topics"]]

    def refused(self, act, pattern="."):
        before = self.read(), self.waiting()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            act()
        self.assertEqual((self.read(), self.waiting()), before)
        self.assertNotIn("\n", str(e.exception))

    def test_current(self):
        self.job("t:3", "Cove", "ready", ["a gap with no topic"])
        got = self.current()
        self.assertEqual(got["topics"][0], {"key": "rxjs", "name": "RxJS", "status": "open", "jobs": 2,
                                            "companies": ["Bolt", "Acme"], "texts": ["no RxJS", "RxJS is not shown"]})
        self.assertEqual([t["name"] for t in got["topics"]], ["RxJS", "Go"])
        self.assertEqual(got["roles"], ["Examplecorp", "Testco", "Samplesoft"])
        redis = next(s for s in got["skills"] if s["name"] == "Redis")
        self.assertEqual((redis["roles"], redis["depth"]), (["Examplecorp"], "strong"))
        self.assertEqual((got["untagged"], got["can_undo"], got["last_save"]), (1, False, ""))

    def test_no_and_skip(self):
        self.assertEqual(self.save({"topic": "go", "answer": "no"}), "saved: no to Go. It is not asked again")
        self.assertEqual(self.save({"topic": "rxjs", "answer": "skip"}), "skipped RxJS for now")
        self.assertEqual(self.waiting(), [("RxJS", "skipped")])
        self.assertEqual(self.read(), self.original)

    def test_yes_with_a_bullet(self):
        message = self.yes(bullet="Built live search\n in Angular with RxJS streams. ")
        self.assertEqual(message, "saved: yes to RxJS, with the skill RxJS and a bullet for Examplecorp")
        self.assertEqual(model.load_facts(self.files[0]).skills["RxJS"].roles, ["Examplecorp"])
        b = model.load_bullets(self.files[1])[-1]
        self.assertEqual((b.role, b.text, b.skills, b.tracks), ("Examplecorp", TEXT, ["RxJS"], ["A"]))
        self.assertEqual(self.waiting(), [("Go", "open")])

    def test_yes_to_a_skill_the_facts_have(self):
        self.job("t:3", "Cove", "applied", [{"topic": "Redis", "text": "Redis at scale"}])
        self.assertEqual(self.yes("redis", "redis", ["Examplecorp", "Testco"], "working", None),
                         "saved: yes to Redis, with Testco added to the skill Redis")
        skill = model.load_facts(self.files[0]).skills["Redis"]
        self.assertEqual((skill.roles, skill.depth_by_role), (["Examplecorp", "Testco"], {"Testco": "working"}))

    def test_yes_with_nothing_new(self):
        self.job("t:3", "Cove", "applied", [{"topic": "Redis", "text": "Redis at scale"}])
        self.assertEqual(self.yes("redis", "Redis", ["Examplecorp"], "strong", None),
                         "saved: yes to Redis. Your facts had it already")
        self.assertEqual(self.read(), self.original)
        gapsedit.undo(self.home, NOW)
        self.assertIn(("Redis", "open"), self.waiting())

    def test_refusals(self):
        self.refused(lambda: self.yes(roles=[]), "role")
        self.refused(lambda: self.yes(roles=["Nowhere"]), "Nowhere")
        self.refused(lambda: self.yes(name=" "), "name")
        self.refused(lambda: self.yes(name="Rx\u200bJS"), "hidden character")
        self.refused(lambda: self.yes(name="Kafka"), "never-claim")
        self.refused(lambda: self.yes(depth="working"), "working knowledge")
        self.refused(lambda: self.yes(role="Testco"), "not confirmed for Testco")
        self.refused(lambda: self.yes(bullet="Ran it on Kubernetes."), "Kubernetes")
        self.refused(lambda: self.yes(bullet="x" * 1001), "1000")
        for bad in (None, [], {}, {"topic": "go"}, {"topic": "go", "answer": "maybe"}, {"topic": 3, "answer": "no"}, {"topic": "\ud800", "answer": "no"},
                    {"topic": "go", "answer": "no", "skill": {}}, {"topic": "go", "answer": "yes"},
                    {"topic": "go", "answer": "yes", "skill": [], "bullet": None},
                    {"topic": "go", "answer": "yes", "skill": {"name": "Go", "roles": "Testco", "depth": "strong"}, "bullet": None},
                    {"topic": "go", "answer": "yes", "skill": {"name": "Go", "roles": ["Testco"], "depth": []}, "bullet": None},
                    {"topic": "go", "answer": "yes", "skill": {"name": "Go", "roles": ["Testco"], "depth": "strong"}, "bullet": "x"}):
            with self.subTest(bad):
                self.refused(lambda bad=bad: self.save(bad))

    def test_a_page_that_is_out_of_date(self):
        base = self.current()["base"]
        gaps.answer(self.home, "Go", {"answer": "no"}, NOW)
        self.refused(lambda: self.save({"topic": "go", "answer": "skip"}, base=base), "Go .*answered.*Refresh")
        self.refused(lambda: self.save({"topic": "nope", "answer": "no"}, base=base), "Refresh")
        self.files[0].write_bytes(self.files[0].read_bytes() + b"\n# mine\n")
        self.refused(lambda: self.yes(base=base), "changed after this page loaded")

    def test_a_yes_waits_for_a_run_and_a_no_does_not(self):
        with mock.patch(OPEN_STEP, side_effect=JobInTheBagError("a scout run is tailoring")):
            self.refused(self.yes, "scout run")
            self.save({"topic": "go", "answer": "no"})
            gapsedit.undo(self.home, NOW)
        self.yes()
        with mock.patch(OPEN_STEP, side_effect=JobInTheBagError("a scout run is tailoring")):
            self.refused(lambda: gapsedit.undo(self.home, NOW), "scout run")

    def test_both_files_or_neither(self):
        real = fileedit._write

        def fails(path, data):
            if path.name == "bullets.toml":
                raise JobInTheBagError("cannot write bullets.toml")
            real(path, data)

        with mock.patch("jobinthebag.fileedit._write", side_effect=fails):
            self.refused(self.yes, "cannot write")
        self.yes()
        with mock.patch("jobinthebag.fileedit._write", side_effect=fails):
            self.refused(lambda: gapsedit.undo(self.home, NOW), "cannot write")
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.read(), self.original)

    def test_undo_a_yes(self):
        self.yes()
        got = self.current()
        self.assertTrue(got["can_undo"])
        self.assertEqual(got["last_save"], "This takes back your yes to RxJS, with the skill RxJS and a bullet for Examplecorp, "
                                           "and asks about it again.")
        self.assertEqual(gapsedit.undo(self.home, NOW), "undone: RxJS is waiting for an answer again")
        self.assertEqual(self.read(), self.original)
        self.assertEqual(self.waiting(), [("RxJS", "open"), ("Go", "open")])
        self.assertFalse(self.current()["can_undo"])
        self.refused(lambda: gapsedit.undo(self.home, NOW), "nothing to undo")

    def test_undo_a_no_and_a_skip(self):
        self.save({"topic": "go", "answer": "skip"})
        self.save({"topic": "go", "answer": "no"})
        self.assertEqual(self.current()["last_save"], "This takes back your no to Go, and asks about it again.")
        gapsedit.undo(self.home, NOW)
        self.save({"topic": "go", "answer": "skip"})
        self.assertEqual(self.current()["last_save"], "This takes back your skip of Go, and asks about it again.")
        self.save({"topic": "go", "answer": "no"})
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.waiting(), [("RxJS", "open"), ("Go", "skipped")])

    def test_undo_never_loses_a_later_change(self):
        self.yes()
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"delete_skill": "Terraform"}, NOW)
        self.assertFalse(self.current()["can_undo"])
        self.refused(lambda: gapsedit.undo(self.home, NOW), "facts.toml changed after that answer")

    def test_undo_after_the_topic_moved_on(self):
        self.save({"topic": "go", "answer": "no"})
        gaps.retopic_now(self.home, "Go", "RxJS", NOW)
        self.assertFalse(self.current()["can_undo"])
        self.refused(lambda: gapsedit.undo(self.home, NOW), "nothing to undo")

    def test_undo_never_leaves_a_later_bullet_without_its_skill(self):
        self.yes(bullet=None)
        add = {"role": "Examplecorp", "text": TEXT, "skills": ["RxJS"], "tags": [], "tracks": ["A"]}
        bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"add": add}, NOW)
        self.assertFalse(self.current()["can_undo"])
        self.refused(lambda: gapsedit.undo(self.home, NOW), "bullets.toml changed after that answer")

    def test_undo_puts_back_the_first_file_when_the_second_fails(self):
        self.yes()
        real, failed = fileedit._write, []

        def fails_once(path, data):
            if path.name == "facts.toml" and not failed:
                failed.append(path)
                raise JobInTheBagError("cannot write facts.toml")
            real(path, data)

        with mock.patch("jobinthebag.fileedit._write", side_effect=fails_once):
            self.refused(lambda: gapsedit.undo(self.home, NOW), "cannot write facts")
        self.assertTrue(self.current()["can_undo"])

    def test_undo_covers_an_interview_answer(self):
        self.current()
        gaps.answer(self.home, "RxJS", {"answer": "yes", "skill": {"name": "RxJS", "roles": ["Testco"], "depth": "strong"}}, NOW)
        self.assertEqual(self.current()["last_save"], "This takes back your yes to RxJS, with the skill RxJS, and asks about it again.")
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.read(), self.original)

    def due(self, now):
        conn = db.connect(db_path(self.home))
        try:
            return gaps.due(conn, now)["due"]
        finally:
            conn.close()

    def sort(self, **answers):
        return self.save({"sort": answers})

    def test_sorting_saves_several_answers_and_no_file(self):
        self.sort(rxjs="used", go="no")
        self.assertEqual(self.waiting(), [("RxJS", "used")])
        self.assertEqual(self.read(), self.original)
        got = self.current()
        self.assertEqual((got["sorted"], got["answered"]), (1, []))   # the no; a yes still waits for its details
        self.assertIn("your no to Go", got["last_save"])

    def test_a_yes_that_waits_for_details_is_finished_later(self):
        self.sort(rxjs="used")
        self.assertIn("RxJS", self.yes())
        got = self.current()
        self.assertEqual((got["sorted"], got["answered"]), (1, [{"key": "rxjs", "name": "RxJS"}]))
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.waiting(), [("Go", "open"), ("RxJS", "used")])

    def test_a_sorted_answer_can_be_changed(self):
        for first in ("no", "skip", "used"):
            self.sort(go=first)
            self.sort(go="open")
            self.assertEqual(self.waiting(), [("RxJS", "open"), ("Go", "open")])
            self.assertFalse(self.current()["can_undo"])
        self.sort(go="no")
        self.sort(go="used")
        self.assertIn(("Go", "used"), self.waiting())

    def test_a_yes_in_the_facts_is_not_sorted_away(self):
        self.yes()
        for kind in ("open", "no", "used"):
            self.refused(lambda k=kind: self.sort(rxjs=k), "RxJS was already answered")

    def test_sorting_is_all_or_nothing(self):
        self.refused(lambda: self.sort(go="no", gone="no"), "no longer there")
        for wrong in ({"sort": {}}, {"sort": {"go": "yes"}}, {"sort": ["go"]}, {"sort": {"go": "no"}, "topic": "go"}):
            self.refused(lambda w=wrong: self.save(w), "one answer|sort")

    def test_topics_that_need_details_still_count(self):
        self.sort(rxjs="used", go="used")
        self.assertEqual(dashboard.app_payload(self.home, NOW, view="gaps")["gaps"], 2)
        self.assertTrue(self.due(NOW + timedelta(minutes=1)))
        conn = db.connect(db_path(self.home))
        try:
            self.assertEqual([t["status"] for t in gaps.answers(conn)["topics"]], ["used", "used"])   # a backup keeps them
            self.assertFalse(gaps.prompt(conn)["show"])
        finally:
            conn.close()

    def test_going_through_every_topic_counts_as_an_interview(self):
        later = NOW + timedelta(minutes=1)
        self.save({"topic": "go", "answer": "skip"})
        self.assertTrue(self.due(later))
        self.save({"topic": "rxjs", "answer": "skip"})
        self.assertFalse(self.due(later))
        gapsedit.undo(self.home, NOW)
        self.assertTrue(self.due(later))

    def test_the_other_tabs_do_not_undo_half_an_answer(self):
        self.yes()
        for tab in (factsedit, bulletedit):
            self.assertFalse(tab.current(self.home)["can_undo"])
            self.refused(lambda tab=tab: tab.undo(self.home, NOW), "undo")
        self.save({"topic": "go", "answer": "no"})
        self.assertFalse(factsedit.current(self.home)["can_undo"])

    def test_undo_brings_back_the_other_tabs_own_undo(self):
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"delete_skill": "Terraform"}, NOW)
        self.yes()
        gapsedit.undo(self.home, NOW)
        self.assertTrue(factsedit.current(self.home)["can_undo"])

    def alias_topic(self):
        """A topic kept under a skill the facts knew it by, before that other name was removed."""
        conn = db.connect(db_path(self.home))
        conn.execute("INSERT INTO gap_topics (key, name, status) VALUES ('sqlserver', 'MSSQL', 'open')")
        conn.execute("INSERT INTO gaps (key, text, topic_key, seen_at) VALUES ('t:1', 'MSSQL depth', 'sqlserver', ?)", (db.iso(NOW),))
        conn.commit()
        conn.close()
        self.files[0].write_bytes(self.original[0].replace(b'"MSSQL"', b'"MS SQL Server"'))

    def test_the_answer_goes_to_the_topic_shown(self):
        self.alias_topic()
        self.assertIn(("MSSQL", "open"), self.waiting())
        self.assertEqual(self.save({"topic": "sqlserver", "answer": "no"}), "saved: no to MSSQL. It is not asked again")
        self.assertNotIn(("MSSQL", "open"), self.waiting())
        gapsedit.undo(self.home, NOW)
        self.job("t:3", "Cove", "ready", [{"topic": "MSSQL", "text": "no MSSQL"}])
        self.current()   # a second topic with the same name
        self.assertIn("with the skill GraphQL", self.yes("sqlserver", "GraphQL", bullet=None))
        keys = [t["key"] for t in self.current()["topics"]]
        self.assertNotIn("sqlserver", keys)

    def test_a_commit_that_fails_puts_the_files_back(self):
        def broken(*_):
            raise sqlite3.OperationalError("disk I/O error")

        with mock.patch("jobinthebag.workflow.refresh_open_hashes", side_effect=broken):
            before = self.read(), self.waiting()
            with self.assertRaises(sqlite3.OperationalError):
                self.yes()
            self.assertEqual((self.read(), self.waiting()), before)
        self.yes()
        after = self.read()
        with mock.patch("jobinthebag.gaps.take_back", side_effect=broken), self.assertRaises(sqlite3.OperationalError):
            gapsedit.undo(self.home, NOW)
        self.assertEqual(self.read(), after)
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.read(), self.original)

    def test_a_busy_database_refuses_before_the_files_change(self):
        base = self.current()["base"]
        other = db.connect(db_path(self.home))
        self.addCleanup(other.close)
        real = sqlite3.connect
        quick = mock.patch("jobinthebag.db.sqlite3.connect", side_effect=lambda p, **kw: real(p, timeout=0.05))
        for hold in ("BEGIN; SELECT * FROM gaps LIMIT 1", "BEGIN IMMEDIATE"):
            for sql in hold.split("; "):
                other.execute(sql).fetchone()
            with quick, self.assertRaisesRegex(JobInTheBagError, "busy"):
                self.yes(base=base)
            other.rollback()
            self.assertEqual(self.read(), self.original)

    def test_undo_keeps_the_date_of_an_interview(self):
        self.current()
        gaps.answer(self.home, "Go", {"answer": "no"}, NOW)
        gaps.done(self.home, NOW + timedelta(hours=1))
        gapsedit.undo(self.home, NOW)
        self.assertFalse(self.due(NOW + timedelta(hours=2)))

    def test_the_interview_summary_counts_answers_from_the_app(self):
        self.save({"topic": "go", "answer": "no"})
        self.yes(now=NOW + timedelta(minutes=5))
        summary = gaps.done(self.home, NOW + timedelta(minutes=6))
        self.assertIn("1 yes, 1 no", summary)
        self.assertIn("Bolt", summary)

    def test_undo_after_the_job_is_forgotten(self):
        self.save({"topic": "go", "answer": "no"})
        conn = db.connect(db_path(self.home))
        gaps.forget_job(conn, "t:1")
        conn.commit()
        conn.close()
        shutil.rmtree(job_work_dir(self.home, "t:1"))
        self.assertFalse(self.current()["can_undo"])
        self.refused(lambda: gapsedit.undo(self.home, NOW), "nothing to undo")

    def add_to(self, bullet_id="ex-4", text=None, **kw):
        old = next(b for b in model.load_bullets(self.files[1]) if b.id == bullet_id)
        text = text or old.text[:-1] + ", with live search in RxJS."
        return old, self.save({"topic": "rxjs", "answer": "yes", "skill": {"name": "RxJS", "roles": ["Examplecorp"], "depth": "strong"},
                               "bullet": {"id": bullet_id, "text": text}, **kw})

    def test_yes_changes_a_bullet_you_have(self):
        count = len(model.load_bullets(self.files[1]))
        old, message = self.add_to()
        self.assertEqual(message, "saved: yes to RxJS, with the skill RxJS and a changed bullet for Examplecorp")
        bank = model.load_bullets(self.files[1])
        new = next(b for b in bank if b.id == old.id)
        self.assertEqual((len(bank), new.text, new.skills), (count, old.text[:-1] + ", with live search in RxJS.", [*old.skills, "RxJS"]))
        self.assertIn("a changed bullet for Examplecorp", self.current()["last_save"])
        page = resumeedit.current(self.home)      # the main resume had this bullet as text, and shows the change
        self.assertIn({"id": old.id, "text": new.text}, page["jobs"][0]["bullets"])
        gapsedit.undo(self.home, NOW)
        self.assertEqual(self.read(), self.original)

    def test_changing_a_bullet_is_checked(self):
        self.refused(lambda: self.add_to(text="Ran it on Kubernetes."), "Kubernetes")
        self.refused(lambda: self.add_to("te-1"), "not confirmed for Testco")
        self.refused(lambda: self.save({"topic": "rxjs", "answer": "yes", "bullet": {"id": "gone", "text": "x"},
                                        "skill": {"name": "RxJS", "roles": ["Examplecorp"], "depth": "strong"}}), "not in your bullet bank")

    def test_the_page_offers_every_bullet(self):
        self.assertEqual([b["id"] for b in self.current()["bullets"]], [b.id for b in model.load_bullets(self.files[1])])

    def test_the_interview_waits_to_change_a_bullet(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        run = db.start_run(conn, NOW)
        db.create_action(conn, run, "critique", {}, NOW)
        conn.commit()
        self.refused(lambda: gaps.answer(self.home, "Go", {"answer": "yes", "bullets": [{"id": "ex-4", "text": "Built it."}]}, NOW), "scout run")

    def test_a_removed_job_is_not_named(self):
        conn = db.connect(db_path(self.home))
        conn.execute("UPDATE jobs SET flags = ? WHERE key = 't:1'", (json.dumps(["removed"]),))
        conn.commit()
        conn.close()
        self.yes()
        done = gaps.done(self.home, NOW)
        self.assertIn("Bolt", done)
        self.assertNotIn("Acme", done)

    def test_commands(self):
        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            with (mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), contextlib.redirect_stdout(out),
                  contextlib.redirect_stderr(err)):
                return cli.main(list(argv)), out.getvalue(), err.getvalue()
        base = json.loads(run("gaps", "show")[1])["base"]
        code, out, _ = run("gaps", "set", "--json", json.dumps({"base": base, "changes": {"topic": "go", "answer": "no"}}))
        self.assertEqual((code, out), (0, "saved: no to Go. It is not asked again\n"))
        self.assertEqual(run("gaps", "undo")[:2], (0, "undone: Go is waiting for an answer again\n"))
        code, _, err = run("gaps", "set", "--json", "{}")
        self.assertEqual(code, 1)
        self.assertIn("jobinthebag gaps show", err)


if __name__ == "__main__":
    unittest.main()
