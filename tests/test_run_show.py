import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import db, runlock, runner, runshow, workflow
from jobinthebag.config import db_path
from tests.test_tailoring_workflow import NOW, SEND, TailorCase

NAMES = ["Read job alerts", "Get job descriptions", "Score them", "Write and check resumes", "Finish the report"]


class ShowTest(TailorCase):
    def setUp(self):
        super().setUp()
        (self.home / "setup.json").write_text("{}", encoding="utf-8")
        p = mock.patch.dict("os.environ", {runner.STAND_IN: "claude"})
        p.start()
        self.addCleanup(p.stop)

    def agree(self):
        runlock.run_dir(self.home).mkdir(exist_ok=True)
        (runlock.run_dir(self.home) / "allowed.json").write_text(json.dumps({"version": runner.ALLOW_VERSION}), encoding="utf-8")

    def write(self, **state):
        runlock.write_state(self.home, {"key": "k", "run": None, "started": db.iso(NOW), "ended": "", "end": "", "asleep": [], "refused": [],
                                        "resets": "", "redo": "", **state})

    def next(self, driver="app", now=NOW):
        return workflow.next_action(self.home, sources=[], now=now, driver=driver)

    def counts(self, **values):
        conn = db.connect(db_path(self.home))
        rid = conn.execute("SELECT max(id) FROM runs").fetchone()[0]
        for k, v in values.items():
            db.set_count(conn, rid, k, v)
        conn.commit()
        conn.close()

    def show(self, minutes=1, **kw):
        return runshow.show(self.home, NOW + timedelta(minutes=minutes), **kw)

    def held(self):
        folder = runlock.run_dir(self.home)
        folder.mkdir(exist_ok=True)
        return runlock.hold(folder / "lock")

    def steps(self, info):
        return [(s["mark"], s["detail"]) for s in info["steps"]]

    def finished(self, **counts):
        a = self.next()
        self.assertEqual(a["action"], "report")
        self.counts(**counts)
        self.submit(a, {})
        self.write(run=a["run_id"], ended=db.iso(NOW + timedelta(minutes=12)))

    def waiting(self, *keys):
        conn = db.connect(db_path(self.home))
        for key in keys:
            db.insert_job(conn, dict(key=key, source="email_alerts", company="Acme", role="Engineer", url="https://www.linkedin.com/jobs/view/1/"), NOW)
            db.set_status(conn, key, "needs_jd", "", None, NOW)
        conn.commit()
        conn.close()

    def test_a_page_reader_that_was_blocked(self):
        self.agree()
        self.waiting("li:901", "li:902")
        self.finished(_browser_stopped="after 0 page(s) (sign-in wall)")
        info = self.show(20)
        self.assertEqual((info["undescribed"], info["walled"]), (2, "LinkedIn asked for a sign-in"))
        self.assertEqual(self.show(8 * 24 * 60)["walled"], "")       # it may work again after a week
        self.counts(_browser_stopped="after 3 page(s) (security check)")
        self.assertEqual(self.show(20)["walled"], "LinkedIn blocked the page reader")
        self.counts(_browser_stopped="after 0 page(s) (browser pane is signed in to LinkedIn)")      # the user can put that right
        self.assertEqual(self.show(20)["walled"], "")

    def test_the_last_try_at_the_pages_counts(self):
        self.waiting("li:901", "tj:902")
        self.finished(_browser_stopped="after 0 page(s) (sign-in wall)")
        self.assertEqual(self.show(20)["walled"], "The job site asked for a sign-in")
        later = NOW + timedelta(minutes=30)
        conn = db.connect(db_path(self.home))
        db.start_run(conn, later, NOW)
        conn.commit()
        conn.close()
        self.assertNotEqual(self.show(40)["walled"], "")      # that run read no pages
        self.counts(jd_browser=2)
        self.assertEqual(self.show(40)["walled"], "")
        workflow.remove(self.home, "li:901", now=later)
        self.assertEqual(self.show(40)["undescribed"], 1)

    def test_a_finished_run_says_how_many_jobs_it_can_show(self):
        self.finished()
        before = self.show()["jobs"]
        conn = db.connect(db_path(self.home))
        run = db.last_finished_run(conn)
        for key, status in (("mn:90", "queued"), ("mn:91", "dropped")):
            db.insert_job(conn, {"key": key, "source": "manual", "company": "A", "role": "B", "status": status}, db.parse_ts(run["started_at"]))
        conn.commit()
        conn.close()
        self.assertEqual(self.show()["jobs"], before + 1)

    def test_since_when_the_next_run_looks(self):
        def day(at):
            return at.astimezone().date().isoformat()
        self.agree()
        self.assertEqual(self.show()["back"]["usual"], day(NOW - timedelta(days=3)))
        asked = day(NOW - timedelta(days=10))
        workflow.set_look_back(self.home, asked, NOW)
        got = self.show()
        self.assertEqual((got["state"], got["back"]["asked"]), ("ready", asked))
        self.finished(collected=4, duplicates=4)
        got = self.show()
        self.assertEqual((got["state"], got["looked"], got["back"]["asked"]), ("finished", asked, ""))

    # ---- the states

    def test_first_and_ready(self):
        info = self.show()
        self.assertEqual((info["state"], info["last"]), ("first", None))
        self.agree()
        self.assertEqual(self.show()["state"], "ready")
        self.finished(collected=5, duplicates=2)
        info = self.show(seen=db.iso(NOW))
        self.assertEqual((info["state"], info["last"]), ("ready", {"when": db.iso(NOW), "new": 3, "ready": 0}))

    def test_running(self):
        self.agree()
        self.add_job()
        self.next()
        self.write()
        with self.held():
            info = self.show()
        self.assertEqual((info["state"], info["run"], info["started"]), ("running", 1, db.iso(NOW)))
        self.assertFalse(info["watcher_lost"])

    def test_just_started(self):
        self.write()
        with self.held():
            info = self.show()
        self.assertEqual((info["state"], info["run"]), ("running", None))
        self.assertEqual(self.steps(info), [("now", "")] + [("todo", "")] * 4)

    def test_quiet_leaves_out_sleep(self):
        self.add_job()
        self.next()
        self.write(asleep=[[db.iso(NOW - timedelta(minutes=5)), 9000], [db.iso(NOW + timedelta(minutes=9)), 600]])
        with self.held():
            self.assertEqual(self.show(25)["state"], "running")
            self.assertEqual(self.show(35)["state"], "quiet")

    def test_held_lock_with_a_broken_state_is_running(self):
        with self.held():
            for text in ("{", "[]", '{"asleep": 3, "started": 4, "refused": 5, "ended": []}'):
                (runlock.run_dir(self.home) / "state.json").write_text(text, encoding="utf-8")
                with self.subTest(text=text):
                    self.assertEqual(self.show()["state"], "running")

    def test_elsewhere(self):
        self.add_job()
        self.next("chat")
        info = self.show(10)
        self.assertEqual((info["state"], info["can_take_over"], info["moved"]), ("elsewhere", False, db.iso(NOW)))
        self.assertTrue(self.show(31)["can_take_over"])
        self.assertNotEqual(self.show(60 * 13)["state"], "elsewhere")       # the next run closes it as stale

    def test_paused(self):
        self.agree()
        self.add_job()
        self.next()
        workflow.pause(self.home, now=NOW)
        self.write(run=1, ended=db.iso(NOW), end="limit", resets="2026-12-14T12:00:00Z", redo="Northwind")
        info = self.show()
        self.assertEqual((info["state"], info["why"], info["resets"], info["redo"]), ("paused", "limit", "2026-12-14T12:00:00Z", "Northwind"))
        self.assertEqual(self.steps(info)[3][0], "now")
        with self.held():                   # and it goes on
            self.assertEqual(self.show()["state"], "running")
        self.next("chat")
        self.assertEqual(self.show()["state"], "elsewhere")

    def test_stopped_at_the_report(self):
        self.next()
        workflow.pause(self.home, now=NOW)
        self.write(run=1, ended=db.iso(NOW), end="stopped")
        self.assertEqual([m for m, _ in self.steps(self.show())], ["done"] * 4 + ["now"])

    def test_a_lost_watcher_is_flagged(self):
        self.agree()
        self.add_job()
        self.next()
        self.write()
        info = self.show()
        self.assertEqual((info["state"], info["watcher_lost"], info["why"]), ("paused", True, "ended"))
        (runlock.run_dir(self.home) / "state.json").unlink()
        self.assertTrue(self.show()["watcher_lost"])
        runner.stop(self.home, NOW)
        self.assertFalse(self.show()["watcher_lost"])
        self.assertEqual(self.show()["state"], "paused")

    def test_claude_ended_before_it_made_a_run(self):
        self.agree()
        self.write(ended=db.iso(NOW), end="signed_out")
        info = self.show()
        self.assertEqual((info["state"], info["why"], info["run"], info["steps"]), ("paused", "signed_out", None, []))
        self.assertEqual(self.show(60 * 13)["state"], "ready")
        self.write(ended=db.iso(NOW), end="stopped")
        self.assertEqual(self.show()["state"], "ready")

    def test_a_start_that_failed_with_an_old_run_left_open(self):
        self.agree()
        self.add_job()
        self.next()
        workflow.pause(self.home, now=NOW)
        late = 60 * 20
        self.write(run=1, ended=db.iso(NOW + timedelta(minutes=late)), end="offline")
        info = self.show(late + 1)
        self.assertEqual((info["state"], info["why"], info["run"]), ("paused", "offline", None))

    def test_an_old_failure_is_not_shown_after_a_later_run(self):
        self.agree()
        self.write(ended=db.iso(NOW - timedelta(minutes=5)), end="offline")
        a = self.next(driver="chat")
        self.submit(a, {})
        self.assertEqual(self.show()["state"], "ready")

    def test_finished(self):
        self.agree()
        self.finished(collected=31)
        info = self.show()
        self.assertEqual((info["state"], info["run"], info["took"], info["new"]), ("finished", 1, 720, 31))
        self.assertEqual({m for m, _ in self.steps(info)}, {"done"})
        self.assertEqual(self.show(seen=info["started"])["state"], "ready")
        self.assertEqual(self.show(seen=db.iso(NOW - timedelta(days=1)))["state"], "finished")      # numbers start again after Clear everything

    def test_the_last_seconds_stay_at_the_last_step(self):
        self.agree()
        self.finished(ready=1)
        self.write(started=db.iso(NOW - timedelta(minutes=2)))      # the report is in and Claude says goodbye
        with self.held():
            info = self.show()
        self.assertEqual((info["state"], info["run"], info["ready"]), ("running", 1, 1))
        self.assertEqual([m for m, _ in self.steps(info)], ["done"] * 4 + ["now"])
        self.write(started=db.iso(NOW + timedelta(minutes=1)))      # the next run, before Claude has made it
        with self.held():
            self.assertEqual([m for m, _ in self.steps(self.show(2))], ["now"] + ["todo"] * 4)

    def test_nothing_new_is_not_an_error(self):
        self.agree()
        self.finished()
        info = self.show()
        self.assertEqual((info["state"], info["new"], info["notes"]), ("finished", 0, []))
        self.assertEqual([d for _, d in self.steps(info)], ["nothing new"] * 4 + [""])

    def test_a_chats_finished_run_is_not_shown_as_ours(self):
        self.agree()
        self.submit(self.next("chat"), {})
        self.assertEqual(self.show()["state"], "ready")

    def test_blocked_says_what_is_missing(self):
        with mock.patch.object(runner, "find_claude", return_value=None):
            info = self.show()
        self.assertEqual((info["state"], info["why"]), ("blocked", "no_claude"))
        with mock.patch.object(runner, "signed_in", return_value=(False, "")) as ask:
            self.assertEqual(self.show()["state"], "first")
            ask.assert_not_called()                                        # only when asked: it starts a program
            info = self.show(check=True)
        self.assertEqual((info["state"], info["why"]), ("blocked", "signed_out"))
        with mock.patch.object(runner, "signed_in", return_value=(True, "key")):
            self.assertEqual(self.show(check=True)["bill"], "key")
        (self.home / "setup.json").unlink()
        self.assertEqual(self.show()["why"], "no_source")
        (self.home / "bullets.toml").unlink()
        self.assertEqual(self.show()["why"], "no_resume")
        (self.home / "profile.toml").unlink()
        self.assertEqual(self.show()["why"], "no_profile")

    # ---- the steps and the notes

    def test_the_five_steps(self):
        self.add_job()
        a = self.next()
        conn = db.connect(db_path(self.home))
        for n in range(9):
            conn.execute("INSERT INTO jobs (key, source, status, url, found_at, updated_at) VALUES (?, 'linkedin', 'needs_jd', 'https://example.com/x', ?, ?)",
                         (f"li:{n}", db.iso(NOW), db.iso(NOW)))
        conn.execute("UPDATE jobs SET company = 'Northwind' WHERE status = 'tailoring'")
        conn.commit()
        conn.close()
        self.add_job(score=75)
        self.counts(collected=40, duplicates=9, fetched=12, shortlisted=5, tailor_started=2, _tailor_started=2)
        self.write()
        self.assertEqual(a["action"], "tailor")
        with self.held():
            info = self.show()
        self.assertEqual([s["name"] for s in info["steps"]], NAMES)
        self.assertEqual(self.steps(info), [("done", "31 new jobs"), ("done", "12 ready, 9 waiting"), ("done", "5 shortlisted"),
                                            ("now", "2 of 3, Northwind"), ("todo", "")])

    def test_of_three_counts_what_can_be_written(self):
        self.add_job()
        asked = self.add_job(score=40, status="skipped")
        workflow.request_tailor(self.home, asked, now=NOW)
        self.next()
        self.write()
        with self.held():
            self.assertEqual(self.steps(self.show())[3], ("now", "1 of 2, Examplecorp"))

    def test_the_step_follows_the_run(self):
        profile = self.home / "profile.toml"
        profile.write_text(profile.read_text(encoding="utf-8").replace(
            "[sources.email_alerts]\nenabled = false", '[sources.email_alerts]\nenabled = true\nmode = "agent"\nsenders = ["a@example.com"]'), encoding="utf-8")
        self.add_job(status="fetched")
        self.write()
        at = []
        with self.held():
            for result in ({"saved": 0}, None):
                a = self.next()
                at.append((a["action"], [m for m, _ in self.steps(self.show())].index("now")))
                if result:
                    self.submit(a, result)
        self.assertEqual(at, [("save_emails", 0), ("score", 2)])

    def test_the_notes(self):
        self.agree()
        self.finished(_mail_unread="no mail tool", _unread=True, _budget_hit=True)
        self.write(run=1, ended=db.iso(NOW), refused=["Bash"])
        self.assertEqual(self.steps(self.show())[0], ("done", "not read"))
        self.assertEqual(self.show()["notes"], [{"code": "mail", "why": "no mail tool"}, {"code": "refused", "names": ["Bash"]}, {"code": "budget"}])
        p = self.home / "profile.toml"
        text = p.read_text(encoding="utf-8")
        self.assertEqual(text.count("[sources.email_alerts]\nenabled = false"), 1)
        p.write_text(text.replace("[sources.email_alerts]\nenabled = false", '[sources.email_alerts]\nenabled = true\nmode = "imap"\nsenders = ["a@example.com"]\n'
                                  'imap_user = "me@example.com"\nimap_password_env = "JOBINTHEBAG_TEST_PW"'), encoding="utf-8")
        self.assertEqual(self.show()["notes"][0], {"code": "mailbox", "why": "no mail tool"})

    def test_it_writes_nothing(self):
        def tree():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(self.home).rglob("*") if p.is_file()}
        self.show()
        self.assertFalse(db_path(self.home).exists())
        self.add_job()
        c = self.tailor_pass()
        self.write()
        before = tree()
        self.show()
        self.assertEqual(tree(), before)
        self.submit(c, SEND)


if __name__ == "__main__":
    unittest.main()
