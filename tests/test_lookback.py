"""Looking further back than the last run, for one run."""
import contextlib
import io
import json
import os
from datetime import timedelta
from unittest import mock

from jobinthebag import cli, db, lookback, triage, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import JobInTheBagError
from tests.test_sources_imap import LINKEDIN, FakeImap, ImapInTheWorkflow, alert
from tests.test_workflow import NOW, PROFILE, FakeEmail, WorkflowCase, raw


def day(days):
    return (NOW - timedelta(days=days)).astimezone().date().isoformat()


def start_of(days):
    return lookback.parse(day(days), NOW)


class LookBackCase(WorkflowCase):
    @contextlib.contextmanager
    def db(self):
        conn = db.connect(db_path(self.home))
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def look_back(self, days):
        workflow.set_look_back(self.home, day(days), NOW)

    def stored(self):
        with self.db() as conn:
            return lookback.read(conn)

    def finish(self, sources, now=NOW):
        """Skip whatever is open until the run is over."""
        while (a := self.nxt(sources, now))["action"] != "done":
            workflow.skip(self.home, a["id"], now=now)

    def add(self, key, status, days, reason="", flags=(), role="Senior .NET Developer", company=""):
        with self.db() as conn:
            db.insert_job(conn, dict(key=key, source="email_alerts", company=company or key, role=role, location="London", status=status, reason=reason,
                                     flags=list(flags), posted_at=db.iso(NOW - timedelta(days=days)), url=f"https://example.com/{key}"), NOW - timedelta(days=days))


class DateTest(LookBackCase):
    def test_a_day_starts_at_midnight_here(self):
        got = start_of(10).astimezone()
        self.assertEqual((got.date().isoformat(), got.hour, got.minute), (day(10), 0, 0))

    def test_dates_that_are_refused(self):
        for text, words in ((day(-1), "in the future"), (day(31), "last 30 days"), ("19 Dec", "YYYY-MM-DD"), ("2026-02-31", "YYYY-MM-DD"), ("", "YYYY-MM-DD")):
            with self.subTest(text=text), self.assertRaisesRegex(JobInTheBagError, words):
                lookback.parse(text, NOW)
        lookback.parse(day(30), NOW)
        lookback.parse(day(0), NOW)

    def test_the_command(self):
        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), mock.patch.object(db, "utcnow", return_value=NOW), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return cli.main(["run", "since", *args]), out.getvalue() + err.getvalue()
        code, said = run(day(10))
        self.assertEqual((code, self.stored()), (0, start_of(10)))
        self.assertIn("the next run looks back to", said)
        self.assertEqual(run("off")[0], 0)
        self.assertIsNone(self.stored())
        self.assertEqual(run("soon")[0], 1)


class RunTest(LookBackCase):
    def test_one_run_uses_it_and_the_next_does_not(self):
        self.look_back(10)
        src = FakeEmail([])
        self.finish([src])
        self.assertEqual(src.since_seen, [start_of(10)])
        self.assertIsNone(self.stored())
        self.finish([src], NOW + timedelta(days=1))
        self.assertEqual(src.since_seen[-1], NOW - timedelta(days=1))

    def test_a_date_after_the_usual_one_hides_nothing(self):
        self.look_back(1)
        src = FakeEmail([])
        self.finish([src])
        self.assertEqual(src.since_seen, [NOW - timedelta(days=3)])

    def test_it_is_kept_until_everything_was_read(self):
        self.look_back(10)
        src = FakeEmail([])
        src.unread = "the mailbox could not be opened"
        self.finish([src])
        self.assertEqual(self.stored(), start_of(10))
        src.unread = ""
        later = NOW + timedelta(days=2)
        self.finish([src], later)
        self.assertEqual(src.since_seen, [start_of(10)] * 2)
        self.assertIsNone(self.stored())

    def test_not_while_a_run_is_open(self):
        self.nxt([FakeEmail([])])
        with self.assertRaisesRegex(JobInTheBagError, "not finished"):
            self.look_back(10)


class AgeTest(LookBackCase):
    def test_jobs_dropped_for_age_come_back(self):
        self.add("li:1", "dropped", 8, "aged out")
        self.add("li:2", "dropped", 8, "aged out, no JD")
        self.add("li:3", "dropped", 12, "aged out")                       # before the date
        self.add("li:4", "dropped", 8, "contract roles not wanted")
        self.add("li:5", "dropped", 8, "aged out", ["removed"])
        self.add("li:6", "dropped", 8, "aged out", company="Same")        # it is in the list under another key
        self.add("li:7", "exported", 2, company="Same")
        self.add("li:8", "dropped", 8, "aged out", company="Twice")       # two old copies: one comes back
        self.add("li:9", "dropped", 7, "aged out", company="Twice")
        self.look_back(10)
        self.finish([FakeEmail([raw("li:20", "Senior .NET Developer", "Oldco", hours_old=9 * 24)])])
        got = {k: self.job(k)["status"] for k in [f"li:{n}" for n in range(1, 10)] + ["li:20"]}
        self.assertEqual(got, {"li:1": "needs_jd", "li:2": "needs_jd", "li:3": "dropped", "li:4": "dropped", "li:5": "dropped", "li:6": "dropped",
                               "li:7": "exported", "li:8": "dropped", "li:9": "needs_jd", "li:20": "needs_jd"})
        with self.db() as conn:
            run = db.last_finished_run(conn)
            self.assertEqual(json.loads(run["counts"])["_brought_back"], 3)
            found, worked = db.run_jobs(conn, run)
        self.assertEqual((found, worked), ({"li:20"}, {"li:1", "li:2", "li:9"}))       # See this run shows them

    def test_what_waits_is_not_dropped_in_the_next_run(self):
        self.look_back(10)
        src = FakeEmail([raw(f"li:{n}", "Senior .NET Developer", f"Co{n}", hours_old=9 * 24) for n in range(8)])       # 3 are fetched in a run
        self.finish([src])
        self.finish([src], NOW + timedelta(days=1))
        self.assertNotIn("dropped", {self.job(f"li:{n}")["status"] for n in range(8)})
        for days in (40, 41):      # the front of the queue is still tried once
            self.finish([src], NOW + timedelta(days=days))
        self.assertEqual({self.job(f"li:{n}")["status"] for n in range(8)}, {"dropped"})       # not for ever

    def test_an_old_posting_gets_no_resume_by_itself(self):
        from tests.test_tailoring_workflow import TailorCase
        case = TailorCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.add_job()
        conn = db.connect(db_path(case.home))
        self.addCleanup(conn.close)
        key = conn.execute("SELECT key FROM jobs").fetchone()[0]
        profile = load_profile(case.home)

        def queue():
            return [[j["key"] for j in part] for part in workflow.tailor_queue(conn, case.home, profile, {}, NOW)]
        db.update_job(conn, key, posted_at=db.iso(NOW - timedelta(days=20)))
        self.assertEqual(queue(), [[], [key]])            # it was on the list anyway
        db.update_job(conn, key, flags=[lookback.FLAG])
        self.assertEqual(queue(), [[], []])
        db.update_job(conn, key, flags=[lookback.FLAG, workflow.REQUEST_FLAG])
        self.assertEqual(queue(), [[key], []])            # asked for
        db.update_job(conn, key, flags=[lookback.FLAG], posted_at=db.iso(NOW - timedelta(days=13)))
        self.assertEqual(queue(), [[], [key]])

    def test_the_usual_age_rule_is_as_it_was(self):
        self.add("li:1", "needs_jd", 8)
        self.assertTrue(triage.is_aged_out(self.job("li:1"), load_profile(self.home), NOW))
        self.finish([FakeEmail([])])
        self.assertEqual(self.job("li:1")["status"], "dropped")


class WeeksTest(LookBackCase):
    profile_text = PROFILE.replace('mode = "dir"', 'mode = "agent"')

    def test_one_step_for_each_week_newest_first(self):
        self.look_back(16)
        src, steps = FakeEmail([]), []
        while (a := self.nxt([src]))["action"] == "save_emails":
            steps.append(a)
            self.assertEqual(self.nxt([src]), a)
            self.submit(a, {"saved": 1})
        self.assertEqual(len(steps), 3)
        self.assertNotIn("before_epoch", steps[0])
        for newer, older in zip(steps, steps[1:], strict=False):
            self.assertEqual(newer["since_epoch"], older["before_epoch"])       # no day is left out
            self.assertRegex(older["query"], r" after:\d{4}/\d\d/\d\d before:\d{4}/\d\d/\d\d$")
        self.assertEqual(steps[-1]["since_epoch"], int(start_of(16).timestamp()))
        self.assertEqual(len(src.since_seen), 1)          # collected once, after the last week

    def test_one_bad_week_keeps_the_date_and_the_others(self):
        self.look_back(16)
        src = FakeEmail([])
        for result in ({"saved": 3}, {"saved": 1, "unread": "2 of 3 emails could not be saved"}, {"saved": 2}):
            self.submit(self.nxt([src]), result)
        self.finish([src])
        self.assertEqual(len(src.since_seen), 1)
        self.assertEqual(self.stored(), start_of(16))

    def test_without_a_mail_tool_it_asks_once(self):
        self.look_back(16)
        a = self.nxt([FakeEmail([])])
        self.submit(a, {"saved": 0, "unread": "no mail tool"})
        self.assertNotEqual(self.nxt([FakeEmail([])])["action"], "save_emails")

    def test_a_skipped_week_was_not_read(self):
        self.look_back(5)
        self.finish([FakeEmail([])])
        self.assertEqual(self.stored(), start_of(5))


class ImapTest(ImapInTheWorkflow):
    def test_mail_that_was_read_before_is_read_again(self):
        box = FakeImap({5: (LINKEDIN, alert(3)), 7: (LINKEDIN, alert(4))})
        src = self.make(box)
        self.finish_run(src, self.now())
        workflow.set_look_back(self.home, day(20), self.now())
        box.fetched.clear()
        self.finish_run(src, self.now(hours=3))
        self.assertEqual(box.fetched, [5, 7])
        conn = db.connect(db_path(self.home))
        try:
            db.set_mail_state(conn, src.mail_account, "42", 9)
            conn.commit()
        finally:
            conn.close()
        workflow.set_look_back(self.home, day(20), self.now(hours=3))
        self.finish_run(src, self.now(hours=6))
        conn = db.connect(db_path(self.home))
        try:
            self.assertEqual(db.get_mail_state(conn, src.mail_account), ("42", 9))       # never back
        finally:
            conn.close()


class MissedTest(LookBackCase):
    def runs(self, *spans, unread=()):
        with self.db() as conn:
            for n, (since, started) in enumerate(spans):
                rid = db.start_run(conn, NOW - timedelta(days=since), NOW - timedelta(days=started))
                db.set_count(conn, rid, "_collected", True)
                db.set_count(conn, rid, "_unread", n in unread)
                db.finish_run(conn, rid, NOW - timedelta(days=started))

    def missed(self):
        with self.db() as conn:
            got = lookback.missed(conn, workflow._since(conn, NOW), NOW)
        return got and tuple(round((NOW - t) / timedelta(days=1)) for t in got)

    def test_days_no_run_has_read(self):
        self.assertIsNone(self.missed())
        self.runs((14, 13), (13, 10))
        self.assertEqual(self.missed(), (10, 7))          # the next run would leave them out
        self.runs((7, 0))
        self.assertEqual(self.missed(), (10, 7))
        self.runs((11, 0))                                # a run that looked further back
        self.assertIsNone(self.missed())

    def test_a_run_that_read_nothing_does_not_count(self):
        self.runs((13, 10), (11, 5), (6, 0), unread=(1,))
        self.assertEqual(self.missed(), (10, 6))

    def test_only_days_that_can_still_be_chosen(self):
        self.runs((60, 50), (40, 3))
        self.assertIsNone(self.missed())


del LookBackCase, WorkflowCase, ImapInTheWorkflow
