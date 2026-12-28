"""Load and validate the user's resume data: a JSON Resume track, bullets.toml and facts.toml.

Every loader raises ResumeError with all the problems it found, so one run shows everything to fix.
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jobinthebag.errors import ResumeError

DEPTHS = ("strong", "working")
PLACEMENTS = ("tech_stack", "skills")      # where a skill with a `placement` list may appear
LABEL_KEYS = ("summary", "skills", "experience", "projects", "education")
ALWAYS_SHOWN = LABEL_KEYS[:3]     # a plan writes these, so they cannot be hidden
DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


# ---------------------------------------------------------------- types

@dataclass
class Bullet:
    id: str
    role: str                      # company name, as in work[].name
    text: str
    tags: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    tracks: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)   # the ids of other wordings that were merged into this one


@dataclass
class Skill:
    name: str
    depth: str                     # "strong" or "working"
    roles: list[str] = field(default_factory=list)   # company names; "*" means any role
    aliases: list[str] = field(default_factory=list)
    placement: list[str] = field(default_factory=list)       # empty: anywhere the other rules allow
    depth_by_role: dict[str, str] = field(default_factory=dict)   # role -> depth, overriding `depth`
    years: int | None = None       # the most years the user can claim; None: not stated

    @property
    def terms(self) -> list[str]:
        return [self.name, *self.aliases]

    def depth_in(self, role: str) -> str:
        """The depth of this skill in one role: the role's own entry, else the global `depth`."""
        return self.depth_by_role.get(role, self.depth)

    @property
    def strong_somewhere(self) -> bool:
        """Strong globally or in at least one role: the test for the headline and summary."""
        return self.depth == "strong" or "strong" in self.depth_by_role.values()

    def allowed_in(self, role: str) -> bool:
        return "*" in self.roles or role in self.roles


@dataclass
class Facts:
    skills: dict[str, Skill] = field(default_factory=dict)
    numbers_allowed: list[str] = field(default_factory=list)       # global (and the "*" key of a table)
    numbers_by_role: dict[str, list[str]] = field(default_factory=dict)   # per-role scope, bullets of that role only
    banned: list[str] = field(default_factory=list)
    never_claim: list[str] = field(default_factory=list)
    never_claim_aliases: dict[str, list[str]] = field(default_factory=dict)   # item -> other spellings
    not_skills: list[str] = field(default_factory=list)   # words the user's own bullets may use, though they look like skills

    def never_claim_terms(self) -> list[tuple[str, list[str]]]:
        """Each never_claim item with its aliases."""
        return [(item, self.never_claim_aliases.get(item, [])) for item in self.never_claim]


# ---------------------------------------------------------------- reading

def _fail(path: Path, problems: list[str]) -> ResumeError:
    shown = "; ".join(problems[:8]) + (f"; and {len(problems) - 8} more" if len(problems) > 8 else "")
    return ResumeError(f"{path.name} is invalid: {shown}")


def read_json(path: Path) -> Any:
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ResumeError(f"{path} does not exist") from None
    except OSError as e:
        raise ResumeError(f"cannot read {path}: {e.strerror or e}") from e
    except ValueError as e:
        raise ResumeError(f"{path.name} is not valid JSON: {e}") from e


def read_toml(path: Path) -> dict[str, Any]:
    path = Path(path)
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise ResumeError(f"{path} does not exist") from None
    except OSError as e:
        raise ResumeError(f"cannot read {path}: {e.strerror or e}") from e
    except tomllib.TOMLDecodeError as e:
        raise ResumeError(f"{path.name} is not valid TOML: {e}") from e


def _is_text(v: Any, allow_empty: bool = False) -> bool:
    return isinstance(v, str) and (allow_empty or bool(v.strip()))


def _text_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


# ---------------------------------------------------------------- track (JSON Resume)

def track_problems(data: Any) -> list[str]:
    """Every problem in a JSON Resume track, as short messages."""
    if not isinstance(data, dict):
        return ["the top level must be an object"]
    out: list[str] = []
    basics = data.get("basics")
    if not isinstance(basics, dict):
        out.append("basics must be an object")
    else:
        if not _is_text(basics.get("name")):
            out.append("basics.name is required")
        for k in ("label", "summary"):
            if not _is_text(basics.get(k)):
                out.append(f"basics.{k} is required (the plan replaces it, but the track needs a base)")
        if "rightToWork" in basics and not _is_text(basics["rightToWork"]):
            out.append("basics.rightToWork must be non-empty text")
    work = data.get("work")
    if not isinstance(work, list) or not work:
        out.append("work must be a non-empty list")
    else:
        names: list[str] = []
        for i, w in enumerate(work):
            where = f"work[{i}]"
            if not isinstance(w, dict):
                out.append(f"{where} must be an object")
                continue
            if not _is_text(w.get("name")):
                out.append(f"{where}.name is required")
            else:
                names.append(w["name"])
            if not _is_text(w.get("position")):
                out.append(f"{where}.position is required")
            sd = w.get("startDate")
            if not (isinstance(sd, str) and DATE_RE.match(sd)):
                out.append(f"{where}.startDate must look like 2022 or 2022-03")
            ed = w.get("endDate")
            if ed is not None and not (isinstance(ed, str) and (DATE_RE.match(ed) or ed == "")):
                out.append(f"{where}.endDate must look like 2022 or 2022-03, or be left out for a current role")
            if not _text_list(w.get("highlights", [])):
                out.append(f"{where}.highlights must be a list of text values")
            if "bullets" in w and not (isinstance(w["bullets"], list) and all(
                    _is_text(b) or (isinstance(b, dict) and set(b) == {"text"} and _is_text(b["text"])) for b in w["bullets"])):
                out.append(f"{where}.bullets must be a list of bullet ids, or {{\"text\": ...}} for a line that is not in bullets.toml")
            if "summary" in w and not (_is_text(w["summary"]) or (
                    _text_list(w["summary"]) and w["summary"] and all(x.strip() for x in w["summary"]))):
                out.append(f"{where}.summary must be text, or a non-empty list of text values")
            if "techStack" in w and not (_text_list(w["techStack"]) and all(x.strip() for x in w["techStack"])):
                out.append(f"{where}.techStack must be a list of text values")
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            out.append(f"work[].name must be unique, repeated: {dup}")
    out += _meta_problems(data.get("meta"))
    skills = data.get("skills", [])
    if not isinstance(skills, list):
        out.append("skills must be a list")
    else:
        for i, s in enumerate(skills):
            if not (isinstance(s, dict) and _is_text(s.get("name")) and _text_list(s.get("keywords"))):
                out.append(f"skills[{i}] needs a name and a keywords list")
    for key, need in (("projects", "name"), ("education", "institution")):
        items = data.get(key, [])
        if not isinstance(items, list):
            out.append(f"{key} must be a list")
        else:
            for i, it in enumerate(items):
                if not (isinstance(it, dict) and _is_text(it.get(need))):
                    out.append(f"{key}[{i}].{need} is required")
                elif not _text_list(it.get("highlights", [])):
                    out.append(f"{key}[{i}].highlights must be a list of text values")
    sections = data.get("sections", [])
    if not isinstance(sections, list):
        return [*out, "sections must be a list"]
    for i, s in enumerate(sections):
        if not (isinstance(s, dict) and _is_text(s.get("name")) and s.get("lines") and _text_list(s["lines"]) and all(x.strip() for x in s["lines"])):
            out.append(f"sections[{i}] needs a name and a list of lines")
    return out


def _meta_problems(meta: Any) -> list[str]:
    if meta is None:
        return []
    if not isinstance(meta, dict):
        return ["meta must be an object"]
    out = [f"meta.{k} must be a list of section names" for k in ("order", "hidden") if k in meta and not _text_list(meta[k])]
    if not out:
        out += [f"meta.hidden cannot name {k}: every resume has it" for k in ALWAYS_SHOWN if k in meta.get("hidden", [])]
    word = meta.get("word")
    if word is not None and not (isinstance(word, dict) and _is_text(word.get("import")) and _text_list(word.get("parts"))):
        out.append("meta.word must be an object with sha and parts")
    labels = meta.get("labels")
    if labels is None:
        return out
    if not isinstance(labels, dict):
        return [*out, "meta.labels must be an object like {\"skills\": \"Core Skills\"}"]
    for k, v in labels.items():
        if k not in LABEL_KEYS:
            out.append(f"meta.labels.{k} is not a section (use one of {list(LABEL_KEYS)})")
        elif not _is_text(v):
            out.append(f"meta.labels.{k} must be non-empty text")
    return out


def load_track(path: Path) -> dict[str, Any]:
    data = read_json(path)
    problems = track_problems(data)
    if problems:
        raise _fail(Path(path), problems)
    return data


# ---------------------------------------------------------------- bullets.toml

def load_bullets(path: Path) -> list[Bullet]:
    return bullets_from(read_toml(path), path)


def bullets_from(data: dict[str, Any], path: Path) -> list[Bullet]:
    """The checked bullets in parsed bullets.toml data; `path` is named in the errors."""
    raw = data.get("bullet", [])
    if not isinstance(raw, list) or not all(isinstance(b, dict) for b in raw):
        raise _fail(Path(path), ["bullets must be [[bullet]] tables"])
    problems: list[str] = []
    out: list[Bullet] = []
    seen: set[str] = set()
    for i, b in enumerate(raw, start=1):
        where = f"bullet {i}" + (f" ({b['id']})" if isinstance(b.get("id"), str) else "")
        for k in ("id", "role", "text"):
            if not _is_text(b.get(k)):
                problems.append(f"{where}: {k} is required")
        for k in ("tags", "skills", "tracks", "merged"):
            if k in b and not _text_list(b[k]):
                problems.append(f"{where}: {k} must be a list of text values")
        unknown = sorted(set(b) - {"id", "role", "text", "tags", "skills", "tracks", "merged"})
        if unknown:
            problems.append(f"{where}: unknown keys {unknown}")
        if _is_text(b.get("id")):
            if b["id"] in seen:
                problems.append(f"{where}: the id is used twice")
            seen.add(b["id"])
        if not any(p.startswith(where + ":") for p in problems):
            out.append(Bullet(id=b["id"].strip(), role=b["role"].strip(), text=b["text"].strip(),
                              tags=list(b.get("tags", [])), skills=list(b.get("skills", [])),
                              tracks=list(b.get("tracks", [])), merged=list(b.get("merged", []))))
    if not raw:
        problems.append("no [[bullet]] entries")
    if problems:
        raise _fail(Path(path), problems)
    return out


def load_most(path: Path) -> dict[str, dict[str, int]]:
    return most_from(read_toml(path), path)


def most_from(data: dict[str, Any], path: Path) -> dict[str, dict[str, int]]:
    """The [most.<track>] tables of parsed bullets.toml data: the most bullets of each company on one resume."""
    raw = data.get("most", {})
    if not isinstance(raw, dict) or not all(isinstance(t, dict) for t in raw.values()):
        raise _fail(Path(path), ["most must be tables like [most.main]"])
    problems = [f"most.{track}: {role} must be a whole number of 1 or more" for track, roles in raw.items()
                for role, n in roles.items() if type(n) is not int or n < 1]
    if problems:
        raise _fail(Path(path), problems)
    return raw


# ---------------------------------------------------------------- facts.toml

def load_facts(path: Path) -> Facts:
    return facts_from(read_toml(path), path)


def facts_from(data: dict[str, Any], path: Path) -> Facts:
    """The checked facts in parsed facts.toml data; `path` is named in the errors."""
    problems: list[str] = []
    facts = Facts()
    skills = data.get("skills", {})
    if not isinstance(skills, dict) or not all(isinstance(v, dict) for v in skills.values()):
        problems.append('skills must be tables like [skills."C#"]')
        skills = {}
    for name, s in skills.items():
        where = f"skills.{name}"
        depth = s.get("depth")
        if depth not in DEPTHS:
            problems.append(f'{where}.depth must be "strong" or "working"')
        roles, aliases = s.get("roles", []), s.get("aliases", [])
        if not _text_list(roles):
            problems.append(f"{where}.roles must be a list of company names")
        if not _text_list(aliases):
            problems.append(f"{where}.aliases must be a list of text values")
        placement, by_role = s.get("placement", []), s.get("depth_by_role", {})
        if not (_text_list(placement) and all(p in PLACEMENTS for p in placement)):
            problems.append(f"{where}.placement must be a list drawn from {list(PLACEMENTS)}")
        by_role_ok = isinstance(by_role, dict) and all(v in DEPTHS for v in by_role.values())
        if not by_role_ok:
            problems.append(f'{where}.depth_by_role must be a table like {{"Examplecorp" = "strong"}} '
                            'with "strong" or "working" values')
        elif _text_list(roles) and "*" not in roles:
            stray = sorted(r for r in by_role if r not in roles)
            if stray:
                problems.append(f"{where}.depth_by_role names {stray}, which are not in roles")
        years = s.get("years")
        if years is not None and (type(years) is not int or not 1 <= years <= 60):
            problems.append(f"{where}.years must be a whole number from 1 to 60")
            years = None
        unknown = sorted(set(s) - {"depth", "roles", "aliases", "placement", "depth_by_role", "years"})
        if unknown:
            problems.append(f"{where}: unknown keys {unknown}")
        if depth in DEPTHS and _text_list(roles) and _text_list(aliases) and by_role_ok \
                and _text_list(placement) and all(p in PLACEMENTS for p in placement):
            facts.skills[name] = Skill(name=name, depth=depth, roles=list(roles), aliases=list(aliases),
                                       placement=list(placement), depth_by_role=dict(by_role), years=years)
    _load_numbers(data.get("numbers", {}), facts, problems)
    _load_never_claim(data.get("never_claim", {}), facts, problems)
    wording = data.get("wording", {})
    if not isinstance(wording, dict):
        problems.append("[wording] must be a table")
    else:
        vals = wording.get("banned", [])
        if not _text_list(vals):
            problems.append("wording.banned must be a list of text values")
        else:
            facts.banned = [v for v in vals if v.strip()]
    plain = data.get("not_skills", {})
    if not isinstance(plain, dict) or not _text_list(plain.get("items", [])):
        problems.append("[not_skills] must be a table, and its items a list of text values")
    else:
        facts.not_skills = [w for w in plain.get("items", []) if w.strip()]
    unknown = sorted(set(data) - {"skills", "numbers", "wording", "never_claim", "not_skills"})
    if unknown:
        problems.append(f"unknown sections {unknown}")
    if problems:
        raise _fail(Path(path), problems)
    return facts


def _load_numbers(sec: Any, facts: Facts, problems: list[str]) -> None:
    """numbers.allowed is a list (global) or a table keyed by role name ("*" is global)."""
    if not isinstance(sec, dict):
        problems.append("[numbers] must be a table")
        return
    vals = sec.get("allowed", [])
    if isinstance(vals, dict):
        for role, items in vals.items():
            if not _text_list(items):
                problems.append(f"numbers.allowed.{role} must be a list of text values")
            elif role == "*":
                facts.numbers_allowed = [v for v in items if v.strip()]
            else:
                facts.numbers_by_role[role] = [v for v in items if v.strip()]
    elif not _text_list(vals):
        problems.append("numbers.allowed must be a list of text values, or a table keyed by role name")
    else:
        facts.numbers_allowed = [v for v in vals if v.strip()]


def _load_never_claim(sec: Any, facts: Facts, problems: list[str]) -> None:
    """never_claim.items entries are text, or {name = "Kubernetes", aliases = ["K8s"]}."""
    if not isinstance(sec, dict):
        problems.append("[never_claim] must be a table")
        return
    items = sec.get("items", [])
    if not isinstance(items, list):
        problems.append("never_claim.items must be a list")
        return
    for i, it in enumerate(items):
        if isinstance(it, str):
            if it.strip():
                facts.never_claim.append(it)
        elif isinstance(it, dict) and _is_text(it.get("name")) and _text_list(it.get("aliases", [])) \
                and not set(it) - {"name", "aliases"}:
            facts.never_claim.append(it["name"])
            facts.never_claim_aliases[it["name"]] = [a for a in it.get("aliases", []) if a.strip()]
        else:
            problems.append(f'never_claim.items[{i}] must be text or {{name = "...", aliases = [...]}}')


# ---------------------------------------------------------------- shared helpers

def all_skill_terms(facts: Facts) -> list[tuple[str, Skill]]:
    return [(t, s) for s in facts.skills.values() for t in s.terms if t.strip()]


def work_summary_lines(work: dict[str, Any]) -> list[str]:
    """work[].summary as a list of lines: it may be one string or a list of strings."""
    value = work.get("summary")
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [v for v in value or [] if isinstance(v, str) and v.strip()]


def work_names(track: dict[str, Any]) -> list[str]:
    return [w["name"] for w in track.get("work", [])]


def resume_plain_text(resume: dict[str, Any]) -> str:
    """All the text of a resume as one string, for keyword searches."""
    b = resume.get("basics", {})
    parts = [b.get("name", ""), b.get("label", ""), b.get("rightToWork", ""), b.get("summary", "")]
    for s in resume.get("skills", []):
        parts.append(s.get("name", "") + ": " + ", ".join(s.get("keywords", [])))
    for w in resume.get("work", []):
        parts += [w.get("position", ""), w.get("name", ""), *work_summary_lines(w), *w.get("highlights", []),
                  ", ".join(w.get("techStack", []))]
    for p in resume.get("projects", []):
        parts += [p.get("name", ""), p.get("description", ""), *p.get("highlights", [])]
    for e in resume.get("education", []):
        parts += [e.get("institution", ""), e.get("studyType", ""), e.get("area", "")]
    for s in resume.get("sections", []):
        parts += [s["name"], *s["lines"]]
    return "\n".join(x for x in parts if x)
