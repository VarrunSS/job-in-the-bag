"""Look at and end programs by number and start time. A number alone may have been given to another program since."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from typing import Any

NO_WINDOW = 0x08000000
NEW_GROUP = 0x00000200
OUTSIDE_JOB = 0x01000000


def look(pid: int) -> dict[str, Any] | None:
    """{"pid", "born"} of a program that runs, else None."""
    born = _born(pid)
    return {"pid": pid, "born": born} if born else None


def alive(who: Any) -> bool:
    return isinstance(who, dict) and isinstance(who.get("pid"), int) and who["pid"] > 0 and _born(who["pid"]) == who.get("born")


def end(who: Any, wait: float = 5.0) -> bool:
    """End this program and every program it started. True when it is gone. Another program with its number is left alone."""
    if not alive(who):
        return True
    pid = who["pid"]
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False, creationflags=NO_WINDOW)
    else:
        with contextlib.suppress(OSError):
            if os.getpgid(pid) == pid:
                os.killpg(pid, signal.SIGKILL)      # it leads the group its programs are in
            else:
                os.kill(pid, signal.SIGKILL)
    until = time.monotonic() + wait
    while alive(who):
        if time.monotonic() > until:
            return False
        time.sleep(0.1)
    return True


def _born(pid: int) -> str:
    """When the program started, in words that only this computer compares. Empty when it does not run."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = k.OpenProcess(0x1000, False, pid)      # only to ask about it
        if not handle:
            return ""
        try:
            made, gone, a, b = (wintypes.FILETIME() for _ in range(4))
            if not k.GetProcessTimes(handle, *(ctypes.byref(t) for t in (made, gone, a, b))):
                return ""
            ended = gone.dwHighDateTime or gone.dwLowDateTime
            return "" if ended else str(made.dwHighDateTime << 32 | made.dwLowDateTime)
        finally:
            k.CloseHandle(handle)
    try:
        r = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True, check=False,
                           env={**os.environ, "LC_ALL": "C"})
    except OSError:
        return ""
    stat, _, born = r.stdout.strip().partition(" ")
    return "" if stat.startswith("Z") else born.strip()
