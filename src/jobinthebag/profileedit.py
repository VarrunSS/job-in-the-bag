"""Read, save and undo the search preferences in profile.toml, for the dashboard app."""
from __future__ import annotations

import base64
import binascii
import json
import math
import sqlite3
import tomllib
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, sourceedit, tomledit, workflow
from jobinthebag.config import (
    Profile,
    bullets_path,
    db_path,
    load_profile,
    parse_profile,
    profile_path,
    track_docx_path,
    track_json_path,
)
from jobinthebag.errors import JobInTheBagError, ProfileError
from jobinthebag.resume import base as rbase
from jobinthebag.resume import docx_convert, docx_template, fit, lookfile, model
from jobinthebag.resume.look import Look, Own, of_file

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
    "look": ("render", "look", "Resume look"),              # "builtin", "file" or "word", see _look
    "own": ("look", "file", "Look of the Word file"),       # all of [look], as JSON text; "" without one
    "email_on": ("sources", "email_alerts", "Job alert emails"),        # these five are read and written by sourceedit
    "reed_on": ("sources", "reed", "Reed"),
    "reed_searches": ("sources", "reed", "Searches"),
    "reed_agencies": ("sources", "reed", "Include jobs from agencies"),
    "boards": ("sources", "boards", "Company job boards"),              # as text: "lever:testco,workable:sampleworks"
    "read_pages": ("jd", "chain", "Read job pages in Claude's browser"),     # a switch for one name in the list
}
MAX_NUMBER = 1_000_000_000
_PAGES = "browser"
_SCORES = 30         # how many of the last scored jobs the page counts


def _imported(home: Path, profile: Profile) -> bool:
    """Is there a Word layout from `template import` that resumes can use?"""
    for t in profile.tracks:
        docx = track_docx_path(home, t)
        try:
            if docx_template.map_path(docx).is_file() and not rbase.out_of_step(model.load_track(track_json_path(home, t)), docx_template.import_id(docx)):
                return True
        except JobInTheBagError:
            continue
    return False


def _look(home: Path, profile: Profile) -> str:
    """Which look new resumes have: the imported Word layout, the look of a Word file, or the built-in one."""
    if profile.render.template == "auto" and _imported(home, profile):
        return "word"
    return "file" if profile.render.look == "file" and profile.render.own.file else "builtin"


def _own_text(own: Own) -> str:
    return json.dumps(asdict(own)) if own.file else ""


def _value(home: Path, profile: Profile, name: str) -> Any:
    if name in sourceedit.NAMES:
        return sourceedit.value(profile, name)
    if name == "look":
        return _look(home, profile)
    if name == "own":
        return _own_text(profile.render.own)
    if name == "read_pages":
        return _PAGES in profile.jd.chain
    section, key, _ = FIELDS[name]
    value = getattr(getattr(profile, section), key)
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _clean(name: str, value: Any) -> Any:
    label = FIELDS[name][2]
    if name in sourceedit.NAMES:
        return sourceedit.clean(name, value)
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


def _written(home: Path, profile: Profile, name: str, value: Any) -> dict[tuple[str, str], Any]:
    """What goes in the file, by section and key."""
    if name == "look":
        if value == "word" and _imported(home, profile):
            return {("render", "template"): "auto"}
        if value not in ("builtin", "file"):
            raise JobInTheBagError("Resume look must be the built-in one or one from a Word file")
        out = {("render", "look"): "file" if value == "file" else "choices"}
        return {**out, ("render", "template"): "builtin"} if _imported(home, profile) else out      # the latest choice wins
    if name == "own":
        if not value:
            return {("look", "file"): ""}
        try:
            own = json.loads(value)
        except (TypeError, ValueError) as e:
            raise JobInTheBagError("the look of the Word file could not be read") from e
        if not isinstance(own, dict) or set(own) != set(asdict(Own())) or not own["file"]:
            raise JobInTheBagError("the look of the Word file is not complete. Add the file again")
        return {("look", k): v for k, v in own.items()}
    if name == "read_pages":
        value = [n for n in profile.jd.chain if n != _PAGES] + ([_PAGES] if value else [])
    return {FIELDS[name][:2]: value}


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
    own = profile.render.own
    return {"base": base, "values": {name: _value(home, profile, name) for name in FIELDS},
            "can_undo": fileedit.can_undo(home, profile_path(home), base), "scores": _scores(home),
            "sources": sourceedit.info(home, profile),
            "look": {"word": _imported(home, profile), "file": _shown(home, profile, lookfile.Found(own)) if own.file else None,
                     "edits": bool(docx_convert.find_libreoffice() or docx_convert.find_word())}}


def _shown(home: Path, profile: Profile, found: lookfile.Found) -> dict[str, Any]:
    """The look of a Word file for the page: what to save, what to show, and what to say about it."""
    own, says = found.own, list(found.says)
    installed = docx_convert.installed_fonts()
    fonts = [f for f in (own.font, own.heading_font) if f]
    for font in docx_convert.missing_fonts(fonts, set(), installed) if installed else ():
        says.append(f"{font} is not installed on this computer, so the PDF will have another font.")
    if _too_long(home, profile, of_file(own)):
        says.append("With your longest bullets, a resume in this look may run past 2 pages.")
    return {"own": _own_text(own), "file": own.file, "rows": lookfile.describe(own), "css": of_file(own).css(), "beside": own.dates == "right", "says": says}


def _too_long(home: Path, profile: Profile, look: Look) -> bool:
    """Whether a resume could pass 2 pages in this look, and not in the built-in one."""
    try:
        bank, most, paper = model.load_bullets(bullets_path(home)), model.load_most(bullets_path(home)), profile.export.paper
        for t in profile.tracks:
            track = rbase.fill(model.load_track(track_json_path(home, t)), bank)
            pages = [fit.longest_pages(track, bank, t.name, most.get(t.name, {}), paper, x) for x in (look, Look())]
            if pages[0] > fit.PAGES >= pages[1]:
                return True
    except JobInTheBagError:        # no resume yet
        pass
    return False


def read_look(home: Path, value: Any) -> dict[str, Any]:
    """The look of a Word file: {"docx": "<base64>", "name": "..."}. Nothing is saved, and the file is not kept."""
    home = Path(home)
    try:
        data, name = base64.b64decode(value["docx"], validate=True), str(value["name"])
    except (TypeError, KeyError, ValueError, binascii.Error) as e:
        raise JobInTheBagError("the app could not send that file") from e
    return _shown(home, load_profile(home), lookfile.read(data, name))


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
             if value != _value(home, profile, name) or isinstance(value, bool) != isinstance(_value(home, profile, name), bool)}
    if not clean:
        return "no changes to save"
    text = tomledit.set_values(raw.decode("utf-8"), {k: v for n, value in clean.items() if n not in sourceedit.NAMES
                                                           for k, v in _written(home, profile, n, value).items()})
    if sources := {n: clean[n] for n in sourceedit.NAMES if n in clean}:
        text = sourceedit.write(home, text, profile, tomllib.loads(text), sources)
    try:
        new = parse_profile(tomllib.loads(text))
    except ProfileError as e:
        raise JobInTheBagError(plain(e)) from e
    if new.render.look == "file" and not new.render.own.file:
        raise JobInTheBagError("add a Word file first, or choose the built-in look")
    fileedit.replace(home, path, raw, text)
    return "saved: " + ", ".join(FIELDS[n][2] for n in clean)


def undo(home: Path, now: datetime) -> str:
    """Put back the profile as it was before the last save."""
    home = Path(home)
    backup = fileedit.check_undo(home, profile_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now)
    fileedit.put_back(profile_path(home), backup)
    return "undone: your preferences are as they were before the last save"
