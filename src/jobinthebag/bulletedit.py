"""Add, change, delete and undo one bullet of bullets.toml, for the dashboard app.

A bullet gets the same checks as one from the gap interview. When a bullet is edited, its text is checked in full
if it changed. What did not change is not a reason to refuse: an old problem there comes back as a warning."""
from __future__ import annotations

import json
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, fileedit, gapwrite, tomledit, workflow
from jobinthebag.config import bullets_path, db_path, facts_path, job_work_dir, load_profile
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.models import NEEDS_REVIEW, READY
from jobinthebag.resume import model
from jobinthebag.resume.tracer import source_text_problems

MAX_TEXT = 1000
EDITABLE = ("text", "tags", "skills", "tracks")   # not the role: plans hold bullets by role
_OWN_COMMENTS = ("# added in the dashboard app on ", gapwrite.OWN_COMMENT)


def _used_by(home: Path) -> dict[str, list[str]]:
    """Bullet id -> the companies whose waiting resume uses it: without the bullet, it cannot be exported."""
    if not db_path(home).is_file():
        return {}
    conn = db.connect(db_path(home))
    try:
        jobs = conn.execute("SELECT key, company FROM jobs WHERE status IN (?, ?) ORDER BY company, key",
                            (READY, NEEDS_REVIEW)).fetchall()
    finally:
        conn.close()
    out: dict[str, list[str]] = {}
    for job in jobs:
        try:
            plan = json.loads((job_work_dir(home, job["key"]) / "plan.json").read_text(encoding="utf-8-sig"))
            ids = {e["id"] for entries in plan["roles"].values() for e in entries}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue   # a plan that cannot be read cannot be exported either
        for bullet_id in ids:
            companies = out.setdefault(bullet_id, [])
            if job["company"] not in companies:
                companies.append(job["company"])
    return out


def current(home: Path) -> dict[str, Any]:
    """The bullets and what a new one may use, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    path = bullets_path(home)
    base = workflow._sha(path)   # before reading, so a change in between is caught at the save
    bank, facts, tracks, used = model.load_bullets(path), model.load_facts(facts_path(home)), gapwrite.track_roles(home), _used_by(home)
    names = dict.fromkeys([r for roles in tracks.values() for r in roles] + [b.role for b in bank])
    roles = []
    for role in names:
        on = [t for t, has in tracks.items() if role in has]
        skills = [s.name for s in facts.skills.values()
                  if s.allowed_in(role) and s.depth_in(role) == "strong" and not s.placement] if on else []
        roles.append({"name": role, "tracks": on, "skills": sorted(skills, key=str.casefold)})
    bullets = [{"id": b.id, "role": b.role, "text": b.text, "skills": b.skills, "tags": b.tags, "tracks": b.tracks,
                "used_by": used.get(b.id, [])} for b in bank]
    return {"base": base, "roles": roles, "bullets": bullets, "can_undo": fileedit.can_undo(home, path, base),
            "last_save": _last_save(fileedit.last_text(home, path, base), bank, used)}


def _last_save(before: Path, bank: list[model.Bullet], used: dict[str, list[str]]) -> str:
    """What an undo would do, for the question it asks first."""
    try:
        old = {b.id: b for b in model.load_bullets(before)}
    except ResumeError:
        return ""
    new = {b.id: b for b in bank}
    for b in bank:
        if b.id not in old:
            waiting = f" (The resume waiting for {', '.join(used[b.id])} uses it.)" if b.id in used else ""
            return f"This takes away the bullet you added to {b.role}: {b.text}{waiting}"
        if b != old[b.id]:
            return f"This puts back the bullet of {b.role} you changed. It now says: {b.text}"
    return next((f"This brings back the bullet you deleted from {b.role}: {b.text}" for i, b in old.items() if i not in new), "")


def _clean(value: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise JobInTheBagError(f"a bullet needs exactly these: {', '.join(keys)}")
    return value


def _clean_text(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        raise JobInTheBagError("a bullet needs its text")
    text = " ".join(text.split())   # pasted text may be wrapped over lines
    if len(text) > MAX_TEXT:
        raise JobInTheBagError(f"a bullet can have at most {MAX_TEXT} characters")
    if any("\ud800" <= c <= "\udfff" for c in text):
        raise JobInTheBagError("the text has a broken character; type it again")
    return text


def _clean_one(key: str, value: Any) -> Any:
    return _clean_text(value) if key == "text" else fileedit.words(key.capitalize(), value)


def _list_problems(home: Path, b: dict[str, Any], facts: model.Facts, others: list[model.Bullet]) -> list[str]:
    return (gapwrite.bullet_shape_problems(b, gapwrite.track_roles(home))
            + gapwrite.bullet_list_problems([b], facts, others))


def _refuse(problems: list[str]) -> None:
    if problems:
        raise JobInTheBagError("; ".join(dict.fromkeys(problems)))


def _add(home: Path, text: str, bank: list[model.Bullet], value: Any, now: datetime) -> tuple[str, str]:
    new = _clean(value, ("role", *EDITABLE))
    new = {"role": new["role"], **{k: _clean_one(k, new[k]) for k in EDITABLE}}
    if not isinstance(new["role"], str):
        raise JobInTheBagError("a bullet needs its role")
    facts = model.load_facts(facts_path(home))
    _refuse(_list_problems(home, new, facts, bank)
            + source_text_problems(new["text"], facts, new["role"], " ".join(b.text for b in bank)))
    entry = {"id": gapwrite.new_bullet_id("app", now, {b.id for b in bank}), **new}
    return (tomledit.add_table(text, ("bullet",), entry, f"{_OWN_COMMENTS[0]}{now:%Y-%m-%d}", many=True),
            f"added a bullet to {new['role']}")


def _index(bank: list[model.Bullet], bullet_id: Any) -> int:
    for i, b in enumerate(bank):
        if b.id == bullet_id:
            return i
    raise JobInTheBagError("that bullet is not in your bullet bank")


def _edit(home: Path, text: str, bank: list[model.Bullet], value: Any) -> tuple[str, str]:
    sent = _clean(value, ("id", *EDITABLE))
    i = _index(bank, sent["id"])
    old = {k: getattr(bank[i], k) for k in EDITABLE}
    changes = {k: _clean_one(k, sent[k]) for k in EDITABLE if sent[k] != old[k]}
    if changes.get("text") == " ".join(old["text"].split()):
        del changes["text"]
    changes = {k: v for k, v in changes.items() if v != old[k]}
    if not changes:
        return text, "no changes to save"
    new, role, others = {**old, **changes}, bank[i].role, bank[:i] + bank[i + 1:]
    facts = model.load_facts(facts_path(home))
    before = _list_problems(home, {"role": role, **old}, facts, others)
    after = _list_problems(home, {"role": role, **new}, facts, others)
    wording = source_text_problems(new["text"], facts, role, " ".join(b.text for b in bank))
    _refuse([p for p in after if p not in before] + (wording if "text" in changes else []))
    if not new["tracks"]:   # tracks are optional in the file
        after = [p for p in after if p != gapwrite.NO_TRACK]
    message = f"changed a bullet of {role}"
    if after or wording:
        message += "\nwarning: it still has a problem it had before: " + "; ".join(dict.fromkeys(after + wording))
    return tomledit.set_table(text, ("bullet", i), changes), message


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Make one change: {"add": {...}}, {"edit": {"id", ...}} or {"delete": "<id>"}. Raises JobInTheBagError,
    leaving the file as it was, on any problem."""
    home = Path(home)
    if not isinstance(changes, dict) or len(changes) != 1 or not set(changes) <= {"add", "edit", "delete"}:
        raise JobInTheBagError("send one bullet to add, edit or delete")
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    path = bullets_path(home)
    raw = fileedit.read_at(path, base)
    text, bank = raw.decode("utf-8"), model.load_bullets(path)
    if "add" in changes:
        text, message = _add(home, text, bank, changes["add"], now)
    elif "edit" in changes:
        text, message = _edit(home, text, bank, changes["edit"])
    else:
        i = _index(bank, changes["delete"])
        if len(bank) == 1:
            raise JobInTheBagError("your bullet bank needs at least one bullet, so add another before deleting this one")
        text = tomledit.remove_table(text, ("bullet", i), _OWN_COMMENTS)
        message = f"deleted a bullet from {bank[i].role}"
    data = text.encode("utf-8")
    if data == raw:
        return message
    model.bullets_from(tomllib.loads(text), path)   # as every other command will read it
    fileedit.replace(home, path, raw, text)
    return message


def undo(home: Path, now: datetime) -> str:
    """Put back bullets.toml as it was before the last save. Refused when that brings back a bullet with a skill the
    facts no longer confirm."""
    home = Path(home)
    backup = fileedit.check_undo(home, bullets_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    bank, facts = model.load_bullets(bullets_path(home)), model.load_facts(facts_path(home))
    back = [b for b in model.load_bullets(backup) if b not in bank]
    _refuse(gapwrite.bullet_list_problems([vars(b) for b in back], facts, []))
    approved = " ".join(b.text for b in bank)
    wording = [p for b in back for p in source_text_problems(b.text, facts, b.role, approved)]
    fileedit.put_back(bullets_path(home), backup)
    return ("undone: your bullets are as they were before the last save"
            + (f"\nwarning: a bullet that came back has a problem: {'; '.join(dict.fromkeys(wording))}" if wording else ""))
