import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobinthebag import cli, db, runlock
from jobinthebag.config import db_path
from tests.test_workflow import NOW, WorkflowCase

HOLDER = """import sys, time
from pathlib import Path
from jobinthebag import runlock
with runlock.hold(Path(sys.argv[1])):
    print("held", flush=True)
    time.sleep(60)
"""


def other_program(case, path):
    """Another Python program that holds the lock."""
    env = {**os.environ, "PYTHONPATH": str(Path(runlock.__file__).parents[1])}
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(path)], stdout=subprocess.PIPE, text=True, env=env)
    case.addCleanup(p.stdout.close)
    case.addCleanup(p.wait)
    case.addCleanup(p.kill)
    case.assertEqual(p.stdout.readline().strip(), "held")
    return p


class LockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "a home, with n\u00e4mes"
        self.home.mkdir()
        self.lock = runlock.run_dir(self.home) / "lock"

    def test_looking_creates_nothing(self):
        self.assertFalse(runlock.held(self.home))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_a_second_holder_is_refused(self):
        self.lock.parent.mkdir()
        other_program(self, self.lock)
        self.assertTrue(runlock.held(self.home))
        with self.assertRaises(runlock.Held), runlock.hold(self.lock):
            self.fail("held twice")

    def test_the_lock_is_free_after_the_holder_is_killed(self):
        self.lock.parent.mkdir()
        p = other_program(self, self.lock)
        p.kill()
        p.wait()
        for _ in range(50):      # the system may take a moment to let go
            if not runlock.held(self.home):
                break
            time.sleep(0.1)
        self.assertFalse(runlock.held(self.home))
        with runlock.hold(self.lock):
            pass

    def test_broken_state_reads_as_empty(self):
        self.assertEqual(runlock.read_state(self.home), {})
        self.lock.parent.mkdir()
        for text in ("", '{"a', "[]", "3", "\ufffd"):
            (self.lock.parent / "state.json").write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(runlock.read_state(self.home), {})

    def test_state_is_written_whole(self):
        runlock.write_state(self.home, {"end": "stopped"})
        self.assertEqual(runlock.read_state(self.home), {"end": "stopped"})
        self.assertEqual([p.name for p in runlock.run_dir(self.home).iterdir()], ["state.json"])


class OneDriverTest(WorkflowCase):
    """While the app's run goes, only the Claude it started may move it."""

    def run_cli(self, *args, key=None):
        env = {"JOBINTHEBAG_HOME": str(self.home)} | ({runlock.KEY: key} if key else {})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if not key:
                os.environ.pop(runlock.KEY, None)
            code = cli.main(list(args))
        return code, out.getvalue() + err.getvalue()

    def going(self):
        (self.home / "profile.toml").write_text(self.profile_text.replace('mode = "dir"', 'mode = "agent"'), encoding="utf-8")
        runlock.write_state(self.home, {"key": hashlib.sha256(b"right").hexdigest()})
        return other_program(self, runlock.run_dir(self.home) / "lock")

    def test_next_submit_and_skip_without_the_key_are_refused(self):
        self.going()
        for args in (["next", "--json"], ["submit", "1", "--json", "{}"], ["skip", "1"]):
            for key in (None, "wrong"):
                with self.subTest(args=args, key=key):
                    code, text = self.run_cli(*args, key=key)
                    self.assertEqual(code, 1)
                    self.assertIn("a scout run is going in the dashboard app; stop it there first", text)
        self.assertFalse(db_path(self.home).is_file())

    def test_with_the_key_they_work(self):
        self.going()
        code, text = self.run_cli("next", "--json", key="right")
        a = json.loads(text)
        self.assertEqual((code, a["action"]), (0, "save_emails"))
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        self.assertEqual(db.get_counts(conn, a["run_id"])["_driver"], "app")
        self.assertEqual(self.run_cli("submit", str(a["id"]), "--json", '{"saved": 0}', key="right")[0], 0)

    def test_a_claude_that_was_left_over_is_refused(self):
        """The watcher is gone, so nobody can stop this Claude: it must not go on with the run."""
        runlock.write_state(self.home, {"key": hashlib.sha256(b"right").hexdigest()})
        code, text = self.run_cli("next", "--json", key="right")
        self.assertEqual(code, 1)
        self.assertIn("this run was stopped", text)

    def test_a_chat_works_when_nothing_runs(self):
        self.assertEqual(self.run_cli("next", "--json")[0], 0)
        self.assertIsNotNone(NOW)


if __name__ == "__main__":
    unittest.main()
