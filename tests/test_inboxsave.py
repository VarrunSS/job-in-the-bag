import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import cli, inboxsave
from jobinthebag.errors import JobInTheBagError
from jobinthebag.sources.email_alerts import EmailAlertsSource

FIX = Path(__file__).parent / "fixtures" / "sources" / "linkedin_alert_1.json"


class InboxSaveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.home, self.config = base / "home", base / "claude"
        self.folder = self.config / "projects" / "a-project" / "a-session" / "tool-results"
        self.folder.mkdir(parents=True)
        self.home.mkdir()
        self.good = self.folder / "result.txt"
        shutil.copy(FIX, self.good)

    def save(self, file, ident="18f3a_b-C"):
        return inboxsave.save(self.home, str(file), ident, self.config / "projects")

    def refused(self, file, ident="18f3a", pattern="."):
        with self.assertRaisesRegex(JobInTheBagError, pattern):
            self.save(file, ident)
        self.assertFalse((self.home / "inbox").exists() and list((self.home / "inbox").iterdir()))

    def jobs(self):
        return EmailAlertsSource(self.home, [], "dir").collect(datetime(2026, 12, 1, tzinfo=UTC))

    def test_saves_a_result_file(self):
        self.assertEqual(self.save(self.good), "saved 18f3a_b-C.json")
        self.assertTrue((self.home / "inbox" / "18f3a_b-C.json").is_file())
        self.assertTrue(self.jobs())

    def test_saves_a_result_kept_as_text_blocks(self):
        self.good.write_text(json.dumps([{"type": "text", "text": FIX.read_text(encoding="utf-8")}]), encoding="utf-8")
        self.save(self.good)
        self.assertTrue(self.jobs())

    def test_a_file_outside_the_folder_is_refused(self):
        outside = self.config / "projects" / "a-project" / "notes.json"      # not in a tool-results folder
        elsewhere = self.home.parent / "tool-results" / "mail.json"          # not in Claude Code's folder
        elsewhere.parent.mkdir()
        for path in (outside, elsewhere):
            shutil.copy(FIX, path)
            with self.subTest(path=path):
                self.refused(path, pattern="saved tool result")
        self.refused(f"{self.folder}/../../notes.json")
        self.refused(f"{self.folder}/../../../../../tool-results/mail.json")
        self.refused(self.folder / "missing.json", pattern="no file")
        self.refused(self.folder, pattern="no file")

    def test_a_link_that_leads_outside_is_refused(self):
        target = self.home.parent / "secret.json"
        shutil.copy(FIX, target)
        link = self.folder / "link.json"
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("this system does not let us make links")
        self.refused(link, pattern="saved tool result")

    def test_only_a_plain_message_id_is_taken(self):
        for ident in ("../x", "a/b", "a\\b", "", "a" * 101, "a.b", "CON:x", "a\n"):
            with self.subTest(ident=ident):
                self.refused(self.good, ident, "message id")

    def test_a_file_that_is_not_an_email_is_refused(self):
        for text in ("plain words", "[]", "3", '{"a": 1}', '{"plaintextBody": "x"}', '{"from": "a@example.com"}',
                     '{"from": ["a"], "plaintextBody": "x"}', '[{"type": "text", "text": "no"}]', "[" * 100000):
            self.good.write_text(text, encoding="utf-8")
            with self.subTest(text=text[:40]):
                self.refused(self.good, pattern="not an email")
        self.good.write_bytes(b"\xff\xfe\x00")
        self.refused(self.good, pattern="not an email")

    def test_a_huge_file_is_refused(self):
        with mock.patch.object(inboxsave, "MOST", 100):
            self.refused(self.good, pattern="too large")

    def test_the_command(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.config)}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["inbox", "save", str(self.good), "abc"]), 0)
        self.assertEqual(out.getvalue().strip(), "saved 1 email")

    def test_many_emails_with_one_command(self):
        bad = self.folder / "bad.txt"
        bad.write_text("no", encoding="utf-8")

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.config)}), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return cli.main(["inbox", "save", *map(str, args)]), out.getvalue() + err.getvalue()
        self.assertEqual(run(self.good, "a1", self.good, "a2"), (0, "saved 2 emails\n"))
        code, said = run(bad, "b1", self.good, "b2")      # one that fails does not stop the others
        self.assertEqual(code, 1)
        self.assertIn("saved 1 of 2 emails", said)
        self.assertIn("b1: the file is not an email", said)
        self.assertEqual({p.stem for p in (self.home / "inbox").iterdir()}, {"a1", "a2", "b2"})
        code, said = run(self.good, "c1", self.good)
        self.assertEqual(code, 1)
        self.assertIn("a message id after each file", said)
        self.assertFalse((self.home / "inbox" / "c1.json").exists())


if __name__ == "__main__":
    unittest.main()
