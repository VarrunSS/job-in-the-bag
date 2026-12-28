"""Change facts.toml one step at a time, for the dashboard app: skills, allowed numbers, the never-claim list and
the words that are not skills.

The honesty checks rest on this file. So a change that would leave a bullet without its skill is refused, and a
change that makes the facts stricter is always allowed, with a warning about what it breaks."""
from __future__ import annotations

import tomllib
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, gapwrite, tomledit, workflow
from jobinthebag.config import bullets_path, facts_path, load_profile
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import model
from jobinthebag.resume.tracer import SkillMatcher, claim_hit, numbers_in
from jobinthebag.resume.validate import validate_profile_data

ANY_ROLE = "*"
_SKILL_KEYS = ("depth", "roles", "depth_by_role", "years", "aliases")
_OWN_COMMENTS = ("# added in the dashboard app on ", gapwrite.OWN_COMMENT)


def _roles(home: Path) -> list[str]:
    return list(dict.fromkeys(r for roles in gapwrite.track_roles(home).values() for r in roles))


def _bank(home: Path) -> list[model.Bullet] | None:
    """The approved bullets, or None when the file is there but cannot be read."""
    path = bullets_path(home)
    try:
        return model.load_bullets(path) if path.is_file() else []
    except ResumeError:
        return None


def _short(b: model.Bullet) -> str:
    text = " ".join(b.text.split())
    return f'{b.role} bullet "{text[:60].rstrip()}{"..." if len(text) > 60 else ""}"'


def _used(facts: model.Facts, bank: list[model.Bullet]) -> dict[str, list[model.Bullet]]:
    """Skill name -> the bullets that list it or name it in their text."""
    out: dict[str, list[model.Bullet]] = {name: [] for name in facts.skills}
    matcher = SkillMatcher(facts)
    for b in bank:
        names = {s.name for s in matcher.skills_in(b.text)}
        names |= {sk.name for s in b.skills if (sk := gapwrite.find_skill(facts, s))}
        for name in names:
            out[name].append(b)
    return out


def current(home: Path) -> dict[str, Any]:
    """The facts as they are now, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    path = facts_path(home)
    base = workflow._sha(path)   # before reading, so a change in between is caught at the save
    facts = model.load_facts(path)
    bank = _bank(home)
    used = _used(facts, bank or [])
    skills = [{"name": s.name, "depth": s.depth, "roles": s.roles, "depth_by_role": s.depth_by_role, "years": s.years,
               "aliases": s.aliases, "placement": s.placement, "used": [_short(b) for b in used[s.name]]}
              for s in sorted(facts.skills.values(), key=lambda s: s.name.casefold())]
    return {"base": base, "roles": _roles(home), "skills": skills, "bank_ok": bank is not None,
            "numbers": [{"scope": k, "items": v} for k, v in {ANY_ROLE: facts.numbers_allowed, **facts.numbers_by_role}.items()],
            "never": [{"name": n, "aliases": a} for n, a in dict(facts.never_claim_terms()).items()],
            "words": facts.not_skills, "can_undo": fileedit.can_undo(home, path, base),
            "last_save": _last_save(fileedit.last_text(home, path, base), facts)}


def _last_save(before: Path, new: model.Facts) -> str:
    """What an undo would do, for the question it asks first."""
    try:
        old = model.load_facts(before)
    except ResumeError:
        return ""
    for name in [*new.skills, *old.skills]:
        if name not in old.skills:
            return f"This takes away the skill {name}."
        if name not in new.skills:
            return f"This brings back the skill {name}."
        if old.skills[name] != new.skills[name]:
            return f"This puts back the skill {name} as it was."
    was, now = dict(old.never_claim_terms()), dict(new.never_claim_terms())
    for name in [*now, *was]:
        if name not in was:
            return f"This takes {name} off your never-claim list."
        if name not in now:
            return f"This puts {name} back on your never-claim list."
        if was[name] != now[name]:
            return f"This puts back the other spellings of {name} on your never-claim list."
    if (old.numbers_allowed, old.numbers_by_role) != (new.numbers_allowed, new.numbers_by_role):
        return "This puts back your allowed numbers."
    gone = [w for w in old.not_skills if w not in new.not_skills]
    if gone:
        return f"This puts {', '.join(gone)} back on your list of words that are not skills."
    return "This puts your facts back as they were before it."


# ---------------------------------------------------------------- checks

def _refuse(problems: list[str]) -> None:
    if problems:
        raise JobInTheBagError("; ".join(dict.fromkeys(problems)))


def _fields(value: Any, keys: Iterable[str], what: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise JobInTheBagError(f"{what} needs exactly these: {', '.join(keys)}")
    return value


def _name(value: Any, what: str) -> str:
    names = fileedit.words(f"The name of {what}", [value])
    if not names or not _readable(names[0]):
        raise JobInTheBagError(f"{what} needs a name")
    return names[0]


def _readable(name: str) -> bool:
    return any(c.isalnum() for c in name)


def _list(label: str, value: Any, known: list[str]) -> list[str]:
    """The checked list. An item that is already in `known` goes through as it is."""
    out: list[str] = []
    for item in value if isinstance(value, list) else fileedit.words(label, value):
        if isinstance(item, str) and item in known:
            out += [item] if item not in out else []
        else:
            out += [w for w in fileedit.words(label, [item]) if w.casefold() not in {x.strip().casefold() for x in out}]
    if len(out) > max(fileedit.MAX_ITEMS, len(known)):
        raise JobInTheBagError(f"{label} can hold at most {fileedit.MAX_ITEMS} entries")
    return out


def _names(label: str, value: Any, known: list[str]) -> list[str]:
    out = _list(label, value, known)
    _refuse([f"{n} has no letter or digit in it" for n in out if n not in known and not _readable(n)])
    return out


def _clashes(names: list[str], facts: model.Facts, own: str = "") -> list[str]:
    """Names that already belong to another skill."""
    out = []
    for n in names:
        other = gapwrite.find_skill(facts, n)
        if other is not None and other.name != own:
            out.append(f"{n} is already the skill {other.name}" if n != other.name else f"{n} is already a skill")
    return out


def _clean_skill(value: dict[str, Any], old: model.Skill | None, facts: model.Facts, roles_ok: list[str]) -> dict[str, Any]:
    """The checked fields. What an edit leaves as it was is not judged again."""
    depth, roles, by_role, years = (value[k] for k in ("depth", "roles", "depth_by_role", "years"))
    known = [*roles_ok, ANY_ROLE, *(old.roles if old else [])]
    roles = _list("Roles", roles, known)
    problems = []
    if depth not in model.DEPTHS:
        problems.append("the depth must be strong or working")
    if ANY_ROLE in roles and len(roles) > 1:
        problems.append("choose any role, or name the roles, not both")
    problems += [f"{r} is not a role in any resume track" for r in roles if r not in known]
    if not isinstance(by_role, dict) or not all(d in model.DEPTHS for d in by_role.values() if isinstance(d, str)) \
            or not all(isinstance(d, str) for d in by_role.values()):
        problems.append("the depth in a role must be strong or working")
    else:
        allowed = [*known, *(old.depth_by_role if old else [])] if ANY_ROLE in roles else roles
        problems += [f"{r} has a depth of its own, but it is not one of the skill's roles" for r in by_role if r not in allowed]
    if years is not None and (type(years) is not int or not 1 <= years <= 60):
        problems.append("the years must be a whole number from 1 to 60, or empty")
    had = old.aliases if old else []
    aliases = _names("Other names", value["aliases"], had)
    new = [a for a in aliases if a not in had]
    problems += _clashes(new, facts, old.name if old else "") + gapwrite.never_claim_clashes(new, facts)
    _refuse(problems)
    return {"depth": depth, "roles": roles, "depth_by_role": by_role, "years": years, "aliases": aliases}


def _skill(facts: model.Facts, name: Any) -> model.Skill:
    if not isinstance(name, str) or name not in facts.skills:
        raise JobInTheBagError(f"{name} is not a skill in your facts" if isinstance(name, str) else "name the skill")
    return facts.skills[name]


# ---------------------------------------------------------------- the changes: each returns (new text, message)

def _add_skill(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    name = _name(_fields(value, ("name", *_SKILL_KEYS), "a skill")["name"], "a skill")
    _refuse(_clashes([name], facts) + gapwrite.never_claim_clashes([name], facts))
    clean = _clean_skill(value, None, facts, _roles(home))
    entry = {k: v for k, v in clean.items() if v not in (None, {}) and (v or k != "aliases")}
    return (tomledit.add_table(text, ("skills", name), entry, f"{_OWN_COMMENTS[0]}{now:%Y-%m-%d}"), f"added the skill {name}")


def _edit_skill(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    old = _skill(facts, _fields(value, ("name", *_SKILL_KEYS), "a skill")["name"])
    clean = _clean_skill(value, old, facts, _roles(home))
    changes = {k: v if v != {} else None for k, v in clean.items() if v != getattr(old, k)}
    if changes.get("aliases") == []:
        changes["aliases"] = None
    return (tomledit.set_table(text, ("skills", old.name), changes) if changes else text), f"changed the skill {old.name}"


def _check_unused(home: Path, facts: model.Facts, name: str) -> None:
    """Refuse to take a skill away from under the bullets that use it."""
    bank = _bank(home)
    if bank is None:
        raise JobInTheBagError(f"bullets.toml cannot be read, so whether a bullet uses {name} is not known; fix it first")
    used = [_short(b) for b in _used(facts, bank)[name]]
    if used:
        more = f", and {len(used) - 3} more" if len(used) > 3 else ""
        raise JobInTheBagError(f"change these first, since they use {name}: {', '.join(used[:3])}{more}")


def _delete_skill(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    skill = _skill(facts, value)
    _check_unused(home, facts, skill.name)
    return tomledit.remove_table(text, ("skills", skill.name), _OWN_COMMENTS), f"deleted the skill {skill.name}"


def _numbers(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    scope, items = (_fields(value, ("scope", "items"), "a list of numbers")[k] for k in ("scope", "items"))
    table = tomllib.loads(text).get("numbers", {}).get("allowed", [])
    by_role = isinstance(table, dict)
    if not isinstance(scope, str) or scope not in (ANY_ROLE, *(table if by_role else ())):
        raise JobInTheBagError(f"facts.toml has no list of allowed numbers for {scope}; add it by hand")
    old = table.get(scope, []) if by_role else table
    new = _list("Allowed numbers", items, old)
    _refuse([f"{n} has no number in it" for n in new if n not in old and not numbers_in(n)])
    section, key = (("numbers", "allowed"), scope) if by_role else (("numbers",), "allowed")
    for i in reversed(range(len(old))):
        if old[i] not in new:
            text = tomledit.set_entry(text, section, key, i, None)
    for n in new:
        if n not in old:
            text = tomledit.set_entry(text, section, key, None, n)
    return text, "changed your allowed numbers"


def _never_index(text: str, name: Any) -> int:
    if isinstance(name, str) and name.strip():
        items = tomllib.loads(text).get("never_claim", {}).get("items", [])
        at = [i for i, x in enumerate(items) if name == (x["name"] if isinstance(x, dict) else x)]
        if len(at) > 1:
            raise JobInTheBagError(f"{name} is on your never-claim list twice; remove one in facts.toml by hand")
        if at:
            return at[0]
    raise JobInTheBagError(f"{name} is not on your never-claim list" if isinstance(name, str) else "name the entry")


def _never_entry(name: str, aliases: list[str]) -> Any:
    return {"name": name, "aliases": aliases} if aliases else name


def _add_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    name = _name(_fields(value, ("name", "aliases"), "a never-claim entry")["name"], "a never-claim entry")
    aliases = _names("Other spellings", value["aliases"], [])
    taken = [f"{n} is already on your never-claim list, as {item}" for n in [name, *aliases] for item, more in facts.never_claim_terms()
             if gapwrite.name_key(n) in {gapwrite.name_key(x) for x in [item, *more]}]
    skills = [f"{p}; delete it there first if it is not true" for p in _clashes([name, *aliases], facts)]
    _refuse(taken + skills)
    return (tomledit.set_entry(text, ("never_claim",), "items", None, _never_entry(name, aliases)),
            f"added {name} to your never-claim list")


def _edit_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    name = _fields(value, ("name", "aliases"), "a never-claim entry")["name"]
    i = _never_index(text, name)
    old = facts.never_claim_aliases.get(name, [])
    aliases = _names("Other spellings", value["aliases"], old)
    _refuse([f"{p}; delete it there first if it is not true" for p in _clashes([a for a in aliases if a not in old], facts)])
    if aliases != old:
        text = tomledit.set_entry(text, ("never_claim",), "items", i, _never_entry(name, aliases))
    return text, f"changed {name} on your never-claim list"


def _delete_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    return (tomledit.set_entry(text, ("never_claim",), "items", _never_index(text, value), None),
            f"deleted {value} from your never-claim list")


def _delete_word(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    items = tomllib.loads(text).get("not_skills", {}).get("items", [])
    if not isinstance(value, str) or value not in items:
        raise JobInTheBagError(f"{value} is not on your list of words that are not skills" if isinstance(value, str) else "name the word")
    return (tomledit.set_entry(text, ("not_skills",), "items", items.index(value), None),
            f"removed {value} from the words that are not skills")


_CHANGES = {"add_skill": _add_skill, "edit_skill": _edit_skill, "delete_skill": _delete_skill, "numbers": _numbers,
            "add_never": _add_never, "edit_never": _edit_never, "delete_never": _delete_never,
            "delete_word": _delete_word}


def _broken(home: Path, before: model.Facts, after: model.Facts) -> list[str]:
    """What no longer fits after the change and did before it, one reason for each bullet."""
    bank = _bank(home)
    out = [] if bank is not None else ["bullets.toml cannot be read, so your bullets were not checked"]
    bank = bank or []

    def found(facts: model.Facts) -> list[tuple[str, str]]:
        """(bullet id or "", problem), the plainest reason for a bullet first."""
        out = [("", f"resumes that name {s.name} will be stopped, since {item} is on your never-claim list")
               for s in facts.skills.values() for item, more in facts.never_claim_terms()
               if any(claim_hit(t, item, more) for t in s.terms)]
        out += [(b.id, f"{_short(b)}: {p}") for b in bank for p in gapwrite.bullet_list_problems([vars(b)], facts, [])]
        for level, m in validate_profile_data(home, facts):
            if level == "ok" or (m.startswith("track ") and not before.skills):   # nothing fitted a track before either
                continue
            b = next((b for b in bank if m.startswith((f"bullet {b.id} ", f"bullet {b.id}:"))), None)
            out.append((b.id, _short(b) + m.removeprefix(f"bullet {b.id}")) if b else ("", m))
        return out

    old, told = set(found(before)), set()
    for bullet, m in found(after):
        if (bullet, m) not in old and bullet not in told:
            out.append(m)
            told |= {bullet} - {""}
    now = _used(after, bank)
    for name, bullets in _used(before, bank).items():
        ids = {b.id for b in now.get(name, [])}
        out += [f"{_short(b)} no longer counts as using {name}, so it is not checked for it" for b in bullets if b.id not in ids]
    return out


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Make one change, named by its key in `_CHANGES`. Raises JobInTheBagError, leaving the file as it was, on
    any problem."""
    home = Path(home)
    if not isinstance(changes, dict) or len(changes) != 1 or not set(changes) <= set(_CHANGES):
        raise JobInTheBagError("send one change to your facts")
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    path = facts_path(home)
    raw = fileedit.read_at(path, base)
    old_text = raw.decode("utf-8")
    facts = model.load_facts(path)
    [(kind, value)] = changes.items()
    text, message = _CHANGES[kind](home, old_text, facts, value, now)
    if text == old_text:
        return "no changes to save"
    after = model.facts_from(tomllib.loads(text), path)   # as every other command will read it
    broken = _broken(home, facts, after)
    fileedit.replace(home, path, raw, text)
    return message + _warning(broken)


def _warning(broken: list[str]) -> str:
    more = f"; and {len(broken) - 3} more" if len(broken) > 3 else ""
    return f"\nwarning: this no longer fits: {'; '.join(broken[:3])}{more}" if broken else ""


def undo(home: Path, now: datetime) -> str:
    """Put back facts.toml as it was before the last save, under the same rules as a save: bullets may have changed since."""
    home = Path(home)
    backup = fileedit.check_undo(home, facts_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    facts, old = model.load_facts(facts_path(home)), model.load_facts(backup)
    for name in facts.skills:
        if name not in old.skills:
            _check_unused(home, facts, name)
    broken = _broken(home, facts, old)
    fileedit.put_back(facts_path(home), backup)
    return "undone: your facts are as they were before the last save" + _warning(broken)
