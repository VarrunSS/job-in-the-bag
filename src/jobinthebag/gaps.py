"""The gap store: the critic's gaps, merged into topics the gap interview asks about.

Gaps are kept until their job is forgotten (`jobinthebag forget`); a topic's status decides whether it is asked:
open, used and skipped topics are listed, yes and no topics are not. "used" is a yes given while sorting in the app,
which still needs where and how well, so nothing is in the facts yet."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from jobinthebag import db
from jobinthebag.config import job_work_dir
from jobinthebag.errors import JobInTheBagError
from jobinthebag.models import DROPPED
from jobinthebag.resume.tracer import fold

TEXT_LIMIT = 300
DUE_DAYS = 7
STATUSES = ("open", "used", "skipped", "no", "yes")
WAITING = ("open", "used", "skipped")
SORTED = {"no": "no", "skip": "skipped", "used": "used", "open": "open"}   # an answer while sorting, and its status
_STRENGTH = {"open": 0, "skipped": 1, "no": 2, "used": 3, "yes": 4}
_LAST = "last_gap_interview"
_ALL_ASKED = "gap_topics_all_asked"  # when the app was last left with nothing new to ask
_LATER = "gap_prompt_later"          # the topics that were open when the user chose Later on the dashboard
_LAST_ANSWER = "last_gap_answer"     # what `gapsedit.undo` needs to take the last answer back
MERGED = "merged"          # a topic moved into another by retopic; `note` holds the key it joined


def _squash(name: str) -> str:
    return re.sub(r"[\s._\-]+", "", fold(name).lower())


def topic_key(name: str, facts: Any = None) -> str:
    """The key topics merge on: case, spaces, dots, hyphens and underscores ignored, and a facts
    skill's aliases counted as that skill."""
    key = _squash(name)
    if facts is not None:
        for skill in facts.skills.values():
            if key in {_squash(skill.name), *(_squash(a) for a in skill.aliases)}:
                return _squash(skill.name)
    return key


def _clean(text: Any) -> str:
    from jobinthebag.workflow import _clean_text  # late import: workflow imports this module
    return _clean_text(text, TEXT_LIMIT)


def _topic_name(name: Any) -> str:
    clean = _clean(name)[:60].strip()
    if not clean or not _squash(clean):
        raise JobInTheBagError("a topic needs a name")
    return clean


def _follow(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    """The topic row for `key`, following merges (a merged topic points at the one it joined)."""
    for _ in range(20):
        row = conn.execute("SELECT * FROM gap_topics WHERE key = ?", (key,)).fetchone()
        if row is None or row["status"] != MERGED:
            return row
        key = row["note"]
    raise JobInTheBagError(f"gap topic merges loop at {key!r}")


def _lookup(conn: sqlite3.Connection, name: str, facts: Any) -> sqlite3.Row | None:
    """A topic by its own name first, then through the facts aliases."""
    return _follow(conn, _squash(name)) or _follow(conn, topic_key(name, facts))


def _ensure_topic(conn: sqlite3.Connection, name: str, facts: Any) -> str:
    row = _lookup(conn, name, facts)
    if row is not None:
        return row["key"]
    key = topic_key(name, facts)
    conn.execute("INSERT INTO gap_topics (key, name, status) VALUES (?, ?, 'open')", (key, name))
    return key


def _topic_row(conn: sqlite3.Connection, name: str, facts: Any = None) -> sqlite3.Row:
    row = _lookup(conn, name, facts)
    if row is None:
        raise JobInTheBagError(f"no gap topic {name!r}; see `jobinthebag gaps list --all`")
    return row


def collect(conn: sqlite3.Connection, key: str, items: list, now: datetime, facts: Any = None) -> list[dict]:
    """Store a critique's gaps for job `key`: plain strings stay untagged, {"topic","text"} objects
    join that topic. Idempotent on (job, text). Returns {"id","topic","status"} per gap."""
    out = []
    for item in items or []:
        if isinstance(item, dict):
            text, topic = _clean(item.get("text")), item.get("topic")
        else:
            text, topic = _clean(item), None
        if not text:
            continue
        tkey = None
        if topic is not None and _squash(_clean(topic)):
            tkey = _ensure_topic(conn, _topic_name(topic), facts)
        conn.execute("INSERT OR IGNORE INTO gaps (key, text, topic_key, seen_at) VALUES (?, ?, ?, ?)",
                     (key, text, tkey, db.iso(now)))
        if tkey is not None:
            conn.execute("UPDATE gaps SET topic_key = ? WHERE key = ? AND text = ? AND topic_key IS NULL",
                         (tkey, key, text))
        row = conn.execute("SELECT g.id, t.name, t.status FROM gaps g LEFT JOIN gap_topics t ON t.key = g.topic_key "
                           "WHERE g.key = ? AND g.text = ?", (key, text)).fetchone()
        out.append({"id": row["id"], "topic": row["name"], "status": row["status"]})
    conn.commit()
    return out


def topics_only_from(conn: sqlite3.Connection, key: str) -> list[sqlite3.Row]:
    """Open topics that only this job asks for."""
    return conn.execute("SELECT * FROM gap_topics WHERE status = 'open' "
                        "AND key IN (SELECT topic_key FROM gaps WHERE key = ?) "
                        "AND key NOT IN (SELECT topic_key FROM gaps WHERE key != ? AND topic_key IS NOT NULL) "
                        "ORDER BY name", (key, key)).fetchall()


def forget_job(conn: sqlite3.Connection, key: str) -> None:
    """Delete a job's gaps and the open topics only it asked for. Topics the user answered stay."""
    gone = [t["key"] for t in topics_only_from(conn, key)]
    conn.execute("DELETE FROM gaps WHERE key = ?", (key,))
    hidden = json.loads(_meta(conn, _LATER) or "[]")
    while gone:
        topic = gone.pop()
        hidden = [k for k in hidden if k != topic]   # new again if another job asks for it
        gone += [r["key"] for r in conn.execute("SELECT key FROM gap_topics WHERE status = ? AND note = ?",
                                                (MERGED, topic))]
        conn.execute("DELETE FROM gap_topics WHERE key = ?", (topic,))
    if _meta(conn, _LATER):
        _set_meta(conn, _LATER, json.dumps(hidden))


def _gap_items(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("gaps") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def backfill(conn: sqlite3.Connection, home: Path, now: datetime, facts: Any = None) -> int:
    """Collect gaps from every saved critique.json of a job in the db. Returns how many were new."""
    before = conn.execute("SELECT COUNT(*) FROM gaps").fetchone()[0]
    for job in conn.execute("SELECT key FROM jobs ORDER BY key").fetchall():
        path = job_work_dir(Path(home), job["key"]) / "critique.json"
        if path.is_file():
            collect(conn, job["key"], _gap_items(path), now, facts)
    return conn.execute("SELECT COUNT(*) FROM gaps").fetchone()[0] - before


def list_topics(conn: sqlite3.Connection, include_all: bool = False) -> list[dict]:
    """Topics to ask: open first, then used, then skipped; each by how many jobs asked, then most recent.
    `include_all` adds yes and no topics after them."""
    wanted = STATUSES if include_all else WAITING
    topics = []
    for t in conn.execute("SELECT * FROM gap_topics").fetchall():
        if t["status"] not in wanted:
            continue
        rows = conn.execute("SELECT g.key, g.text, g.seen_at, j.company FROM gaps g LEFT JOIN jobs j ON j.key = g.key "
                            "WHERE g.topic_key = ? ORDER BY g.seen_at DESC, g.id DESC", (t["key"],)).fetchall()
        if not rows:
            continue
        jobs = list({r["key"]: {"key": r["key"], "company": r["company"] or ""} for r in rows}.values())
        topics.append({"topic": t["name"], "key": t["key"], "status": t["status"], "jobs": jobs,
                       "texts": [r["text"] for r in rows], "last_seen": rows[0]["seen_at"],
                       "answered_at": t["answered_at"], "note": t["note"]})
    order = {s: i for i, s in enumerate(wanted)}
    topics.sort(key=lambda t: t["last_seen"], reverse=True)
    topics.sort(key=lambda t: (order[t["status"]], -len(t["jobs"])))
    return topics


def untagged(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT g.id, g.key, g.text, j.company FROM gaps g LEFT JOIN jobs j ON j.key = g.key "
                        "WHERE g.topic_key IS NULL ORDER BY g.id").fetchall()
    return [{"id": r["id"], "key": r["key"], "company": r["company"] or "", "text": r["text"]} for r in rows]


def tag(conn: sqlite3.Connection, mapping: dict[str, str], now: datetime, facts: Any = None) -> int:
    """Put untagged gaps (by id) into topics. All or nothing."""
    if not isinstance(mapping, dict):
        raise JobInTheBagError('expected {"<gap id>": "<topic>", ...}')
    plan = []
    for gid, name in mapping.items():
        try:
            row = conn.execute("SELECT id FROM gaps WHERE id = ?", (int(gid),)).fetchone()
        except (TypeError, ValueError):
            row = None
        if row is None:
            raise JobInTheBagError(f"no gap with id {gid}")
        plan.append((row["id"], _topic_name(name)))
    for gid, name in plan:
        conn.execute("UPDATE gaps SET topic_key = ? WHERE id = ?", (_ensure_topic(conn, name, facts), gid))
    conn.commit()
    return len(plan)


def retopic(conn: sqlite3.Connection, old: str, new: str, now: datetime, facts: Any = None) -> int:
    """Move every gap of topic `old` to `new` (a merge when `new` exists). The merged topic keeps the
    stronger status: yes, then used, then no, then skipped, then open."""
    src = _topic_row(conn, old, facts)
    name = _topic_name(new)
    dst_key = _ensure_topic(conn, name, facts)
    if dst_key == src["key"]:
        conn.execute("UPDATE gap_topics SET name = ? WHERE key = ?", (name, dst_key))
        conn.commit()
        return 0
    dst = conn.execute("SELECT * FROM gap_topics WHERE key = ?", (dst_key,)).fetchone()
    if _STRENGTH[src["status"]] > _STRENGTH[dst["status"]]:
        conn.execute("UPDATE gap_topics SET status = ?, answered_at = ?, note = ? WHERE key = ?",
                     (src["status"], src["answered_at"], src["note"], dst_key))
    n = conn.execute("UPDATE gaps SET topic_key = ? WHERE topic_key = ?", (dst_key, src["key"])).rowcount
    conn.execute("UPDATE gap_topics SET status = ?, note = ? WHERE key = ?", (MERGED, dst_key, src["key"]))
    conn.commit()
    return n


def set_status(conn: sqlite3.Connection, topic: str, status: str, now: datetime, note: str = "",
               facts: Any = None) -> None:
    if status not in STATUSES:
        raise JobInTheBagError(f"unknown gap status {status!r}")
    _set_answer(conn, _topic_row(conn, topic, facts)["key"], status, db.iso(now), note)
    conn.commit()


def _set_answer(conn: sqlite3.Connection, key: str, status: str, answered_at: str, note: str) -> None:
    conn.execute("UPDATE gap_topics SET status = ?, answered_at = ?, note = ? WHERE key = ?", (status, answered_at, note, key))


def _meta(conn: sqlite3.Connection, name: str) -> str:
    row = conn.execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()
    return row["value"] if row else ""


def _set_meta(conn: sqlite3.Connection, name: str, value: str) -> None:
    conn.execute("INSERT INTO meta (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                 (name, value))


def last_interview(conn: sqlite3.Connection) -> datetime | None:
    value = _meta(conn, _LAST)
    return db.parse_ts(value) if value else None


def set_last_interview(conn: sqlite3.Connection, now: datetime) -> None:
    _set_meta(conn, _LAST, db.iso(now))
    conn.commit()


def set_all_asked(conn: sqlite3.Connection, now: datetime) -> None:
    """If nothing new is left to ask, the user has been through every topic, which counts as an interview."""
    if not untagged(conn) and all(t["status"] == "skipped" for t in list_topics(conn)):
        _set_meta(conn, _ALL_ASKED, db.iso(now))
        conn.commit()


def due(conn: sqlite3.Connection, now: datetime) -> dict:
    """Is a gap interview due: at least one waiting topic, and no interview in the last 7 days."""
    topics = list_topics(conn)
    jobs = {j["key"] for t in topics for j in t["jobs"]}
    times = [t for name in (_LAST, _ALL_ASKED) if (t := db.parse_ts(_meta(conn, name)))]
    is_due = bool(topics) and (not times or db.to_utc(now) - max(times) >= timedelta(days=DUE_DAYS))
    return {"due": is_due, "topics": len(topics), "jobs": len(jobs)}


def _open(conn: sqlite3.Connection) -> list[dict]:
    return [t for t in list_topics(conn) if t["status"] == "open"]


def prompt(conn: sqlite3.Connection) -> dict[str, Any]:
    """The dashboard's gap prompt: the open topics that jobs in the list ask for, those jobs, and whether to show it.
    After Later it stays hidden until a topic turns up that was not open then. `open` counts every open topic."""
    live = {r["key"] for r in conn.execute(f"SELECT key FROM jobs WHERE status != ? AND {db.NOT_REMOVED}", (DROPPED,))}
    every = _open(conn)
    topics = [t for t in every if any(j["key"] in live for j in t["jobs"])]
    hidden = json.loads(_meta(conn, _LATER) or "[]")
    return {"open": len(every), "topics": len(topics), "jobs": len({j["key"] for t in topics for j in t["jobs"]} & live),
            "show": any(t["key"] not in hidden for t in topics)}


def to_answer(conn: sqlite3.Connection) -> int:
    """How many topics need the user: not sorted yet, or a yes without its details."""
    return sum(t["status"] != "skipped" for t in list_topics(conn))


def later(home: Path) -> str:
    conn = _connect(home)
    try:
        _set_meta(conn, _LATER, json.dumps([t["key"] for t in _open(conn)]))
        conn.commit()
        return "the gap prompt is hidden until a new gap turns up"
    finally:
        conn.close()


# ---------------------------------------------------------------- interview session (used by the CLI)

def _facts_or_none(home: Path) -> Any:
    from jobinthebag.config import facts_path
    from jobinthebag.errors import ResumeError
    from jobinthebag.resume import model
    try:
        return model.load_facts(facts_path(home))
    except ResumeError:
        return None


def _connect(home: Path) -> sqlite3.Connection:
    from jobinthebag.config import db_path, ensure_dirs
    ensure_dirs(Path(home))
    return db.connect(db_path(Path(home)))


def overview(home: Path, now: datetime, include_all: bool = False) -> dict:
    """Backfill from saved critiques, then {"topics", "untagged", "due"}."""
    conn = _connect(home)
    try:
        backfill(conn, Path(home), now, _facts_or_none(home))
        return {"topics": list_topics(conn, include_all), "untagged": untagged(conn), "due": due(conn, now)}
    finally:
        conn.close()


def render_overview(data: dict) -> str:
    lines = []
    if data["topics"]:
        lines.append("Gap topics to ask, most asked first:")
        for i, t in enumerate(data["topics"], 1):
            n = len(t["jobs"])
            who = ", ".join(j["company"] for j in t["jobs"][:4] if j["company"])
            lines.append(f"{i}. {t['topic']}: {n} job{'s' if n != 1 else ''}"
                         + (f" ({who})" if who else "") + f" [{t['status']}]")
            lines += [f"   - {x}" for x in t["texts"][:2]]
    else:
        lines.append("No gap topics to ask.")
    if data["untagged"]:
        lines += ["", "Untagged gaps (give each a topic with `jobinthebag gaps tag`):"]
        lines += [f"- {u['id']} | {u['company']} | {u['text']}" for u in data["untagged"]]
    return "\n".join(lines)


def lock(conn: sqlite3.Connection) -> None:
    """Keep everyone else out until the commit. Taken before the user's files change, so a busy database refuses the
    whole step. Shared locks count too: a reader could hold up the commit after the files have changed."""
    try:
        conn.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as e:
        raise JobInTheBagError("the database is busy, perhaps with a scout run; try again in a moment") from e


def record(home: Path, topic: str, result: Any, now: datetime) -> dict[str, Any]:
    """Record one answer: no, skip, or yes (written into facts and bullets after the checks). Returns {"topic",
    "answer", "skill", "roles_added", "learned", "not_skills", "bullets", "changed", "wrote"}, where "wrote" names the files that changed, and keeps what an
    undo needs. The files and the topic change together or not at all."""
    from jobinthebag import bulletedit, fileedit, gapwrite, workflow
    from jobinthebag.config import bullets_path, facts_path, load_profile
    if not isinstance(result, dict) or result.get("answer") not in ("yes", "no", "skip"):
        raise JobInTheBagError('expected {"answer": "yes" | "no" | "skip", ...}')
    home = Path(home)
    changed = {b["id"] for b in result.get("bullets") or [] if isinstance(b, dict) and isinstance(b.get("id"), str)}
    if changed:   # an open step may rest on that bullet
        fileedit.check_no_open_step(home, load_profile(home), now, workflow.TAILOR_KINDS)
    if result["answer"] == "yes" and result.get("bullets"):   # the bank may change
        workflow.keep_all(home)
        bulletedit.follow(home, changed, now)
    conn = _connect(home)
    try:
        facts = _facts_or_none(home)
        lock(conn)
        row = _topic_row(conn, topic, facts)
        kind = result["answer"]
        out = {"topic": row["name"], "answer": kind, "skill": None, "roles_added": [], "learned": [], "not_skills": [], "bullets": [], "changed": [], "wrote": []}
        if kind != "yes":
            status = "no" if kind == "no" else "skipped"
            _keep_for_undo(conn, row, status, now, out, {})
            _set_answer(conn, row["key"], status, db.iso(now), "")
            conn.commit()
            return out
        paths = {"facts": facts_path(home), "bullets": bullets_path(home)}
        before = {k: workflow._sha(p) for k, p in paths.items()}
        written = gapwrite.write_yes(home, result, now, row["name"])
        out.update(written)
        after = {k: workflow._sha(p) for k, p in paths.items()}
        out["wrote"] = [k for k in paths if after[k] != before[k]]
        try:
            _keep_for_undo(conn, row, "yes", now, out, after)
            _set_answer(conn, row["key"], "yes", db.iso(now), _note(out))
            workflow.refresh_open_hashes(conn, home, before)
            conn.commit()
        except BaseException:
            fileedit.put_all_back([(paths[k], fileedit.check_undo(home, paths[k], gapwrite.BACKUPS)) for k in out["wrote"]])
            raise
        return out
    finally:
        conn.close()


def sort(home: Path, answers: dict[str, str], now: datetime) -> None:
    """Quick answers by topic key, all or none: no, skip, used, or open to take one of those back. No file changes, and a
    yes that is in the facts stays."""
    conn = _connect(home)
    try:
        lock(conn)
        for key, answer in answers.items():
            row = waiting_topic(conn, key, (*WAITING, "no"))
            if answer != "open":
                out = {"topic": row["name"], "answer": answer, "skill": None, "roles_added": [], "bullets": [], "wrote": []}
                _keep_for_undo(conn, row, SORTED[answer], now, out, {})
            _set_answer(conn, key, SORTED[answer], "" if answer == "open" else db.iso(now), "")
            if answer == "open":   # not everything has been asked after all
                conn.execute("DELETE FROM meta WHERE name = ?", (_ALL_ASKED,))
        conn.commit()
        set_all_asked(conn, now)
    finally:
        conn.close()


def waiting_topic(conn: sqlite3.Connection, key: Any, statuses: tuple[str, ...] = WAITING) -> sqlite3.Row:
    """The topic with this key, if it has one of these statuses."""
    row = next((r for r in conn.execute("SELECT * FROM gap_topics") if r["key"] == key), None)
    if row is None or row["status"] not in statuses:
        what = f"{row['name']} was already answered" if row and row["status"] != MERGED else "that topic is no longer there"
        raise JobInTheBagError(f"{what}. Refresh to see what is waiting")
    return row


def _keep_for_undo(conn: sqlite3.Connection, row: sqlite3.Row, status: str, now: datetime, out: dict[str, Any],
                   files: dict[str, str]) -> None:
    """`files` holds the hash of each file after a yes, and out["wrote"] says which it changed. Committed with the topic's new status."""
    _set_meta(conn, _LAST_ANSWER, json.dumps({
        "key": row["key"], "was": [row["status"], row["answered_at"], row["note"]], "status": status,
        "answered_at": db.iso(now), "all_asked": _meta(conn, _ALL_ASKED), "files": files, **out}))


def _note(out: dict[str, Any]) -> str:
    parts = []
    if out["skill"]:
        parts.append(f"skill {out['skill']}" + (f" (roles added: {', '.join(out['roles_added'])})"
                                                if out["roles_added"] else ""))
    if out["learned"]:
        parts.append(f"skill(s) {', '.join(out['learned'])}")
    if out["bullets"]:
        parts.append(f"bullet(s) {', '.join(out['bullets'])}")
    if out["changed"]:
        parts.append(f"changed bullet(s) {', '.join(out['changed'])}")
    return "; ".join(parts)


def answer(home: Path, topic: str, result: Any, now: datetime) -> str:
    """`record`, in one line for the interview."""
    out = record(home, topic, result, now)
    if out["answer"] == "yes":
        return f"{out['topic']}: yes, saved {_note(out) or 'nothing new (already in facts)'}"
    return f"{out['topic']}: {'no, not asked again' if out['answer'] == 'no' else 'skipped, asked again later'}"


def last_answer(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The last answer, as `record` kept it, while its topic still has it and a job still asks for it."""
    value = _meta(conn, _LAST_ANSWER)
    kept = json.loads(value) if value else None
    if kept is None:
        return None
    row = conn.execute("SELECT status, answered_at FROM gap_topics WHERE key = ? "
                       "AND key IN (SELECT topic_key FROM gaps)", (kept["key"],)).fetchone()
    return kept if row and (row["status"], row["answered_at"]) == (kept["status"], kept["answered_at"]) else None


_ANSWER_META = (_LAST, _ALL_ASKED, _LATER, _LAST_ANSWER)


def answers(conn: sqlite3.Connection) -> dict[str, Any]:
    """Every answer the user gave, for `mydata` to keep in a backup."""
    topics = conn.execute("SELECT key, name, status, answered_at, note FROM gap_topics WHERE status IN ('used', 'skipped', 'no', 'yes') ORDER BY key")
    return {"topics": [dict(t) for t in topics], "meta": {n: v for n in _ANSWER_META if (v := _meta(conn, n))}}


def clear_answers(conn: sqlite3.Connection) -> None:
    """Every topic is open again: the answers rested on facts that are gone."""
    conn.execute("UPDATE gap_topics SET status = 'open', answered_at = '', note = '' WHERE status IN ('used', 'skipped', 'no', 'yes')")
    conn.executemany("DELETE FROM meta WHERE name = ?", [(n,) for n in _ANSWER_META])


def put_answers(conn: sqlite3.Connection, saved: dict[str, Any]) -> None:
    """Take the answers of a backup. A topic that was merged into another since hands its answer to that one."""
    clear_answers(conn)
    for t in saved["topics"]:
        now = _follow(conn, t["key"])
        if now is not None and now["key"] != t["key"]:
            conn.execute("UPDATE gap_topics SET status = ?, answered_at = ?, note = ? WHERE key = ? AND status = 'open'",
                         (t["status"], t["answered_at"], t["note"], now["key"]))
            continue
        conn.execute("INSERT INTO gap_topics (key, name, status, answered_at, note) VALUES (:key, :name, :status, :answered_at, :note) "
                     "ON CONFLICT(key) DO UPDATE SET status = excluded.status, answered_at = excluded.answered_at, note = excluded.note", t)
    for name, value in saved["meta"].items():
        if name in _ANSWER_META:
            _set_meta(conn, name, value)


def take_back(conn: sqlite3.Connection, kept: dict[str, Any]) -> None:
    """The topic as it was before `kept`, so that not everything has been asked."""
    _set_answer(conn, kept["key"], *kept["was"])
    _set_meta(conn, _ALL_ASKED, kept["all_asked"])
    conn.execute("DELETE FROM meta WHERE name = ?", (_LAST_ANSWER,))
    conn.commit()


def may_improve(conn: sqlite3.Connection, keys: list[str], statuses: tuple[str, ...]) -> list[sqlite3.Row]:
    """Jobs with one of these statuses, not removed, that asked for one of these topics."""
    marks = [", ".join("?" for _ in x) for x in (keys, statuses)]
    return conn.execute(f"SELECT DISTINCT j.key, j.company, j.role, j.status FROM gaps g JOIN jobs j ON j.key = g.key "
                        f"WHERE g.topic_key IN ({marks[0]}) AND j.status IN ({marks[1]}) "
                        f"AND j.{db.NOT_REMOVED} ORDER BY j.key",
                        (*keys, *statuses)).fetchall()


def done(home: Path, now: datetime) -> str:
    """End the interview: count the answers, set the date, and list jobs whose gaps were answered yes."""
    from jobinthebag.models import EXPORTED, NEEDS_REVIEW, READY, TAILORED, TAILORING
    home = Path(home)
    conn = _connect(home)
    try:
        since = last_interview(conn)
        answered = [t for t in conn.execute("SELECT * FROM gap_topics WHERE answered_at != ''").fetchall()
                    if since is None or (db.parse_ts(t["answered_at"]) or since) >= since]
        yes = [t["key"] for t in answered if t["status"] == "yes"]
        counts = {s: sum(1 for t in answered if t["status"] == s) for s in ("yes", "no", "skipped")}
        lines = [f"Gap interview done: {counts['yes']} yes, {counts['no']} no, {counts['skipped']} skipped."]
        can = may_improve(conn, yes, (NEEDS_REVIEW, READY, EXPORTED))
        busy = may_improve(conn, yes, (TAILORING, TAILORED))
        if can or busy:
            lines += ["", "Jobs your answers may improve (pick which to re-tailor):"]
            lines += [f"- {j['company']} | {j['role']}: jobinthebag tailor {j['key']}" for j in can]
            lines += [f"- {j['company']} | {j['role']}: being tailored now; check after this run" for j in busy]
        set_last_interview(conn, now)
        return "\n".join(lines)
    finally:
        conn.close()


def due_now(home: Path, now: datetime) -> dict:
    conn = _connect(home)
    try:
        backfill(conn, Path(home), now, _facts_or_none(home))
        return due(conn, now)
    finally:
        conn.close()


def tag_now(home: Path, mapping: Any, now: datetime) -> str:
    conn = _connect(home)
    try:
        return f"tagged {tag(conn, mapping, now, _facts_or_none(home))} gap(s)"
    finally:
        conn.close()


def retopic_now(home: Path, old: str, new: str, now: datetime) -> str:
    conn = _connect(home)
    try:
        n = retopic(conn, old, new, now, _facts_or_none(home))
        return f"moved {n} gap(s) from {old} to {new}"
    finally:
        conn.close()
