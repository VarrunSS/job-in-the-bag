"""Answer the waiting gap topics one at a time, for the dashboard app, and take back the last answer.

`gaps.record` stores an answer, here and in the gap interview. This adds what a page needs: a refusal when what it
showed is out of date, one when a yes would change files an open step rests on, and an undo of both files and topic."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import bulletedit, fileedit, gaps, gapwrite, workflow
from jobinthebag.config import bullets_path, facts_path, load_profile, work_dir
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model, picked
from jobinthebag.resume.tracer import wordings

SHOWN = 3   # gap texts for each topic


def _base(home: Path) -> str:
    return f"{workflow._sha(facts_path(home))}:{workflow._sha(bullets_path(home))}"


def current(home: Path, now: datetime) -> dict[str, Any]:
    """The waiting topics and what an answer may use, and `base`: the hash of both files, which a yes sends back."""
    home = Path(home)
    base = _base(home)   # before reading, so a change in between is caught at the save
    bank = model.load_bullets(bullets_path(home))
    facts, tracks, data = model.load_facts(facts_path(home)), gapwrite.track_roles(home), gaps.overview(home, now, include_all=True)
    topics = [{"key": t["key"], "name": t["topic"], "status": t["status"], "jobs": len(t["jobs"]),
               "companies": list(dict.fromkeys(j["company"] for j in t["jobs"] if j["company"])),
               "texts": list(dict.fromkeys(t["texts"]))[:SHOWN]} for t in data["topics"] if t["status"] in gaps.WAITING]
    yes = [{"key": t["key"], "name": t["topic"]} for t in data["topics"] if t["status"] == "yes"]
    skills = [{"name": s.name, "aliases": s.aliases, "roles": s.roles, "depth": s.depth, "depth_by_role": s.depth_by_role,
               "placement": s.placement} for s in facts.skills.values()]
    conn = gaps._connect(home)
    try:
        kept = gaps.last_answer(conn)
    finally:
        conn.close()
    can_undo = kept is not None and not _changed_since(home, kept)
    saw = next((b for b in bank if can_undo and b.id in [*kept["bullets"], *kept.get("changed", [])]), None)   # what the last answer wrote
    return {"base": base, "topics": topics, "answered": yes, "sorted": len(data["topics"]) - len(topics), "untagged": len(data["untagged"]), "skills": skills,
            "bullets": [{"id": b.id, "role": b.role, "text": b.text} for b in bank],
            "groups": [[b.id for b in g] for g in wordings(bank)], "saw": saw.id if saw else "", "saw_role": saw.role if saw else "",
            "roles": list(dict.fromkeys(r for roles in tracks.values() for r in roles)),
            "can_undo": can_undo, "last_save": _undo_text(home, kept) if can_undo else ""}


# ---------------------------------------------------------------- an answer

def _wrote(home: Path, out: dict[str, Any]) -> str:
    """What a yes put in the files, or ""."""
    parts = []
    if out["roles_added"]:
        parts.append(f"{', '.join(out['roles_added'])} added to the skill {out['skill']}")
    elif out["skill"] and "facts" in out["wrote"]:
        parts.append(f"the skill {out['skill']}")
    if out.get("learned"):
        parts.append(f"the {'skill' if len(out['learned']) == 1 else 'skills'} {', '.join(out['learned'])}")
    for ids, one, many in ((out["bullets"], "a bullet", "bullets"), (out.get("changed", []), "a changed bullet", "changed bullets")):
        if ids:   # an answer kept by an older version has no "changed"
            roles = [b.role for b in model.load_bullets(bullets_path(home)) if b.id in ids]
            parts.append(f"{one if len(roles) == 1 else f'{len(roles)} {many}'} for {', '.join(dict.fromkeys(roles))}")
    if out.get("not_skills"):
        parts.append(f"{', '.join(out['not_skills'])} marked as not {'a skill' if len(out['not_skills']) == 1 else 'skills'}")
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _yes(home: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """The answer as the gap interview would send it."""
    skill, bullet = changes["skill"], changes["bullet"]
    if not isinstance(skill, dict) or set(skill) != {"name", "roles", "depth"}:
        raise JobInTheBagError("a yes needs the skill's name, roles and depth")
    names = fileedit.words("The skill", [skill["name"]])
    if not names or not any(c.isalnum() for c in names[0]):
        raise JobInTheBagError("the skill needs a name")
    if not fileedit.words("The roles", skill["roles"]):
        raise JobInTheBagError("choose at least one role where you used it")
    if skill["depth"] not in gapwrite.DEPTHS:
        raise JobInTheBagError("the depth must be strong or working")
    out: dict[str, Any] = {"answer": "yes", "skill": {**skill, "name": names[0]}}
    if changes.get("learn") is not None:
        out["learn"] = changes["learn"]
    if bullet is not None:
        if not isinstance(bullet, dict) or set(bullet) not in ({"role", "text"}, {"id", "text"}):
            raise JobInTheBagError("a bullet needs its text, and its role or the id of the one to change")
        if "id" in bullet:
            return {**out, "bullets": [{"id": bullet["id"], "text": bulletedit._clean_text(bullet["text"])}]}
        role, known = bullet["role"], gapwrite.find_skill(model.load_facts(facts_path(home)), names[0])
        out["bullets"] = [{"role": role, "text": bulletedit._clean_text(bullet["text"]),
                           "skills": [known.name if known else names[0]],
                           "tracks": [t for t, roles in gapwrite.track_roles(home).items() if role in roles]}]
    return out


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Store one answer: {"topic": "<key>", "answer": "no" | "skip"}, or "yes" with "skill": {"name", "roles",
    "depth"} and "bullet": {"role", "text"}, {"id", "text"} to change one, or null. "learn" may add other skills the
    bullet names (see `skillask`). Or {"sort": {"<key>": "no" | "skip" | "used" | "open"}}: see `gaps.sort`. Raises JobInTheBagError, changing nothing, on any problem."""
    home = Path(home)
    if isinstance(changes, dict) and "sort" in changes:
        quick = changes["sort"]
        if len(changes) != 1 or not isinstance(quick, dict) or not quick or not all(a in gaps.SORTED for a in quick.values() if isinstance(a, str)) \
                or not all(isinstance(a, str) for a in quick.values()):
            raise JobInTheBagError("sort needs topics, each with no, skip, used or open")
        gaps.sort(home, quick, now)
        return f"sorted {len(quick)} topic{'' if len(quick) == 1 else 's'}"
    kind = changes.get("answer") if isinstance(changes, dict) else None
    keys = {"topic", "answer", "skill", "bullet"} if kind == "yes" else {"topic", "answer"}
    if kind not in ("yes", "no", "skip") or set(changes) - ({"learn"} if kind == "yes" else set()) != keys:
        raise JobInTheBagError("send one answer: yes, no or skip")
    conn = gaps._connect(home)
    try:
        key = gaps.waiting_topic(conn, changes["topic"])["key"]
        result: dict[str, Any] = {"answer": kind}
        if kind == "yes":
            fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
            if base != _base(home):
                raise JobInTheBagError("your facts or bullets changed after this page loaded. Refresh, then answer again")
            result = _yes(home, changes)
        out = gaps.record(home, key, result, now)
        gaps.set_all_asked(conn, now)
        if kind == "no":
            return f"saved: no to {out['topic']}. It is not asked again"
        if kind == "skip":
            return f"skipped {out['topic']} for now"
        wrote = _wrote(home, out)
        return (f"saved: yes to {out['topic']}" + (f", with {wrote}" if wrote
                                                   else ". Your facts had it already"))
    finally:
        conn.close()


# ---------------------------------------------------------------- undo

def _paths(home: Path) -> dict[str, Path]:
    return {"bullets": bullets_path(home), "facts": facts_path(home)}


def _changed_since(home: Path, kept: dict[str, Any]) -> list[str]:
    """The files that are not as a yes left them. Both count: a bullet added since may rest on the skill it added."""
    return [p.name for k, p in _paths(home).items() if kept["wrote"]
            and (workflow._sha(p) != kept["files"][k] or (k in kept["wrote"] and not fileedit.can_undo(home, p, kept["files"][k], gapwrite.BACKUPS)))]


def _undo_text(home: Path, kept: dict[str, Any]) -> str:
    """What an undo would do, for the question it asks first."""
    wrote = _wrote(home, kept)
    said = {"skip": "skip of", "used": "yes to"}.get(kept["answer"], f"{kept['answer']} to")
    return (f"This takes back your {said} {kept['topic']}, {f'with {wrote}, ' if wrote else ''}and asks about it again.")


def undo(home: Path, now: datetime) -> str:
    """Take back the last answer: the topic waits again, and the files a yes wrote are as they were before it."""
    home = Path(home)
    conn = gaps._connect(home)
    try:
        kept = gaps.last_answer(conn)
        if kept is None:
            raise JobInTheBagError("there is nothing to undo")
        changed = _changed_since(home, kept)
        if changed:
            raise JobInTheBagError(f"your {' and '.join(changed)} changed after that answer, so undo would lose the later change")
        if kept["wrote"]:
            fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
        if "bullets" in kept["wrote"]:
            picked.keep_all(work_dir(home), bullets_path(home), model.load_bullets(bullets_path(home)))
        gaps.lock(conn)
        if gaps.last_answer(conn) != kept:
            raise JobInTheBagError("your answers changed just now. Refresh, then try again")
        fileedit.put_all_back([(p, fileedit.check_undo(home, p, gapwrite.BACKUPS)) for k, p in _paths(home).items()
                               if k in kept["wrote"]], lambda: gaps.take_back(conn, kept))
        return f"undone: {kept['topic']} is waiting for an answer again"
    finally:
        conn.close()
