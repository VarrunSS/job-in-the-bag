"""`jobinthebag forget`: delete one job and what is kept for it.

Files are deleted before the database rows. When a file cannot be deleted, the job stays and the command can
be run again."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag import costs, db, gaps
from jobinthebag.config import db_path, jd_dir, job_out_dir, job_work_dir, out_dir, work_dir
from jobinthebag.errors import WorkflowError
from jobinthebag.workflow import jd_file_name

_UNCHANGED, _BROKEN = object(), object()      # what _trimmed found


@dataclass
class _Action:
    """A stored action that names the job, and its payload without the job."""
    id: int
    open: bool
    payload: dict[str, Any]
    others: bool            # a batch that still has other jobs
    result: Any


@dataclass
class _Files:
    delete: list[Path] = field(default_factory=list)
    trim: list[Path] = field(default_factory=list)      # JSON files that also hold other jobs
    outside: list[Path] = field(default_factory=list)   # left alone: not inside the profile folder
    shared_jd: bool = False


def forget_job(home: Path, key: str, yes: bool = False, now: datetime | None = None) -> tuple[bool, list[str]]:
    """Returns (done, lines). Without `yes` nothing changes and the lines say what would be deleted."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        mentions = _mentions(key)
        actions = _actions_for(conn, key, mentions)
        files = _files_for(conn, home, job, actions, mentions)
        lines = _describe(conn, job, actions, files)
        if not yes:
            return False, ["would delete:", *lines, "nothing was deleted; run again with --yes to delete it"]
        failed = _delete_files(files, mentions)
        if failed:
            return False, ["could not delete:", *failed,
                           f"{key} is still in your list; close what uses these files and run the command again"]
        _delete_rows(conn, job, actions, mentions, now)
        conn.commit()
    finally:
        conn.close()
    return True, ["forgot:", *lines]


# ---------------------------------------------------------------- finding what names the job

def _mentions(key: str) -> re.Pattern[str]:
    """Matches the key as a whole, so `li:12` is not found in `li:123`."""
    return re.compile(rf"(?<![\w.:-]){re.escape(key)}(?![\w-])")


def _without(value: Any, mentions: re.Pattern[str]) -> Any:
    """`value` with every list entry about the job taken out: its objects (by "key") and texts that name it."""
    if isinstance(value, dict):
        return {k: _without(v, mentions) for k, v in value.items()}
    if isinstance(value, list):
        return [_without(v, mentions) for v in value if not _about(v, mentions)]
    return value


def _about(item: Any, mentions: re.Pattern[str]) -> bool:
    if isinstance(item, dict):
        return isinstance(item.get("key"), str) and bool(mentions.fullmatch(item["key"]))
    return isinstance(item, str) and bool(mentions.search(item))


def _actions_for(conn: sqlite3.Connection, key: str, mentions: re.Pattern[str]) -> list[_Action]:
    found = []
    for row in conn.execute("SELECT * FROM actions ORDER BY id"):
        try:
            payload = json.loads(row["payload"])
            result = json.loads(row["result"] or "null")
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        jobs = payload.get("jobs") if isinstance(payload.get("jobs"), list) else []
        rest = [j for j in jobs if not _about(j, mentions)]
        if payload.get("key") == key:
            payload, rest, result = {}, [], {} if result != {"skipped": True} else result
        elif len(rest) < len(jobs):
            gone = payload.get(costs.FORGOTTEN, 0) + len(jobs) - len(rest)
            payload = {**payload, "jobs": rest, costs.FORGOTTEN: gone}
            result = _without(result, mentions)
        else:
            continue
        found.append(_Action(row["id"], row["submitted_at"] is None, payload, bool(rest), result))
    return found


def _inside(home: Path, path: Path, parent: Path) -> bool:
    """`path` resolves to a place strictly inside `parent`, and `parent` is inside the profile folder."""
    try:
        root, par, target = Path(home).resolve(), Path(parent).resolve(), Path(path).resolve()
        par.relative_to(root)
        target.relative_to(par)
    except (OSError, ValueError):
        return False
    return target != par


def _files_for(conn: sqlite3.Connection, home: Path, job: sqlite3.Row, actions: list[_Action],
               mentions: re.Pattern[str]) -> _Files:
    key, files, work = job["key"], _Files(), work_dir(home)
    others = [r["key"] for r in conn.execute("SELECT key FROM jobs WHERE key != ?", (key,))]
    other_folders = {job_work_dir(home, k) for k in others}
    wanted = [(job_work_dir(home, key), work), (job_out_dir(home, key), out_dir(home)),
              (job_out_dir(home, key + "-adhoc"), out_dir(home))]
    for action in actions:
        folder = work / str(action.id)
        if folder in other_folders or not folder.is_dir():
            continue
        if not action.others:
            wanted.append((folder, work))
            continue
        wanted.append((folder / jd_file_name(key), work))
        if _inside(home, folder, work):
            files.trim += [f for f in sorted(folder.glob("*.json")) if _trimmed(f, mentions) is not _UNCHANGED]
    if job["jd_path"]:
        jd = home / job["jd_path"]
        files.shared_jd = jd.is_file() and conn.execute(
            "SELECT 1 FROM jobs WHERE jd_path = ? AND key != ?", (job["jd_path"], key)).fetchone() is not None
        if not files.shared_jd:
            wanted.append((jd, jd_dir(home)))
    for path, parent in wanted:
        if path.exists():
            (files.delete if _inside(home, path, parent) else files.outside).append(path)
    return files


# ---------------------------------------------------------------- saying and doing it

def _describe(conn: sqlite3.Connection, job: sqlite3.Row, actions: list[_Action], files: _Files) -> list[str]:
    key = job["key"]

    def count(table: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE key = ?", (key,)).fetchone()[0]

    closed = sum(a.open and not a.others for a in actions)
    trimmed = sum(a.open and a.others for a in actions)
    past = sum(not a.open for a in actions)
    topics = [t["name"] for t in gaps.topics_only_from(conn, key)]
    lines = [f"{key}: {job['company']} | {job['role']} (status {job['status']})",
             f"  database: the job row, {count('events')} event(s), {count('gaps')} gap(s) and its application record"]
    lines += [f"  {text}: {n}" for text, n in (("open actions closed", closed),
                                               ("open batches that go on without it", trimmed),
                                               ("past actions stripped of its details", past)) if n]
    if topics:
        lines.append("  gap topics nothing else asks for: " + ", ".join(topics))
    lines += [f"  {'folder' if p.is_dir() else 'file'}: {p}" for p in files.delete]
    lines += [f"  its entries in: {p}" for p in files.trim]
    lines += [f"  kept, outside the profile folder: {p}" for p in files.outside]
    if files.shared_jd:
        lines.append(f"  kept: the job description file, which another job uses ({job['jd_path']})")
    lines.append("  kept: run reports already written, saved alert emails, backups of data you cleared, and notes on "
                 "other jobs that are duplicates of it")
    return lines


def _delete_files(files: _Files, mentions: re.Pattern[str]) -> list[str]:
    """Delete what can be deleted. Returns a line for each path that could not be."""
    failed = []
    for path in files.delete + files.trim:
        try:
            if path in files.trim:
                _trim_json(path, mentions)
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as e:
            failed.append(f"  {path}: {e.strerror or e}")
    return failed


def _trimmed(path: Path, mentions: re.Pattern[str]) -> Any:
    """A result file's data without the job, `_UNCHANGED` when it does not name the job, or `_BROKEN` when it
    does but is not valid JSON."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        data = json.loads(text)
    except ValueError:
        return _BROKEN if mentions.search(text) else _UNCHANGED
    rest = _without(data, mentions)
    return _UNCHANGED if rest == data else rest


def _trim_json(path: Path, mentions: re.Pattern[str]) -> None:
    data = _trimmed(path, mentions)
    if data is _BROKEN:         # nothing can read it, so it is no use to the other jobs either
        path.unlink()
    elif data is not _UNCHANGED:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _delete_rows(conn: sqlite3.Connection, job: sqlite3.Row, actions: list[_Action], mentions: re.Pattern[str],
                 now: datetime) -> None:
    key = job["key"]
    for a in actions:
        db.set_action_payload(conn, a.id, a.payload)
        if not a.open:
            conn.execute("UPDATE actions SET result = ? WHERE id = ?", (json.dumps(a.result, ensure_ascii=False), a.id))
        elif not a.others:      # not "skipped": the work may be done, so it still counts toward the budget
            db.close_action(conn, a.id, {"forgotten": True}, now)
    for run in conn.execute("SELECT id, counts FROM runs").fetchall():
        counts = _without(json.loads(run["counts"]), mentions)
        conn.execute("UPDATE runs SET counts = ? WHERE id = ?", (json.dumps(counts, ensure_ascii=False), run["id"]))
    gaps.forget_job(conn, key)
    for table in ("events", "applications", "jobs"):
        conn.execute(f"DELETE FROM {table} WHERE key = ?", (key,))
