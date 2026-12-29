"""Read, save and undo the search preferences in profile.toml, for the dashboard app."""
from __future__ import annotations

import math
import sqlite3
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, tomledit, workflow
from jobinthebag.config import Profile, db_path, load_profile, parse_profile, profile_path
from jobinthebag.errors import JobInTheBagError, ProfileError

# What the app may change: name -> (section, key, the label people see).
FIELDS: dict[str, tuple[str, str, str]] = {
    "locations": ("search", "locations", "Locations"),
    "remote_ok": ("search", "remote_ok", "Remote is fine"),
    "contracts_ok": ("search", "contracts_ok", "Contract roles are fine"),
    "remote_countries": ("search", "remote_countries", "Countries for remote jobs"),
    "salary_floor": ("search", "salary_floor", "Minimum salary"),
    "currency": ("search", "currency", "Currency"),
    "include_titles": ("search", "include_titles", "Titles that rank first"),
    "stack_words": ("search", "stack_words", "Stack words"),
    "exclude_titles": ("search", "exclude_titles", "Never show"),
    "exclude_languages": ("search", "exclude_languages", "Languages you do not want"),
    "blocked_companies": ("search", "blocked_companies", "Blocked companies"),
    "max_age_hours": ("search", "max_age_hours", "Oldest job, in hours"),
    "shortlist": ("thresholds", "shortlist", "Shortlist at"),
    "tailor": ("thresholds", "tailor", "Write a resume at"),
    "auto_score": ("export", "auto_score", "Export at"),
    "auto_export": ("export", "auto_export", "Export strong matches automatically"),
    "fetch_per_run": ("limits", "fetch_per_run", "Job descriptions per run"),
    "tailor_per_run": ("limits", "tailor_per_run", "Resumes per run"),
    "color": ("render", "color", "Colour"),
    "font": ("render", "font", "Font"),
    "spacing": ("render", "spacing", "Spacing"),
    "read_pages": ("jd", "chain", "Read job pages in Claude's browser"),     # a switch for one name in the list
}
MAX_NUMBER = 1_000_000_000
_PAGES = "browser"
_SCORES = 30         # how many of the last scored jobs the page counts


def _value(profile: Profile, name: str) -> Any:
    if name == "read_pages":
        return _PAGES in profile.jd.chain
    section, key, _ = FIELDS[name]
    value = getattr(getattr(profile, section), key)
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _clean(name: str, value: Any) -> Any:
    label = FIELDS[name][2]
    if name == "read_pages" and not isinstance(value, bool):
        raise JobInTheBagError(f"{label} must be on or off")
    if isinstance(value, list):
        return fileedit.words(label, value)
    if name == "currency":
        code = value.strip().upper() if isinstance(value, str) else ""
        if not (len(code) == 3 and code.isascii() and code.isalpha()):
            raise JobInTheBagError("Currency must be a three-letter code, such as GBP")
        return code
    if isinstance(value, (int, float)) and value > MAX_NUMBER and value != math.inf:
        raise JobInTheBagError(f"{label} is too large")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise JobInTheBagError(f"{label} must be a number")
        return int(value) if value.is_integer() else value
    return value


def _written(profile: Profile, name: str, value: Any) -> Any:
    """What goes in the file."""
    if name != "read_pages":
        return value
    return [n for n in profile.jd.chain if n != _PAGES] + ([_PAGES] if value else [])


def plain(error: ProfileError) -> str:
    """The profile's own complaint, with the names people see on the page."""
    message = str(error).removeprefix("invalid profile: ")
    for section, key, label in FIELDS.values():
        message = message.replace(f"{section}.{key} ", f"{label} ")
    return message


def current(home: Path) -> dict[str, Any]:
    """The preferences as they are now, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    base = workflow._sha(profile_path(home))   # before reading, so a change in between is caught at the save
    profile = load_profile(home)
    return {"base": base, "values": {name: _value(profile, name) for name in FIELDS},
            "can_undo": fileedit.can_undo(home, profile_path(home), base), "scores": _scores(home)}


def _scores(home: Path) -> list[int]:
    """The fit scores of the jobs found last, newest first. Only reads, and a missing or busy database is no reason to fail."""
    try:
        conn = sqlite3.connect(f"{db_path(home).resolve().as_uri()}?mode=ro", uri=True)
        try:
            return [int(round(r[0])) for r in conn.execute("SELECT score FROM jobs WHERE score IS NOT NULL ORDER BY found_at DESC, key LIMIT ?", (_SCORES,))]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Write the changed preferences. Raises JobInTheBagError, leaving the file as it was, on any problem."""
    home = Path(home)
    if not isinstance(changes, dict) or not changes:
        raise JobInTheBagError("there is nothing to save")
    unknown = [str(k) for k in changes if k not in FIELDS]
    if unknown:
        raise JobInTheBagError(f"these preferences cannot be changed here: {', '.join(unknown)}")
    profile = load_profile(home)
    fileedit.check_no_open_step(home, profile, now)
    path = profile_path(home)
    raw = fileedit.read_at(path, base)
    clean = {name: _clean(name, value) for name, value in changes.items()}
    clean = {name: value for name, value in clean.items()
             if value != _value(profile, name) or isinstance(value, bool) != isinstance(_value(profile, name), bool)}
    if not clean:
        return "no changes to save"
    text = tomledit.set_values(raw.decode("utf-8"), {FIELDS[n][:2]: _written(profile, n, v) for n, v in clean.items()})
    try:
        parse_profile(tomllib.loads(text))
    except ProfileError as e:
        raise JobInTheBagError(plain(e)) from e
    fileedit.replace(home, path, raw, text)
    return "saved: " + ", ".join(FIELDS[n][2] for n in clean)


def undo(home: Path, now: datetime) -> str:
    """Put back the profile as it was before the last save."""
    home = Path(home)
    backup = fileedit.check_undo(home, profile_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now)
    fileedit.put_back(profile_path(home), backup)
    return "undone: your preferences are as they were before the last save"
