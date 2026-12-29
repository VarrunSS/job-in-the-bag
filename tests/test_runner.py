import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import db, procs, runlock, runner, workflow
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from tests.test_runlock import other_program
from tests.test_tailoring_workflow import NOW, TailorCase

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "fixtures" / "fake_claude.py"
SCOUT = ["init", ["jobinthebag:scout"]]
DONE = ["say", {"type": "result", "subtype": "success", "is_error": False, "result": "All done."}]


class CommandTest(unittest.TestCase):
    PY, SCRIPT, HOME = "C:/Python 3/python.exe", Path("D:/it's a plugin/scripts/jobinthebag.py"), Path("D:/M\u00fc's (own) home")

    def setUp(self):
        self.allowed, self.denied = runner.permissions(self.PY, self.SCRIPT, self.HOME)
        self.cmd = runner.command("claude", self.PY, self.SCRIPT, self.HOME)

    def test_the_command(self):
        for flag, value in (("--model", "sonnet"), ("--permission-mode", "dontAsk"), ("--setting-sources", ""),
                            ("--plugin-dir", str(self.SCRIPT.parent.parent)), ("--add-dir", str(self.HOME))):
            self.assertEqual(self.cmd[self.cmd.index(flag) + 1], value)
        self.assertIn("-p", self.cmd)
        self.assertNotIn("bypass", " ".join(self.cmd))
        self.assertNotIn("--dangerously", " ".join(self.cmd))

    def test_the_rules_go_as_json(self):
        self.assertFalse([a for a in self.cmd if "llowed" in a and a.startswith("--")])      # that list breaks at a bracket in a folder name
        rules = json.loads(self.cmd[self.cmd.index("--settings") + 1])
        self.assertEqual(rules, {"permissions": {"allow": self.allowed, "deny": self.denied}})

    def test_mail_is_read_only(self):
        mail = {a.rsplit("__", 1)[1] for a in self.allowed if "Gmail" in a}
        self.assertEqual(mail, {"search_threads", "get_message", "get_thread"})
        for word in ("send", "reply", "forward", "draft", "delete", "trash", "label", "spam", "WebFetch", "WebSearch", "Browser", "chrome"):
            with self.subTest(word=word):
                self.assertTrue(any(word in d for d in self.denied))
                self.assertFalse(any(word in a for a in self.allowed))
        self.assertEqual(set(self.allowed) & set(self.denied), set())

    def test_writing_only_in_work_and_inbox(self):
        writes = [a for a in self.allowed if a.startswith(("Write", "Edit", "NotebookEdit"))]
        self.assertTrue(writes)
        for w in writes:
            self.assertRegex(w, r"^(Write|Edit)\(//d/M\u00fc's \(own\) home/(work|inbox)/\*\*\)$")

    def test_only_five_engine_commands(self):
        start = f'Bash("{self.PY}" "{self.SCRIPT.as_posix()}" '
        rules = [a for a in self.allowed if a.startswith("Bash")]
        self.assertTrue(all(r.startswith(start) for r in rules))
        self.assertEqual({r[len(start):-1] for r in rules}, {"doctor", "next --json", "submit *", "skip *", "inbox save *"})
        self.assertIn(start + "submit *--accept-data-change*)", self.denied)

    def test_the_prompt_says_where_to_write(self):
        extra = self.cmd[self.cmd.index("--append-system-prompt") + 1]
        self.assertIn(f'"{self.PY}" "{self.SCRIPT.as_posix()}"', extra)
        self.assertIn(self.HOME.as_posix() + "/work/", extra)

    def test_a_posix_home(self):
        self.assertIn("Write(//home/sam/jobs/work/**)", runner.permissions("/usr/bin/python3", Path("/opt/x/scripts/jobinthebag.py"), Path("/home/sam/jobs"))[0])

    def test_finding_claude(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t)
            env = {"HOME": t, "USERPROFILE": t, "PATH": ""}
            self.assertIsNone(runner.find_claude(env, which=lambda *a, **k: None))
            name = "claude.exe" if sys.platform == "win32" else "claude"
            exe = home / ".local" / "bin" / name
            exe.parent.mkdir(parents=True)
            exe.write_text("")
            self.assertEqual(runner.find_claude(env, which=lambda *a, **k: None), str(exe))
            self.assertEqual(runner.find_claude(env, which=lambda *a, **k: "/x/claude"), "/x/claude")
            # a .cmd file would hand our quotes and stars to cmd.exe, so the program behind it is used, or nothing
            self.assertEqual(runner.find_claude(env, which=lambda *a, **k: str(home / "claude.cmd")), str(exe))

    def test_signed_in(self):
        def answer(text, code=0):
            return lambda *a, **k: subprocess.CompletedProcess(a, code, text, "")
        self.assertEqual(runner.signed_in("c", answer('{"loggedIn": true, "authMethod": "claude.ai"}')), (True, "plan"))
        self.assertEqual(runner.signed_in("c", answer('{"loggedIn": true, "authMethod": "api_key"}')), (True, "key"))
        self.assertEqual(runner.signed_in("c", answer('{"loggedIn": false}', 1))[0], False)
        self.assertEqual(runner.signed_in("c", answer("nonsense"))[0], False)

        def gone(*a, **k):
            raise subprocess.TimeoutExpired("c", 1)
        self.assertEqual(runner.signed_in("c", gone)[0], False)

    def test_each_reason(self):
        failed = {"is_error": True, "subtype": "error_during_execution"}
        for result, error, code in (
                ({**failed, "result": "You've hit your session limit - resets 3pm"}, "", "limit"),
                ({**failed, "result": "Claude AI usage limit reached|1798521600"}, "", "limit"),
                ({**failed, "result": "Not logged in. Please run /login"}, "", "signed_out"),
                (None, "Invalid API key", "signed_out"),
                ({**failed, "result": "API Error: 401 authentication_error"}, "", "signed_out"),
                ({**failed, "result": "API Error: Connection error."}, "", "offline"),
                (None, "getaddrinfo ENOTFOUND api.anthropic.com", "offline"),
                (None, "", "ended"),
                (None, "Segmentation fault", "ended"),
                ({"is_error": False, "subtype": "success", "result": "I stopped, the usage limit was reached"}, "", "ended")):
            with self.subTest(result=result, error=error):
                self.assertEqual(runner.why(result, error), code)


class RunCase(TailorCase):
    """Runs the real watcher as its own program, with a stand-in for Claude."""

    def setUp(self):
        super().setUp()
        self.base = Path(self.tmp.name)
        self.plan = self.base / "plan.json"
        self.ticks = self.base / "ticks.txt"
        env = {"JOBINTHEBAG_HOME": str(self.home), "FAKE_CLAUDE": str(self.plan), runner.STAND_IN: str(FAKE)}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop(runlock.KEY, None)
        self.addCleanup(self.end_all)
        (self.home / "setup.json").write_text("{}", encoding="utf-8")

    def end_all(self):
        with contextlib.suppress(JobInTheBagError):
            runner.stop(self.home)
        for who in ("claude", "watcher"):
            procs.end(runlock.read_state(self.home).get(who))
        self.until(lambda: not runlock.held(self.home), "the lock to be free")

    def go(self, *steps, allow=1, take_over=False, now=None):
        self.plan.write_text(json.dumps(steps), encoding="utf-8")
        return runner.start(self.home, allow, take_over, now)

    def until(self, ok, what, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if ok():
                return
            time.sleep(0.05)
        self.fail(f"waited too long for {what}")

    def state(self):
        return runlock.read_state(self.home)

    def over(self):
        self.until(lambda: self.state().get("ended") and not runlock.held(self.home), "the run to end")
        return self.state()

    def ticking(self):
        size = self.ticks.stat().st_size if self.ticks.is_file() else 0
        time.sleep(0.5)
        return (self.ticks.stat().st_size if self.ticks.is_file() else 0) != size

    def run_row(self):
        conn = db.connect(db_path(self.home))
        try:
            row = conn.execute("SELECT * FROM runs ORDER BY id DESC").fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def tailoring(self):
        """A run that has a resume being written, with a child program that keeps working."""
        key = self.add_job()
        self.go(SCOUT, ["engine", ["next", "--json"]], ["child", str(self.ticks)], ["wait", 60])
        self.until(lambda: self.job(key)["status"] == "tailoring" and self.ticks.is_file(), "the resume step")
        return key


class RunTest(RunCase):
    def test_a_run_to_the_report(self):
        for number in (1, 2):      # the second start is a run of its own, not a leftover `done`
            with self.subTest(number=number):
                steps = [["engine", ["next", "--json"]], ["engine", ["submit", "1", "--json", "{}"]]] if number == 1 else [["scout", 0]]
                self.assertEqual(self.go(SCOUT, *steps, DONE), "the scout has started")
                s = self.over()
                self.assertEqual((s["end"], s["run"]), ("", number))
                self.assertIsNotNone(self.run_row()["finished_at"])

    def test_two_starts_at_once_make_one_run(self):
        self.plan.write_text(json.dumps([SCOUT, ["wait", 30]]), encoding="utf-8")
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\nfrom pathlib import Path\nfrom jobinthebag import runner\n" \
               "try: print(runner.start(Path(sys.argv[1]), 1, False))\nexcept Exception as e: print(e)"
        both = [subprocess.Popen([sys.executable, "-c", code, str(self.home)], stdout=subprocess.PIPE, text=True) for _ in range(2)]
        self.assertEqual(sorted(p.communicate(timeout=60)[0].strip() for p in both), ["the scout has started", "the scout is already running"])

    def test_stop_ends_everything(self):
        key = self.tailoring()
        self.assertTrue(self.ticking())
        self.assertEqual(runner.stop(self.home), "the scout has stopped")
        self.assertFalse(self.ticking())
        self.assertFalse(runlock.held(self.home))
        self.assertEqual(self.job(key)["status"], "shortlisted")
        self.assertEqual((self.state()["end"], self.state()["redo"]), ("stopped", "Examplecorp"))
        self.assertEqual(runner.stop(self.home), "the scout is not running")
        self.assertEqual(self.state()["end"], "stopped")

    def test_continue_goes_on_with_the_same_run(self):
        self.tailoring()
        runner.stop(self.home)
        self.go(SCOUT, ["engine", ["next", "--json"]], DONE)
        s = self.over()
        self.assertEqual((s["run"], s["end"]), (1, "ended"))       # Claude ended before the report was in

    def spare_this_program(self):
        """The watcher ran in here, so ending it would end the tests."""
        runlock.write_state(self.home, {**self.state(), "watcher": None})

    def test_a_claude_that_cannot_be_ended_is_not_called_stopped(self):
        self.plan.write_text(json.dumps([SCOUT, ["wait", 30]]), encoding="utf-8")
        folder = runlock.run_dir(self.home)
        folder.mkdir()
        with mock.patch.dict(os.environ, {runlock.KEY: "k" * 64}), mock.patch.object(procs, "end", return_value=False):
            watcher = threading.Thread(target=runner.watch, args=(self.home,))
            watcher.start()
            self.until(lambda: self.state().get("claude"), "Claude")
            (folder / "stop").touch()
            watcher.join(30)
            self.spare_this_program()
            self.assertFalse(self.state()["ended"])
            with self.assertRaisesRegex(JobInTheBagError, "could not be ended"):
                runner.stop(self.home)
        self.assertEqual(runner.stop(self.home), "the scout has stopped")

    def test_nothing_is_left_when_the_watcher_fails(self):
        self.plan.write_text(json.dumps([["wait", 30]]), encoding="utf-8")
        runlock.run_dir(self.home).mkdir()
        write, claude = runlock.write_state, []

        def full(home, state):
            if state["claude"] and not claude:
                claude.append(state["claude"])
                raise PermissionError("no")
            write(home, state)
        with mock.patch.dict(os.environ, {runlock.KEY: "k" * 64}), mock.patch.object(runlock, "write_state", full), self.assertRaises(PermissionError):
            runner.watch(self.home)
        self.spare_this_program()
        self.assertFalse(procs.alive(claude[0]))
        self.assertTrue(self.state()["ended"])

    def test_stop_with_nothing_running(self):
        self.assertEqual(runner.stop(self.home), "the scout is not running")
        self.assertFalse(runlock.run_dir(self.home).exists())

    def test_stop_before_claude_has_started(self):
        self.go(["wait", 60])
        self.assertEqual(runner.stop(self.home), "the scout has stopped")
        self.assertEqual(self.state()["end"], "stopped")

    def test_stop_leaves_a_chats_run_alone(self):
        self.add_job()
        self.nxt()
        self.assertEqual(runner.stop(self.home), "the scout is not running")
        self.assertFalse(json.loads(self.run_row()["counts"])["_paused"])

    def test_a_killed_watcher(self):
        key = self.tailoring()
        s = self.state()
        self.assertTrue(procs.alive(s["watcher"]))
        os.kill(s["watcher"]["pid"], 9)
        self.until(lambda: not runlock.held(self.home), "the lock to be free")
        self.assertFalse(self.state()["ended"])
        self.assertEqual(runner.stop(self.home), "the scout has stopped")
        self.assertFalse(self.ticking())
        self.assertEqual(self.job(key)["status"], "shortlisted")
        self.assertEqual(self.state()["end"], "ended")

    def test_a_reused_process_number_is_left_alone(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        me = procs.look(p.pid)
        self.assertTrue(procs.alive(me))
        runlock.write_state(self.home, {"claude": {**me, "born": "another time"}, "watcher": None, "ended": "", "end": ""})
        runner.stop(self.home)
        self.assertIsNone(p.poll())
        procs.end(me)
        self.assertIsNotNone(p.wait(10))
        self.assertFalse(procs.alive(me))

    def test_a_chat_run_needs_take_over(self):
        key = self.add_job()
        self.nxt()                                       # a chat, at NOW
        for quiet, flag, words in ((10, False, "a Claude chat"), (10, True, "a Claude chat"), (40, False, "Take over")):
            with self.subTest(quiet=quiet, flag=flag), self.assertRaisesRegex(JobInTheBagError, words):
                self.go(SCOUT, DONE, take_over=flag, now=self.moved() + timedelta(minutes=quiet))
        self.go(SCOUT, DONE, take_over=True, now=self.moved() + timedelta(minutes=40))
        self.over()
        self.assertEqual(self.job(key)["status"], "shortlisted")

    def test_a_paused_run_taken_by_a_chat(self):
        self.add_job()
        workflow.next_action(self.home, sources=[], now=datetime(2026, 12, 14, 9, tzinfo=UTC), driver="app")
        workflow.pause(self.home, now=NOW)
        self.nxt()
        with self.assertRaisesRegex(JobInTheBagError, "a Claude chat"):
            self.go(SCOUT, DONE, now=self.moved() + timedelta(minutes=5))

    def moved(self):
        conn = db.connect(db_path(self.home))
        try:
            return runner.last_moved(conn, db.open_run(conn))
        finally:
            conn.close()

    def test_start_needs_the_users_yes(self):
        for allow in (None, 0, 2):
            with self.subTest(allow=allow), self.assertRaisesRegex(JobInTheBagError, "agree"):
                self.go(SCOUT, DONE, allow=allow)
        self.go(SCOUT, DONE)
        self.over()
        self.go(SCOUT, DONE, allow=None)                 # kept
        self.over()
        with mock.patch.object(runner, "ALLOW_VERSION", 2), self.assertRaisesRegex(JobInTheBagError, "agree"):
            self.go(SCOUT, DONE, allow=None)

    def test_a_wrong_date_starts_nothing(self):
        with self.assertRaisesRegex(JobInTheBagError, "YYYY-MM-DD"):
            runner.start(self.home, runner.ALLOW_VERSION, False, since="soon")
        self.assertFalse(runner.agreed(self.home))

    def test_start_says_what_is_missing(self):
        with mock.patch.dict(os.environ, {runner.STAND_IN: ""}), mock.patch.object(runner, "find_claude", return_value=None), \
                self.assertRaisesRegex(JobInTheBagError, "command line"):
            self.go(SCOUT, DONE)
        with mock.patch.object(runner, "signed_in", return_value=(False, "")), self.assertRaisesRegex(JobInTheBagError, "sign in"):
            self.go(SCOUT, DONE)
        (self.home / "bullets.toml").unlink()
        (self.home / "tracks" / "a.json").unlink()
        with self.assertRaisesRegex(JobInTheBagError, "resume"):
            self.go(SCOUT, DONE)

    def test_without_the_scout_skill_it_stops(self):
        self.go(["init", ["design"]], ["child", str(self.ticks)], ["wait", 60])
        self.assertEqual(self.over()["end"], "no_skill")
        self.assertFalse(self.ticking())

    def test_changed_data_stops_with_its_own_reason(self):
        self.add_job()
        facts = self.home / "facts.toml"
        self.go(SCOUT, ["engine", ["next", "--json"]], ["write", [str(facts), facts.read_text(encoding="utf-8") + "\n# edited\n"]], DONE)
        self.assertEqual(self.over()["end"], "changed")

    def test_a_used_up_limit(self):
        self.go(SCOUT, ["engine", ["next", "--json"]],
                ["say", {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1798521600}}],
                ["say", {"type": "result", "subtype": "success", "is_error": True, "result": "limit"}], ["exit", 1])
        s = self.over()
        self.assertEqual((s["end"], s["resets"]), ("limit", "2026-12-29T05:20:00Z"))

    def test_nothing_private_is_kept(self):
        self.go(SCOUT, ["say", {"type": "assistant", "message": {"content": "Dear Sam, SECRETWORD"}}],
                ["say", {"type": "system", "subtype": "permission_denied", "tool_name": "Write", "message": "SECRETWORD"}],
                ["say", {"type": "result", "is_error": True, "result": "SECRETWORD"}],
                *[["error", f"line {n}"] for n in range(40)], ["exit", 1])
        self.assertEqual(self.over()["refused"], ["Write"])
        for path in runlock.run_dir(self.home).iterdir():
            self.assertNotIn(b"SECRETWORD", path.read_bytes())
        kept = (runlock.run_dir(self.home) / "last-error.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(kept, [f"line {n}" for n in range(20, 40)])

    def test_output_that_is_not_json_does_no_harm(self):
        self.go(SCOUT, ["say", {"type": "result", "result": None}], ["say", {"type": 3}], ["say", {"type": "system", "subtype": "init"}],
                ["error", "\u00e9"], ["scout", 0], DONE)
        self.assertIn(self.over()["end"], ("", "no_skill"))

    def test_start_is_refused_while_the_lock_is_held(self):
        runlock.run_dir(self.home).mkdir()
        other_program(self, runlock.run_dir(self.home) / "lock")
        with self.assertRaisesRegex(JobInTheBagError, "already running"):
            self.go(SCOUT, DONE)


@unittest.skipIf(sys.platform == "win32", "Windows ends the whole tree itself")
class FamilyTest(unittest.TestCase):
    def test_a_program_in_a_group_of_its_own_is_ended_too(self):
        code = "import subprocess, sys, time\nprint(subprocess.Popen(['sleep', '60'], start_new_session=True).pid, flush=True)\ntime.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True)
        child = procs.look(int(p.stdout.readline()))
        threading.Thread(target=p.wait, daemon=True).start()
        self.assertTrue(procs.alive(child))
        self.assertTrue(procs.end(procs.look(p.pid)))
        self.assertFalse(procs.alive(child))
        p.stdout.close()

    def test_a_change_of_time_zone_is_not_another_program(self):
        me = procs.look(os.getpid())
        with mock.patch.dict(os.environ, TZ="Asia/Tokyo"):
            self.assertTrue(procs.alive(me))


class SleepTest(unittest.TestCase):
    def test_sleep_is_not_quiet_time(self):
        clock = runner.Clock(1000.0)
        for now, asleep in ((1000.5, 0), (1030.0, 0), (1030.5, 0), (4630.5, 3600), (4631.0, 3600), (4600.0, 3600)):
            clock.look(now)
            self.assertEqual(sum(n[1] for n in clock.naps), asleep)
        self.assertEqual(clock.naps[0][0], "1970-01-01T01:17:10Z")


if __name__ == "__main__":
    unittest.main()
