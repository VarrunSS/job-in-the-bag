"""When a bullet names a skill the facts do not confirm: what to ask the user, and what a yes changes.

A save that only a missing skill stands in the way of raises NeedsSkill, which holds the questions. The app asks them and
sends the same change again with "learn", the skills the user said yes to. Nothing is added to the facts without that."""
from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, tomledit
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from jobinthebag.resume.tracer import SkillMatcher, known_words, squash, unknown_terms

MAX_LEARN = 10


class Refused(JobInTheBagError):
    """What the checks found wrong with a bullet."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(dict.fromkeys(problems))
        super().__init__("; ".join(self.problems))


class NeedsSkill(Refused):
    """Only skills are missing. `ask` has one question each: {"word" as typed, "name" to save, "kind", "role", "at" (the
    companies that have it)}. The kind is "new", "role" (known at another company) or "depth" (only working knowledge)."""

    def __init__(self, problems: list[str], ask: list[dict[str, Any]]) -> None:
        super().__init__(problems)
        self.ask = ask


def refuse(problems: list[str]) -> None:
    if problems:
        raise Refused(problems)


# ---------------------------------------------------------------- names

def squash_name(text: str) -> str:
    return re.sub(r"[\s._\-]+", "", str(text).lower())


def name_key(name: str) -> str:
    """One key for every way to write a name, read as the tracer reads it: CI/CD, ci-cd and "CI CD" are one."""
    return squash(name) or squash_name(name)


def find_skill(facts: model.Facts, name: str) -> model.Skill | None:
    want = name_key(name)
    for sk in facts.skills.values():
        if want in {name_key(t) for t in sk.terms}:
            return sk
    return None


def never_claim_clashes(names: list[str], facts: model.Facts) -> list[str]:
    """A skill name or alias that is on the never-claim list: saving it would make a skill the checks then block."""
    out = []
    for item, aliases in facts.never_claim_terms():
        spellings = {name_key(x) for x in [item, *aliases]}
        if any(name_key(n) in spellings for n in names if n.strip()):
            out.append(f"{item} is on the never-claim list in facts.toml; if that is no longer true, "
                       "delete it there first")
    return out


# ---------------------------------------------------------------- the questions

def _phrases(words: list[str], text: str) -> list[list[str]]:
    """Unknown words that stand side by side are one name: Google Analytics."""
    out: list[list[str]] = []
    for w in words:
        if out and f"{' '.join(out[-1])} {w}" in text:
            out[-1].append(w)
        else:
            out.append([w])
    return out


def questions(text: str, skills: list[str], facts: model.Facts, role: str, approved: str, problems: list[str]) -> list[dict[str, Any]]:
    """What to ask about the skills behind `problems`, for a bullet of `role` with this text and these skill labels."""
    matcher, out = SkillMatcher(facts), {}

    def behind(*starts: str) -> bool:
        return any(p.startswith(starts) for p in problems)

    def add(word: str, name: str, kind: str, at: list[str]) -> None:
        out.setdefault(name_key(name), {"word": word, "name": name, "kind": kind, "role": role, "at": at})

    unknown = [w for w in unknown_terms(text, known_words(facts, approved), matcher) if behind(f"{w!r} is not in facts")]
    new = [" ".join(p) for p in _phrases(unknown, text)]
    new += [s for s in skills if find_skill(facts, s) is None and behind(f"bullet skill {s!r} is not in facts")]
    for word in new:
        add(word, word[0].upper() + word[1:] if word.islower() else word, "new", [])
    for sk in [*matcher.skills_in(text), *filter(None, (find_skill(facts, s) for s in skills))]:
        if behind(f"{sk.name} is not confirmed for "):
            add(sk.name, sk.name, "role", sk.roles)
        elif behind(f"{sk.name} is working knowledge in "):
            add(sk.name, sk.name, "depth", sk.roles)
    return list(out.values())


# ---------------------------------------------------------------- a yes

def respell(text: str, word: str, name: str) -> str:
    """The text with the skill written as the user confirmed it."""
    for old in (name, word):   # a longer name may be there already
        new, n = re.subn(rf"(?<![\w]){re.escape(old)}(?![\w])", lambda _: name, text, flags=re.IGNORECASE)
        if n:
            return new
    return text


def with_learned(text: str, skills: list[str], learn: list[dict[str, Any]], names: list[str]) -> tuple[str, list[str]]:
    """A bullet's text and skill labels, with the skills just confirmed. `names` is what the facts call them."""
    skills = list(skills)
    for item, name in zip(learn, names, strict=True):
        text = respell(text, item["word"], name)
        skills = [name if name_key(s) == name_key(item["word"]) else s for s in skills]
        if name_key(name) not in {name_key(s) for s in skills}:
            skills.append(name)
    return text, list(dict.fromkeys(skills))


def check_learn(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 0 < len(value) <= MAX_LEARN or not all(
            isinstance(v, dict) and set(v) == {"word", "name", "roles"} and isinstance(v["word"], str) and v["word"].strip() for v in value):
        raise JobInTheBagError("the skills to add could not be read")
    out = []
    for v in value:
        names = fileedit.words("The skill", [v["name"]])
        if not names or not any(c.isalnum() for c in names[0]):
            raise JobInTheBagError("the skill needs a name")
        out.append({"word": v["word"].strip(), "name": names[0], "roles": fileedit.words("The companies", v["roles"])})
    return out


def learn(text: str, path: Path, facts: model.Facts, items: list[dict[str, Any]], role: str, known: set[str],
          comment: str) -> tuple[str, model.Facts, list[str]]:
    """facts.toml with each skill strong at the bullet's company, and at the others the user ticked: (its text, the facts
    in it, the skills' names there)."""
    names = []
    for item in items:
        roles = list(dict.fromkeys([role, *item["roles"]]))
        problems = [f"{r!r} is not a role (work name) in any track" for r in roles if r not in known]
        refuse(problems + never_claim_clashes([item["name"]], facts))
        old = find_skill(facts, item["name"])
        if old is None:
            text = tomledit.add_table(text, ("skills", item["name"]), {"depth": "strong", "roles": roles}, comment)
        else:
            add = [r for r in roles if not old.allowed_in(r)]
            deeper = [r for r in roles if old.depth_in(r) != "strong"]
            changes = {**({"roles": [*old.roles, *add]} if add else {}),
                       **({"depth_by_role": {**old.depth_by_role, **dict.fromkeys(deeper, "strong")}} if deeper else {})}
            if changes:
                text = tomledit.set_table(text, ("skills", old.name), changes)
        names.append(old.name if old else item["name"])
        facts = model.facts_from(tomllib.loads(text), path)
    return text, facts, names


def ask_or_refuse(e: Refused, asks: list[dict[str, Any]], retry: Callable[[list[dict[str, Any]]], None]) -> None:
    """Raise NeedsSkill when a yes to every question would let the save through; otherwise raise what else is wrong.
    `retry` tries the save in memory, as if the user had said yes."""
    if not asks:
        raise e
    retry([{"word": a["word"], "name": a["name"], "roles": []} for a in asks])   # raises Refused for the rest
    raise NeedsSkill(e.problems, asks) from e
