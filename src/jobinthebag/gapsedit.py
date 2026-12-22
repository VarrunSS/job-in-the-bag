"""Answer the waiting gap topics one at a time, for the dashboard app, and take back the last answer.

`gaps.record` stores an answer, here and in the gap interview. This adds what a page needs: a refusal when what it
showed is out of date, one when a yes would change files an open step rests on, and an undo of both files and topic."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import bulletedit, fileedit, gaps, gapwrite, workflow
from jobinthebag.config import bullets_path, facts_path, load_profile
from jobinthebag.errors import JobInTheBagError
from jobinthebag.models import EXPORTED, NEEDS_REVIEW, READY
from jobinthebag.resume import model

SHOWN = 3   # gap texts for each topic


def _base(home: Path) -> str:
    return f"{workflow._sha(facts_path(home))}:{workflow._sha(bullets_path(home))}"


def current(home: Path, now: datetime) -> dict[str, Any]:
    """The waiting topics and what an answer may use, and `base`: the hash of both files, which a yes sends back."""
    home = Path(home)
    base = _base(home)   # before reading, so a change in between is caught at the save
    facts, tracks, data = model.load_facts(facts_path(home)), gapwrite.track_roles(home), gaps.overview(home, now)
    topics = [{"key": t["key"], "name": t["topic"], "status": t["status"], "jobs": len(t["jobs"]),
               "companies": list(dict.fromkeys(j["company"] for j in t["jobs"] if j["company"])),
               "texts": list(dict.fromkeys(t["texts"]))[:SHOWN]} for t in data["topics"]]
    skills = [{"name": s.name, "aliases": s.aliases, "roles": s.roles, "depth": s.depth, "depth_by_role": s.depth_by_role,
               "placement": s.placement} for s in facts.skills.values()]
    conn = gaps._connect(home)
    try:
        kept = gaps.last_answer(conn)
    finally:
        conn.close()
    can_undo = kept is not None and not _changed_since(home, kept)
    return {"base": base, "topics": topics, "untagged": len(data["untagged"]), "skills": skills,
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
    if out["bullets"]:
        roles = [b.role for b in model.load_bullets(bullets_path(home)) if b.id in out["bullets"]]
        parts.append(f"{'a bullet' if len(roles) == 1 else f'{len(roles)} bullets'} for {', '.join(dict.fromkeys(roles))}")
    return " and ".join(parts)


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
    if bullet is not None:
        if not isinstance(bullet, dict) or set(bullet) != {"role", "text"}:
            raise JobInTheBagError("a bullet needs its role and text")
        role, known = bullet["role"], gapwrite.find_skill(model.load_facts(facts_path(home)), names[0])
        out["bullets"] = [{"role": role, "text": bulletedit._clean_text(bullet["text"]),
                           "skills": [known.name if known else names[0]],
                           "tracks": [t for t, roles in gapwrite.track_roles(home).items() if role in roles]}]
    return out


def _check_waiting(conn: sqlite3.Connection, key: Any) -> None:
    row = conn.execute("SELECT name, status FROM gap_topics WHERE key = ?", (key,)).fetchone() if isinstance(key, str) else None
    if row is None or row["status"] not in ("open", "skipped"):
        what = f"{row['name']} was already answered" if row and row["status"] != gaps.MERGED else "that topic is no longer there"
        raise JobInTheBagError(f"{what}. Refresh to see what is waiting")


def _asked(conn: sqlite3.Connection, key: str) -> str:
    """The waiting resumes that asked for a topic, which only a new tailoring changes."""
    names = list(dict.fromkeys(j["company"] for j in gaps.may_improve(conn, [key], (NEEDS_REVIEW, READY, EXPORTED))
                               if j["company"]))
    if not names:
        return ""
    who = f"{', '.join(names[:3])} and {len(names) - 3} more" if len(names) > 3 else " and ".join(
        [x for x in (", ".join(names[:-1]), names[-1]) if x])
    return f". The resume{'s' if len(names) > 1 else ''} for {who} can use it once you tailor {'them' if len(names) > 1 else 'it'} again"


def save(home: Path, base: Any, changes: Any, now: datetime) -> str:
    """Store one answer: {"topic": "<key>", "answer": "no" | "skip"}, or "yes" with "skill": {"name", "roles",
    "depth"} and "bullet": {"role", "text"} or null. Raises JobInTheBagError, changing nothing, on any problem."""
    home = Path(home)
    kind = changes.get("answer") if isinstance(changes, dict) else None
    keys = {"topic", "answer", "skill", "bullet"} if kind == "yes" else {"topic", "answer"}
    if kind not in ("yes", "no", "skip") or set(changes) != keys:
        raise JobInTheBagError("send one answer: yes, no or skip")
    conn = gaps._connect(home)
    try:
        _check_waiting(conn, changes["topic"])
        result: dict[str, Any] = {"answer": kind}
        if kind == "yes":
            fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
            if base != _base(home):
                raise JobInTheBagError("your facts or bullets changed after this page loaded. Refresh, then answer again")
            result = _yes(home, changes)
        out = gaps.record(home, changes["topic"], result, now)
        if not gaps.untagged(conn) and all(t["status"] != "open" for t in gaps.list_topics(conn)):
            gaps.set_last_interview(conn, now)   # nothing new is left to ask
        if kind == "no":
            return f"saved: no to {out['topic']}. It is not asked again"
        if kind == "skip":
            return f"skipped {out['topic']} for now"
        kept = gaps.last_answer(conn)
        wrote = _wrote(home, kept) if kept else ""
        return (f"saved: yes to {out['topic']}" + (f", with {wrote}{_asked(conn, changes['topic'])}" if wrote
                                                   else ". Your facts had it already"))
    finally:
        conn.close()


# ---------------------------------------------------------------- undo

def _paths(home: Path) -> dict[str, Path]:
    return {"bullets": bullets_path(home), "facts": facts_path(home)}


def _changed_since(home: Path, kept: dict[str, Any]) -> list[str]:
    """The files that are not as a yes left them. Both count: a bullet added since may rest on the skill it added."""
    return [p.name for k, p in _paths(home).items() if kept["wrote"]
            and (workflow._sha(p) != kept["files"][k] or (k in kept["wrote"] and not fileedit.can_undo(home, p, kept["files"][k])))]


def _undo_text(home: Path, kept: dict[str, Any]) -> str:
    """What an undo would do, for the question it asks first."""
    wrote = _wrote(home, kept)
    used = bulletedit._used_by(home)
    waiting = list(dict.fromkeys(c for b in kept["bullets"] for c in used.get(b, [])))
    said = "skip of" if kept["answer"] == "skip" else f"{kept['answer']} to"
    return (f"This takes back your {said} {kept['topic']}, {f'with {wrote}, ' if wrote else ''}and asks about it again."
            + (f" (The resume waiting for {', '.join(waiting)} uses the bullet.)" if waiting else ""))


def undo(home: Path, now: datetime) -> str:
    """Take back the last answer: the topic waits again, and the files a yes wrote are as they were before it."""
    home = Path(home)
    conn = gaps._connect(home)
    try:
        conn.execute("BEGIN IMMEDIATE")   # before the files change, so a busy database refuses the whole undo
        kept = gaps.last_answer(conn)
        if kept is None:
            raise JobInTheBagError("there is nothing to undo")
        changed = _changed_since(home, kept)
        if changed:
            raise JobInTheBagError(f"your {' and '.join(changed)} changed after that answer, so undo would lose the later change")
        if kept["wrote"]:
            fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
            fileedit.put_all_back([(p, fileedit.check_undo(home, p)) for k, p in _paths(home).items() if k in kept["wrote"]])
        gaps.take_back(conn, kept)
        return f"undone: {kept['topic']} is waiting for an answer again"
    finally:
        conn.close()
