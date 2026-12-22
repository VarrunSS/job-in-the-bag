"""Answering gap topics in the dashboard app: what the page shows, the answers, and undoing the last one."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import bulletedit, cli, db, factsedit, fileedit, gaps, gapsedit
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
        self.assertEqual(message, "saved: yes to RxJS, with the skill RxJS and a bullet for Examplecorp. The resumes "
                                  "for Acme and Bolt can use it once you tailor them again")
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
        for bad in (None, [], {}, {"topic": "go"}, {"topic": "go", "answer": "maybe"}, {"topic": 3, "answer": "no"},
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

    def test_going_through_every_topic_counts_as_an_interview(self):
        later = NOW + timedelta(minutes=1)
        self.save({"topic": "go", "answer": "skip"})
        self.assertTrue(self.due(later))
        self.save({"topic": "rxjs", "answer": "skip"})
        self.assertFalse(self.due(later))
        gapsedit.undo(self.home, NOW)
        self.assertTrue(self.due(later))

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
