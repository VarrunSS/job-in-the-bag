"""Clearing the profile or everything, and the backups that bring it back."""
import contextlib
import copy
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

from jobinthebag import cli, dashboard, datapage, db, gaps, mydata, resumeedit, runlock, setupedit, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import JobInTheBagError
from tests.resume_fixtures import copy_home
from tests.test_setupedit import ANSWER, TEXT

NOW = datetime(2026, 12, 26, 20, 50, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


def tree(home):
    """Every file in the profile folder but the backups, with its content. The database is compared by its rows."""
    return {p.relative_to(home).as_posix(): p.read_bytes() for p in sorted(home.rglob("*"))
            if p.is_file() and "cleared" not in p.relative_to(home).parts and p.name != "jobinthebag.db"}


def rows(home):
    conn = db.connect(db_path(home))
    try:
        return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1") if r[0] != "other_resume"] for t in ("jobs", "gaps", "gap_topics", "meta", "events")}
    finally:
        conn.close()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = copy_home(Path(tmp.name))
        for name in ("README.md", "plan.json", "plan-bad.json", "demo", "jd"):   # not part of a real profile folder
            p = self.home / name
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        for name, text in (("backups/facts-aa.toml", "old"), ("cache/jd/li_1.txt", "a job"), ("inbox/x.eml", "mail"),
                           ("out/2026-12/Examplecorp - Dev (li_1)/Sam_Resume.pdf", "pdf"), ("work/li_1/plan.json", "{}"), ("denylist.txt", "mine")):
            p = self.home / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        self.sql("INSERT INTO jobs (key, source, company, role, found_at, status, score, updated_at) "
                 "VALUES ('li:1', 'x', 'Examplecorp', 'Dev', '2026-12-01T00:00:00Z', 'shortlisted', 80, '2026-12-01T00:00:00Z')",
                 "INSERT INTO gaps (key, text, topic_key, seen_at) VALUES ('li:1', 'No Rust', 'rust', '2026-12-01T00:00:00Z')",
                 "INSERT INTO gaps (key, text, topic_key, seen_at) VALUES ('li:1', 'No Go', 'go', '2026-12-01T00:00:00Z')",
                 "INSERT INTO gap_topics VALUES ('rust', 'Rust', 'no', '2026-12-02T00:00:00Z', '')",
                 "INSERT INTO gap_topics VALUES ('go', 'Go', 'open', '', '')",
                 "INSERT INTO gap_topics VALUES ('golang', 'Golang', 'merged', '', 'go')",
                 "INSERT INTO meta VALUES ('last_gap_interview', '2026-12-02T00:00:00Z')")

    def sql(self, *statements):
        conn = db.connect(db_path(self.home))
        for s in statements:
            conn.execute(s)
        conn.commit()
        conn.close()

    def refused(self, pattern, func, *args):
        files, data, kept = tree(self.home), rows(self.home), mydata.backups(self.home)
        with self.assertRaisesRegex(JobInTheBagError, pattern):
            func(self.home, *args)
        self.assertEqual((tree(self.home), rows(self.home), mydata.backups(self.home)), (files, data, kept))

    def ids(self):
        return [b["id"] for b in mydata.backups(self.home)]


class ClearTest(Base):
    def test_profile_only_keeps_the_jobs(self):
        mydata.clear(self.home, "profile", NOW)
        self.assertEqual(sorted(tree(self.home)), ["cache/jd/li_1.txt", "denylist.txt", "inbox/x.eml",
                                                   "out/2026-12/Examplecorp - Dev (li_1)/Sam_Resume.pdf", "work/li_1/plan.json"])
        now = rows(self.home)
        self.assertEqual(len(now["jobs"]), 1)
        self.assertEqual([t[2] for t in now["gap_topics"]], ["open", "merged", "open"])   # to ask again, against the new resume
        self.assertFalse(setupedit.done(self.home)["preferences"])

    def test_an_unfinished_review_goes_too(self):
        (self.home / "setup-draft.json").write_text("{}", encoding="utf-8")
        mydata.clear(self.home, "profile", NOW)
        self.assertNotIn("setup-draft.json", tree(self.home))

    def test_everything_leaves_only_what_is_not_ours(self):
        mydata.clear(self.home, "all", NOW)
        self.assertEqual((list(tree(self.home)), db_path(self.home).exists()), (["denylist.txt"], False))

    def test_each_comes_back_exactly(self):
        workflow.keep_all(self.home)
        files, data = tree(self.home), rows(self.home)
        for kind in mydata.KINDS:
            with self.subTest(kind=kind):
                mydata.clear(self.home, kind, NOW)
                mydata.restore(self.home, self.ids()[0], LATER)
                self.assertEqual((tree(self.home), rows(self.home), self.ids()), (files, data, []))

    def test_a_track_kept_elsewhere(self):
        text = (self.home / "profile.toml").read_text(encoding="utf-8")
        track = load_profile(self.home).tracks[0].resume
        outside = self.home.parent / "outside.txt"
        outside.write_text("mine", encoding="utf-8")
        (self.home / "resumes").mkdir()
        shutil.move(self.home / track, self.home / "resumes" / "cv.txt")
        more = f'\n[[tracks]]\nname = "Z"\nlabel = "Other"\nresume = {json.dumps(str(outside))}\n'
        (self.home / "profile.toml").write_text(text.replace(json.dumps(track), '"resumes/cv.txt"') + more, encoding="utf-8")
        files = tree(self.home)
        self.assertEqual(mydata.current(self.home, NOW)["outside"], [str(outside)])
        mydata.clear(self.home, "profile", NOW)
        self.assertNotIn("resumes/cv.txt", tree(self.home))
        self.assertTrue(outside.is_file())
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual(tree(self.home), files)

    def test_waits_for_a_scout_run(self):
        conn = db.connect(db_path(self.home))
        db.start_run(conn, NOW, NOW - timedelta(hours=1))
        conn.commit()
        conn.close()
        for kind in mydata.KINDS:
            self.refused("scout run", mydata.clear, kind, NOW)
        mydata.clear(self.home, "profile", NOW + timedelta(days=2))   # a run left open long ago does not count

    def open_run(self, paused):
        conn = db.connect(db_path(self.home))
        rid = db.start_run(conn, NOW, NOW - timedelta(hours=1))
        db.set_count(conn, rid, "_paused", db.iso(NOW) if paused else "")
        conn.commit()
        conn.close()

    def finished(self):
        conn = db.connect(db_path(self.home))
        try:
            return db.open_run(conn) is None
        finally:
            conn.close()

    def test_clear_is_refused_while_the_scout_runs(self):
        self.open_run(paused=True)
        runlock.run_dir(self.home).mkdir()
        with runlock.hold(runlock.run_dir(self.home) / "lock"):
            for kind in mydata.KINDS:      # Windows lets nobody read a locked file, so `refused` cannot compare here
                with self.assertRaisesRegex(JobInTheBagError, "stop the scout first"):
                    mydata.clear(self.home, kind, NOW)
        self.assertEqual(mydata.backups(self.home), [])
        self.assertFalse(self.finished())

    def test_clear_closes_a_paused_run_first(self):
        self.open_run(paused=True)
        runlock.write_state(self.home, {"end": "stopped"})
        mydata.clear(self.home, "all", NOW)
        self.assertEqual(runlock.read_state(self.home), {})
        mydata.restore(self.home, self.ids()[0], NOW)
        self.assertTrue(self.finished())

    def test_deleting_a_backup_keeps_a_paused_run(self):
        mydata.clear(self.home, "resume", NOW)
        self.open_run(paused=True)
        mydata.delete(self.home, self.ids()[0])
        self.assertFalse(self.finished())

    def test_a_file_in_use_leaves_everything_as_it_was(self):
        real = os.rename

        def rename(a, b):
            if Path(a).name == "tracks":
                raise PermissionError(13, "in use")
            real(a, b)
        with mock.patch.object(mydata.os, "rename", rename), mock.patch.object(mydata.time, "sleep"):
            self.refused("tracks.*nothing was changed", mydata.clear, "all", NOW)

    def test_a_failed_database_change_leaves_everything_as_it_was(self):
        with mock.patch.object(gaps, "clear_answers", side_effect=[JobInTheBagError("no"), None]):   # then the roll back works
            self.refused("no", mydata.clear, "profile", NOW)

    def test_refuses_what_it_does_not_know(self):
        self.refused("profile or all", mydata.clear, "tracks", NOW)
        (self.home / "cleared").mkdir()
        for bad in ("", "..", "20261226-205000", "../out", "x" * 300):
            self.refused("no backup", mydata.restore, bad, NOW)
            self.refused("no backup", mydata.delete, bad)
        mydata.clear(self.home, "all", NOW)
        with self.assertRaisesRegex(JobInTheBagError, "nothing to clear"):
            mydata.clear(self.home, "all", LATER)

    def test_two_in_one_second(self):
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        mydata.clear(self.home, "profile", NOW)
        self.assertEqual(len(self.ids()), 2)


class CrashTest(Base):
    """The program is killed between two moves: no clean-up runs."""

    def killed(self, func, *args, after=2):
        real, left = os.rename, [after]

        def rename(a, b):
            if not left[0]:
                raise KeyboardInterrupt
            left[0] -= 1
            real(a, b)
        with mock.patch.object(mydata.os, "rename", rename), mock.patch.object(mydata, "_settle", return_value=(False, "")), self.assertRaises(KeyboardInterrupt):
            func(self.home, *args)

    def test_half_a_clear_is_put_back(self):
        files, data = tree(self.home), rows(self.home)
        self.killed(mydata.clear, "all", NOW)
        self.assertNotEqual(tree(self.home), files)
        said = mydata.restore(self.home, self.ids()[0], LATER)
        self.assertIn("back", said)
        self.assertEqual((tree(self.home), rows(self.home), self.ids()), (files, data, []))

    def test_a_new_profile_made_since_is_not_lost(self):
        files, data = tree(self.home), rows(self.home)
        self.killed(mydata.clear, "profile", NOW)
        self.assertFalse((self.home / "profile.toml").exists())
        new = b"# made by hand"
        (self.home / "profile.toml").write_bytes(new)
        mydata.clear(self.home, "profile", LATER)
        self.assertEqual((self.home / "cleared" / self.ids()[0] / "data" / "profile.toml").read_bytes(), new)
        mydata.restore(self.home, self.ids()[1], LATER)
        self.assertEqual((tree(self.home), rows(self.home)), (files, data))   # the old one is whole again

    def test_half_a_restore_can_be_done_again(self):
        files = tree(self.home)
        mydata.clear(self.home, "profile", NOW)
        self.killed(mydata.restore, self.ids()[0], LATER)
        self.assertFalse(setupedit.done(self.home)["preferences"])   # profile.toml comes last
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual(tree(self.home), files)


    def test_a_leftover_journal_never_takes_the_live_data(self):
        workflow.keep_all(self.home)
        """The restore is done, but the list of moves could not be deleted."""
        files, data = tree(self.home), rows(self.home)
        for kind in mydata.KINDS:
            for act in ("delete", "open", "clear"):
                with self.subTest(kind=kind, act=act):
                    mydata.clear(self.home, kind, NOW)
                    ident = self.ids()[0]
                    with mock.patch.object(mydata, "_unlink", side_effect=PermissionError(13, "in use")):
                        self.assertIn("restored", mydata.restore(self.home, ident, LATER))
                    self.assertTrue((self.home / "cleared" / "moving.json").is_file())
                    self.assertEqual(self.ids(), [])
                    if act == "delete":
                        with self.assertRaises(JobInTheBagError):
                            mydata.delete(self.home, ident)
                    elif act == "open":
                        dashboard.app_payload(self.home, LATER)
                    else:
                        mydata.clear(self.home, kind, LATER)
                        mydata.restore(self.home, self.ids()[0], LATER)
                    self.assertEqual((tree(self.home), rows(self.home)), (files, data))
                    self.assertFalse((self.home / "cleared" / "moving.json").exists())

    def test_opening_the_app_puts_a_half_done_clear_back(self):
        files, data = tree(self.home), rows(self.home)
        self.killed(mydata.clear, "all", NOW)
        self.assertEqual(dashboard.app_payload(self.home, LATER)["view"], "jobs")
        self.assertEqual((tree(self.home), rows(self.home), self.ids()), (files, data, []))

    def test_a_new_profile_waits_for_a_half_done_clear(self):
        files = tree(self.home)
        self.killed(mydata.clear, "profile", NOW)
        with self.assertRaisesRegex(JobInTheBagError, "already exists"):
            setupedit.create(self.home)
        self.assertEqual(tree(self.home), files)

    def test_nothing_starts_a_put_back_during_a_scout_run(self):
        mydata.clear(self.home, "profile", NOW)
        with mock.patch.object(mydata, "_unlink", side_effect=PermissionError(13, "in use")):
            mydata.restore(self.home, self.ids()[0], NOW)
        conn = db.connect(db_path(self.home))
        db.start_run(conn, NOW, NOW - timedelta(hours=1))
        conn.commit()
        conn.close()
        self.refused("scout run", mydata.clear, "profile", NOW)

    def test_newer_answers_survive_a_put_back(self):
        busy = sqlite3.OperationalError("database is locked")
        with mock.patch.object(gaps, "clear_answers", side_effect=busy), mock.patch.object(mydata, "_unlink", side_effect=PermissionError(13, "x")):
            with self.assertRaisesRegex(JobInTheBagError, "locked"):
                mydata.clear(self.home, "profile", NOW)
        self.sql("UPDATE gap_topics SET status = 'no' WHERE key = 'go'")
        now = rows(self.home)
        with self.assertRaises(JobInTheBagError):
            mydata.delete(self.home, "20200101-000000")
        self.assertEqual(rows(self.home), now)

    def test_a_put_back_that_fails_too_says_so(self):
        real = os.rename

        def rename(a, b):
            if Path(a).name == "out" or "cleared" in Path(a).parts:
                raise PermissionError(13, "in use")
            real(a, b)
        files = tree(self.home)
        with mock.patch.object(mydata.os, "rename", rename), mock.patch.object(mydata.time, "sleep"):
            with self.assertRaises(JobInTheBagError) as e:
                mydata.clear(self.home, "all", NOW)
        self.assertNotIn("nothing was changed", str(e.exception))
        self.assertIn("nothing is lost", str(e.exception))
        dashboard.app_payload(self.home, LATER)
        self.assertEqual(tree(self.home), files)

    def test_a_damaged_journal_is_set_aside(self):
        for text in ("", "{}", "[]", '{"id": "x"'):
            (self.home / "cleared").mkdir(exist_ok=True)
            (self.home / "cleared" / "moving.json").write_text(text, encoding="utf-8")
            mydata.clear(self.home, "all", NOW)
            mydata.restore(self.home, self.ids()[0], LATER)

    def test_one_at_a_time(self):
        with mydata._alone(self.home):
            self.refused("still running", mydata.clear, "all", NOW)
            self.assertEqual(dashboard.app_payload(self.home, LATER)["view"], "jobs")

    def test_a_delete_that_stopped_is_finished_later(self):
        mydata.clear(self.home, "profile", NOW)
        with mock.patch.object(mydata.shutil, "rmtree", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            mydata.delete(self.home, self.ids()[0])
        dashboard.app_payload(self.home, LATER)
        self.assertEqual([p.name for p in (self.home / "cleared").iterdir()], ["lock"])


class OddTest(Base):
    def test_a_track_in_other_letter_case(self):
        p = self.home / "profile.toml"
        track = load_profile(self.home).tracks[0].resume
        p.write_text(p.read_text(encoding="utf-8").replace(json.dumps(track), json.dumps(track.replace("tracks", "Tracks"))), encoding="utf-8")
        if not (self.home / "Tracks").is_dir():
            self.skipTest("letter case counts here")
        workflow.keep_all(self.home)
        files = tree(self.home)
        for kind in mydata.KINDS:
            mydata.clear(self.home, kind, NOW)
            mydata.restore(self.home, self.ids()[0], LATER)
            self.assertEqual(tree(self.home), files)

    def test_files_that_cannot_be_read_can_still_be_cleared(self):
        (self.home / "bullets.toml").write_bytes(b"caf\xe9 = 1")
        self.assertIn("bullets.toml", mydata.current(self.home, NOW)["clear"]["profile"])
        db_path(self.home).write_bytes(b"not a database" * 100)
        with self.assertRaisesRegex(JobInTheBagError, "database"):
            mydata.clear(self.home, "profile", NOW)
        self.assertTrue((self.home / "profile.toml").is_file())
        mydata.clear(self.home, "all", NOW)
        self.assertEqual(list(tree(self.home)), ["denylist.txt"])

    def test_answers_that_cannot_be_read_do_not_stop_a_restore(self):
        files = tree(self.home)
        mydata.clear(self.home, "profile", NOW)
        (self.home / "cleared" / self.ids()[0] / "answers.json").write_text("{", encoding="utf-8")
        self.assertIn("gap answers", mydata.restore(self.home, self.ids()[0], LATER))
        self.assertEqual(tree(self.home), files)

    def test_an_answer_to_a_topic_that_was_merged_since(self):
        mydata.clear(self.home, "profile", NOW)
        self.sql("UPDATE gap_topics SET status = 'merged', note = 'go' WHERE key = 'rust'")
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual({t[0]: t[2] for t in rows(self.home)["gap_topics"]}, {"rust": "merged", "go": "no", "golang": "merged"})

    def test_a_file_in_the_way_is_named(self):
        mydata.clear(self.home, "all", NOW)
        (self.home / "tracks").mkdir()
        (self.home / "tracks" / "mine.txt").write_text("x", encoding="utf-8")
        with mock.patch.object(mydata, "_items", return_value=[]):
            self.refused("already something.*Rename", mydata.restore, self.ids()[0], LATER)


class RestoreTest(Base):
    def test_switching_back_and_forth(self):
        first = tree(self.home)
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        second = tree(self.home)
        self.assertIn("new backup", mydata.restore(self.home, self.ids()[0], LATER))
        self.assertEqual(tree(self.home), first)
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual(tree(self.home), second)
        self.assertEqual(len(self.ids()), 1)

    def test_a_restore_that_fails_keeps_the_present_profile(self):
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        real, old = os.rename, self.ids()[0]

        def rename(a, b):
            if old in Path(a).parts and Path(a).name == "profile.toml":
                raise PermissionError(13, "in use")
            real(a, b)
        with mock.patch.object(mydata.os, "rename", rename), mock.patch.object(mydata.time, "sleep"):
            self.refused("profile.toml", mydata.restore, old, LATER)

    def test_the_profile_goes_back_beside_other_jobs(self):
        mydata.clear(self.home, "profile", NOW)
        profile = self.ids()[0]
        mydata.clear(self.home, "all", LATER)
        mydata.restore(self.home, profile, LATER)
        self.assertTrue(setupedit.done(self.home)["preferences"])
        self.assertEqual([t[:3] for t in rows(self.home)["gap_topics"]], [("rust", "Rust", "no")])   # still not asked again

    def test_empty_folders_do_not_stop_it(self):
        files = tree(self.home)
        mydata.clear(self.home, "all", NOW)
        (self.home / "tracks").mkdir()
        (self.home / "cache" / "jd").mkdir(parents=True)
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual(tree(self.home), files)

    def test_a_changed_list_cannot_write_outside(self):
        mydata.clear(self.home, "profile", NOW)
        about = self.home / "cleared" / self.ids()[0] / "about.json"
        about.write_text(about.read_text(encoding="utf-8").replace('"facts.toml"', '"../../facts.toml"'), encoding="utf-8")
        self.assertEqual(self.ids(), [])


class DeleteTest(Base):
    def test_for_good(self):
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        mydata.clear(self.home, "all", LATER)
        new, old = self.ids()
        os.chmod(next((self.home / "cleared" / old / "data" / "tracks").iterdir()), 0o444)
        mydata.delete(self.home, old)
        self.assertEqual((self.ids(), sorted(p.name for p in (self.home / "cleared").iterdir())), ([new], [new, "lock"]))

    def test_a_backup_in_use_stays_whole(self):
        mydata.clear(self.home, "profile", NOW)
        with mock.patch.object(mydata.os, "rename", side_effect=PermissionError(13, "in use")), mock.patch.object(mydata.time, "sleep"):
            with self.assertRaisesRegex(JobInTheBagError, "nothing was deleted"):
                mydata.delete(self.home, self.ids()[0])
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertTrue(setupedit.done(self.home)["resume"])


class SaidTest(Base):
    def test_what_the_page_gets(self):
        now = mydata.current(self.home, NOW)
        self.assertEqual(now["backups"], [])
        self.assertIn("1 gap answer", now["clear"]["profile"])
        self.assertIn("1 job, with its status and notes", now["clear"]["all"])
        self.assertIn("1 tailored resume", now["clear"]["all"])
        mydata.clear(self.home, "all", NOW)
        b = mydata.backups(self.home)[0]
        self.assertEqual((b["what"], b["size"] > 0, "1 job" in b["holds"]), ("Everything", True, True))
        self.assertIn("Dec 2026", b["when"])

    def test_the_card(self):
        mydata.clear(self.home, "profile", NOW)
        self.assertIn("Restore it", dashboard.app_payload(self.home, LATER)["html"])   # the setup offers it
        setupedit.create(self.home)
        html = dashboard.app_payload(self.home, LATER, "preferences")["html"]
        self.assertIn(f'data-act="delete" data-id="{self.ids()[0]}"', html)
        self.assertEqual(html.count('data-clear="'), 2)
        bad = '</script><img src=x>"'
        state = mydata.current(self.home, LATER) | {"outside": [bad]}
        state["backups"][0]["holds"] = bad
        self.assertNotIn("<img", datapage.card(state))

    def test_an_empty_resume_file_is_not_a_resume(self):
        mydata.clear(self.home, "all", NOW)
        setupedit.create(self.home)
        self.assertEqual(mydata.current(self.home, NOW)["clear"]["all"], ["Preferences"])

    def test_jobs_scored_against_another_resume_say_so(self):
        def note():
            return "another resume" in dashboard.app_payload(self.home, LATER)["html"]
        self.assertFalse(note())
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        self.assertTrue(note())
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertFalse(note())   # the resume they were scored against is back, and nothing was scored in between

    def test_it_is_the_time_of_the_score_that_counts(self):
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        self.sql("INSERT INTO events (key, at, kind, data) VALUES ('li:1', '2026-12-26T21:00:00Z', 'status', '{\"from\": \"new\", \"to\": \"shortlisted\"}')")
        self.assertNotIn("another resume", dashboard.app_payload(self.home, LATER)["html"])   # scored since, with this one

    def test_jobs_scored_while_another_profile_was_there_say_so(self):
        mydata.clear(self.home, "profile", NOW)
        setupedit.create(self.home)
        self.sql("INSERT INTO jobs (key, source, company, role, found_at, status, score, updated_at) "
                 "VALUES ('li:2', 'x', 'Testco', 'Dev', '2026-12-26T21:00:00Z', 'shortlisted', 80, '2026-12-26T21:00:00Z')")
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertIn("another resume", dashboard.app_payload(self.home, LATER)["html"])
        self.sql("UPDATE jobs SET status = 'applied' WHERE key = 'li:2'")
        self.assertNotIn("another resume", dashboard.app_payload(self.home, LATER)["html"])


class StartOverTest(Base):
    def setUp(self):
        super().setUp()
        (self.home / "setup.json").write_text('{"sources": "2026-12-01"}', encoding="utf-8")
        (self.home / "backups" / "profile-bb.toml").write_text("old", encoding="utf-8")
        workflow.keep_all(self.home)

    def new_resume(self):
        """Another resume, added the way the setup page does it."""
        d = setupedit.draft({"text": TEXT, "answer": copy.deepcopy(ANSWER)})
        for s in d["skills"]:
            s["depth"] = "strong"
        d["numbers"] = [n["number"] for n in d["numbers"]]
        setupedit.save(self.home, "", {"resume": d | {"text": TEXT}}, NOW)

    def test_start_over_keeps_the_rest(self):
        before = tree(self.home)
        jobs = rows(self.home)["jobs"]
        mydata.clear(self.home, "resume", NOW)
        after = tree(self.home)
        gone = set(before) - set(after)
        self.assertEqual({k: before[k] for k in after}, after)
        self.assertEqual({g.split("/")[0] for g in gone}, {"bullets.toml", "facts.toml", "tracks", "backups"})
        self.assertIn("backups/profile-bb.toml", after)
        self.assertEqual(rows(self.home)["jobs"], jobs)
        done = setupedit.done(self.home)
        self.assertEqual((done["preferences"], done["resume"], done["sources"]), (True, False, True))
        self.assertEqual(mydata.backups(self.home)[0]["what"], "Resume only")
        self.assertNotIn("Preferences", mydata.backups(self.home)[0]["holds"])

    def test_start_over_then_restore(self):
        def kept(home):      # the setup saves the profile, and an undo step of that fits only its own version
            return {k: v for k, v in tree(home).items() if not k.startswith("backups/profile-")}
        files, data = kept(self.home), rows(self.home)
        mydata.clear(self.home, "resume", NOW)
        self.new_resume()
        newer = kept(self.home)
        said = mydata.restore(self.home, self.ids()[0], LATER)
        self.assertIn("your resume", said)
        self.assertEqual((kept(self.home), rows(self.home)), (files, data))     # the label in the profile too
        mydata.restore(self.home, self.ids()[0], LATER + timedelta(hours=1))
        self.assertEqual(kept(self.home), newer)

    def test_a_failure_at_any_move_changes_nothing(self):
        moves = len(mydata._items(self.home, "resume"))
        self.assertGreater(moves, 3)
        real = os.rename
        for stop in range(moves):
            seen = []

            def rename(a, b, stop=stop, seen=seen):
                if "cleared" in Path(b).parts:
                    seen.append(a)
                    if len(seen) > stop:
                        raise PermissionError(13, "in use")
                real(a, b)
            with self.subTest(stop=stop), mock.patch.object(mydata.os, "rename", rename), mock.patch.object(mydata.time, "sleep"):
                self.refused("nothing was changed", mydata.clear, "resume", NOW)

    def test_ready_resumes_are_counted_and_keep_what_they_were_made_from(self):
        self.assertEqual(mydata.start_over(self.home)["ready"], 0)
        self.sql("UPDATE jobs SET status = 'ready'")
        self.assertEqual(resumeedit.current(self.home)["start_over"]["ready"], 1)
        for p in (self.home / "work" / "li_1").iterdir():
            if p.name != "plan.json":
                p.unlink()
        mydata.clear(self.home, "resume", NOW)
        self.assertGreater(len(list((self.home / "work" / "li_1").iterdir())), 1)

    def test_what_cannot_be_read_can_still_be_cleared(self):
        (self.home / "bullets.toml").write_bytes(b"caf\xe9 = 1")
        mydata.clear(self.home, "resume", NOW)
        self.assertFalse(setupedit.done(self.home)["resume"])

    def test_a_restore_needs_a_profile_with_that_track(self):
        mydata.clear(self.home, "resume", NOW)
        ident = self.ids()[0]
        p = self.home / "profile.toml"
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace('name = "A"', 'name = "Q"'), encoding="utf-8")
        self.refused("resume track A", mydata.restore, ident, LATER)
        p.write_text(text, encoding="utf-8")
        mydata.clear(self.home, "profile", LATER)
        self.refused("your profile first", mydata.restore, ident, LATER)

    def test_only_with_one_track_in_the_profile_folder(self):
        p = self.home / "profile.toml"
        text = p.read_text(encoding="utf-8")
        p.write_text(text + '\n[[tracks]]\nname = "Z"\nlabel = "Other"\nresume = "tracks/z.json"\n', encoding="utf-8")
        self.refused("more than one resume track", mydata.clear, "resume", NOW)
        self.assertIn("more than one", mydata.start_over(self.home)["why"])
        outside = self.home.parent / "mine.json"
        shutil.copy(self.home / "tracks" / "a.json", outside)
        p.write_text(text.replace(json.dumps(load_profile(self.home).tracks[0].resume), json.dumps(str(outside))), encoding="utf-8")
        self.refused("outside the profile folder", mydata.clear, "resume", NOW)

    def test_a_profile_clear_brings_the_new_fields_back(self):
        now = resumeedit.current(self.home)
        resumeedit.save(self.home, now["base"], {"arrange": {"order": now["order"][::-1], "hidden": ["projects"] if "projects" in now["order"] else []}}, NOW)
        want = resumeedit.current(self.home)
        mydata.clear(self.home, "profile", NOW)
        mydata.restore(self.home, self.ids()[0], LATER)
        self.assertEqual(resumeedit.current(self.home), want)

    def test_a_scout_run_without_a_resume_says_so(self):
        mydata.clear(self.home, "resume", NOW)
        with self.assertRaisesRegex(JobInTheBagError, "add your resume first"):
            workflow.next_action(self.home, sources=[], now=LATER)
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        self.assertIsNone(db.open_run(conn))      # so that adding the resume is not refused for an unfinished run

    def test_the_gap_topics_open_again_and_the_jobs_say_another_resume(self):
        mydata.clear(self.home, "resume", NOW)
        self.assertEqual([t[2] for t in rows(self.home)["gap_topics"]], ["open", "merged", "open"])
        self.assertIn("another resume", dashboard.app_payload(self.home, LATER)["html"])
        for view in ("resume", "bullets", "facts", "gaps"):
            self.assertIn("Add my resume", dashboard.app_payload(self.home, LATER, view)["html"])

    def test_the_command_says_what_it_would_do(self):
        self.sql("UPDATE jobs SET status = 'ready'")
        before, out = tree(self.home), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["data", "clear", "resume"]), 1)
        self.assertRegex(out.getvalue(), r"would move to a backup: Resume, \d+ bullets.*\n.*1 tailored resume is ready")
        self.assertEqual(tree(self.home), before)


if __name__ == "__main__":
    unittest.main()
