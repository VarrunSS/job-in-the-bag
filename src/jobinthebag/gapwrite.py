"""Write a gap interview "yes" into the user's facts.toml and bullets.toml.

Only adds: a new [skills."X"] block, new roles on an existing skill (its one-line `roles` and
`depth_by_role` values), and new [[bullet]] blocks. The user's comments and layout are kept. Every write
is re-read and checked; on any problem both files are put back byte for byte."""
from __future__ import annotations

import re
import tomllib
from collections.abc import Container
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag.config import bullets_path, facts_path, load_profile, track_json_path
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import model
from jobinthebag.resume.tracer import source_text_problems, squash
from jobinthebag.resume.validate import validate_profile_data
from jobinthebag.tomledit import quote, quote_list

DEPTHS = ("strong", "working")
NO_TRACK = "a bullet must list at least one track"
_HEADER = re.compile(r"^\s*\[\s*skills\s*\.\s*(.+?)\s*\]\s*(?:#.*)?$")
_ANY_HEADER = re.compile(r"^\s*\[")


def squash_name(text: str) -> str:
    return re.sub(r"[\s._\-]+", "", str(text).lower())


def name_key(name: str) -> str:
    """One key for every way to write a name, read as the tracer reads it: CI/CD, ci-cd and "CI CD" are one."""
    return squash(name) or squash_name(name)


def _texts(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def track_roles(home: Path) -> dict[str, list[str]]:
    """Each track's roles in resume order. A track that has no usable JSON file has none."""
    out: dict[str, list[str]] = {}
    for t in load_profile(home).tracks:
        try:
            out[t.name] = model.work_names(model.load_track(track_json_path(home, t)))
        except ResumeError:
            out[t.name] = []
    return out


def find_skill(facts: model.Facts, name: str) -> model.Skill | None:
    want = name_key(name)
    for sk in facts.skills.values():
        if want in {name_key(t) for t in sk.terms}:
            return sk
    return None


# ---------------------------------------------------------------- facts.toml text edits

def _block(lines: list[str], name: str) -> tuple[int, int]:
    """Line range [start, end) of the [skills.<name>] table."""
    for i, line in enumerate(lines):
        m = _HEADER.match(line)
        if not m:
            continue
        try:
            key = next(iter(tomllib.loads(f"{m.group(1)} = 1")))
        except (tomllib.TOMLDecodeError, StopIteration):
            continue
        if key == name:
            end = i + 1
            while end < len(lines) and not _ANY_HEADER.match(lines[end]):
                end += 1
            return i, end
    raise JobInTheBagError(f"cannot find the [skills] table of {name} in facts.toml; edit it by hand")


def _value_line(lines: list[str], start: int, end: int, key: str, name: str) -> tuple[int | None, Any, str]:
    """(index, value, trailing comment) of a one-line `key = value` in the block, or (None, None, "")."""
    rx = re.compile(rf"^\s*{key}\s*=")
    for i in range(start + 1, end):
        if not rx.match(lines[i]):
            continue
        line = lines[i]
        try:
            value = tomllib.loads(line)[key]
        except tomllib.TOMLDecodeError:
            raise JobInTheBagError(f"{key} of {name} spans several lines; edit {name} in facts.toml by hand") from None
        comment = ""
        for pos in [m.start() for m in re.finditer("#", line)]:
            try:
                if tomllib.loads(line[:pos]).get(key) == value:
                    comment = line[pos:]
                    break
            except tomllib.TOMLDecodeError:
                continue
        return i, value, comment
    return None, None, ""


def _add_roles(text: str, nl: str, sk: model.Skill, roles: list[str], depth: str) -> tuple[str, list[str]]:
    new = [r for r in roles if r not in sk.roles and "*" not in sk.roles]
    if not new:
        return text, []
    lines = text.split(nl)
    start, end = _block(lines, sk.name)
    ri, current, comment = _value_line(lines, start, end, "roles", sk.name)
    if ri is None:
        raise JobInTheBagError(f"{sk.name} has no roles line; edit it in facts.toml by hand")
    indent = re.match(r"\s*", lines[ri]).group(0)
    lines[ri] = f"{indent}roles = {quote_list(list(current) + new)}" + (f"  {comment.strip()}" if comment else "")
    if depth != sk.depth:
        di, by_role, dcomment = _value_line(lines, start, end, "depth_by_role", sk.name)
        merged = dict(by_role or {})
        merged.update({r: depth for r in new})
        inline = "depth_by_role = { " + ", ".join(f"{quote(k)} = {quote(v)}" for k, v in merged.items()) + " }"
        if di is None:
            lines.insert(ri + 1, f"{indent}{inline}")
        else:
            lines[di] = f"{indent}{inline}" + (f"  {dcomment.strip()}" if dcomment else "")
    return nl.join(lines), new


def _append(text: str, nl: str, block: list[str]) -> str:
    if text and not text.endswith(nl):
        text += nl
    return text + nl + nl.join(block) + nl


# ---------------------------------------------------------------- the answer

def _check_skill(skill: Any, facts: model.Facts, roles_ok: set[str]) -> list[str]:
    if not isinstance(skill, dict):
        return ['skill must be {"name", "roles", "depth", "aliases"?}']
    out = []
    name = skill.get("name")
    if not (isinstance(name, str) and name.strip() and "\n" not in name):
        out.append("skill.name must be a one-line name")
    roles = skill.get("roles")
    if not (_texts(roles) and roles):
        out.append("skill.roles must list at least one role")
    else:
        out += [f"{r!r} is not a role (work name) in any track" for r in roles if r not in roles_ok]
    if skill.get("depth") not in DEPTHS:
        out.append('skill.depth must be "strong" or "working"')
    aliases = skill.get("aliases", [])
    if not _texts(aliases):
        out.append("skill.aliases must be a list of names")
    elif isinstance(name, str) and name.strip():
        existing = find_skill(facts, name)
        if existing is None:
            for a in aliases:
                other = find_skill(facts, a)
                if other is not None:
                    out.append(f"alias {a!r} is already {other.name} in facts.toml")
        elif [a for a in aliases if name_key(a) not in {name_key(x) for x in existing.terms}]:
            out.append(f"{existing.name} is already in facts.toml; add new aliases to it by hand")
    out += never_claim_clashes([n for n in [name, *(aliases if _texts(aliases) else [])] if isinstance(n, str)],
                                facts)
    return out


def never_claim_clashes(names: list[str], facts: model.Facts) -> list[str]:
    """A skill name or alias that is on the never-claim list: saving it would make a skill the checks then block."""
    out = []
    for item, aliases in facts.never_claim_terms():
        spellings = {name_key(x) for x in [item, *aliases]}
        if any(name_key(n) in spellings for n in names if n.strip()):
            out.append(f"{item} is on the never-claim list in facts.toml; if that is no longer true, "
                       "delete it there first")
    return out


def bullet_shape_problems(b: Any, roles: dict[str, list[str]]) -> list[str]:
    if not isinstance(b, dict):
        return ['each bullet must be {"role", "text", "skills", "tracks", "tags"?}']
    out = []
    role, text = b.get("role"), b.get("text")
    if not (isinstance(text, str) and text.strip()):
        out.append("a bullet needs its text")
    elif "\n" in text or "\r" in text:
        out.append("a bullet must be one line")
    tracks = b.get("tracks")
    if not (_texts(tracks) and tracks):
        out.append(NO_TRACK)
    else:
        for t in tracks:
            if t not in roles:
                out.append(f"track {t!r} does not exist")
            elif role not in roles[t]:
                out.append(f"track {t} has no role {role!r}")
    if not any(role in r for r in roles.values()):
        out.append(f"{role!r} is not a role (work name) in any track")
    for k in ("skills", "tags"):
        if not _texts(b.get(k, [])):
            out.append(f"bullet {k} must be a list of names")
    return out


def new_bullet_id(prefix: str, now: datetime, taken: Container[str]) -> str:
    """An id from the time, so a deleted bullet's id is not used again and an old plan cannot pick up another bullet."""
    first = out = f"{prefix}-{now:%Y%m%d-%H%M%S}"
    n = 1
    while out in taken:
        n += 1
        out = f"{first}-{n}"
    return out


def bullet_problems(bullets: list[dict], facts: model.Facts, bank: list[model.Bullet]) -> list[str]:
    """Why these new bullets may not join `bank`."""
    approved = " ".join(x.text for x in bank)
    out = bullet_list_problems(bullets, facts, bank)
    for b in bullets:
        out += source_text_problems(b["text"].strip(), facts, b["role"], approved)
    return list(dict.fromkeys(out))


def bullet_list_problems(bullets: list[dict], facts: model.Facts, bank: list[model.Bullet]) -> list[str]:
    """The checks beside the wording: repeats, and skills the facts do not confirm for the role."""
    out = []
    seen: set[tuple[str, str]] = set()
    for b in bullets:
        role, text = b["role"], b["text"].strip()
        if (role, squash_name(text)) in seen:
            out.append(f"the same bullet is in this answer twice for {role}")
        seen.add((role, squash_name(text)))
        for s in b.get("skills", []):
            sk = find_skill(facts, s)
            if sk is None:
                out.append(f"bullet skill {s!r} is not in facts.toml")
            elif not sk.allowed_in(role):
                out.append(f"{sk.name} is not confirmed for {role}")
            elif sk.depth_in(role) != "strong":
                out.append(f"{sk.name} is working knowledge in {role}, so it cannot be in a bullet")
        if any(x.role == role and squash_name(x.text) == squash_name(text) for x in bank):
            out.append(f"this bullet is already in the bullet bank for {role}")
    return out


def write_yes(home: Path, answer: dict, now: datetime, topic: str) -> dict:
    """Validate a yes answer and write it. Returns {"skill", "roles_added", "bullets"}; raises
    JobInTheBagError (every problem, joined by "; ") and leaves both files unchanged on any failure."""
    home = Path(home)
    if not isinstance(answer, dict):
        raise JobInTheBagError("a yes answer must be a JSON object")
    skill, bullets = answer.get("skill"), answer.get("bullets", [])
    if not isinstance(bullets, list):
        raise JobInTheBagError("bullets must be a list")
    if skill is None and not bullets:
        raise JobInTheBagError("a yes answer needs a skill, a bullet or both")
    ff, bf = facts_path(home), bullets_path(home)
    facts_raw, bullets_raw = ff.read_bytes(), bf.read_bytes()
    facts = model.load_facts(ff)
    bank = model.load_bullets(bf)
    roles = track_roles(home)
    roles_ok = {r for names in roles.values() for r in names}

    problems = _check_skill(skill, facts, roles_ok) if skill is not None else []
    if not problems and skill is not None:
        skill = {**skill, "roles": list(dict.fromkeys(skill["roles"]))}
    for b in bullets:
        problems += bullet_shape_problems(b, roles)
    if problems:
        raise JobInTheBagError("; ".join(problems))

    before = {m for lvl, m in validate_profile_data(home) if lvl == "FAIL"}
    ftext = facts_raw.decode("utf-8")
    fnl = "\r\n" if "\r\n" in ftext else "\n"
    out = {"skill": None, "roles_added": [], "bullets": []}
    try:
        if skill is not None:
            existing = find_skill(facts, skill["name"])
            if existing is None:
                block = [f"[skills.{quote(skill['name'].strip())}]", f"depth = {quote(skill['depth'])}",
                         f"roles = {quote_list(skill['roles'])}"]
                if skill.get("aliases"):
                    block.append(f"aliases = {quote_list(skill['aliases'])}")
                ftext = _append(ftext, fnl, block)
                out["skill"] = skill["name"].strip()
            else:
                ftext, out["roles_added"] = _add_roles(ftext, fnl, existing, skill["roles"], skill["depth"])
                out["skill"] = existing.name
            if ftext.encode("utf-8") != facts_raw:
                ff.write_bytes(ftext.encode("utf-8"))
            facts = model.load_facts(ff)
        if bullets:
            problems = bullet_problems(bullets, facts, bank)
            if problems:
                raise JobInTheBagError("; ".join(problems))
            btext = bullets_raw.decode("utf-8")
            bnl = "\r\n" if "\r\n" in btext else "\n"
            taken = {x.id for x in bank}
            for b in bullets:
                bid = new_bullet_id("gap", now, taken)
                taken.add(bid)
                block = [f"# added by the gap interview on {now:%Y-%m-%d}, topic {topic}", "[[bullet]]",
                         f"id = {quote(bid)}", f"role = {quote(b['role'])}", f"text = {quote(b['text'].strip())}",
                         f"tags = {quote_list(b.get('tags', []))}", f"skills = {quote_list(b.get('skills', []))}",
                         f"tracks = {quote_list(b['tracks'])}"]
                btext = _append(btext, bnl, block)
                out["bullets"].append(bid)
            bf.write_bytes(btext.encode("utf-8"))
            model.load_bullets(bf)
        after = [m for lvl, m in validate_profile_data(home) if lvl == "FAIL" and m not in before]
        if after:
            raise JobInTheBagError("the profile check fails after this answer: " + "; ".join(after))
    except BaseException as e:
        for path, raw in ((ff, facts_raw), (bf, bullets_raw)):
            try:
                path.write_bytes(raw)
            except OSError:
                pass
        if isinstance(e, (JobInTheBagError, ResumeError, OSError, UnicodeError)):
            raise JobInTheBagError(str(e)) from e
        raise
    return out
