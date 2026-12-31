"""Clear your profile, your resume alone, or everything, and bring it back.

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
import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, fileedit, gaps, runlock, tomledit, workflow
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
from jobinthebag.errors import DBError, JobInTheBagError
from jobinthebag.resume import docx_template, model
from jobinthebag.sources.reed import key_path

KINDS = {"profile": "Profile only", "resume": "Resume only", "all": "Everything"}
_PROFILE = ("profile.toml", "bullets.toml", "facts.toml", "setup.json", "setup-draft.json", "tracks", "backups")
_RESUME = ("bullets.toml", "facts.toml", "setup-draft.json", "tracks")      # and the undo steps of these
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


def _there(path: Path) -> bool:
    """Is there a file here? An empty folder does not count."""
    return path.is_symlink() or path.is_file() or any(names for _, _, names in os.walk(path))


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _within(home: Path, name: str, item: str) -> bool:
    """Is `name` the item, or in it? The disk decides, as letter case counts on some systems and not on others."""
    path = home / name
    return any(_same(p, home / item) for p in (path, *path.parents) if p != home and p.is_relative_to(home))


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
            if p.is_relative_to(root) and not _within(root, p.relative_to(root).as_posix(), "cleared"):
                inside[p.relative_to(root).as_posix()] = None
            else:
                outside[str(p)] = None
    return list(inside), list(outside)


def _items(home: Path, kind: str) -> list[str]:
    """What a clear moves, relative to the profile folder. The first is profile.toml, or bullets.toml of a resume alone, so
    a half-done clear shows as no profile or no resume."""
    names = (*_PROFILE, *(_JOBS if kind == "all" else ()))
    if kind == "resume":
        names = (*_RESUME, *sorted(f"backups/{f.name}" for f in _files(home / "backups")
                                   if f.parent == home / "backups" and not f.name.startswith("profile-")))
    out: list[str] = []
    for name in (*names, *_tracks(home)[0]):
        if _there(home / name) and not any(_within(home, name, o) for o in out):
            out.append(name)
    return out


def _many(n: int, one: str, more: str = "") -> str:
    return f"{n:,} {one if n == 1 else more or one + 's'}"


def _holds(home: Path, kind: str) -> list[str]:
    """What a clear would take, in words, with counts where the files can be read."""
    out = []
    if kind != "resume" and profile_path(home).is_file():
        out.append("Preferences")
    if any(not (f.suffix == ".txt" and f.read_bytes().startswith(b"Paste the plain text of your"))   # what a new profile starts with
           for f in (*_files(home / "tracks"), *(home / t for t in _tracks(home)[0]))):
        out.append("Resume")
    for path, one, read in ((bullets_path(home), "bullet", model.load_bullets), (facts_path(home), "skill", lambda p: model.load_facts(p).skills)):
        if path.is_file():
            try:
                out.append(_many(len(read(path)), one))
            except (JobInTheBagError, OSError, ValueError):
                out.append(path.name)
    if not db_path(home).is_file():
        return out
    try:
        return out + _held_in_db(home, kind)
    except (sqlite3.Error, DBError):
        return [*out, "Jobs"] if kind == "all" else out


def _held_in_db(home: Path, kind: str) -> list[str]:
    out = []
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


def _about_at(folder: Path) -> str:
    about = _about(folder)
    return str(about["at"]) if about else ""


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
        if a["kind"] == "resume" and not all(isinstance(a["track"][k], str) for k in ("name", "resume", "label", "candidate")):
            return None
        return {**a, "id": folder.name, "when": _when(a["at"]), "size": int(a["size"]), "holds": [str(h) for h in a["holds"]]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def backups(home: Path) -> list[dict[str, Any]]:
    """Every backup, newest first."""
    vault = _vault(Path(home))
    found = [a for f in (vault.iterdir() if vault.is_dir() else ()) if f.is_dir() and (a := _about(f)) and _there(f / "data")]
    found.sort(key=lambda a: (a["at"], len(a["id"]), a["id"]), reverse=True)
    return [{"id": a["id"], "when": a["when"], "what": KINDS[a["kind"]], "size": a["size"], "holds": ", ".join(a["holds"])} for a in found]


def _running(home: Path, now: datetime) -> bool:
    """A paused run does not count: nothing works on it."""
    if runlock.held(home):
        return True
    if not db_path(home).is_file():
        return False
    try:
        profile = load_profile(home)
    except JobInTheBagError:
        profile = Profile()
    try:
        conn = db.connect(db_path(home))
        try:
            run = db.open_run(conn)
            return run is not None and not workflow._is_stale(run, profile, now) and not workflow.is_paused(run)
        finally:
            conn.close()
    except (sqlite3.Error, DBError) as e:
        if isinstance(e, sqlite3.OperationalError):
            raise JobInTheBagError(f"the jobs database is busy ({e}); try again in a moment") from e
        return False      # a damaged database has no run that could go on


def _check_idle(home: Path, now: datetime) -> None:
    if runlock.held(home):
        raise JobInTheBagError("stop the scout first, then try again")
    if _running(home, now):
        raise JobInTheBagError("a scout run is not finished; let it finish in Claude, then try again")


def current(home: Path, now: datetime) -> dict[str, Any]:
    """For the Preferences page: what each clear there would take, what stays, and the backups."""
    home = Path(home)
    return {"clear": {k: _holds(home, k) for k in ("profile", "all")}, "outside": _tracks(home)[1], "running": _running(home, now), "key": key_path(home).is_file(), "backups": backups(home)}


def start_over(home: Path) -> dict[str, Any]:
    """For the My resume page: what clearing the resume alone would take, how many resumes are ready but not exported,
    and why it cannot be done, if so."""
    home = Path(home)
    ready = 0
    if db_path(home).is_file():
        conn = db.connect(db_path(home))
        try:
            ready = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE status = 'ready' AND {db.NOT_REMOVED}").fetchone()[0]
        finally:
            conn.close()
    return {"holds": _holds(home, "resume"), "ready": ready, "why": _not_alone(home)}


def _not_alone(home: Path) -> str:
    """Why the resume cannot be cleared alone. The setup adds one resume again, in the profile folder."""
    if len(load_profile(home).tracks) > 1:
        return "you have more than one resume track, and the setup can add only one again"
    outside = _tracks(home)[1]
    return f"your resume is outside the profile folder ({outside[0]}), so it would stay as it is" if outside else ""


def _track(home: Path) -> dict[str, str]:
    """What the setup writes into the profile with a resume, and what says which profile that is."""
    p = load_profile(home)
    t = p.tracks[0]
    return {"name": t.name, "resume": t.resume, "label": t.label, "candidate": p.candidate.name}


def _check_fits(home: Path, about: dict[str, Any]) -> None:
    """A resume alone goes back only into a profile that has its track."""
    was = about["track"]
    now = _track(home) if profile_path(home).is_file() else None
    if now is None:
        raise JobInTheBagError("this backup holds only a resume. Restore or set up your profile first")
    if (now["name"], now["resume"]) != (was["name"], was["resume"]):
        raise JobInTheBagError(f"this backup belongs to the resume track {was['name']} ({was['resume']}), which your profile does not have. "
                               "Restore the profile it belongs to first")


# ---------------------------------------------------------------- moving files, all or none

class _Failed(JobInTheBagError):
    """A move that did not work. `reason` is the first part of the message, without what to do about it."""
    def __init__(self, reason: str, rest: str) -> None:
        super().__init__(f"{reason}{rest}")
        self.reason = reason


def _end_paused(home: Path, now: datetime) -> None:
    """Close a run that waits to be continued, so that a backup does not bring it back."""
    if db_path(home).is_file():
        with contextlib.suppress(DBError, sqlite3.DatabaseError):     # a damaged database has no run
            workflow.end_paused(home, now)
    (runlock.run_dir(home) / "state.json").unlink(missing_ok=True)


@contextlib.contextmanager
def _alone(home: Path) -> Iterator[None]:
    """One clear, restore or delete at a time, also across programs. The system drops the lock when a program ends."""
    if not home.is_dir():
        yield
        return
    _vault(home).mkdir(exist_ok=True)
    try:
        with runlock.hold(_vault(home) / "lock"):
            yield
    except runlock.Held as e:
        raise JobInTheBagError("another clear, restore or delete is still running; wait a moment, then try again") from e


def _patiently(act: Callable[[], None]) -> None:
    """Windows refuses while a virus scanner looks at a file, so try for a moment."""
    for wait in (0.1, 0.3, 0.6, None):
        try:
            act()
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _unlink(path: Path) -> None:
    _patiently(lambda: path.unlink(missing_ok=True))


def _drop_empty(path: Path) -> None:
    """Remove a folder that holds only empty folders. A file in it makes this fail, never go."""
    for folder, _, _ in os.walk(path, topdown=False):
        os.rmdir(folder)


def _rename(a: Path, b: Path) -> None:
    """Move within the profile folder."""
    b.parent.mkdir(parents=True, exist_ok=True)
    if b.is_dir() and not _there(b):
        _drop_empty(b)        # the engine makes empty folders as it needs them
    if os.path.lexists(b):    # os.rename would replace a file on some systems
        raise FileExistsError(17, "there is already something in its place")
    _patiently(lambda: os.rename(a, b))


def _remove(folder: Path) -> None:
    """Remove what is left of a backup whose data is gone from it."""
    if not _there(folder / "data"):
        with contextlib.suppress(OSError):
            (folder / "answers.json").unlink(missing_ok=True)
            (folder / "about.json").unlink(missing_ok=True)
            _drop_empty(folder)


def _settle(home: Path) -> tuple[bool, str]:
    """Finish or undo a move that stopped half way: whether there was one, and the backup whose data is back, if any.

    A move that got everything across is finished, whichever way it went: undoing it would take live data away. One that
    did not is undone, database first. When something new is in a file's old place, the rest of a clear follows instead,
    so the backup is whole and the new file stays."""
    journal = _journal(home)
    if not journal.is_file():
        return False, ""
    try:
        data = json.loads(journal.read_text(encoding="utf-8"))
        folder, clears, periods = _vault(home) / data["id"], bool(data["clears"]), data["periods"]
        pairs = [(home / a, home / b) for a, b in data["moves"]]
    except (ValueError, KeyError, TypeError):
        os.replace(journal, journal.with_name("unreadable-moving.json"))    # nothing to go by, so leave the files as they are
        return False, ""
    waiting = [(a, b) for a, b in pairs if _there(a)]
    done = not waiting
    if clears and any(_there(b) for _, b in waiting):
        for a, b in waiting:
            if not _there(b):
                _rename(a, b)
        _undo_answers(home, folder, clears=False, periods=[["", _about_at(folder)]])
        done = True
    if not done:
        _undo_answers(home, folder, clears, periods)
        for a, b in reversed(pairs):
            if _there(b) and not _there(a):
                _rename(b, a)
    _unlink(journal)
    _remove(folder)
    return True, data["id"] if clears != done else ""


def _move(home: Path, ident: str, pairs: list[tuple[Path, Path]], clears: bool, periods: list[list[str]], change: Callable[[], None]) -> None:
    """Move every pair. The database changes just before the last one, so "all moved" always means "complete"."""
    def name(p: Path) -> str:
        return p.relative_to(home).as_posix()
    fileedit._write(_journal(home), json.dumps({"id": ident, "clears": clears, "periods": periods,
                                                "moves": [[name(a), name(b)] for a, b in pairs]}).encode())
    try:
        for n, (a, b) in enumerate(pairs, 1):
            if n == len(pairs):
                change()
            try:
                _rename(a, b)
            except OSError as e:
                hint = f"Rename or move {name(b)}" if isinstance(e, FileExistsError) else "Close any program that uses it"
                raise _Failed(f"could not move {name(a)} ({e.strerror or e})", hint) from e
    except BaseException as e:
        try:
            _settle(home)
            rest = ", so nothing was changed. "
        except (OSError, sqlite3.Error, JobInTheBagError):    # the journal stays, so opening the app tries again
            raise _Failed(getattr(e, "reason", str(e)), f". Part of your data is still in {name(_vault(home) / ident)}, and nothing is lost. "
                          "Close any program that uses your files, then choose Refresh to put it back") from e
        if isinstance(e, _Failed):
            raise _Failed(e.reason, f"{rest}{str(e)[len(e.reason):]}, then try again") from e
        if isinstance(e, (OSError, sqlite3.Error, JobInTheBagError)):
            raise _Failed(str(e), f"{rest}Try again in a moment") from e
        raise
    with contextlib.suppress(OSError):    # everything is in its place, so what is left of the journal does no harm
        _unlink(_journal(home))


# ---------------------------------------------------------------- gap answers, which are in the database

def _in_db(home: Path, act: Callable[[sqlite3.Connection], None]) -> None:
    conn = db.connect(db_path(home))
    try:
        act(conn)
        conn.commit()
    finally:
        conn.close()


def _saved(folder: Path) -> dict[str, Any] | None:
    """The answers of a backup: None when they cannot be read, empty when it has none."""
    file = folder / "answers.json"
    if not file.is_file():
        return {}
    try:
        saved = json.loads(file.read_text(encoding="utf-8"))
        return {"gaps": {"topics": list(saved["gaps"]["topics"]), "meta": dict(saved["gaps"]["meta"])}, "periods": list(saved["periods"])}
    except (ValueError, KeyError, TypeError):
        return None


def _undo_answers(home: Path, folder: Path, clears: bool, periods: list[list[str]]) -> None:
    """Put the answers back after a clear, or take them out after a restore. Answers given since are never touched."""
    saved = _saved(folder)
    if not saved or not db_path(home).is_file():
        return

    def act(conn: sqlite3.Connection) -> None:
        now = gaps.answers(conn)
        if clears and not now["topics"]:
            gaps.put_answers(conn, saved["gaps"])
            _set_periods(conn, periods)
        elif not clears and now == saved["gaps"]:
            gaps.clear_answers(conn)
            _set_periods(conn, periods)
    _in_db(home, act)


def _periods(conn: sqlite3.Connection) -> list[list[str]]:
    row = conn.execute("SELECT value FROM meta WHERE name = ?", (_OTHER_RESUME,)).fetchone()
    return json.loads(row[0]) if row else []


def _set_periods(conn: sqlite3.Connection, periods: list[list[str]]) -> None:
    conn.execute("DELETE FROM meta WHERE name = ?", (_OTHER_RESUME,))
    if periods:
        conn.execute("INSERT INTO meta (name, value) VALUES (?, ?)", (_OTHER_RESUME, json.dumps(periods)))


def _now_in_db(home: Path) -> dict[str, Any]:
    kept: dict[str, Any] = {"gaps": {"topics": [], "meta": {}}, "periods": []}
    if db_path(home).is_file():
        try:
            _in_db(home, lambda conn: kept.update(gaps=gaps.answers(conn), periods=_periods(conn)))
        except (sqlite3.Error, DBError) as e:
            raise JobInTheBagError(f"the jobs database cannot be read ({e}), so nothing was changed") from e
    return kept


def other_resume(conn: sqlite3.Connection) -> bool:
    """Are there open jobs that were scored while another resume was there?"""
    scored = ("COALESCE((SELECT MAX(at) FROM events WHERE events.key = jobs.key AND kind = 'status' AND "
              "(data LIKE '%\"to\": \"shortlisted\"%' OR data LIKE '%\"to\": \"needs_review\"%')), found_at)")
    return any(conn.execute(f"SELECT 1 FROM jobs WHERE {scored} > ? AND {scored} <= ? AND score IS NOT NULL AND status IN "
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
    if kind == "resume":
        about["track"] = _track(home)
    in_db = kind != "all" and db_path(home).is_file()
    kept = _now_in_db(home) if in_db else {"periods": []}

    def change() -> None:
        def act(conn: sqlite3.Connection) -> None:
            gaps.clear_answers(conn)
            _set_periods(conn, [["", db.iso(now)]])
        if in_db:
            _in_db(home, act)
    try:
        if in_db:
            fileedit._write(folder / "answers.json", json.dumps(kept, ensure_ascii=False).encode())
        fileedit._write(folder / "about.json", json.dumps(about, ensure_ascii=False, indent=1).encode())
        _move(home, folder.name, [(home / i, folder / "data" / i) for i in items], True, kept["periods"], change)
    except BaseException:
        if not _journal(home).is_file():
            _remove(folder)
        raise
    return folder


def _put_back(home: Path, folder: Path, now: datetime) -> str:
    """Move a backup's files back. Returns what could not be restored, in words."""
    about, saved = _about(folder), _saved(folder)
    items = [i for i in about["items"] if _there(folder / "data" / i)] if about else []
    if about is None or not items:
        raise JobInTheBagError("that backup is empty or cannot be read")
    before = _now_in_db(home)["periods"] if about["kind"] != "all" else []

    def change() -> None:
        def act(conn: sqlite3.Connection) -> None:
            if saved:
                gaps.put_answers(conn, saved["gaps"])
            _set_periods(conn, [*(saved["periods"] if saved else before), [about["at"], db.iso(now)]])
        if about["kind"] != "all" and (db_path(home).is_file() or (saved and saved["gaps"]["topics"])):
            _in_db(home, act)
    _move(home, folder.name, [(folder / "data" / i, home / i) for i in reversed(items)], False, before, change)
    if not _journal(home).is_file():
        _remove(folder)
    return ". The gap answers in it could not be read, so those topics are open again" if saved is None else ""


def _find(home: Path, ident: Any) -> Path:
    folder = _vault(home) / ident if isinstance(ident, str) and _ID.fullmatch(ident) else None
    if folder is None or _about(folder) is None or not _there(folder / "data"):
        raise JobInTheBagError("there is no backup with that name. Refresh to see the ones there are")
    return folder


def _purge(home: Path) -> None:
    """Finish deletes that stopped, and remove folders of backups whose data was put back."""
    for folder in list(_vault(home).iterdir()):
        if folder.name.startswith("deleting-"):
            _patiently(lambda folder=folder: _delete_tree(folder))  # type: ignore[misc]
        elif _ID.fullmatch(folder.name) and not _journal(home).is_file():
            _remove(folder)


def _delete_tree(folder: Path) -> None:
    def again(func: Callable[[str], Any], path: str, _: Any) -> None:
        os.chmod(path, 0o600)      # Windows does not delete a read-only file
        func(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=again)
    else:
        shutil.rmtree(folder, onerror=again)


def _ready(home: Path, now: datetime) -> tuple[bool, str]:
    """Before any change: no scout run, and nothing half done."""
    _check_idle(home, now)
    try:
        return _settle(home)
    except (OSError, sqlite3.Error) as e:
        raise JobInTheBagError(f"an earlier clear or restore stopped half way and cannot be put right yet ({e}). Nothing is lost. "
                               "Close any program that uses your files, then try again") from e


def tidy(home: Path, now: datetime | None = None) -> None:
    """Put right what a clear, restore or delete left when it was stopped. Costs nothing when there is nothing."""
    home = Path(home)
    vault = _vault(home)
    if vault.is_dir() and (_journal(home).is_file() or any(
            f.name.startswith("deleting-") or (_ID.fullmatch(f.name) and not _there(f / "data")) for f in vault.iterdir())):
        with _alone(home):
            _ready(home, now or db.utcnow())
            with contextlib.suppress(OSError):
                _purge(home)


_SAID = {"profile": "your profile", "resume": "your resume", "all": "everything"}


def _keep_tailored(home: Path) -> None:
    """The resumes made for jobs stay, so they keep what they were made from. Files that cannot be read made none."""
    with contextlib.suppress(JobInTheBagError, OSError, ValueError):
        workflow.keep_all(home)


def clear(home: Path, kind: str, now: datetime) -> str:
    home = Path(home)
    if kind not in KINDS:
        raise JobInTheBagError("choose what to clear: resume, profile or all")
    with _alone(home):
        _ready(home, now)
        items = _items(home, kind)
        key = key_path(home)
        if not items and not (kind == "all" and key.is_file()):
            raise JobInTheBagError("there is nothing to clear")
        if kind == "resume":
            if why := _not_alone(home):
                raise JobInTheBagError(why)
            _keep_tailored(home)
        _end_paused(home, now)
        if items:
            _clear(home, kind, items, now)
        if kind == "all":       # a key is not kept in a backup
            try:
                key.unlink(missing_ok=True)
            except OSError as e:
                raise JobInTheBagError(f"everything but the Reed key is cleared. Delete {key} yourself ({e.strerror or e})") from e
        if not items:
            return "deleted the Reed key"
    return f"cleared {_SAID[kind]}" + ". The backup is on this computer until you delete it"


def restore(home: Path, ident: Any, now: datetime) -> str:
    """Put a backup back. What is there now goes into a new backup first."""
    home = Path(home)
    with _alone(home):
        _, back = _ready(home, now)
        if back and back == ident:
            return "your data is back"      # the move had stopped, and that put it right
        folder = _find(home, ident)
        about = _about(folder)
        assert about is not None
        if about["kind"] == "resume":
            _check_fits(home, about)
            _keep_tailored(home)
        items = _items(home, about["kind"])
        _end_paused(home, now)
        kept = _clear(home, about["kind"], items, now) if items else None
        try:
            missing = _put_back(home, folder, now)
        except BaseException as e:
            if kept is None:
                raise
            try:
                if _journal(home).is_file():
                    raise JobInTheBagError("not put right yet") from e
                _put_back(home, kept, now)
            except JobInTheBagError:
                raise JobInTheBagError(f"{getattr(e, 'reason', e)}. Nothing is lost: what you had before is in the newest backup. Close any program "
                                       "that uses your files, choose Refresh, then restore that backup") from e
            raise
    if about["kind"] == "resume" and _track(home) != about["track"]:
        file = profile_path(home)
        text = tomledit.set_values(fileedit.read(file).decode("utf-8"), {("candidate", "name"): about["track"]["candidate"]})
        fileedit._write(file, tomledit.set_table(text, ("tracks", 0), {"label": about["track"]["label"]}).encode("utf-8"))
    return f"restored {_SAID[about['kind']]} from {about['when']}" + (". What you had before is in a new backup" if kept else "") + missing


def delete(home: Path, ident: Any) -> str:
    """Delete a backup for good. It is renamed first, so a backup that is in use stays whole."""
    home = Path(home)
    with _alone(home):
        if _journal(home).is_file() and _ready(home, db.utcnow())[0]:
            raise JobInTheBagError("an earlier clear or restore had stopped half way and has now been put right, so nothing was deleted. "
                                   "Look at the backups again first")
        folder = _find(home, ident)
        when = _about(folder)["when"]  # type: ignore[index]
        try:
            _rename(folder, folder.with_name(f"deleting-{folder.name}"))
        except OSError as e:
            raise JobInTheBagError(f"could not delete the backup ({e.strerror or e}), so nothing was deleted. Close any program that uses it, then try again") from e
        try:
            _purge(home)
        except OSError as e:
            raise JobInTheBagError(f"part of the backup could not be deleted yet ({e.strerror or e}). Close any program that uses it, then choose Refresh") from e
    return f"deleted the backup from {when}"
