"""What every tab of the dashboard app that edits a file shares: one safe write, one step of undo, and the
checks on what was typed.

A save is worked out and checked in memory first, so a refusal leaves the file as it was. Before the file is
replaced, its old text goes to <home>/backups/<name>-<hash of the new text>, with the ending of the file. Undo is there while the file
still has that hash, so it can never undo a later change, and a crash at any point leaves a whole file."""
from __future__ import annotations

import contextlib
import glob
import hashlib
import json
import os
import tempfile
import unicodedata
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, workflow
from jobinthebag.config import Profile, db_path
from jobinthebag.errors import JobInTheBagError

MAX_ITEMS, MAX_ITEM_LENGTH = 200, 100


def words(label: str, value: Any) -> list[str]:
    """A list of short texts, trimmed, without blanks or repeats."""
    out: dict[str, str] = {}
    for item in value if isinstance(value, list) else [None]:
        if not isinstance(item, str):
            raise JobInTheBagError(f"{label} must be a list of words")
        if any(unicodedata.category(c).startswith("C") for c in item):
            raise JobInTheBagError(f"{label} has an entry with a line break or a hidden character")
        item = item.strip()
        if len(item) > MAX_ITEM_LENGTH:
            raise JobInTheBagError(f"{label} has an entry longer than {MAX_ITEM_LENGTH} characters")
        if item:
            out.setdefault(item.casefold(), item)
    if len(out) > MAX_ITEMS:
        raise JobInTheBagError(f"{label} can hold at most {MAX_ITEMS} entries")
    return list(out.values())


def check_no_open_step(home: Path, profile: Profile, now: datetime, kinds: tuple[str, ...] | None = None) -> None:
    """Refuse while a scout run has a step open that rests on the user's files: one of `kinds`, or without
    them any step that recorded what its files looked like. The engine would reject that step's result."""
    if not db_path(home).is_file():
        return
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is None or workflow._is_stale(run, profile, now):
            return
        rows = conn.execute("SELECT kind, payload FROM actions WHERE run_id = ? AND submitted_at IS NULL",
                            (run["id"],)).fetchall()
    finally:
        conn.close()
    if any(r["kind"] in kinds if kinds else json.loads(r["payload"]).get("_hashes") for r in rows):
        raise JobInTheBagError("a scout run is scoring or tailoring now; try again when it has finished")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as e:
        raise JobInTheBagError(f"cannot read {path}: {e.strerror or e}") from e


def _backup(home: Path, path: Path, after: str, by: str = "") -> Path:
    """Where the text that was replaced by the text with hash `after` is kept. `by` keeps the backups of a save that
    changes more than this file apart, so that undoing this file alone cannot undo half of it."""
    return home / "backups" / f"{by}{path.stem}-{after[:16]}{path.suffix}"


def _backups(home: Path, path: Path, by: str) -> list[Path]:
    return list((home / "backups").glob(f"{by}{glob.escape(path.stem)}-*{path.suffix}"))


def _drop_backups(home: Path, path: Path, keep: Path | None, by: str = "") -> None:
    """Best effort: an old backup that stays behind is harmless, since it only fits its own hash."""
    for old in _backups(home, path, by):
        if old != keep:
            with contextlib.suppress(OSError):
                old.unlink()


def _write(path: Path, data: bytes) -> None:
    """Replace a file in one step, so it is never half written."""
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException as e:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        if isinstance(e, OSError):
            raise JobInTheBagError(f"cannot write {path}: {e.strerror or e}") from e
        raise


def _changed(path: Path) -> JobInTheBagError:
    return JobInTheBagError(f"your {path.name} changed after this page loaded. Refresh, then make your changes again")


def read_at(path: Path, base: Any) -> bytes:
    """The file, if it is still the one the page was made from."""
    raw = read(path)
    if base != digest(raw):
        raise _changed(path)
    return raw


def _write_all(files: list[tuple[Path, bytes, bytes]], then: Callable[[], None] | None = None) -> None:
    """Write (path, old, new) for each file, then call `then`. If any of it fails, the files get their old text back."""
    done: list[tuple[Path, bytes]] = []
    try:
        for path, old, new in files:
            _write(path, new)
            done.append((path, old))
        if then:
            then()
    except BaseException:
        for path, old in done:
            with contextlib.suppress(JobInTheBagError):
                _write(path, old)
        raise


def replace_all(home: Path, files: list[tuple[Path, bytes, str]], by: str = "") -> None:
    """Write each `text` over the file that held `raw`, all or none, and keep each `raw` for one undo."""
    new = [(path, raw, text.encode("utf-8")) for path, raw, text in files]
    backups = {path: _backup(home, path, digest(data), by) for path, _, data in new}
    for path, raw, _ in new:
        _write(backups[path], raw)
    for path, raw, _ in new:
        if read(path) != raw:
            raise _changed(path)
    _write_all(new)
    for path, backup in backups.items():
        _drop_backups(home, path, backup, by)


def replace(home: Path, path: Path, raw: bytes, text: str) -> None:
    replace_all(home, [(path, raw, text)])


def can_undo(home: Path, path: Path, base: str, by: str = "") -> bool:
    return _backup(home, path, base, by).is_file()


def last_text(home: Path, path: Path, base: str, by: str = "") -> Path:
    """Where the text before the last save is, if the file with hash `base` came from a save."""
    return _backup(home, path, base, by)


def check_undo(home: Path, path: Path, by: str = "") -> Path:
    """The backup an undo would put back."""
    backup = _backup(home, path, digest(read(path)), by)
    if not backup.is_file():
        if _backups(home, path, by):
            raise JobInTheBagError(f"your {path.name} changed after that save, so undo would lose the later change")
        raise JobInTheBagError("there is nothing to undo")
    return backup


def group_undo(home: Path, files: list[Path], by: str) -> list[tuple[Path, Path]]:
    """What takes back the last save of a page that may change any of `files`: each (path, backup) of that save. Empty when
    there was none. Raises when one of its files changed since."""
    kept = [p for p in files if _backups(home, p, by)]
    return [(p, check_undo(home, p, by)) for p in kept]


def forget_others(home: Path, files: list[Path], saved: list[Path], by: str) -> None:
    """After a save of `saved`: the page's undo is for that save only, so what an older one kept of the other files goes."""
    for path in files:
        if path not in saved:
            _drop_backups(home, path, None, by)


def put_all_back(files: list[tuple[Path, Path]], then: Callable[[], None] | None = None) -> None:
    """Put back each (path, backup) and call `then`, all or nothing."""
    _write_all([(path, read(path), read(backup)) for path, backup in files], then)
    for _, backup in files:
        with contextlib.suppress(OSError):
            backup.unlink()


def put_back(path: Path, backup: Path) -> None:
    put_all_back([(path, backup)])
