"""Who may move a scout run: one program at a time holds <home>/run/lock, and the Claude it started carries its key.

The system drops the lock when its holder ends, however it ends, so "is it running?" never rests on a process number."""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from jobinthebag.errors import JobInTheBagError

KEY = "JOBINTHEBAG_RUN_KEY"


class Held(JobInTheBagError):
    """Another program has the lock."""


def run_dir(home: Path) -> Path:
    return Path(home) / "run"


@contextlib.contextmanager
def hold(path: Path) -> Iterator[None]:
    """Hold a lock file. Its folder must exist."""
    with open(path, "a+b") as f:
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Held("another program has the lock") from e
        try:
            yield
        finally:
            if sys.platform == "win32":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def held(home: Path) -> bool:
    """Does a run of the app go on? Looks a few times, as another program that only looks has the lock for a moment too."""
    path = run_dir(home) / "lock"
    if not path.is_file():
        return False
    for wait in (0.02, 0.05, 0.1, None):
        try:
            with hold(path):
                return False
        except Held:
            if wait:
                time.sleep(wait)
    return True


def read_state(home: Path) -> dict[str, Any]:
    """What the runner wrote. Empty when there is none, or it cannot be read."""
    try:
        state = json.loads((run_dir(home) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def write_state(home: Path, state: dict[str, Any]) -> None:
    folder = run_dir(home)
    folder.mkdir(exist_ok=True)
    new = folder / f"state-{os.getpid()}.tmp"
    new.write_text(json.dumps(state), encoding="utf-8")
    for wait in (0.05, 0.1, 0.3, None):     # Windows refuses while another program reads the file
        try:
            os.replace(new, folder / "state.json")
            return
        except PermissionError:
            if wait is None:
                new.unlink(missing_ok=True)
                raise
            time.sleep(wait)


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def check_driver(home: Path, env: Mapping[str, str]) -> str:
    """"app" for the Claude that the app's run started, "chat" for anyone else while no such run goes on. Else refuses."""
    key = env.get(KEY, "")
    if not held(home):
        if key:     # its watcher is gone, so nobody could stop it
            raise JobInTheBagError("this run was stopped; do not go on with it")
        return "chat"
    if key and hmac.compare_digest(digest(key), str(read_state(home).get("key", ""))):
        return "app"
    raise JobInTheBagError("a scout run is going in the dashboard app; stop it there first")
