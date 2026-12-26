"""Clear your profile, or everything, and bring it back.

Clearing moves files into <home>/cleared/<time>/data, so a backup is never a copy that could be incomplete. While
files move, a journal says which ones, and the next clear, restore or delete puts a half-done move back. Only names
JobInTheBag makes are touched: anything else in the folder stays where it is."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, fileedit, gaps, workflow
from jobinthebag.config import (
    Profile,
    bullets_path,
    db_path,
    facts_path,
    load_profile,
    out_dir,
    profile_path,
    track_docx_path,
    track_json_path,
    track_path,
)
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import docx_template, model

KINDS = {"profile": "Profile only", "all": "Everything"}
_PROFILE = ("profile.toml", "bullets.toml", "facts.toml", "setup.json", "tracks", "backups")
_JOBS = ("jobinthebag.db", "jobinthebag.db-journal", "jobinthebag.db-wal", "jobinthebag.db-shm", "cache", "inbox", "work", "out")
_ID = re.compile(r"\d{8}-\d{6}(?:-\d{1,3})?")
_OTHER_RESUME = "other_resume"     # in the database's meta table: periods, as [after, until], when another resume was there


# ---------------------------------------------------------------- what there is

def _vault(home: Path) -> Path:
    return home / "cleared"


def _journal(home: Path) -> Path:
    return _vault(home) / "moving.json"


def _files(path: Path) -> list[Path]:
    """The files in a folder, or the file itself. Links are not followed."""
    if path.is_symlink() or path.is_file():
        return [path]
    return [Path(d, f) for d, _, names in os.walk(path) for f in names]


def _tracks(home: Path) -> tuple[list[str], list[str]]:
    """The resume files of each track: those in the profile folder, relative to it, and those kept elsewhere."""
    try:
        tracks = load_profile(home).tracks if profile_path(home).is_file() else []
    except JobInTheBagError:
        return [], []
    inside: dict[str, None] = {}
    outside: dict[str, None] = {}
    root = Path(os.path.abspath(home))
    for t in tracks:
        docx = track_docx_path(home, t)
        for p in (track_path(home, t), track_json_path(home, t), docx, docx_template.map_path(docx)):
            p = Path(os.path.abspath(p))
            if not p.is_file():
                continue
            if p.is_relative_to(root):
                inside[p.relative_to(root).as_posix()] = None
            else:
                outside[str(p)] = None
    return list(inside), list(outside)


def _items(home: Path, kind: str) -> list[str]:
    """What a clear moves, relative to the profile folder. profile.toml is first, so a half-done clear shows as no profile."""
    out: list[str] = []
    for name in (*_PROFILE, *(_JOBS if kind == "all" else ()), *_tracks(home)[0]):
        if not any(name == o or name.startswith(o + "/") for o in (*out, "cleared")) and _files(home / name):
            out.append(name)
    return out


def _many(n: int, one: str, more: str = "") -> str:
    return f"{n:,} {one if n == 1 else more or one + 's'}"


def _holds(home: Path, kind: str) -> list[str]:
    """What a clear would take, in words, with counts where the files can be read."""
    out = []
    if profile_path(home).is_file():
        out.append("Preferences")
    if any(not (f.suffix == ".txt" and f.read_bytes().startswith(b"Paste the plain text of your"))   # what a new profile starts with
           for f in (*_files(home / "tracks"), *(home / t for t in _tracks(home)[0]))):
        out.append("Resume")
    for path, one, read in ((bullets_path(home), "bullet", model.load_bullets), (facts_path(home), "skill", lambda p: model.load_facts(p).skills)):
        if path.is_file():
            try:
                out.append(_many(len(read(path)), one))
            except JobInTheBagError:
                out.append(path.name)
    if not db_path(home).is_file():
        return out
    conn = db.connect(db_path(home))
    try:
        answers = sum(t["status"] in ("yes", "no") for t in gaps.answers(conn)["topics"])
        jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    finally:
        conn.close()
    if answers:
        out.append(_many(answers, "gap answer"))
    if kind == "all":
        if jobs:
            out.append(_many(jobs, "job, with its status and notes", "jobs, with their statuses and notes"))
        made = {f.parent for f in _files(out_dir(home)) if f.suffix.lower() in (".pdf", ".docx") and f.parent != out_dir(home)}
        if made:
            out.append(_many(len(made), "tailored resume"))
        if _files(home / "cache") or _files(home / "inbox"):
            out.append("Saved job descriptions and alert emails")
    return out


def _when(at: str) -> str:
    t = db.parse_ts(at)
    if t is None:
        raise ValueError(at)
    t = t.astimezone()
    return f"{t.day} {t:%b %Y, %H:%M}"


def _about(folder: Path) -> dict[str, Any] | None:
    """What a backup says about itself, or None when it is not one of ours."""
    try:
        a = json.loads((folder / "about.json").read_text(encoding="utf-8"))
        if a["kind"] not in KINDS or not _ID.fullmatch(folder.name) or folder.is_symlink():
            return None
        for item in a["items"]:
            if not item or os.path.isabs(item) or re.search(r'[\\:]|(^|/)\.\.?(/|$)', item) or item.split("/")[0] == "cleared":
                return None
        return {**a, "id": folder.name, "when": _when(a["at"]), "size": int(a["size"]), "holds": [str(h) for h in a["holds"]]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def backups(home: Path) -> list[dict[str, Any]]:
    """Every backup, newest first."""
    vault = _vault(Path(home))
    found = [a for f in (vault.iterdir() if vault.is_dir() else ()) if f.is_dir() and (a := _about(f))]
    found.sort(key=lambda a: (a["at"], len(a["id"]), a["id"]), reverse=True)
    return [{"id": a["id"], "when": a["when"], "what": KINDS[a["kind"]], "size": a["size"], "holds": ", ".join(a["holds"])} for a in found]


def _running(home: Path, now: datetime) -> bool:
    if not db_path(home).is_file():
        return False
    try:
        profile = load_profile(home)
    except JobInTheBagError:
        profile = Profile()
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        return run is not None and not workflow._is_stale(run, profile, now)
    finally:
        conn.close()


def _check_idle(home: Path, now: datetime) -> None:
    if _running(home, now):
        raise JobInTheBagError("a scout run is not finished; let it finish in Claude, then try again")


def current(home: Path, now: datetime) -> dict[str, Any]:
    """For the page: what each clear would take, what stays, and the backups."""
    home = Path(home)
    return {"clear": {k: _holds(home, k) for k in KINDS}, "outside": _tracks(home)[1], "running": _running(home, now), "backups": backups(home)}


# ---------------------------------------------------------------- moving files, all or none

def _rename(a: Path, b: Path) -> None:
    """Move within the profile folder. Windows refuses while a virus scanner looks at a file, so try for a moment."""
    b.parent.mkdir(parents=True, exist_ok=True)
    if b.is_dir() and not b.is_symlink() and not _files(b):
        shutil.rmtree(b)      # only empty folders, which the engine makes as it needs them
    if os.path.lexists(b):    # os.rename would replace a file on some systems
        raise FileExistsError(17, "there is already something in its place")
    for wait in (0.1, 0.3, 0.6, None):
        try:
            os.rename(a, b)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _roll_back(home: Path) -> str:
    """Put a half-done move back, and return the backup it was for. When something new is in a file's old place, both
    are kept: the move then stays as far as it got."""
    journal = _journal(home)
    if not journal.is_file():
        return ""
    data = json.loads(journal.read_text(encoding="utf-8"))
    pairs = [(home / a, home / b) for a, b in data["moves"]]
    done = [(a, b) for a, b in pairs if os.path.lexists(b) and not (os.path.lexists(a) and not _files(b))]
    if not any(_files(a) for a, _ in done):
        for a, b in reversed(done):
            _rename(b, a)
        if data["clears"]:
            _put_answers(home, _vault(home) / data["id"])
    journal.unlink()
    folder = _vault(home) / data["id"]
    if not _files(folder / "data"):
        shutil.rmtree(folder, ignore_errors=True)
        return data["id"]
    return ""


def _move(home: Path, ident: str, pairs: list[tuple[Path, Path]], clears: bool, then: Callable[[], None]) -> None:
    moves = [[p.relative_to(home).as_posix() for p in pair] for pair in pairs]
    fileedit._write(_journal(home), json.dumps({"id": ident, "clears": clears, "moves": moves}).encode())
    try:
        for a, b in pairs:
            try:
                _rename(a, b)
            except OSError as e:
                raise JobInTheBagError(f"could not move {a.relative_to(home).as_posix()} ({e.strerror or e}), so nothing was changed. "
                                       "Close any program that uses it, then try again") from e
        then()
    except BaseException:
        with contextlib.suppress(OSError, sqlite3.Error, JobInTheBagError):    # the journal stays, so the next clear or restore tries again
            _roll_back(home)
        raise
    _journal(home).unlink()


# ---------------------------------------------------------------- gap answers, which are in the database

def _in_db(home: Path, act: Callable[[sqlite3.Connection], None]) -> None:
    conn = db.connect(db_path(home))
    try:
        act(conn)
        conn.commit()
    finally:
        conn.close()


def _put_answers(home: Path, folder: Path) -> None:
    file = folder / "answers.json"
    if file.is_file():
        saved = json.loads(file.read_text(encoding="utf-8"))

        def act(conn: sqlite3.Connection) -> None:
            gaps.put_answers(conn, saved["gaps"])
            _set_periods(conn, saved["periods"])
        if db_path(home).is_file() or saved["gaps"]["topics"]:
            _in_db(home, act)


def _periods(conn: sqlite3.Connection) -> list[list[str]]:
    row = conn.execute("SELECT value FROM meta WHERE name = ?", (_OTHER_RESUME,)).fetchone()
    return json.loads(row[0]) if row else []


def _set_periods(conn: sqlite3.Connection, periods: list[list[str]]) -> None:
    conn.execute("DELETE FROM meta WHERE name = ?", (_OTHER_RESUME,))
    if periods:
        conn.execute("INSERT INTO meta (name, value) VALUES (?, ?)", (_OTHER_RESUME, json.dumps(periods)))


def other_resume(conn: sqlite3.Connection) -> bool:
    """Are there open jobs that were scored while another resume was there?"""
    return any(conn.execute(f"SELECT 1 FROM jobs WHERE found_at > ? AND found_at <= ? AND score IS NOT NULL AND status IN "
                            f"('shortlisted', 'needs_review', 'ready', 'exported') AND {db.NOT_REMOVED} LIMIT 1", p).fetchone()
               for p in _periods(conn))


# ---------------------------------------------------------------- clear, restore, delete

def _new_folder(home: Path, now: datetime) -> Path:
    stamp, n = db.to_utc(now).strftime("%Y%m%d-%H%M%S"), 1
    folder = _vault(home) / stamp
    while os.path.lexists(folder):
        n += 1
        folder = _vault(home) / f"{stamp}-{n}"
    return folder


def _clear(home: Path, kind: str, items: list[str], now: datetime) -> Path:
    folder = _new_folder(home, now)
    size = sum(f.lstat().st_size for i in items for f in _files(home / i))
    about = {"kind": kind, "at": db.iso(now), "items": items, "size": size, "holds": _holds(home, kind)}
    in_db = kind == "profile" and db_path(home).is_file()
    try:
        if in_db:
            kept: dict[str, Any] = {}

            def read(conn: sqlite3.Connection) -> None:
                kept.update(gaps=gaps.answers(conn), periods=_periods(conn))
            _in_db(home, read)
            fileedit._write(folder / "answers.json", json.dumps(kept, ensure_ascii=False).encode())
        fileedit._write(folder / "about.json", json.dumps(about, ensure_ascii=False, indent=1).encode())

        def answers(conn: sqlite3.Connection) -> None:
            gaps.clear_answers(conn)
            _set_periods(conn, [["", db.iso(now)]])
        _move(home, folder.name, [(home / i, folder / "data" / i) for i in items], True, lambda: _in_db(home, answers) if in_db else None)
    except BaseException:
        if not _journal(home).is_file() and not _files(folder / "data"):
            shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def _put_back(home: Path, folder: Path, now: datetime) -> None:
    about = _about(folder)
    items = [i for i in about["items"] if os.path.lexists(folder / "data" / i)] if about else []
    if not items:
        raise JobInTheBagError("that backup is empty or cannot be read")

    def then() -> None:
        _put_answers(home, folder)
        if about["kind"] == "profile" and db_path(home).is_file():
            _in_db(home, lambda conn: _set_periods(conn, [*_periods(conn), [about["at"], db.iso(now)]]))
    _move(home, folder.name, [(folder / "data" / i, home / i) for i in reversed(items)], False, then)
    if not _files(folder / "data"):
        shutil.rmtree(folder, ignore_errors=True)


def _find(home: Path, ident: Any) -> Path:
    folder = _vault(home) / ident if isinstance(ident, str) and _ID.fullmatch(ident) else None
    if folder is None or _about(folder) is None:
        raise JobInTheBagError("there is no backup with that name. Refresh to see the ones there are")
    return folder


def clear(home: Path, kind: str, now: datetime) -> str:
    home = Path(home)
    if kind not in KINDS:
        raise JobInTheBagError("choose what to clear: profile or all")
    _roll_back(home)
    _check_idle(home, now)
    items = _items(home, kind)
    if not items:
        raise JobInTheBagError("there is nothing to clear")
    _clear(home, kind, items, now)
    return ("cleared your profile" if kind == "profile" else "cleared everything") + ". The backup is on this computer until you delete it"


def restore(home: Path, ident: Any, now: datetime) -> str:
    """Put a backup back. What is there now goes into a new backup first."""
    home = Path(home)
    if ident and _roll_back(home) == ident:
        return "your data is back"      # clearing it had stopped half way
    folder = _find(home, ident)
    _check_idle(home, now)
    about = _about(folder)
    assert about is not None
    items = _items(home, about["kind"])
    kept = _clear(home, about["kind"], items, now) if items else None
    try:
        _put_back(home, folder, now)
    except BaseException:
        if kept is not None and not _journal(home).is_file():
            _put_back(home, kept, now)
        raise
    what = "your profile" if about["kind"] == "profile" else "everything"
    return f"restored {what} from {about['when']}" + (". What you had before is in a new backup" if kept else "")


def delete(home: Path, ident: Any) -> str:
    """Delete a backup for good. It is renamed first, so a backup that is in use stays whole."""
    home = Path(home)
    _roll_back(home)
    folder = _find(home, ident)
    when = _about(folder)["when"]  # type: ignore[index]
    gone = folder.with_name(f"deleting-{folder.name}")
    try:
        _rename(folder, gone)
    except OSError as e:
        raise JobInTheBagError(f"could not delete the backup ({e.strerror or e}), so nothing was deleted. Close any program that uses it, then try again") from e
    for old in _vault(home).glob("deleting-*"):
        for f in _files(old):
            if not f.is_symlink():
                with contextlib.suppress(OSError):
                    f.chmod(0o600)      # Windows does not delete a read-only file
        try:
            shutil.rmtree(old)
        except OSError as e:
            raise JobInTheBagError(f"part of the backup could not be deleted ({e.strerror or e}). Delete this folder yourself: {old}") from e
    return f"deleted the backup from {when}"
