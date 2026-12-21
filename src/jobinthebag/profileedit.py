"""Read, save and undo the search preferences in profile.toml, for the dashboard app.

A save is worked out and checked in memory first, so a refusal leaves the file as it was. The file before
the last save is kept in <home>/backups, and undo puts it back unless the file has changed again since."""
from __future__ import annotations

import json
import math
import os
import tempfile
import tomllib
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, tomledit, workflow
from jobinthebag.config import Profile, db_path, load_profile, parse_profile, profile_path
from jobinthebag.errors import JobInTheBagError, ProfileError

# What the app may change: name -> (section, key, the label people see).
FIELDS: dict[str, tuple[str, str, str]] = {
    "locations": ("search", "locations", "Locations"),
    "remote_ok": ("search", "remote_ok", "Remote is fine"),
    "remote_countries": ("search", "remote_countries", "Countries for remote jobs"),
    "contracts_ok": ("search", "contracts_ok", "Contracts are fine"),
    "salary_floor": ("search", "salary_floor", "Minimum salary"),
    "currency": ("search", "currency", "Currency"),
    "include_titles": ("search", "include_titles", "Titles that rank first"),
    "stack_words": ("search", "stack_words", "Stack words"),
    "exclude_titles": ("search", "exclude_titles", "Never show"),
    "exclude_languages": ("search", "exclude_languages", "Languages you do not want"),
    "blocked_companies": ("search", "blocked_companies", "Blocked companies"),
    "max_age_hours": ("search", "max_age_hours", "Oldest job, in hours"),
    "shortlist": ("thresholds", "shortlist", "Shortlist at"),
    "tailor": ("thresholds", "tailor", "Tailor at"),
    "tailor_per_run": ("limits", "tailor_per_run", "Resumes tailored per run"),
}
MAX_ITEMS, MAX_ITEM_LENGTH = 200, 100


def _value(profile: Profile, name: str) -> Any:
    section, key, _ = FIELDS[name]
    value = getattr(getattr(profile, section), key)
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _clean(name: str, value: Any) -> Any:
    label = FIELDS[name][2]
    if isinstance(value, list):
        out: dict[str, str] = {}
        for item in value:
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
    if name == "currency":
        code = value.strip().upper() if isinstance(value, str) else ""
        if not (len(code) == 3 and code.isascii() and code.isalpha()):
            raise JobInTheBagError("Currency must be a three-letter code, such as GBP")
        return code
    if isinstance(value, float):
        if not math.isfinite(value):
            raise JobInTheBagError(f"{label} must be a number")
        return int(value) if value.is_integer() else value
    return value


def _check_no_open_step(home: Path, profile: Profile, now: datetime) -> None:
    """The engine rejects a step's result when the profile changed while it was open, so wait for it."""
    if not db_path(home).is_file():
        return
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is None or workflow._is_stale(run, profile, now):
            return
        rows = conn.execute("SELECT payload FROM actions WHERE run_id = ? AND submitted_at IS NULL",
                            (run["id"],)).fetchall()
    finally:
        conn.close()
    if any(json.loads(r["payload"]).get("_hashes") for r in rows):
        raise JobInTheBagError("a scout run is scoring or tailoring now; try again when it has finished")


def _backup(home: Path) -> tuple[Path, Path]:
    folder = Path(home) / "backups"
    return folder / "profile.toml", folder / "profile.json"


def _write(path: Path, data: bytes) -> None:
    """Replace a file in one step, so it is never half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        if isinstance(e, OSError):
            raise JobInTheBagError(f"cannot write {path}: {e.strerror or e}") from e
        raise


def _can_undo(home: Path) -> bool:
    saved, note = _backup(home)
    try:
        after = json.loads(note.read_text(encoding="utf-8"))["after"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return saved.is_file() and after == workflow._sha(profile_path(home))


def current(home: Path) -> dict[str, Any]:
    """The preferences as they are now, and `base`: the file's hash, which a save sends back."""
    base = workflow._sha(profile_path(home))   # before reading, so a change in between is caught at the save
    profile = load_profile(home)
    return {"base": base, "values": {name: _value(profile, name) for name in FIELDS}, "can_undo": _can_undo(home)}


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Write the changed preferences. Raises JobInTheBagError, leaving the file as it was, on any problem."""
    home = Path(home)
    if not isinstance(changes, dict) or not changes:
        raise JobInTheBagError("there is nothing to save")
    unknown = [str(k) for k in changes if k not in FIELDS]
    if unknown:
        raise JobInTheBagError(f"these preferences cannot be changed here: {', '.join(unknown)}")
    profile = load_profile(home)
    _check_no_open_step(home, profile, now)
    path = profile_path(home)
    if base != workflow._sha(path):
        raise JobInTheBagError("your profile file changed after this page loaded. Refresh, then make your changes again")
    clean = {name: _clean(name, value) for name, value in changes.items()}
    clean = {name: value for name, value in clean.items()
             if value != _value(profile, name) or isinstance(value, bool) != isinstance(_value(profile, name), bool)}
    if not clean:
        return "no changes to save"
    raw = path.read_bytes()
    text = tomledit.set_values(raw.decode("utf-8"), {FIELDS[n][:2]: v for n, v in clean.items()})
    try:
        parse_profile(tomllib.loads(text))
    except ProfileError as e:
        message = str(e).removeprefix("invalid profile: ")
        for section, key, label in FIELDS.values():
            message = message.replace(f"{section}.{key} ", f"{label} ")
        raise JobInTheBagError(message) from e
    data = text.encode("utf-8")
    saved, note = _backup(home)
    note.unlink(missing_ok=True)   # until the new note is written there is nothing to undo
    _write(saved, raw)
    _write(path, data)
    _write(note, json.dumps({"after": workflow._sha(path)}).encode("utf-8"))
    return "saved: " + ", ".join(FIELDS[n][2] for n in clean)


def undo(home: Path, now: datetime) -> str:
    """Put back the profile as it was before the last save."""
    home = Path(home)
    saved, note = _backup(home)
    if not (saved.is_file() and note.is_file()):
        raise JobInTheBagError("there is nothing to undo")
    if not _can_undo(home):
        raise JobInTheBagError("your profile file changed after that save, so undo would lose the later change")
    _check_no_open_step(home, load_profile(home), now)
    _write(profile_path(home), saved.read_bytes())
    note.unlink(missing_ok=True)
    saved.unlink(missing_ok=True)
    return "undone: your preferences are as they were before the last save"
