"""Write a gap interview "yes" into the user's facts.toml and bullets.toml.

It adds a new [skills."X"] block or new roles on an existing skill, and new [[bullet]] blocks, or it changes the text of
a bullet the user has, so that a new detail does not become a second copy of it. The user's comments and layout are kept. Both files are worked out and checked in memory, then replaced together or not at all."""
from __future__ import annotations

import tomllib
from collections.abc import Container
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, skillask, tomledit
from jobinthebag.config import bullets_path, facts_path, load_profile, track_json_path, work_dir
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import model, picked
from jobinthebag.resume.tracer import source_text_problems
from jobinthebag.resume.validate import validate_profile_data
from jobinthebag.skillask import find_skill, name_key, never_claim_clashes, squash_name

DEPTHS = ("strong", "working")
NO_TRACK = "a bullet must list at least one track"
BACKUPS = "gap-"   # an answer can change both files and its topic, so only `gapsedit.undo` takes it back
OWN_COMMENT = "# added by the gap interview on "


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


def _add_skill(text: str, facts: model.Facts, skill: dict, comment: str) -> tuple[str, str, list[str]]:
    """(facts.toml with the skill, its name there, the roles added to a skill it already had)."""
    roles, depth = list(dict.fromkeys(skill["roles"])), skill["depth"]
    old = find_skill(facts, skill["name"])
    if old is None:
        name = skill["name"].strip()
        entry = {"depth": depth, "roles": roles, **({"aliases": skill["aliases"]} if skill.get("aliases") else {})}
        return tomledit.add_table(text, ("skills", name), entry, comment), name, []
    new = [r for r in roles if r not in old.roles and "*" not in old.roles]
    if not new:
        return text, old.name, []
    changes: dict[str, Any] = {"roles": [*old.roles, *new]}
    if depth != old.depth:
        changes["depth_by_role"] = {**old.depth_by_role, **dict.fromkeys(new, depth)}
    return tomledit.set_table(text, ("skills", old.name), changes), old.name, new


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


def taken_ids(bank: list[model.Bullet]) -> set[str]:
    """Every id in use, and those of wordings that were merged away: a main resume may still name one."""
    return {i for b in bank for i in (b.id, *b.merged)}


def new_bullet_id(prefix: str, now: datetime, taken: Container[str]) -> str:
    """An id from the time, so a deleted bullet's id is not used again and an old plan cannot pick up another bullet."""
    first = out = f"{prefix}-{now:%Y%m%d-%H%M%S}"
    n = 1
    while out in taken:
        n += 1
        out = f"{first}-{n}"
    return out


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


def _changed_bullets(items: list[dict], bank: list[model.Bullet], skills: list[str]) -> dict[int, model.Bullet]:
    """Place in the bank -> the bullet as {"id", "text"} changes it, which now shows `skills` too."""
    at = {b.id: i for i, b in enumerate(bank)}
    out: dict[int, model.Bullet] = {}
    for x in items:
        if set(x) != {"id", "text"} or not (isinstance(x["text"], str) and x["text"].strip()) or "\n" in x["text"]:
            raise JobInTheBagError('to change a bullet, send {"id", "text"}, with the text on one line')
        i = at.get(x["id"]) if isinstance(x["id"], str) else None
        if i is None:
            raise JobInTheBagError("that bullet is not in your bullet bank")
        if i in out:
            raise JobInTheBagError("a bullet can be changed once in an answer")
        old = bank[i]
        more = [s for s in skills if name_key(s) not in {name_key(x) for x in old.skills}]
        out[i] = replace(old, text=x["text"].strip(), skills=[*old.skills, *more])
    return out


def write_yes(home: Path, answer: dict, now: datetime, topic: str) -> dict:
    """Validate a yes answer and write it, keeping both old files for one undo. An item of "bullets" is a new
    bullet, or {"id", "text"} for one to change. "learn" has other skills the bullet names, and words that are not skills, as `skillask` reads them.
    Returns {"skill", "roles_added", "learned", "not_skills", "bullets", "changed"}; raises JobInTheBagError (every problem, joined by
    "; ") and leaves both files unchanged on any failure."""
    home = Path(home)
    if not isinstance(answer, dict):
        raise JobInTheBagError("a yes answer must be a JSON object")
    skill, bullets = answer.get("skill"), answer.get("bullets", [])
    if not isinstance(bullets, list):
        raise JobInTheBagError("bullets must be a list")
    if skill is None and not bullets:
        raise JobInTheBagError("a yes answer needs a skill, a bullet or both")
    ff, bf = facts_path(home), bullets_path(home)
    facts, bank = model.load_facts(ff), model.load_bullets(bf)   # first, for their clear errors
    facts_raw, bullets_raw = ff.read_bytes(), bf.read_bytes()
    roles = track_roles(home)
    edits = [b for b in bullets if isinstance(b, dict) and "id" in b]
    bullets = [b for b in bullets if not (isinstance(b, dict) and "id" in b)]

    problems = _check_skill(skill, facts, {r for names in roles.values() for r in names}) if skill is not None else []
    for b in bullets:
        problems += bullet_shape_problems(b, roles)
    if problems:
        raise JobInTheBagError("; ".join(problems))

    comment = f"{OWN_COMMENT}{now:%Y-%m-%d}, topic {topic}"
    ftext, btext = facts_raw.decode("utf-8"), bullets_raw.decode("utf-8")
    out: dict[str, Any] = {"skill": None, "roles_added": [], "learned": [], "not_skills": [], "bullets": [], "changed": []}
    if skill is not None:
        ftext, out["skill"], out["roles_added"] = _add_skill(ftext, facts, skill, comment)
        facts = model.facts_from(tomllib.loads(ftext), ff)
    changed = _changed_bullets(edits, bank, [out["skill"]] if out["skill"] else [])
    others = [b for i, b in enumerate(bank) if i not in changed]
    approved = " ".join(b.text for b in bank)

    def check(new: list[dict], facts: model.Facts) -> None:
        problems = bullet_list_problems(new, facts, others)
        for b in new:
            problems += source_text_problems(b["text"].strip(), facts, b["role"], approved)
        skillask.refuse(problems)

    def learned(b: dict, items: list[dict]) -> tuple[str, model.Facts, list[str], dict]:
        text, known, names = skillask.learn(ftext, ff, facts, items, b["role"], {r for rs in roles.values() for r in rs}, comment)
        said, shows = skillask.with_learned(b["text"], b.get("skills", []), items, names)
        return text, known, names, {**b, "text": said, "skills": shows}

    every = [*bullets, *(vars(b) for b in changed.values())]
    if answer.get("learn") is not None:
        items = skillask.check_learn(answer["learn"])
        if len(every) != 1:
            raise JobInTheBagError("skills can be added with one bullet at a time")
        ftext, facts, names, one = learned(every[0], items)
        out["learned"], out["not_skills"] = [n for n in names if n], skillask.plain_words(items)
        every = [one]
        if changed:
            changed = {i: model.Bullet(**one) for i in changed}
        else:
            bullets = every
    try:
        check(every, facts)
    except skillask.Refused as e:
        if len(every) != 1:
            raise
        b = every[0]

        def retry(items: list[dict]) -> None:
            _, known, _, one = learned(b, items)
            check([one], known)
        skillask.ask_or_refuse(e, skillask.questions(b["text"], b.get("skills", []), facts, b["role"], approved, e.problems), retry)
    for i, b in changed.items():
        new = {k: getattr(b, k) for k in ("text", "skills") if getattr(b, k) != getattr(bank[i], k)}
        if new:
            btext = tomledit.set_table(btext, ("bullet", i), new)
            out["changed"].append(b.id)
    taken = taken_ids(bank)
    for b in bullets:
        bid = new_bullet_id("gap", now, taken)
        taken.add(bid)
        out["bullets"].append(bid)
        entry = {"id": bid, "role": b["role"], "text": b["text"].strip(), "tags": b.get("tags", []),
                 "skills": b.get("skills", []), "tracks": b["tracks"]}
        btext = tomledit.add_table(btext, ("bullet",), entry, comment, many=True)

    before = {m for lvl, m in validate_profile_data(home) if lvl == "FAIL"}
    new_bank = model.bullets_from(tomllib.loads(btext), bf)
    after = [m for lvl, m in validate_profile_data(home, facts, new_bank) if lvl == "FAIL" and m not in before]
    if after:
        raise JobInTheBagError("the profile check fails after this answer: " + "; ".join(after))
    if btext.encode("utf-8") != bullets_raw:
        picked.keep_all(work_dir(home), bullets_path(home), bank)
    fileedit.replace_all(home, [(path, raw, text) for path, raw, text in ((ff, facts_raw, ftext), (bf, bullets_raw, btext))
                                if text.encode("utf-8") != raw], BACKUPS)
    return out
