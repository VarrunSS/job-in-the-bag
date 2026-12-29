"""The main resume in the dashboard app: what the My resume page shows, one change at a time, and one undo.

The bullets stay in bullets.toml; the main resume lists which of them it shows. A change here is for resumes made from
now on: what is already tailored keeps the main resume it was made from (`workflow.keep_all`)."""
from __future__ import annotations

import copy
import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import bulletedit, fileedit, mydata, skillask, tomledit, workflow
from jobinthebag.config import bullets_path, facts_path, load_profile, profile_path, track_docx_path, track_json_path
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import docx_template, model, tracer
from jobinthebag.resume.base import SECTION, by_id, fill, lines, out_of_step
from jobinthebag.resume.look import chosen
from jobinthebag.resume.render import SECTION_LABELS, contact_items, section_keys, section_label, summary_lines

BY = "resume-"      # the backups of this page, apart from those of the pages that edit the same files
MOST_ENTRIES, MOST_LINES = 40, 40
SHORT, LONG = 200, 600
MOST_SUMMARY = 1500
_COMMENT = "# added in the dashboard app on "
_ENTRIES = ("projects", "education")      # they are left out of the file when the last entry goes

Track = dict[str, Any]


@dataclass
class _Edit:
    """One save while it is worked out: the track and the texts of the other files, before and as they will be."""
    home: Path
    name: str                          # the track's name in profile.toml
    track: Track
    bank: list[model.Bullet]
    facts: model.Facts
    now: datetime
    texts: dict[Path, str] = field(default_factory=dict)     # path -> the new text, for a file other than the track
    warnings: list[str] = field(default_factory=list)
    word: str = ""                     # the part of a Word file this change puts out of step

    def text(self, path: Path) -> str:
        return self.texts.get(path) or fileedit.read(path).decode("utf-8")

    @property
    def companies(self) -> list[str]:
        return model.work_names(self.track)


# ---------------------------------------------------------------- what the page shows

def _files(home: Path) -> list[Path]:
    """Every file a save here may change, the main resume first."""
    return [track_json_path(home, load_profile(home).tracks[0]), bullets_path(home), facts_path(home), profile_path(home)]


def _word_import(home: Path) -> str:
    """Which import of a Word file is in use, or "" when there is none."""
    return docx_template.import_id(track_docx_path(home, load_profile(home).tracks[0]))


def _job(w: dict[str, Any], bank: list[model.Bullet]) -> dict[str, Any]:
    return {"company": w["name"], "position": w["position"], "location": w.get("location") or "", "start": w["startDate"],
            "end": w.get("endDate") or "", "context": summary_lines(w), "stack": w.get("techStack", []), "bullets": lines(w, bank)}


def _contact(basics: dict[str, Any]) -> dict[str, Any]:
    located = contact_items({"location": basics.get("location")})
    return {"name": basics["name"], "email": basics.get("email") or "", "phone": basics.get("phone") or "",
            "place": located[0][0] if located else "", "links": [t for t, _ in contact_items({k: basics.get(k) or [] for k in ("url", "profiles")})],
            "authorization": basics.get("rightToWork") or ""}


def _skill_group(s: dict[str, Any]) -> dict[str, Any]:
    return {"name": s["name"], "keywords": s["keywords"]}


def _project(p: dict[str, Any]) -> dict[str, Any]:
    return {"name": p["name"], "description": p.get("description") or "", "lines": p.get("highlights", [])}


def _school(e: dict[str, Any]) -> dict[str, Any]:
    return {"institution": e["institution"], "subject": e.get("area") or "", "degree": e.get("studyType") or "",
            "start": e.get("startDate") or "", "end": e.get("endDate") or ""}


def _parts(track: Track, bank: list[model.Bullet]) -> dict[str, Any]:
    """The main resume in the parts the page edits."""
    b = track["basics"]
    return {
        "contact": _contact(b), "headline": b["label"], "summary": b["summary"],
        "skills": [_skill_group(s) for s in track.get("skills", [])],
        "jobs": [_job(w, bank) for w in track["work"]],
        "projects": [_project(p) for p in track.get("projects", [])],
        "education": [_school(e) for e in track.get("education", [])],
        "sections": [{"name": s["name"], "lines": s["lines"]} for s in track.get("sections", [])],
        "order": section_keys(track), "hidden": [k for k in section_keys(track) if k in (track.get("meta") or {}).get("hidden", [])]}


def current(home: Path) -> dict[str, Any]:
    """The main resume in parts, what may go into it, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    profile = load_profile(home)
    file = track_json_path(home, profile.tracks[0])
    at = workflow._sha(file)      # before reading, so a change in between is caught at the save
    track, bank, facts = model.load_track(file), model.load_bullets(bullets_path(home)), model.load_facts(facts_path(home))
    mine = [b for b in bank if b.role in model.work_names(track)]
    groups = {b.id: n for n, group in enumerate(tracer.wordings(mine)) for b in group}
    word, full = _word_import(home), fill(track, bank)
    try:
        undo_files = fileedit.group_undo(home, _files(home), BY)
    except JobInTheBagError:
        undo_files = []      # one of them changed since
    return {
        "base": at, "track": profile.tracks[0].name, "more_tracks": len(profile.tracks) > 1, **_parts(track, bank),
        "labels": {k: section_label(track, k) for k in SECTION_LABELS},
        "pages": round(tracer.estimate_pages(full, profile.export.paper, tracer.settled(full, profile.export.paper, chosen(profile.render))), 1),
        "known": [{"name": s.name, "roles": s.roles, "skills": not s.placement or "skills" in s.placement} for s in facts.skills.values()],
        "bank": [{"id": b.id, "role": b.role, "text": b.text, "group": groups[b.id]} for b in mine],
        "word": out_of_step(track, word) if word else None, "start_over": mydata.start_over(home),
        "can_undo": bool(undo_files), "last_save": _last_save(track, bank, undo_files) if undo_files else ""}


# ---------------------------------------------------------------- what was typed

def _need(ok: Any, why: str) -> None:
    if not ok:
        raise JobInTheBagError(why)


def _keys(value: Any, keys: str, what: str) -> dict[str, Any]:
    _need(isinstance(value, dict) and set(value) == set(keys.split()), f"{what} needs exactly these: {', '.join(keys.split())}")
    return value


def _line(value: Any, what: str, most: int = SHORT, need: bool = False) -> str:
    _need(isinstance(value, str), f"{what} must be text")
    text = " ".join(value.split())      # pasted text may be wrapped over lines
    _need(text or not need, f"{what} cannot be empty")
    _need(len(text) <= most, f"{what} can have at most {most} characters")
    _need(not any("\ud800" <= c <= "\udfff" for c in text), f"{what} has a broken character; type it again")
    return text


def _list(value: Any, what: str, most: int = LONG) -> list[str]:
    _need(isinstance(value, list), f"{what} must be a list")
    out = [t for t in (_line(v, what, most) for v in value) if t]
    _need(len(out) <= MOST_LINES, f"{what} can have at most {MOST_LINES} lines")
    return out


def _check(e: _Edit, texts: list[str], old: list[str]) -> None:
    """What no text of a resume may have. Text that was there already is only warned about."""
    for text in texts:
        found = tracer.fixed_text_problems(text, e.facts) if text else []
        if text in old:
            e.warnings += found
        else:
            skillask.refuse(found)


def _kept(sent: dict[str, Any], shown: dict[str, Any], key: str, check: Callable[[Any], Any]) -> Any:
    """What was sent for `key`. Its form is checked only when it is not what the page showed: old text never blocks a save."""
    return sent[key] if key in shown and sent[key] == shown[key] else check(sent[key])


def _dates(value: dict[str, Any], what: str, shown: dict[str, Any]) -> dict[str, str]:
    start, end = (_kept(value, shown, k, lambda v, k=k: _line(v, f"the {k} date")) for k in ("start", "end"))
    if shown and (start, end) == (shown["start"], shown["end"]):
        return {"startDate": start, "endDate": end}
    for key, d in (("start", start), ("end", end)):
        _need(not d or d == shown.get(key) or (model.DATE_RE.match(d) and 1 <= int((d.split("-") + ["1"])[1]) <= 12), f"write the dates of {what} as 2022-03 or 2022")
    short = min(len(start), len(end))
    dated = model.DATE_RE.match(start) and model.DATE_RE.match(end)
    _need(not dated or end[:short] >= start[:short], f"{what} ends before it starts")
    return {"startDate": start, "endDate": end}


def _put(entry: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """The entry with these keys set, and the empty ones left out. Its other keys stay as they are."""
    return {k: v for k, v in {**entry, **values}.items() if v or k not in values}


def _was(value: dict[str, Any], old: list[dict[str, Any]], used: set[int] | None = None) -> dict[str, Any]:
    """The entry of the file this one was, by its place there; an empty one when it is new."""
    was = value["was"]
    if was is None:
        return {}
    _need(type(was) is int and 0 <= was < len(old) and was not in (used or ()), "that entry could not be found. Refresh, then try again")
    if used is not None:
        used.add(was)
    return old[was]


def _entries(value: Any, keys: str, old: list[dict[str, Any]], what: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each entry sent, with the one in the file that it was."""
    _need(isinstance(value, list), f"{what} must be a list")
    _need(len(value) <= MOST_ENTRIES, f"a resume can have at most {MOST_ENTRIES} of these: {what}")
    used: set[int] = set()
    return [(sent, _was(sent, old, used)) for sent in (_keys(v, "was " + keys, what) for v in value)]


def _texts(node: Any) -> list[str]:
    return list(tracer._leaf_strings(node))


# ---------------------------------------------------------------- one change each: they set e.track, and return what was done

def _set_contact(e: _Edit, value: Any) -> str:
    sent, basics = _keys(value, "name email phone place links authorization", "your contact details"), e.track["basics"]
    old = _contact(basics)
    new = {k: _kept(sent, old, k, lambda v, k=k, what=what: _line(v, what, need=k == "name")) for k, what in (
        ("name", "your name"), ("email", "the email address"), ("phone", "the phone number"), ("place", "the place"),
        ("authorization", "your right to work"))} | {"links": _kept(sent, old, "links", lambda v: _list(v, "the links", SHORT))}
    _check(e, _texts(new), _texts(old))
    changed = {k: v for k, v in new.items() if v != old[k]}
    if "links" in changed:
        profiles, links = basics.get("profiles", []), list(new["links"])
        known = {p["url"]: p for p in profiles if p.get("url")}
        own = links.pop(0) if links and basics.get("url") else ""      # without a link of its own, all are profiles
        unseen = [p for p in profiles if not p.get("url")]             # the page does not show these
        basics = _put(basics, {"url": own, "profiles": [*(known.get(u) or {"url": u} for u in links), *unseen]})
    if "place" in changed:
        basics = _put(basics, {"location": {"city": new["place"]} if new["place"] else {}})
    names = {"name": "name", "email": "email", "phone": "phone", "authorization": "rightToWork"}
    e.track["basics"] = _put(basics, {names[k]: v for k, v in changed.items() if k in names})
    if "name" in changed:
        path = profile_path(e.home)
        e.texts[path] = tomledit.set_values(e.text(path), {("candidate", "name"): new["name"]})
    e.word = "contact"
    return "saved your contact details"


def _set_top(key: str, what: str, most: int) -> Callable[[_Edit, Any], str]:
    def act(e: _Edit, value: Any) -> str:
        text, old = _line(value, what, most, need=True), e.track["basics"][key]
        if text != " ".join(old.split()):
            approved = " ".join(b.text for b in e.bank)
            had = tracer.top_text_problems(old, e.facts, approved)
            found = tracer.top_text_problems(text, e.facts, approved)
            skillask.refuse([p for p in found if p not in had])
            e.warnings += found
            e.track["basics"][key] = text
        return f"saved {what}"
    return act


def _items_ok(e: _Edit, items: list[str], old: list[str], where: str, role: str = "") -> None:
    """Every item that is new on a skills line, or on the tech stack of `role`, is a skill the facts allow there."""
    lookup, place, bad = tracer.skill_lookup(e.facts), "tech_stack" if role else "skills", []
    for item in items:
        if item in old:
            continue
        terms, problems = tracer.resolve_item(item, lookup)
        bad += [f"{item} {p}" for p in problems]
        for t in terms:
            if t.skill.placement and place not in t.skill.placement:
                bad.append(f"your facts keep {t.skill.name} off {where}")
            elif role and not t.skill.allowed_in(role):
                bad.append(f"{t.skill.name} is not confirmed for {role} in your facts")
    skillask.refuse(bad)


def _set_skills(e: _Edit, value: Any) -> str:
    old = e.track.get("skills", [])
    had, out = [k for s in old for k in s["keywords"]], []
    for sent, was in _entries(value, "name keywords", old, "skills"):
        shown = _skill_group(was) if was else {}
        name = _kept(sent, shown, "name", lambda v: _line(v, "the name of a skill group", need=True))
        words = _kept(sent, shown, "keywords", lambda v: fileedit.words("Skills", v))
        _need(words, f"{name} needs at least one skill")
        _check(e, [name, *words], [*(s["name"] for s in old), *had])
        _items_ok(e, words, had, "skills lines")
        out.append({**was, "name": name, "keywords": words})
    _need(out, "a resume needs at least one group of skills")
    e.track["skills"] = out
    return "saved your skills"


def _set_entries(e: _Edit, key: str, entries: list[dict[str, Any]]) -> None:
    _check(e, _texts(entries), _texts(e.track.get(key, [])))
    if entries:
        e.track[key] = entries
    else:
        e.track.pop(key, None)
        _rekey(e.track, key, None)


def _set_projects(e: _Edit, value: Any) -> str:
    out = []
    for s, was in _entries(value, "name description lines", e.track.get("projects", []), "projects"):
        shown = _project(was) if was else {}
        out.append(_put(was, {"name": _kept(s, shown, "name", lambda v: _line(v, "the name of a project", need=True)),
                              "description": _kept(s, shown, "description", lambda v: _line(v, "the description", LONG)),
                              "highlights": _kept(s, shown, "lines", lambda v: _list(v, "the lines of a project"))}))
    _set_entries(e, "projects", out)
    return "saved your projects"


def _set_education(e: _Edit, value: Any) -> str:
    out = []
    for s, was in _entries(value, "institution subject degree start end", e.track.get("education", []), "education"):
        shown = _school(was) if was else {}
        name = _kept(s, shown, "institution", lambda v: _line(v, "the school or university", need=True))
        out.append(_put(was, {"institution": name, "area": _kept(s, shown, "subject", lambda v: _line(v, "the subject")),
                              "studyType": _kept(s, shown, "degree", lambda v: _line(v, "the degree")), **_dates(s, name, shown)}))
    _set_entries(e, "education", out)
    e.word = "education"
    return "saved your education"


def _meta(track: Track, **values: Any) -> None:
    """Set these in `meta`; an empty one is left out, and so is an empty `meta`."""
    meta = _put(track.get("meta") or {}, values)
    if meta:
        track["meta"] = meta
    else:
        track.pop("meta", None)


def _rekey(track: Track, old: str, new: str | None) -> None:
    """A section got another name, or went: its place in the order and whether it is hidden go with it."""
    stays = old in section_keys(track)      # another section with that name
    meta = track.get("meta") or {}
    for key in ("order", "hidden"):
        if old in meta.get(key, []):
            kept = [x for k in meta[key] for x in ([k] if k != old else [*([old] if stays else []), *([new] if new else [])])]
            _meta(track, **{key: list(dict.fromkeys(kept))})
            meta = track.get("meta") or {}


def _set_section(e: _Edit, value: Any) -> str:
    sent, all_ = _keys(value, "was name lines", "a section"), e.track.setdefault("sections", [])
    was = _was(sent, all_)
    name = _kept(sent, was, "name", lambda v: _line(v, "the name of the section", 60, need=True))
    rows = _kept(sent, was, "lines", lambda v: _list(v, "a section"))
    _need(rows, f"{name} needs at least one line")
    others = [s["name"].casefold() for i, s in enumerate(all_) if i != sent["was"]]
    _need(name == was.get("name") or name.casefold() not in others, f"you already have a section called {name}")
    _check(e, [name, *rows], _texts(all_))
    new = {**was, "name": name, "lines": rows}
    if was:
        all_[sent["was"]] = new
        if name != was["name"]:
            _rekey(e.track, SECTION + was["name"], SECTION + name)
    else:
        all_.append(new)
    e.word = "sections"
    return f"saved {name}"


def _remove_section(e: _Edit, value: Any) -> str:
    gone = _was({"was": value if value is not None else -1}, e.track.get("sections", []))
    e.track["sections"].pop(value)
    if not e.track["sections"]:
        del e.track["sections"]
    _rekey(e.track, SECTION + gone["name"], None)
    e.word = "sections"
    return f"removed {gone['name']}"


def _arrange(e: _Edit, value: Any) -> str:
    sent, keys = _keys(value, "order hidden", "the arrangement"), section_keys(e.track)
    order, hidden = sent["order"], sent["hidden"]
    same = isinstance(order, list) and isinstance(hidden, list) and all(isinstance(k, str) for k in order + hidden)
    _need(same and sorted(order) == sorted(keys) and set(hidden) <= set(keys), "your sections changed. Refresh, then arrange them again")
    fixed = [k for k in hidden if k in model.ALWAYS_SHOWN]
    _need(not fixed, f"{section_label(e.track, fixed[0]) if fixed else ''} cannot be hidden: every resume has it")
    _meta(e.track, order=[], hidden=[k for k in order if k in hidden])
    if order != section_keys(e.track):      # the usual order needs no note of it
        _meta(e.track, order=order)
    e.word = "order"
    return "saved the order of your sections"


# ---------------------------------------------------------------- jobs

_JOB = "company position location start end context"


def _find(e: _Edit, company: Any) -> dict[str, Any]:
    w = next((w for w in e.track["work"] if w["name"] == company), None)
    if w is None:
        raise JobInTheBagError(f"{company} is not a company on your resume. Refresh, then try again")
    return w


def _job_values(e: _Edit, sent: dict[str, Any], company: str, old: dict[str, Any]) -> dict[str, Any]:
    shown = _job(old, []) if old else {}
    out = {"position": _kept(sent, shown, "position", lambda v: _line(v, "the job title", need=True)),
           "location": _kept(sent, shown, "location", lambda v: _line(v, "the location")), **_dates(sent, company, shown),
           "summary": _kept(sent, shown, "context", lambda v: _list(v, "the context lines"))}
    _need(out["startDate"], f"{company} needs a start date, such as 2022-03")
    _check(e, _texts(out), _texts(old))
    if out["summary"] == summary_lines(old):
        out["summary"] = old.get("summary")
    elif len(out["summary"]) == 1:
        out["summary"] = out["summary"][0]
    return out


def _by_date(work: list[dict[str, Any]], job: dict[str, Any]) -> None:
    """Put a job before the first one that started earlier: the newest comes first."""
    at = next((i for i, w in enumerate(work) if w["startDate"] < job["startDate"]), len(work))
    work.insert(at, job)


def _set_job(e: _Edit, value: Any) -> str:
    sent = _keys(value, _JOB, "a job")
    old, work = _find(e, sent["company"]), e.track["work"]
    new = _put(old, _job_values(e, sent, old["name"], old))
    if new["startDate"] == old["startDate"]:
        work[work.index(old)] = new
    else:
        work.remove(old)
        _by_date(work, new)
    if new != old:
        e.word = "jobs"
    return f"saved {old['name']}"


def _set_stack(e: _Edit, value: Any) -> str:
    sent = _keys(value, "company list", "a tech stack line")
    w = _find(e, sent["company"])
    old, items = w.get("techStack", []), sent["list"]
    if items != old:
        items = fileedit.words("The tech stack", items)
        _check(e, items, old)
        _items_ok(e, items, old, "tech stack lines", w["name"])
    e.track["work"][e.track["work"].index(w)] = _put(w, {"techStack": items})
    return f"saved the tech stack line of {w['name']}"


def _stack_asks(e: _Edit, value: dict[str, Any]) -> list[dict[str, Any]]:
    """What to ask about the skills that keep this line from being saved."""
    role, lookup, out = value["company"], tracer.skill_lookup(e.facts), []
    for item in fileedit.words("The tech stack", value["list"]):
        if item in _find(e, role).get("techStack", []):
            continue
        terms, problems = tracer.resolve_item(item, lookup)
        if problems and not re.search(r"[()]| / ", item):      # one of several names in an item is not asked about
            out.append({"word": item, "name": item[0].upper() + item[1:] if item.islower() else item, "kind": "new", "at": []})
        out += [{"word": item, "name": t.skill.name, "kind": "role", "at": t.skill.roles} for t in terms if not t.skill.allowed_in(role)]
    return [{**a, "role": role, "can_skip": False, "roles": e.companies} for a in out] if len(out) <= skillask.MAX_LEARN else []


def _stack_learned(e: _Edit, value: Any, items: list[dict[str, Any]], names: list[str]) -> dict[str, Any]:
    """The line with each new skill as the facts now call it. One that can be read as it was typed stays."""
    lookup, said = tracer.skill_lookup(e.facts), {i["word"]: n for i, n in zip(items, names, strict=True) if n}
    return {**value, "list": [said[x] if x in said and tracer.resolve_item(x, lookup)[1] else x for x in fileedit.words("The tech stack", value["list"])]}


def _add_job(e: _Edit, value: Any) -> str:
    sent = _keys(value, _JOB, "a job")
    company = _line(sent["company"], "the company", need=True)
    _need(company.casefold() not in [n.casefold() for n in e.companies],
          f"{company} is already on your resume. For a second job there, add the year to the name")
    _check(e, [company], [])
    _by_date(e.track["work"], _put({"name": company}, _job_values(e, sent, company, {})) | {"bullets": []})
    e.word = "jobs"
    return f"added {company}"


def _remove_job(e: _Edit, value: Any) -> str:
    gone = _find(e, value)
    _need(len(e.track["work"]) > 1, "a resume needs at least one job")
    company, path = gone["name"], bullets_path(e.home)
    text = e.text(path)
    if company in model.load_most(path).get(e.name, {}):
        text, _ = bulletedit.set_most(text, path, {e.name: {company: None}}, {e.name: e.companies})
    e.track["work"].remove(gone)
    at = [i for i, b in enumerate(e.bank) if b.role == company] if company not in _other_companies(e.home) else []
    _need(len(at) < len(e.bank), f"all your bullets are for {company}, and the bank needs at least one. Add a bullet for another job first")
    for i in reversed(at):
        text = tomledit.remove_table(text, ("bullet", i), bulletedit._OWN_COMMENTS)
    e.texts[path] = text
    e.word = "jobs"
    return f"removed {company}" + (f" and its {_count(len(at))}" if at else "")


def _count(n: int) -> str:
    return "1 bullet" if n == 1 else f"{n} bullets"


def _other_companies(home: Path) -> set[str]:
    """The companies on the user's other tracks."""
    out: set[str] = set()
    for t in load_profile(home).tracks[1:]:
        try:
            out |= set(model.work_names(model.load_track(track_json_path(home, t))))
        except ResumeError:
            continue
    return out


def _set_bullets(e: _Edit, value: Any) -> str:
    sent = _keys(value, "company list", "the bullets of a job")
    w = _find(e, sent["company"])
    _need(isinstance(sent["list"], list), "the bullets must be a list")
    own = [line["text"] for line in lines(w, e.bank) if not line["id"]]
    ids = {b.id: b for b in e.bank}
    for entry in sent["list"]:
        if isinstance(entry, dict):
            _need(set(entry) == {"text"} and entry["text"] in own, "a new bullet is written in Bullets, and then chosen here")
            continue
        _need(isinstance(entry, str) and entry in ids, "one of these bullets is not in Bullets any more. Refresh, then try again")
        _need(ids[entry].role == w["name"], f"that bullet is for {ids[entry].role}, not {w['name']}")
        _need(sent["list"].count(entry) == 1, "the same bullet is there twice")
    w["bullets"] = sent["list"]
    return f"saved the bullets of {w['name']}"


# ---------------------------------------------------------------- saving

_CHANGES: dict[str, Callable[[_Edit, Any], str]] = {
    "contact": _set_contact, "headline": _set_top("label", "the headline", SHORT), "summary": _set_top("summary", "the summary", MOST_SUMMARY),
    "skills": _set_skills, "projects": _set_projects, "education": _set_education, "section": _set_section,
    "remove_section": _remove_section, "arrange": _arrange, "job": _set_job, "add_job": _add_job, "remove_job": _remove_job,
    "stack": _set_stack, "bullets": _set_bullets}
_ASKS = ("headline", "summary", "stack")      # their unknown skills are asked about


def _with_skills(start: Callable[[], _Edit], kind: str, value: Any, learn: Any) -> tuple[_Edit, str]:
    """The headline, summary or a tech stack line, with the skills the user confirmed for it."""
    path, stack = facts_path(start().home), kind == "stack"
    role = _keys(value, "company list", "a tech stack line")["company"] if stack else ""

    def learned(items: list[dict[str, Any]]) -> tuple[_Edit, str]:
        e = start()
        after, e.facts, names = skillask.learn(e.text(path), path, e.facts, items, role, set(e.companies), f"{_COMMENT}{e.now:%Y-%m-%d}")
        e.texts[path] = after
        new = _stack_learned(e, value, items, names) if stack else \
            skillask.with_learned(_line(value, f"the {kind}", MOST_SUMMARY, need=True), [], items, names)[0]
        said, plain = ", ".join(n for n in names if n), ", ".join(skillask.plain_words(items))
        return e, (_CHANGES[kind](e, new) + (f". Also added {said} to your skills" if said else "")
                   + (f". {plain} will not be asked about again" if plain else ""))
    if learn is not None:
        return learned(skillask.check_learn(learn))
    e = start()
    try:
        return e, _CHANGES[kind](e, value)
    except skillask.Refused as problem:
        asks = _stack_asks(e, value) if stack else skillask.questions(_line(value, kind, MOST_SUMMARY), [], e.facts, "", " ".join(b.text for b in e.bank), problem.problems, e.companies)
        skillask.ask_or_refuse(problem, asks, lambda items: learned([{**i, "roles": [role or e.companies[0]]} for i in items]) and None)
        raise


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Make one change, named by its key in `_CHANGES`; the headline, summary and tech stack may have "learn" beside them. Raises
    JobInTheBagError, leaving every file as it was, on a problem or when the main resume is not the one with hash `base`."""
    home = Path(home)
    kinds = set(changes) - {"learn"} if isinstance(changes, dict) else set()
    _need(len(kinds) == 1 and kinds <= set(_CHANGES), "send one change: " + ", ".join(_CHANGES))
    [kind] = kinds
    _need("learn" not in changes or kind in _ASKS, "skills can only be added with the headline, the summary or a tech stack line")
    profile = load_profile(home)
    fileedit.check_no_open_step(home, profile, now)
    path = track_json_path(home, profile.tracks[0])
    raw = fileedit.read_at(path, base)
    old, bank, facts = model.load_track(path), model.load_bullets(bullets_path(home)), model.load_facts(facts_path(home))
    before = {p: fileedit.read(p) for p in _files(home)[1:]}

    def start() -> _Edit:
        return _Edit(home, profile.tracks[0].name, copy.deepcopy(old), bank, facts, now)

    if kind in _ASKS:
        e, message = _with_skills(start, kind, changes[kind], changes.get("learn"))
    else:
        e = start()
        message = _CHANGES[kind](e, changes[kind])
    others = {p: t for p, t in e.texts.items() if t.encode("utf-8") != before[p]}
    if by_id(e.track, bank) == by_id(old, bank) and not others:
        return "no changes to save"
    track = by_id(e.track, bank)
    word = _word_import(home)
    if e.word and word:
        _meta(track, word={"import": word, "parts": list(dict.fromkeys([*out_of_step(track, word), e.word]))})
    skillask.refuse(model.track_problems(track))
    if bullets_path(home) in others:
        model.bullets_from(tomllib.loads(others[bullets_path(home)]), bullets_path(home))      # as every other command will read it
    workflow.keep_all(home)
    files = [(path, raw, json.dumps(track, ensure_ascii=False, indent=2) + "\n"), *((p, before[p], t) for p, t in others.items())]
    fileedit.replace_all(home, files, BY)
    fileedit.forget_others(home, _files(home), [p for p, _, _ in files], BY)
    warned = "; ".join(dict.fromkeys(e.warnings))
    return message + (f"\nwarning: it still has a problem it had before: {warned}" if warned else "")


# ---------------------------------------------------------------- undo

_NAMES = {"contact": "your contact details", "headline": "the headline", "summary": "the summary", "skills": "your skills",
          "projects": "your projects", "education": "your education", "sections": "your other sections"}


def _last_save(track: Track, bank: list[model.Bullet], files: list[tuple[Path, Path]]) -> str:
    """What an undo would do, for the question it asks first."""
    backup = {p.name: b for p, b in files}
    try:
        old_bank = model.load_bullets(backup["bullets.toml"]) if "bullets.toml" in backup else bank
        old, new = _parts(model.load_track(files[0][1]), old_bank), _parts(track, bank)
        learned = ""
        if "facts.toml" in backup:
            path = next(p for p, _ in files if p.name == "facts.toml")
            now, then = model.load_facts(path), model.load_facts(backup["facts.toml"])
            skills = [n for n, s in now.skills.items() if then.skills.get(n) != s]
            words = [w for w in now.not_skills if w not in then.not_skills]
            learned = (f" It also takes back {', '.join(skills)} in your facts." if skills else "") + \
                      (f" It also asks about {', '.join(words)} again." if words else "")
    except ResumeError:
        return ""
    then_jobs, now_jobs = ({j["company"]: j for j in p["jobs"]} for p in (old, new))
    for company, j in then_jobs.items():
        if company not in now_jobs:
            return f"This brings back {company}" + (f" and its {_count(len(j['bullets']))} on your resume." if j["bullets"] else ".")
        if j != now_jobs[company]:
            return f"This puts {company} back as it was.{learned}"
    added = [c for c in now_jobs if c not in then_jobs]
    if added:
        return f"This takes away {added[0]}, which you added."
    changed = [what for key, what in _NAMES.items() if old[key] != new[key]]
    if changed:
        return f"This puts {changed[0]} back as {'it was' if changed[0].startswith('the ') else 'they were'}.{learned}"
    return "This puts the order of your sections back as it was."


def undo(home: Path, now: datetime) -> str:
    """Take back the last save made here, with what it changed in the other files."""
    home = Path(home)
    files = fileedit.group_undo(home, _files(home), BY)
    _need(files, "there is nothing to undo")
    fileedit.check_no_open_step(home, load_profile(home), now)
    workflow.keep_all(home)
    fileedit.put_all_back(files)
    return "undone: your resume is as it was before the last save"
