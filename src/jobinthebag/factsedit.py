"""Change facts.toml one step at a time, for the dashboard app: skills, allowed numbers and the never-claim list.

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
from jobinthebag.resume.tracer import SkillMatcher, numbers_in
from jobinthebag.resume.validate import validate_profile_data

ANY_ROLE = "*"
_SKILL_KEYS = ("depth", "roles", "depth_by_role", "years", "aliases")
_OWN_COMMENTS = ("# added in the dashboard app on ",)


def _roles(home: Path) -> list[str]:
    return list(dict.fromkeys(r for roles in gapwrite.track_roles(home).values() for r in roles))


def _bank(home: Path) -> list[model.Bullet]:
    try:
        return model.load_bullets(bullets_path(home))
    except ResumeError:   # a broken bullet bank is reported where it is edited
        return []


def _short(b: model.Bullet) -> str:
    return f'{b.role} bullet "{b.text[:60].rstrip()}{"..." if len(b.text) > 60 else ""}"'


def _used(facts: model.Facts, bank: list[model.Bullet]) -> dict[str, list[str]]:
    """Skill name -> the bullets that list it or name it in their text."""
    out: dict[str, list[str]] = {name: [] for name in facts.skills}
    matcher = SkillMatcher(facts)
    for b in bank:
        names = {s.name for s in matcher.skills_in(b.text)}
        names |= {sk.name for s in b.skills if (sk := gapwrite.find_skill(facts, s))}
        for name in names:
            out[name].append(_short(b))
    return out


def current(home: Path) -> dict[str, Any]:
    """The facts as they are now, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    path = facts_path(home)
    base = workflow._sha(path)   # before reading, so a change in between is caught at the save
    facts = model.load_facts(path)
    used = _used(facts, _bank(home))
    skills = [{"name": s.name, "depth": s.depth, "roles": s.roles, "depth_by_role": s.depth_by_role, "years": s.years,
               "aliases": s.aliases, "placement": s.placement, "used": used[s.name]}
              for s in sorted(facts.skills.values(), key=lambda s: s.name.casefold())]
    return {"base": base, "roles": _roles(home), "skills": skills,
            "numbers": [{"scope": k, "items": v} for k, v in {ANY_ROLE: facts.numbers_allowed, **facts.numbers_by_role}.items()],
            "never": [{"name": n, "aliases": a} for n, a in facts.never_claim_terms()],
            "can_undo": fileedit.can_undo(home, path, base),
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
    return "This puts back your allowed numbers."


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
    if not names or not gapwrite.squash_name(names[0]):
        raise JobInTheBagError(f"{what} needs a name")
    return names[0]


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
    problems = []
    if depth not in model.DEPTHS:
        problems.append("the depth must be strong or working")
    roles = fileedit.words("Roles", roles) if old is None or roles != old.roles else old.roles
    if ANY_ROLE in roles and len(roles) > 1:
        problems.append("choose any role, or name the roles, not both")
    known = [*roles_ok, ANY_ROLE, *(old.roles if old else [])]
    problems += [f"{r} is not a role in any resume track" for r in roles if r not in known]
    if not isinstance(by_role, dict) or not all(d in model.DEPTHS for d in by_role.values() if isinstance(d, str)) \
            or not all(isinstance(d, str) for d in by_role.values()):
        problems.append("the depth in a role must be strong or working")
    else:
        allowed = [*known, *(old.depth_by_role if old else [])] if ANY_ROLE in roles else roles
        problems += [f"{r} has a depth of its own, but it is not one of the skill's roles" for r in by_role if r not in allowed]
    if years is not None and (type(years) is not int or not 1 <= years <= 60):
        problems.append("the years must be a whole number from 1 to 60, or empty")
    aliases = value["aliases"]
    if old is None or aliases != old.aliases:
        aliases = fileedit.words("Other names", aliases)
        new = [a for a in aliases if old is None or a not in old.aliases]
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


def _delete_skill(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    skill = _skill(facts, value)
    used = _used(facts, _bank(home))[skill.name]
    if used:
        more = f", and {len(used) - 3} more" if len(used) > 3 else ""
        raise JobInTheBagError(f"change these first, since they use {skill.name}: {', '.join(used[:3])}{more}")
    return tomledit.remove_table(text, ("skills", skill.name), _OWN_COMMENTS), f"deleted the skill {skill.name}"


def _numbers(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    scope, items = (_fields(value, ("scope", "items"), "a list of numbers")[k] for k in ("scope", "items"))
    table = tomllib.loads(text).get("numbers", {}).get("allowed", [])
    by_role = isinstance(table, dict)
    if not isinstance(scope, str) or (scope not in table if by_role else scope != ANY_ROLE):
        raise JobInTheBagError(f"facts.toml has no list of allowed numbers for {scope}; add it by hand")
    old = table[scope] if by_role else table
    new = items if items == old else fileedit.words("Allowed numbers", items)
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
    for i, item in enumerate(tomllib.loads(text).get("never_claim", {}).get("items", [])):
        if isinstance(name, str) and name.strip() and name == (item["name"] if isinstance(item, dict) else item):
            return i
    raise JobInTheBagError(f"{name} is not on your never-claim list" if isinstance(name, str) else "name the entry")


def _never_entry(name: str, aliases: list[str]) -> Any:
    return {"name": name, "aliases": aliases} if aliases else name


def _add_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    name = _name(_fields(value, ("name", "aliases"), "a never-claim entry")["name"], "a never-claim entry")
    aliases = fileedit.words("Other spellings", value["aliases"])
    taken = [f"{n} is already on your never-claim list, as {item}" for n in [name, *aliases] for item, more in facts.never_claim_terms()
             if gapwrite.squash_name(n) in {gapwrite.squash_name(x) for x in [item, *more]}]
    skills = [f"{p}; delete it there first if it is not true" for p in _clashes([name, *aliases], facts)]
    _refuse(taken + skills)
    return (tomledit.set_entry(text, ("never_claim",), "items", None, _never_entry(name, aliases)),
            f"added {name} to your never-claim list")


def _edit_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    name = _fields(value, ("name", "aliases"), "a never-claim entry")["name"]
    i = _never_index(text, name)
    old = facts.never_claim_aliases.get(name, [])
    aliases = old if value["aliases"] == old else fileedit.words("Other spellings", value["aliases"])
    _refuse([f"{p}; delete it there first if it is not true" for p in _clashes([a for a in aliases if a not in old], facts)])
    if aliases != old:
        text = tomledit.set_entry(text, ("never_claim",), "items", i, _never_entry(name, aliases))
    return text, f"changed {name} on your never-claim list"


def _delete_never(home: Path, text: str, facts: model.Facts, value: Any, now: datetime) -> tuple[str, str]:
    return (tomledit.set_entry(text, ("never_claim",), "items", _never_index(text, value), None),
            f"deleted {value} from your never-claim list")


_CHANGES = {"add_skill": _add_skill, "edit_skill": _edit_skill, "delete_skill": _delete_skill, "numbers": _numbers,
            "add_never": _add_never, "edit_never": _edit_never, "delete_never": _delete_never}


def _broken(home: Path, before: model.Facts, after: model.Facts) -> list[str]:
    """What no longer fits after the change and did before it, one reason for each bullet."""
    bank = _bank(home)

    def found(facts: model.Facts) -> list[tuple[str, str]]:
        """(bullet id or "", problem), the plainest reason for a bullet first."""
        out = [(b.id, f"{_short(b)}: {p}") for b in bank for p in gapwrite.bullet_list_problems([vars(b)], facts, [])]
        for level, m in validate_profile_data(home, facts):
            if level != "ok":
                b = next((b for b in bank if m.startswith((f"bullet {b.id} ", f"bullet {b.id}:"))), None)
                out.append((b.id, _short(b) + m.removeprefix(f"bullet {b.id}")) if b else ("", m))
        return out

    old, new, told = set(found(before)), [], set()
    for bullet, m in found(after):
        if (bullet, m) not in old and bullet not in told:
            new.append(m)
            told |= {bullet} - {""}
    return new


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
    facts = model.facts_from(tomllib.loads(old_text), path)
    [(kind, value)] = changes.items()
    text, message = _CHANGES[kind](home, old_text, facts, value, now)
    if text == old_text:
        return "no changes to save"
    after = model.facts_from(tomllib.loads(text), path)   # as every other command will read it
    broken = _broken(home, facts, after)
    fileedit.replace(home, path, raw, text)
    if broken:
        more = f"; and {len(broken) - 3} more" if len(broken) > 3 else ""
        message += f"\nwarning: this no longer fits: {'; '.join(broken[:3])}{more}"
    return message


def undo(home: Path, now: datetime) -> str:
    """Put back facts.toml as it was before the last save."""
    home = Path(home)
    backup = fileedit.check_undo(home, facts_path(home))
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    fileedit.put_back(facts_path(home), backup)
    return "undone: your facts are as they were before the last save"
