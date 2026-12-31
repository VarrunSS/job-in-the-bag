"""Add, change, merge, delete and undo bullets of bullets.toml, one change at a time, for the dashboard app.

A bullet gets the same checks as one from the gap interview. When a bullet is edited, its text is checked in full
if it changed. What did not change is not a reason to refuse: an old problem there comes back as a warning."""
from __future__ import annotations

import json
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import fileedit, gapwrite, skillask, tomledit, workflow
from jobinthebag.config import bullets_path, facts_path, load_profile, track_docx_path, track_json_path
from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume import fit, model
from jobinthebag.resume.base import by_id, fill, lines
from jobinthebag.resume.look import chosen
from jobinthebag.resume.tracer import source_text_problems, wordings
from jobinthebag.resume.validate import validate_profile_data

MAX_TEXT = 1000
PAIR = "pair-"   # a bullet saved with a new skill: only `undo` here takes it back, both files at once
EDITABLE = ("text", "tags", "skills", "tracks")   # not the role: plans hold bullets by role
MOST_COMMENT = "# the most bullets of each company on one resume"
_OWN_COMMENTS = ("# added in the dashboard app on ", gapwrite.OWN_COMMENT)


def current(home: Path) -> dict[str, Any]:
    """The bullets and what a new one may use, and `base`: the file's hash, which a save sends back."""
    home = Path(home)
    path = bullets_path(home)
    base = workflow._sha(path)   # before reading, so a change in between is caught at the save
    bank, facts, tracks = model.load_bullets(path), model.load_facts(facts_path(home)), gapwrite.track_roles(home)
    names = dict.fromkeys([r for roles in tracks.values() for r in roles] + [b.role for b in bank])
    roles = []
    for role in names:
        on = [t for t, has in tracks.items() if role in has]
        skills = [s.name for s in facts.skills.values()
                  if s.allowed_in(role) and s.depth_in(role) == "strong" and not s.placement] if on else []
        roles.append({"name": role, "tracks": on, "skills": sorted(skills, key=str.casefold)})
    bullets = [{"id": b.id, "role": b.role, "text": b.text, "skills": b.skills, "tags": b.tags, "tracks": b.tracks}
               for b in bank]
    return {"base": base, "roles": roles, "bullets": bullets, "limits": limits(home, bank),
            "groups": [[b.id for b in g] for g in wordings(bank)], "fresh": _fresh(home, base, bank),
            "can_undo": fileedit.can_undo(home, path, base) or _pair(home, base), "last_save": _last_save(home, base, bank)}


def _pair(home: Path, base: str) -> bool:
    """Did the last save change the bullets and the facts together, with neither changed since?"""
    return (fileedit.can_undo(home, bullets_path(home), base, PAIR)
            and fileedit.can_undo(home, facts_path(home), workflow._sha(facts_path(home)), PAIR))


def _fresh(home: Path, base: str, bank: list[model.Bullet]) -> str:
    """The bullet the last save added or changed, here or in a gap answer, or ""."""
    for by in ("", PAIR, gapwrite.BACKUPS):
        try:
            old = {b.id: b for b in model.load_bullets(fileedit.last_text(home, bullets_path(home), base, by))}
        except ResumeError:
            continue
        ids = [b.id for b in bank if b != old.get(b.id)]
        return ids[0] if len(ids) == 1 else ""
    return ""


def limits(home: Path, bank: list[model.Bullet]) -> dict[str, dict[str, Any]]:
    """For each track: the limits set, what fits 2 pages, how long a resume can get with the limits set, and whether the
    track has a template of its own, whose layout the estimate does not know."""
    profile, most, out = load_profile(home), model.load_most(bullets_path(home)), {}
    for t in profile.tracks:
        try:
            track = fill(model.load_track(track_json_path(home, t)), bank)
        except ResumeError:
            continue
        mine, paper = most.get(t.name, {}), profile.export.paper
        out[t.name] = {"most": mine, "fits": fit.recommend(track, bank, t.name, paper, chosen(profile.render)),
                       "pages": round(fit.longest_pages(track, bank, t.name, mine, paper, chosen(profile.render)), 1),
                       "template": profile.render.template == "auto" and track_docx_path(home, t).is_file()}
    return out


def _last_save(home: Path, base: str, bank: list[model.Bullet]) -> str:
    """What an undo would do, for the question it asks first."""
    if not _pair(home, base):
        return _undoes(fileedit.last_text(home, bullets_path(home), base), bank)
    path = facts_path(home)
    now, old = model.load_facts(path), model.load_facts(fileedit.last_text(home, path, workflow._sha(path), PAIR))
    new = [n for n in now.skills if n not in old.skills]
    changed = [n for n, s in now.skills.items() if n in old.skills and s != old.skills[n]]
    plain = [w for w in now.not_skills if w not in old.not_skills]
    return (_undoes(fileedit.last_text(home, bullets_path(home), base, PAIR), bank)
            + (f" It also takes {', '.join(new)} out of your facts." if new else "")
            + (f" It also puts {', '.join(changed)} back as it was in your facts." if changed else "")
            + (f" It also asks about {', '.join(plain)} again." if plain else ""))


def _undoes(before: Path, bank: list[model.Bullet]) -> str:
    try:
        old = {b.id: b for b in model.load_bullets(before)}
    except ResumeError:
        return ""
    new = {b.id: b for b in bank}
    if old == new:
        return "This puts your bullet limits back as they were."
    gone = [b for i, b in old.items() if i not in new]
    if len(gone) > 1 or (gone and any(b.id in old and b != old[b.id] for b in bank)):
        return f"This brings back the {len(gone) + 1} wordings you merged for {gone[0].role}."
    for b in bank:
        if b.id not in old:
            return f"This takes away the bullet you added to {b.role}: {b.text}"
        if b != old[b.id]:
            return f"This puts back the bullet of {b.role} you changed. It now says: {b.text}"
    return next((f"This brings back a bullet of {b.role} that the last save took out: {b.text}" for b in gone), "")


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


def _add(home: Path, text: str, bank: list[model.Bullet], value: Any, facts: model.Facts, now: datetime) -> tuple[str, str]:
    new = _clean(value, ("role", *EDITABLE))
    new = {"role": new["role"], **{k: _clean_one(k, new[k]) for k in EDITABLE}}
    if not isinstance(new["role"], str):
        raise JobInTheBagError("a bullet needs its role")
    skillask.refuse(_list_problems(home, new, facts, bank)
            + source_text_problems(new["text"], facts, new["role"], " ".join(b.text for b in bank)))
    message = f"added a bullet to {new['role']}"
    if any(len(g) > 1 and any(b.id == "" for b in g) for g in wordings([*bank, model.Bullet(id="", **new)])):
        message += ". It looks like another wording of one you have, so the two are shown together"
    entry = {"id": gapwrite.new_bullet_id("app", now, gapwrite.taken_ids(bank)), **new}
    return (tomledit.add_table(text, ("bullet",), entry, f"{_OWN_COMMENTS[0]}{now:%Y-%m-%d}", many=True), message)


def _index(bank: list[model.Bullet], bullet_id: Any) -> int:
    for i, b in enumerate(bank):
        if b.id == bullet_id:
            return i
    raise JobInTheBagError("that bullet is not in your bullet bank")


def _edit(home: Path, text: str, bank: list[model.Bullet], value: Any, facts: model.Facts, now: datetime) -> tuple[str, str]:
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
    before = _list_problems(home, {"role": role, **old}, facts, others)
    after = _list_problems(home, {"role": role, **new}, facts, others)
    wording = source_text_problems(new["text"], facts, role, " ".join(b.text for b in bank))
    skillask.refuse([p for p in after if p not in before] + (wording if "text" in changes else []))
    if not new["tracks"]:   # tracks are optional in the file
        after = [p for p in after if p != gapwrite.NO_TRACK]
    message = f"changed a bullet of {role}"
    if after or wording:
        message += "\nwarning: it still has a problem it had before: " + "; ".join(dict.fromkeys(after + wording))
    return tomledit.set_table(text, ("bullet", i), changes), message


def _merge(home: Path, text: str, bank: list[model.Bullet], value: Any, facts: model.Facts, now: datetime) -> tuple[str, str]:
    """One bullet in place of several wordings of it. The first keeps its id and its place in the file."""
    sent = _clean(value, ("ids", *EDITABLE))
    ids = sent["ids"]
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids) or len(ids) < 2:
        raise JobInTheBagError("choose at least two wordings to merge")
    at = sorted(_index(bank, i) for i in ids)
    olds, others = [bank[i] for i in at], [b for i, b in enumerate(bank) if i not in at]
    role = olds[0].role
    if any(b.role != role for b in olds):
        raise JobInTheBagError("only bullets of the same role can be merged")
    new = {k: _clean_one(k, sent[k]) for k in EDITABLE}
    before = {p for b in olds for p in _list_problems(home, vars(b), facts, others)}
    wording = source_text_problems(new["text"], facts, role, " ".join(b.text for b in bank))
    known = any(new["text"] == " ".join(b.text.split()) for b in olds)   # an old problem is no reason to refuse
    skillask.refuse([p for p in _list_problems(home, {"role": role, **new}, facts, others) if p not in before] + ([] if known else wording))
    message = f"merged {len(ids)} wordings into one bullet of {role}"
    if known and wording:
        message += "\nwarning: it still has a problem it had before: " + "; ".join(dict.fromkeys(wording))
    for i in reversed(at[1:]):
        text = tomledit.remove_table(text, ("bullet", i), _OWN_COMMENTS)
    # so that a main resume that shows one of the others goes on to show this one
    new["merged"] = list(dict.fromkeys([*olds[0].merged, *(i for b in olds[1:] for i in (b.id, *b.merged))]))
    changes = {k: v for k, v in new.items() if v != getattr(olds[0], k)}
    return tomledit.set_table(text, ("bullet", at[0]), changes), message


def set_most(text: str, path: Path, value: Any, tracks: dict[str, list[str]]) -> tuple[str, str]:
    """Set the limits in {track: {company: number, or None for no limit}}."""
    if not isinstance(value, dict) or not value or not all(isinstance(v, dict) and v for v in value.values()):
        raise JobInTheBagError("send the limit of at least one company")
    now, said = model.most_from(tomllib.loads(text), path), []
    for track, roles in value.items():
        for role, n in roles.items():
            if role not in tracks.get(track, []):
                raise JobInTheBagError(f"{role} is not a company on your resume")
            if n is not None and (type(n) is not int or not 1 <= n <= fit.MAX_MOST):
                raise JobInTheBagError(f"the limit for {role} must be a whole number from 1 to {fit.MAX_MOST}")
        change = {r: n for r, n in roles.items() if n != now.get(track, {}).get(r)}
        if not change:
            continue
        if track in now:
            text = tomledit.set_table(text, ("most", track), change)
        else:
            text = tomledit.add_table(text, ("most", track), change, MOST_COMMENT)
        said += [f"no limit for {r}" if n is None else f"at most {n} {'bullet' if n == 1 else 'bullets'} for {r}" for r, n in change.items()]
    if not said:
        return text, "no changes to save"
    return text, "saved: " + (said[0] if len(said) == 1 else f"the bullet limits of {len(said)} companies")


_WITH_SKILLS = {"add": _add, "edit": _edit, "merge": _merge}


def _role_of(kind: str, value: Any, bank: list[model.Bullet]) -> str:
    if not isinstance(value, dict) or not isinstance(value.get("text"), str) or not isinstance(value.get("skills"), list):
        raise JobInTheBagError("a bullet needs its text and its skills")
    if kind == "add":
        return str(value.get("role"))
    ids = value.get("ids")
    return bank[_index(bank, value.get("id") if kind == "edit" else ids[0] if isinstance(ids, list) and ids else None)].role


def _with_skills(home: Path, kind: str, value: Any, learn: Any, text: str, bank: list[model.Bullet],
                 now: datetime) -> tuple[str, str, str, str]:
    """One bullet added, edited or merged, with the skills the user confirmed: (bullets.toml, what was done, facts.toml
    as it was, facts.toml)."""
    path = facts_path(home)
    before, facts = fileedit.read(path).decode("utf-8"), model.load_facts(path)
    known = {r for roles in gapwrite.track_roles(home).values() for r in roles}

    def learned(items: list[dict[str, Any]]) -> tuple[str, model.Facts, list[str], dict[str, Any]]:
        after, more, names = skillask.learn(before, path, facts, items, _role_of(kind, value, bank), known,
                                            f"{_OWN_COMMENTS[0]}{now:%Y-%m-%d}")
        said, shows = skillask.with_learned(value["text"], fileedit.words("Skills", value["skills"]), items, names)
        return after, more, names, {**value, "text": said, "skills": shows}

    act = _WITH_SKILLS[kind]
    if learn is None:
        try:
            return (*act(home, text, bank, value, facts, now), before, before)
        except skillask.Refused as e:
            asks = skillask.questions(_clean_text(value["text"]), value["skills"], facts, _role_of(kind, value, bank),
                                      " ".join(b.text for b in bank), e.problems)

            def retry(items: list[dict[str, Any]]) -> None:
                _, more, _, one = learned(items)
                act(home, text, bank, one, more, now)
            skillask.ask_or_refuse(e, asks, retry)
    items = skillask.check_learn(learn)
    after, more, names, one = learned(items)
    text, message = act(home, text, bank, one, more, now)
    first, *rest = message.split("\n")
    said, plain = ", ".join(n for n in names if n), ", ".join(skillask.plain_words(items))
    first += f". Also added {said} to your skills" if said else ""
    first += f". {plain} will not be asked about again" if plain else ""
    return text, "\n".join([first, *rest]), before, after


def follow(home: Path, ids: set[str], now: datetime) -> None:
    """Before these bullets change: a main resume that shows one of them as text gets the ids of its bullets, so that the
    change reaches it. It reads the same as before. Refused while a scout run works from that resume."""
    profile, bank = load_profile(home), model.load_bullets(bullets_path(home))
    for t in profile.tracks:
        path = track_json_path(home, t)
        try:
            track = model.load_track(path)
        except ResumeError:
            continue      # a track without its own main resume
        if any(line["id"] in ids for w in track["work"] if "bullets" not in w for line in lines(w, bank)):
            fileedit.check_no_open_step(home, profile, now)
            fileedit._write(path, (json.dumps(by_id(track, bank), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Make one change: {"add": {...}}, {"edit": {"id", ...}}, {"merge": {"ids", ...}},
    {"delete": "<id>"} or {"most": {"<track>": {"<company>": number or None}}}. Beside add, edit and merge, "learn" may add skills the
    bullet names, or words that are not skills (see `skillask`). Raises JobInTheBagError, leaving the files as they were, on any problem."""
    home = Path(home)
    learn = changes.get("learn") if isinstance(changes, dict) and set(changes) & set(_WITH_SKILLS) else None
    if learn is not None:
        changes = {k: v for k, v in changes.items() if k != "learn"}
    if not isinstance(changes, dict) or len(changes) != 1 or not set(changes) <= {"add", "edit", "merge", "delete", "most"}:
        raise JobInTheBagError("send one bullet to add, edit, merge or delete")
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    path = bullets_path(home)
    raw = fileedit.read_at(path, base)
    text, bank = raw.decode("utf-8"), model.load_bullets(path)
    [(kind, value)] = changes.items()
    facts_before = facts_after = ""
    if kind in _WITH_SKILLS:
        text, message, facts_before, facts_after = _with_skills(home, kind, value, learn, text, bank, now)
    elif "most" in changes:
        text, message = set_most(text, path, changes["most"], gapwrite.track_roles(home))
    else:
        i = _index(bank, changes["delete"])
        if len(bank) == 1:
            raise JobInTheBagError("your bullet bank needs at least one bullet, so add another before deleting this one")
        text = tomledit.remove_table(text, ("bullet", i), _OWN_COMMENTS)
        message = f"deleted a bullet from {bank[i].role}"
    data = text.encode("utf-8")
    if data == raw:
        return message
    new = model.bullets_from(tomllib.loads(text), path)   # as every other command will read it
    after = {b.id: b.text for b in new}
    changed = {b.id for b in bank if after.get(b.id) != b.text}
    if facts_after == facts_before:
        workflow.keep_all(home)
        follow(home, changed, now)
        fileedit.replace(home, path, raw, text)
        return message
    was = {m for level, m in validate_profile_data(home) if level == "FAIL"}
    facts = model.facts_from(tomllib.loads(facts_after), facts_path(home))
    skillask.refuse([m for level, m in validate_profile_data(home, facts, new) if level == "FAIL" and m not in was])
    workflow.keep_all(home)
    follow(home, changed, now)
    fileedit.replace_all(home, [(facts_path(home), facts_before.encode("utf-8"), facts_after), (path, raw, text)], PAIR)
    return message


def undo(home: Path, now: datetime) -> str:
    """Put back bullets.toml as it was before the last save, and facts.toml with it when that save added a skill.
    Refused when that brings back a bullet with a skill the facts no longer confirm."""
    home = Path(home)
    path = bullets_path(home)
    by = PAIR if fileedit.can_undo(home, path, workflow._sha(path), PAIR) else ""
    files = [(p, fileedit.check_undo(home, p, by)) for p in ([facts_path(home)] if by else []) + [path]]
    backup = files[-1][1]
    fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    bank, facts = model.load_bullets(path), model.load_facts(files[0][1] if by else facts_path(home))
    back = [b for b in model.load_bullets(backup) if b not in bank]
    skillask.refuse(gapwrite.bullet_list_problems([vars(b) for b in back], facts, []))
    approved = " ".join(b.text for b in bank)
    wording = [p for b in back for p in source_text_problems(b.text, facts, b.role, approved)]
    workflow.keep_all(home)
    fileedit.put_all_back(files)
    return (f"undone: your bullets {'and facts ' if by else ''}are as they were before the last save"
            + (f"\nwarning: a bullet that came back has a problem: {'; '.join(dict.fromkeys(wording))}" if wording else ""))
