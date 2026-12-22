"""Add, change, delete and undo one bullet of bullets.toml, for the dashboard app.

A bullet gets the same checks as one from the gap interview. A change to a bullet is refused only for problems
it did not already have, so a small fix never needs a rewrite; the old ones come back as a warning."""
from __future__ import annotations

import json
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import db, fileedit, gapwrite, tomledit, workflow
from jobinthebag.config import bullets_path, db_path, facts_path, job_work_dir, load_profile, track_json_path
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.models import NEEDS_REVIEW, READY
from jobinthebag.resume import model

MAX_TEXT = 1000
EDITABLE = ("text", "tags", "skills", "tracks")   # not the role: plans hold bullets by role
_OWN_COMMENTS = ("# added in the dashboard app on ", "# added by the gap interview on ")


def _track_roles(home: Path) -> dict[str, list[str]]:
    """Each track's roles in resume order. A track that has no usable JSON file has none."""
    out: dict[str, list[str]] = {}
    for t in load_profile(home).tracks:
        try:
            out[t.name] = model.work_names(model.load_track(track_json_path(home, t)))
        except ResumeError:
            out[t.name] = []
    return out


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
    bank, facts, tracks, used = model.load_bullets(path), model.load_facts(facts_path(home)), _track_roles(home), _used_by(home)
    names = dict.fromkeys([r for roles in tracks.values() for r in roles] + [b.role for b in bank])
    roles = []
    for role in names:
        on = [t for t, has in tracks.items() if role in has]
        skills = [s.name for s in facts.skills.values()
                  if s.allowed_in(role) and s.depth_in(role) == "strong" and not s.placement] if on else []
        roles.append({"name": role, "tracks": on, "skills": sorted(skills, key=str.casefold)})
    bullets = [{"id": b.id, "role": b.role, "text": b.text, "skills": b.skills, "tags": b.tags, "tracks": b.tracks,
                "used_by": used.get(b.id, [])} for b in bank]
    return {"base": base, "roles": roles, "bullets": bullets, "can_undo": fileedit.can_undo(home, path, base)}


def _clean(value: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise JobInTheBagError(f"a bullet needs exactly these: {', '.join(keys)}")
    text = value["text"]
    if not isinstance(text, str) or not text.strip():
        raise JobInTheBagError("a bullet needs its text")
    text = " ".join(text.split())   # pasted text may be wrapped over lines
    if len(text) > MAX_TEXT:
        raise JobInTheBagError(f"a bullet can have at most {MAX_TEXT} characters")
    if any("\ud800" <= c <= "\udfff" for c in text):
        raise JobInTheBagError("the text has a broken character; type it again")
    out = {**value, "text": text}
    for key in ("tags", "skills", "tracks"):
        out[key] = fileedit.words(key.capitalize(), value[key])
    return out


def _problems(home: Path, b: dict[str, Any], others: list[model.Bullet], approved: str) -> list[str]:
    return (gapwrite.bullet_shape_problems(b, {t: set(r) for t, r in _track_roles(home).items()})
            + gapwrite.bullet_problems([b], model.load_facts(facts_path(home)), others, approved))


def _refuse(problems: list[str]) -> None:
    if problems:
        raise JobInTheBagError("; ".join(dict.fromkeys(problems)))


def _add(home: Path, text: str, bank: list[model.Bullet], value: Any, now: datetime) -> tuple[str, str]:
    new = _clean(value, ("role", *EDITABLE))
    if not isinstance(new["role"], str):
        raise JobInTheBagError("a bullet needs its role")
    _refuse(_problems(home, new, bank, " ".join(b.text for b in bank)))
    taken = {b.id for b in bank}
    first = bullet_id = f"app-{now:%Y%m%d-%H%M%S}"   # never used again, so an old plan cannot pick up another bullet
    n = 1
    while bullet_id in taken:
        n += 1
        bullet_id = f"{first}-{n}"
    entry = {"id": bullet_id, **{k: new[k] for k in ("role", *EDITABLE)}}
    return (tomledit.add_item(text, "bullet", entry, f"{_OWN_COMMENTS[0]}{now:%Y-%m-%d}"),
            f"added a bullet to {new['role']}")


def _index(bank: list[model.Bullet], bullet_id: Any) -> int:
    for i, b in enumerate(bank):
        if b.id == bullet_id:
            return i
    raise JobInTheBagError("that bullet is not in your bullet bank")


def _edit(home: Path, text: str, bank: list[model.Bullet], value: Any) -> tuple[str, str]:
    new = _clean(value, ("id", *EDITABLE))
    i = _index(bank, new.pop("id"))
    old = {k: getattr(bank[i], k) for k in EDITABLE}
    if new["text"] == " ".join(old["text"].split()):
        new["text"] = old["text"]
    changes = {k: v for k, v in new.items() if v != old[k]}
    if not changes:
        return text, "no changes to save"
    role, others, approved = bank[i].role, bank[:i] + bank[i + 1:], " ".join(b.text for b in bank)
    before = _problems(home, {"role": role, **old}, others, approved)
    after = _problems(home, {"role": role, **new}, others, approved)
    _refuse([p for p in after if p not in before])
    message = f"changed a bullet of {role}"
    if after:
        message += "\nwarning: it still has a problem it had before: " + "; ".join(dict.fromkeys(after))
    return tomledit.set_item(text, "bullet", i, changes), message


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
        text = tomledit.remove_item(text, "bullet", i, _OWN_COMMENTS)
        message = f"deleted a bullet from {bank[i].role}"
    data = text.encode("utf-8")
    if data == raw:
        return message
    model.bullets_from(tomllib.loads(text), path)   # as every other command will read it
    fileedit.replace(home, path, raw, text)
    return message


def undo(home: Path, now: datetime) -> str:
    """Put back bullets.toml as it was before the last save."""
    home = Path(home)
    backup = fileedit.check_undo(home, bullets_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    fileedit.put_back(bullets_path(home), backup)
    return "undone: your bullets are as they were before the last save"
