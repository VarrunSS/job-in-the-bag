"""IMAP mail mode. No network: the mailbox is an in-memory fake that only allows what an honest reader needs."""
import imaplib
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jobinthebag import db, workflow
from jobinthebag.config import db_path
from jobinthebag.sources import build_sources
from jobinthebag.sources.email_alerts import EmailAlertsSource, _imap_date
from tests.test_workflow import WorkflowCase

FIX = Path(__file__).parent / "fixtures" / "sources"
SINCE = datetime(2026, 12, 1, tzinfo=UTC)
LINKEDIN = "jobalerts-noreply@linkedin.com"
PASSWORD = "app-pass-word-1234"
ENV = {"JOBINTHEBAG_IMAP_PASSWORD": PASSWORD}
SETTINGS = {"imap_host": "imap.example.org", "imap_user": "me@example.org",
            "imap_password_env": "JOBINTHEBAG_IMAP_PASSWORD", "imap_folder": "INBOX"}


def alert(n: int) -> bytes:
    """The fixture alert with three jobs, renumbered so each copy carries different job ids."""
    raw = (FIX / "linkedin_alert.eml").read_bytes()
    for old, new in ((b"2000000001", b"%d000000001" % n), (b"1000000001", b"%d000000002" % n),
                     (b"2000000003", b"%d000000003" % n)):
        raw = raw.replace(old, new)
    return raw


class FakeImap:
    """Only login, select, response, uid and logout exist. A store, copy, expunge, delete or append would
    raise AttributeError, which is how these tests prove the source never writes to the mailbox."""

    def __init__(self, messages, validity="42", fail_fetch=(), login_error=None):
        self.messages = dict(messages)         # uid -> (sender address, raw bytes)
        self.validity, self.fail_fetch, self.login_error = validity, set(fail_fetch), login_error
        self.calls: list[tuple] = []
        self.fetched: list[int] = []

    def login(self, user, password):
        self.calls.append(("login", user))
        if self.login_error:
            raise imaplib.IMAP4.error(self.login_error)
        return "OK", [b"logged in"]

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [b"%d" % len(self.messages)]

    def response(self, code):
        self.calls.append(("response", code))
        return "OK", [self.validity.encode()]

    def uid(self, command, *args):
        self.calls.append(("uid", command, *args))
        if command == "SEARCH":
            assert args[0] is None and args[1] == "FROM" and args[3] == "SINCE" and args[5] == "UID", args
            low = int(args[6].split(":")[0])
            wanted = {u for u in self.messages if u >= low} or {max(self.messages, default=0)}   # the `n:*` quirk
            hit = sorted(u for u in wanted if u in self.messages and self.messages[u][0] == args[2])
            return "OK", [b" ".join(b"%d" % u for u in hit)]
        assert command == "FETCH" and args[1] == "(BODY.PEEK[])", (command, args)
        uid = int(args[0])
        if uid in self.fail_fetch:
            return "NO", [b"nope"]
        self.fetched.append(uid)
        raw = self.messages[uid][1]
        return "OK", [(b"%d (UID %d BODY[] {%d}" % (uid, uid, len(raw)), raw), b")"]

    def logout(self):
        self.calls.append(("logout",))
        return "BYE", [b""]


class ImapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def source(self, box, senders=(LINKEDIN,), env=ENV, **settings):
        self.box = box
        return EmailAlertsSource(self.home, list(senders), "imap", imap={**SETTINGS, **settings},
                                 imap_connect=lambda host: self.connected(host), env=env)

    def connected(self, host):
        self.hosts = getattr(self, "hosts", []) + [host]
        return self.box

    def two_alerts(self, **kw):
        return FakeImap({5: (LINKEDIN, alert(3)), 6: ("other@example.com", alert(8)), 7: (LINKEDIN, alert(4))}, **kw)

    def test_alert_emails_are_read_from_the_mailbox(self):
        src = self.source(self.two_alerts())
        jobs = src.collect(SINCE)
        self.assertEqual(sorted(j.key for j in jobs), ["li:3000000001", "li:3000000002", "li:3000000003",
                                                        "li:4000000001", "li:4000000002", "li:4000000003"])
        self.assertEqual((src.parsed, src.skipped, src.failed, src.errors), (2, 0, 0, []))
        self.assertEqual(self.hosts, ["imap.example.org"])
        self.assertEqual(list(self.home.rglob("*")), [])                  # no copy of any mail is written

    def test_the_mailbox_is_only_read_never_changed(self):
        box = self.two_alerts()
        self.source(box).collect(SINCE)
        names = {c[0] for c in box.calls}
        self.assertEqual(names, {"login", "select", "response", "uid", "logout"})
        select = next(c for c in box.calls if c[0] == "select")
        self.assertEqual(select, ("select", '"INBOX"', True))             # EXAMINE: read-only
        uids = [c for c in box.calls if c[0] == "uid"]
        self.assertEqual({c[1] for c in uids}, {"SEARCH", "FETCH"})
        self.assertTrue(all(c[3] == "(BODY.PEEK[])" for c in uids if c[1] == "FETCH"))   # nothing marked as read
        self.assertEqual(box.calls[-1], ("logout",))

    def test_each_sender_is_searched_with_from_and_since(self):
        box = self.two_alerts()
        self.source(box, senders=(LINKEDIN, "alerts@totaljobs.com")).collect(SINCE)
        searches = [c for c in box.calls if c[0] == "uid" and c[1] == "SEARCH"]
        self.assertEqual([(c[3], c[4], c[5], c[6]) for c in searches],
                         [("FROM", LINKEDIN, "SINCE", "01-Dec-2026"),
                          ("FROM", "alerts@totaljobs.com", "SINCE", "01-Dec-2026")])

    def test_since_date_is_always_english(self):
        self.assertEqual(_imap_date(datetime(2026, 3, 9, tzinfo=UTC)), "09-Mar-2026")
        self.assertEqual(_imap_date(datetime(2026, 12, 31, tzinfo=UTC)), "31-Dec-2026")

    def test_a_folder_with_spaces_is_quoted(self):
        box = self.two_alerts()
        self.source(box, imap_folder="[Gmail]/All Mail").collect(SINCE)
        self.assertEqual(next(c for c in box.calls if c[0] == "select")[1], '"[Gmail]/All Mail"')

    def test_messages_already_read_are_not_fetched_again(self):
        box = self.two_alerts()
        src = self.source(box)
        src.collect(SINCE)
        self.assertEqual(box.fetched, [5, 7])
        self.assertEqual(src.new_mail_state, ("42", 7))
        src.mail_state = src.new_mail_state
        self.assertEqual(src.collect(SINCE), [])                         # the server returns UID 7 again (n:*)
        self.assertEqual(box.fetched, [5, 7])
        search = [c for c in box.calls if c[0] == "uid" and c[1] == "SEARCH"][-1]
        self.assertEqual(search[8], "8:*")
        box.messages[9] = (LINKEDIN, alert(5))
        self.assertEqual(len(src.collect(SINCE)), 3)
        self.assertEqual((box.fetched, src.new_mail_state), ([5, 7, 9], ("42", 9)))

    def test_a_renumbered_mailbox_is_read_again(self):
        box = self.two_alerts()
        src = self.source(box)
        src.mail_state = ("41", 7)               # saved under another UIDVALIDITY
        self.assertEqual(len(src.collect(SINCE)), 6)
        self.assertEqual(src.new_mail_state, ("42", 7))

    def test_a_failed_fetch_keeps_what_was_read_and_stops_there(self):
        box = self.two_alerts(fail_fetch={7})
        src = self.source(box)
        jobs = src.collect(SINCE)
        self.assertEqual(len(jobs), 3)
        self.assertEqual(src.new_mail_state, ("42", 5))                   # the next run starts at 7 again
        self.assertEqual(len(src.errors), 1)
        self.assertIn("message 7", src.errors[0])

    def test_a_message_that_will_not_parse_is_counted_and_passed(self):
        broken = b"Content-Type: multipart/mixed; boundary=x\r\n\r\n--x--\r\n"     # no readable part
        box = FakeImap({5: (LINKEDIN, broken), 7: (LINKEDIN, alert(4))})
        src = self.source(box)
        jobs = src.collect(SINCE)
        self.assertEqual((len(jobs), src.failed, src.parsed), (3, 1, 1))
        self.assertEqual(src.new_mail_state, ("42", 7))

    def test_old_and_foreign_mail_is_skipped(self):
        old = alert(3).replace(b"Sat, 12 Dec 2026", b"Sat, 28 Nov 2026")
        box = FakeImap({5: (LINKEDIN, old), 6: (LINKEDIN, b"From: Someone <someone@example.com>\r\nSubject: hi\r\n\r\nhello\r\n")})
        src = self.source(box)
        self.assertEqual(src.collect(SINCE), [])
        self.assertEqual((src.skipped_old, src.skipped_unknown, src.failed), (1, 1, 0))

    def test_the_password_comes_from_the_environment_and_stays_out_of_errors(self):
        src = self.source(self.two_alerts(), env={})
        self.assertEqual(src.collect(SINCE), [])
        self.assertEqual(len(src.errors), 1)
        self.assertIn("JOBINTHEBAG_IMAP_PASSWORD is not set", src.errors[0])
        self.assertFalse(hasattr(self, "hosts"))                           # it never even connected
        box = self.two_alerts(login_error=f"[AUTHENTICATIONFAILED] bad password {PASSWORD}")
        src = self.source(box)
        self.assertEqual(src.collect(SINCE), [])
        self.assertEqual(len(src.errors), 1)
        self.assertNotIn(PASSWORD, src.errors[0])
        self.assertEqual(box.calls[-1], ("logout",))

    def test_missing_settings_are_reported_not_raised(self):
        src = self.source(self.two_alerts(), imap_user="")
        self.assertEqual(src.collect(SINCE), [])
        self.assertIn("imap_user", src.errors[0])

    def test_mail_account_names_the_mailbox_only_in_imap_mode(self):
        self.assertEqual(self.source(self.two_alerts()).mail_account, "imap.example.org|me@example.org|INBOX")
        self.assertEqual(EmailAlertsSource(self.home, [LINKEDIN], "dir").mail_account, "")

    def test_build_sources_makes_an_imap_source_and_drops_a_stored_password(self):
        settings = {"email_alerts": {"mode": "imap", "senders": [LINKEDIN], **SETTINGS, "imap_password": "x"}}
        (src,) = build_sources(settings, self.home, imap_connect=lambda h: None, env=ENV)
        self.assertEqual((src.mode, src.imap["imap_host"]), ("imap", "imap.example.org"))
        self.assertNotIn("imap_password", src.imap)


class ImapInTheWorkflow(WorkflowCase):
    def make(self, box, env=ENV):
        return EmailAlertsSource(self.home, [LINKEDIN], "imap", imap=SETTINGS, imap_connect=lambda h: box, env=env)

    def finish_run(self, src, now):
        while True:
            a = workflow.next_action(self.home, sources=[src], now=now)
            if a["action"] == "done":
                return
            workflow.skip(self.home, a["id"], now=now)

    def test_the_position_is_saved_and_the_next_run_reads_only_new_mail(self):
        box = FakeImap({5: (LINKEDIN, alert(3)), 7: (LINKEDIN, alert(4))})
        src = self.make(box)
        a = workflow.next_action(self.home, sources=[src], now=self.now())
        self.assertNotEqual(a["action"], "save_emails")
        conn = db.connect(db_path(self.home))
        try:
            self.assertEqual(db.get_mail_state(conn, src.mail_account), ("42", 7))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs WHERE key LIKE 'li:%'").fetchone()[0], 6)
        finally:
            conn.close()
        self.assertEqual(box.fetched, [5, 7])
        workflow.skip(self.home, a["id"], now=self.now())
        self.finish_run(src, self.now())
        later = self.now(hours=3)
        workflow.next_action(self.home, sources=[src], now=later)
        self.assertEqual(box.fetched, [5, 7])                               # nothing was read twice

    def test_a_mailbox_problem_is_reported_and_the_run_goes_on(self):
        src = self.make(FakeImap({}), env={})
        a = workflow.next_action(self.home, sources=[src], now=self.now())
        self.assertEqual(a["action"], "report")
        self.assertIn("Source errors:", a["text"])
        self.assertIn("email_alerts: environment variable JOBINTHEBAG_IMAP_PASSWORD is not set", a["text"])

    def test_mail_that_was_not_read_is_looked_for_again(self):
        broken = {"no password": lambda: self.make(FakeImap({}), env={}), "no sign-in": lambda: self.make(FakeImap({}, login_error="no")),
                  "a message that does not load": lambda: self.make(FakeImap({5: (LINKEDIN, alert(3))}, fail_fetch=[5]))}
        for n, (name, make) in enumerate(broken.items()):
            with self.subTest(name=name):
                now = self.now(hours=48 * n)
                self.finish_run(make(), now)
                conn = db.connect(db_path(self.home))
                try:
                    counts = db.get_counts(conn, db.last_finished_run(conn)["id"])
                    self.assertTrue(counts.get(workflow._UNREAD))
                    self.assertTrue(counts.get(workflow._MAIL_WHY))
                    self.assertLess(workflow._since(conn, now), now - timedelta(days=1, hours=1))       # past this run
                finally:
                    conn.close()

    def now(self, hours=0):
        from tests.test_workflow import NOW
        return NOW + timedelta(hours=hours)


if __name__ == "__main__":
    unittest.main()
