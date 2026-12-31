"""Run the scout from the dashboard app: a watcher of its own starts Claude, waits for it, and records how it ended.

`start` checks and lets the watcher go; `watch` is the watcher; `stop` ends it. The engine's database says how far a run
is, never Claude's words. What Claude prints is read here and not kept."""
from __future__ import annotations

import collections
import contextlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

from jobinthebag import db, lookback, procs, runlock, setupedit, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import JobInTheBagError

ALLOW_VERSION = 1      # raise it when `permissions` allows more: the app then asks again
OUTLIVES = True        # the watcher goes on when the app window closes
QUIET = timedelta(minutes=20)
TAKE_OVER = timedelta(minutes=30)
STAND_IN = "JOBINTHEBAG_CLAUDE"      # another program to use as Claude's command line
SKILL = "jobinthebag:scout"

_ENGINE = ("doctor", "next --json", "submit *", "skip *", "inbox save *")
_HELPERS = ("mail", "score", "tailor", "critique")
_MAIL = "mcp__claude_ai_Gmail__"
_READ_MAIL = ("search_threads", "get_message", "get_thread")
_NEVER = ("WebFetch", "WebSearch", "mcp__Claude_Browser", "mcp__remote-devices__Claude_Browser", "mcp__claude-in-chrome", *(_MAIL + n for n in (
    "send_message", "reply", "forward", "create_draft", "update_draft", "delete_draft", "trash_message", "trash_thread", "untrash_message",
    "untrash_thread", "create_label", "update_label", "delete_label", "label_message", "label_thread", "unlabel_message", "unlabel_thread",
    "update_message_labels", "apply_sensitive_message_label", "apply_sensitive_thread_label", "mark_message_spam", "mark_thread_spam",
    "unmark_message_spam", "unmark_thread_spam", "create_filter")))
_KEEP = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH")

MISSING = {
    "no_profile": "set up your profile first",
    "no_resume": "add your resume first",
    "no_source": "choose where your jobs come from first",
    "no_claude": "install Claude Code's command line first",
    "signed_out": "open a terminal, run `claude` and sign in first",
}


# ---------------------------------------------------------------- Claude's command line

def engine_script() -> Path:
    return Path(__file__).resolve().parents[2] / "scripts" / "jobinthebag.py"


def find_claude(env: Mapping[str, str], which: Callable[..., str | None] = shutil.which) -> str | None:
    """The PATH, then the usual install folders: a program with a window often gets a short PATH."""
    if env.get(STAND_IN):
        return env[STAND_IN]
    found = which("claude", path=env.get("PATH", ""))
    if found and not found.lower().endswith((".cmd", ".bat", ".ps1")):      # those pass our rules through another shell
        return found
    home = Path(env.get("USERPROFILE" if sys.platform == "win32" else "HOME") or Path.home())
    name = "claude.exe" if sys.platform == "win32" else "claude"
    places = [home / ".local" / "bin" / name, home / ".claude" / "local" / name]
    if found:
        places.append(Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / name)
    if sys.platform != "win32":
        places += [Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")]
    return next((str(p) for p in places if p.is_file()), None)


def _program(claude: str) -> list[str]:
    return [sys.executable, claude] if claude.endswith(".py") else [claude]


def signed_in(claude: str, run: Callable[..., Any] = subprocess.run) -> tuple[bool, str]:
    """Is Claude signed in, and is it with a "plan" or a "key" that is billed?"""
    try:
        r = run([*_program(claude), "auth", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                check=False, stdin=subprocess.DEVNULL, env=_clean(os.environ), creationflags=procs.NO_WINDOW if sys.platform == "win32" else 0)
        said = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, ""
    if not isinstance(said, dict) or not said.get("loggedIn"):
        return False, ""
    return True, "plan" if said.get("authMethod") in ("claude.ai", "oauth_token") else "key"


def _clean(env: Mapping[str, str]) -> dict[str, str]:
    """Without what a Claude session that started us left behind."""
    return {k: v for k, v in env.items() if not k.startswith("CLAUDE") or k in _KEEP or k.startswith("CLAUDE_CODE_USE_")}


def permissions(python: str, script: Path, home: Path) -> tuple[list[str], list[str]]:
    """What a background run may do, and what is refused by name as well. Anything else is refused too."""
    engine = f'"{Path(python).as_posix()}" "{script.as_posix()}"'
    mine, plugin = _rule_path(home), _rule_path(script.parent.parent)
    allowed = [f"Bash({engine} {c})" for c in _ENGINE]
    allowed += [f"{tool}({mine}/{folder}/**)" for tool in ("Write", "Edit") for folder in ("work", "inbox")]
    allowed += [f"Read({mine}/**)", f"Read({plugin}/**)", f"Skill({SKILL})", "ToolSearch"]
    allowed += [f"Agent(jobinthebag:{name})" for name in _HELPERS] + [_MAIL + name for name in _READ_MAIL]
    return allowed, [f"Bash({engine} submit *--accept-data-change*)", f"Read({mine}/reed.key)", *_NEVER]


def _rule_path(path: Path) -> str:
    """A full path as Claude's rules write it: //c/Users/..., or //home/..."""
    text = path.as_posix()
    return f"//{text[0].lower()}{text[2:]}" if text[1:2] == ":" else "/" + text


def command(claude: str, python: str, script: Path, home: Path) -> list[str]:
    allowed, denied = permissions(python, script, home)
    engine, work = f'"{Path(python).as_posix()}" "{script.as_posix()}"', home.as_posix() + "/work"
    extra = (f"The engine command is exactly: {engine}\n"
             "Use it as written for ENGINE, with the Bash tool, one command per call, with nothing before or after it. Do not look for another Python.\n"
             f"JOBINTHEBAG_HOME is {home.as_posix()}. Write a result file with the Write tool, always as {work}/<action id>/result.json, "
             "then submit it with a command of its own. You can write nowhere else, and any other command is refused. Nobody can answer a question.")
    return [*_program(claude), "-p", "--model", "sonnet", "--permission-mode", "dontAsk", "--setting-sources", "",
            "--plugin-dir", str(script.parent.parent), "--add-dir", str(home),
            # As JSON: the lists of --allowedTools break at a bracket in a folder name.
            "--settings", json.dumps({"permissions": {"allow": allowed, "deny": denied}}),
            "--append-system-prompt", extra, "--output-format", "stream-json", "--verbose"]


_WHY = (
    ("limit", r"(usage|session|weekly|5-hour|opus|sonnet) limit|hit your .{0,20}limit|limit reached|credit balance"),
    ("signed_out", r"not logged in|/login|invalid api key|authentication|oauth token|\b401\b"),
    ("offline", r"connection error|enotfound|econnrefused|econnreset|etimedout|getaddrinfo|network error|fetch failed|unable to connect"),
)


def why(result: dict[str, Any] | None, error: str) -> str:
    """Why Claude ended early, from a fixed list. Its words count only when it says itself that it failed."""
    text = error
    if result and result.get("is_error"):
        text += f"\n{result.get('result') or ''}"
    return next((code for code, pattern in _WHY if re.search(pattern, text, re.I)), "ended")


# ---------------------------------------------------------------- start

def missing(home: Path, check: bool = True) -> str:
    """What stands in the way of a run: a key of MISSING, or "". With `check`, also asks Claude whether it is signed in."""
    done = setupedit.done(home)
    if not done["preferences"]:
        return "no_profile"
    if not done["resume"]:
        return "no_resume"
    if not done["sources"]:
        return "no_source"
    claude = find_claude(os.environ)
    if claude is None:
        return "no_claude"
    return "signed_out" if check and not signed_in(claude)[0] else ""


def _allowed(home: Path) -> Path:
    return runlock.run_dir(home) / "allowed.json"


def agreed(home: Path) -> bool:
    """Did the user say yes to what this version may do?"""
    try:
        return int(json.loads(_allowed(home).read_text(encoding="utf-8"))["version"]) >= ALLOW_VERSION
    except (OSError, ValueError, KeyError, TypeError):
        return False


def last_moved(conn: sqlite3.Connection, run: sqlite3.Row) -> datetime:
    """When the run last issued a step or took a result."""
    times = [run["started_at"]]
    for a in conn.execute("SELECT created_at, submitted_at FROM actions WHERE run_id = ?", (run["id"],)):
        times += [t for t in a if t]
    return max(t for t in map(db.parse_ts, times) if t)


def start(home: Path, allow: int | None, take_over: bool, now: datetime | None = None, since: str = "") -> str:
    home, now = Path(home).resolve(), db.to_utc(now) if now else db.utcnow()
    if since:
        lookback.parse(since, now)      # a wrong date changes nothing
    if runlock.held(home):
        raise JobInTheBagError("the scout is already running")
    if code := missing(home):
        raise JobInTheBagError(MISSING[code])
    if allow == ALLOW_VERSION:
        runlock.run_dir(home).mkdir(exist_ok=True)
        _allowed(home).write_text(json.dumps({"version": ALLOW_VERSION, "at": db.iso(now)}), encoding="utf-8")
    elif not agreed(home):
        raise JobInTheBagError("agree to what the scout may do first")
    _clear_the_way(home, take_over, now)
    if since:
        workflow.set_look_back(home, since, now)
    return _let_go(home)


def _clear_the_way(home: Path, take_over: bool, now: datetime) -> None:
    """Nobody else may be on the open run. A finished run is done with, so that this start is a run of its own."""
    if _lost(home):
        stop(home, now)
    if not db_path(home).is_file():
        return
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is None or workflow.is_paused(run) or workflow._is_stale(run, profile, now):
            workflow.use_up_done(conn)
            return
        quiet = now - last_moved(conn, run)
    finally:
        conn.close()
    if quiet < TAKE_OVER:
        raise JobInTheBagError("a Claude chat is running the scout. Let it finish there, or stop it there first")
    if not take_over:
        raise JobInTheBagError("a Claude chat started this run and has not moved it for a while. Choose Take over to go on with it here")
    workflow.pause(home, now, driver="app")


def _let_go(home: Path) -> str:
    """Start the watcher so that it does not end with the program that asks for it."""
    folder, key = runlock.run_dir(home), secrets.token_hex(32)
    folder.mkdir(exist_ok=True)
    args = [sys.executable, "-X", "utf8", str(engine_script()), "run", "watch"]
    how: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "cwd": folder,
                           "env": {**_clean(os.environ), "JOBINTHEBAG_HOME": str(home), runlock.KEY: key}}
    if sys.platform == "win32":
        flags = procs.NO_WINDOW | procs.NEW_GROUP
        try:
            watcher = subprocess.Popen(args, creationflags=flags | procs.OUTSIDE_JOB, **how)
        except OSError:      # the app does not let its programs out
            watcher = subprocess.Popen(args, creationflags=flags, **how)
    else:
        watcher = subprocess.Popen(args, start_new_session=True, **how)
    until = time.monotonic() + 10
    while time.monotonic() < until:
        over = watcher.poll() is not None
        if runlock.read_state(home).get("key") == runlock.digest(key):
            return "the scout has started"
        if over:
            break
        time.sleep(0.1)
    if runlock.held(home):
        raise JobInTheBagError("the scout is already running")
    raise JobInTheBagError("the scout could not start. Try again")


# ---------------------------------------------------------------- the watcher

class Clock:
    """Notes when the computer slept: a look every half second that comes over a minute late."""
    naps: list[list[Any]]      # when it woke, and the seconds it had slept

    def __init__(self, now: float) -> None:
        self.last, self.naps = now, []

    def look(self, now: float) -> None:
        if now - self.last > 60:
            self.naps = [*self.naps, [db.iso(datetime.fromtimestamp(now, UTC)), round(now - self.last)]][-20:]
        self.last = now


class _Heard:
    """What the watcher takes from Claude's output. The rest is dropped at once."""
    def __init__(self) -> None:
        self.skills: list[Any] | None = None
        self.result: dict[str, Any] | None = None
        self.refused: list[str] = []
        self.limit, self.resets = False, ""
        self.errors: collections.deque[str] = collections.deque(maxlen=20)

    def out(self, stream: IO[str]) -> None:
        for line in stream:
            with contextlib.suppress(ValueError, RecursionError, TypeError, AttributeError, OverflowError, OSError):
                self._message(json.loads(line))

    def err(self, stream: IO[str]) -> None:
        for line in stream:
            self.errors.append(line.rstrip()[:500])

    def _message(self, m: dict[str, Any]) -> None:
        kind, sub = m.get("type"), m.get("subtype")
        if kind == "system" and sub == "init" and self.skills is None:
            self.skills = [*(m.get("skills") or []), *(m.get("slash_commands") or [])]
        elif kind == "system" and sub == "permission_denied":
            name = re.sub(r"[^\w-]", "", str(m.get("tool_name")))[:80]
            if name not in self.refused:
                self.refused.append(name)
        elif kind == "rate_limit_event":
            info = m["rate_limit_info"]
            self.limit = info.get("status") == "rejected"
            self.resets = db.iso(datetime.fromtimestamp(info["resetsAt"], UTC)) if self.limit and info.get("resetsAt") else ""
        elif kind == "result":
            self.result = m      # a helper in the background makes more than one; the last one counts


def watch(home: Path) -> int:
    """The watcher. Holds the lock for as long as it lives."""
    home = Path(home).resolve()
    key, folder = os.environ.get(runlock.KEY, ""), runlock.run_dir(home)
    if not key or not folder.is_dir():
        raise JobInTheBagError("this command is for the dashboard app; use `jobinthebag run start`")
    with runlock.hold(folder / "lock"):
        for name in ("stop", "last-error.txt"):
            (folder / name).unlink(missing_ok=True)
        state = {"key": runlock.digest(key), "run": None, "watcher": procs.look(os.getpid()), "claude": None, "started": db.iso(db.utcnow()),
                 "ended": "", "end": "", "resets": "", "asleep": [], "refused": [], "redo": ""}
        was = _last_run(home)
        runlock.write_state(home, state)
        end = "ended"
        try:
            end = _with_claude(home, state)
        finally:
            if procs.end(state["claude"]):
                _finish(home, state, end, was)
            # Else no end is written: the run is not over, and `stop` tries again and says so.
    return 0


def _with_claude(home: Path, state: dict[str, Any]) -> str:
    """Start Claude, wait until it ends or is stopped, and say why it ended."""
    claude, folder, heard = find_claude(os.environ), runlock.run_dir(home), _Heard()
    if claude is None:
        return "ended"
    how: dict[str, Any] = {"creationflags": procs.NO_WINDOW | procs.NEW_GROUP} if sys.platform == "win32" else {"start_new_session": True}
    p = subprocess.Popen(command(claude, sys.executable, engine_script(), home), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=folder, env={**os.environ, "PYTHONUTF8": "1"}, text=True, encoding="utf-8", errors="replace", **how)
    state["claude"] = procs.look(p.pid)
    assert p.stdin and p.stdout and p.stderr
    readers = [threading.Thread(target=heard.out, args=(p.stdout,), daemon=True), threading.Thread(target=heard.err, args=(p.stderr,), daemon=True)]
    clock, end = Clock(time.time()), ""
    try:
        runlock.write_state(home, state)
        for r in readers:
            r.start()
        with contextlib.suppress(OSError):
            p.stdin.write(f"/{SKILL}\n")
            p.stdin.close()
        while p.poll() is None and not end:
            time.sleep(0.5)
            clock.look(time.time())
            if (folder / "stop").exists():
                end = "stopped"
            elif heard.skills is not None and SKILL not in heard.skills:
                end = "no_skill"
            if state["asleep"] != clock.naps or state["refused"] != heard.refused:
                state["asleep"], state["refused"] = clock.naps, list(heard.refused)
                runlock.write_state(home, state)
    finally:
        if p.poll() is None and not procs.end(state["claude"]):
            p.kill()
    for r in readers:
        r.join(3)      # a program Claude left behind may keep the pipe open
    state["refused"], state["resets"] = list(heard.refused), heard.resets
    if not end:
        end = "limit" if heard.limit else why(heard.result, "\n".join(heard.errors))
        if p.returncode and heard.errors:
            (folder / "last-error.txt").write_text("\n".join(heard.errors) + "\n", encoding="utf-8")
    return end


def _last_run(home: Path) -> tuple[int, bool]:
    """The newest run's number, and whether it is finished."""
    if not db_path(home).is_file():
        return 0, True
    conn = db.connect(db_path(home))
    try:
        row = conn.execute("SELECT id, finished_at FROM runs ORDER BY id DESC").fetchone()
        return (row["id"], bool(row["finished_at"])) if row else (0, True)
    finally:
        conn.close()


def _finish(home: Path, state: dict[str, Any], end: str, was: tuple[int, bool]) -> None:
    """Record how the run ended. It is finished when the engine closed it, whatever Claude said."""
    number, finished = _last_run(home)
    if finished and (number > was[0] or number == was[0] and not was[1]):
        state["run"], end = number, ""
        conn = db.connect(db_path(home))
        try:
            workflow.use_up_done(conn)
        finally:
            conn.close()
    elif not finished:
        state["run"] = number
        if end in ("ended", "") and workflow.data_changed(home):
            end = "changed"
        state["redo"] = _pause(home)
    state.update(end=end, ended=db.iso(db.utcnow()))
    runlock.write_state(home, state)


def _pause(home: Path) -> str:
    """Pause the app's run. Returns the company of the resume that will be written again, or ""."""
    key = workflow.pause(home)
    if not key:
        return ""
    conn = db.connect(db_path(home))
    try:
        return workflow._clean_text(db.get_job(conn, key)["company"])  # type: ignore[index]
    finally:
        conn.close()


# ---------------------------------------------------------------- stop

def _lost(home: Path) -> bool:
    """Did the watcher go without saying how the run ended?"""
    state = runlock.read_state(home)
    return not runlock.held(home) and (bool(state) and not state.get("ended") or _app_drives(home))


def stop(home: Path, now: datetime | None = None) -> str:
    home = Path(home).resolve()
    going = runlock.held(home)
    if not going and not _lost(home):
        return "the scout is not running"
    folder, until = runlock.run_dir(home), time.monotonic() + 15
    while going and time.monotonic() < until:
        (folder / "stop").touch()
        time.sleep(0.2)
        going = runlock.held(home)
    state = runlock.read_state(home)
    if not going and state.get("ended"):
        (folder / "stop").unlink(missing_ok=True)
        return "the scout has stopped"
    # The watcher does not answer, or is gone: end what is left here.
    gone = [procs.end(state.get("watcher")), procs.end(state.get("claude"))]
    if not all(gone):
        raise JobInTheBagError("Claude could not be ended. Restart the computer, then try again")
    number, finished = _last_run(home)
    if not finished and _app_drives(home):
        state["run"], state["redo"] = number, _pause(home)
    state.update(end="stopped" if going else "ended", ended=db.iso(now or db.utcnow()))
    runlock.write_state(home, state)
    (folder / "stop").unlink(missing_ok=True)
    return "the scout has stopped"


def _app_drives(home: Path) -> bool:
    """Is the open run the app's, and not paused?"""
    if not db_path(home).is_file():
        return False
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        return run is not None and workflow.driver_of(run) == "app" and not workflow.is_paused(run)
    finally:
        conn.close()
