"""Application outcomes: `mark`, `mark-stale`, and the status-sync plan and apply steps.

The user owns these statuses. The engine only records them; it never applies for a job or sends
anything. A sync result comes from Claude reading mail and is checked here before it is stored.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jobinthebag import db
from jobinthebag.config import db_path, ensure_dirs, load_profile
from jobinthebag.errors import WorkflowError
from jobinthebag.models import DROPPED, EXPORTED, READY, REQUEST_FLAG, USER_STATUSES

SYNC_STATUSES = ("rejected", "replied", "interview", "offer")
# Higher is further along. A rejection is also allowed after a reply or an interview.
RANK = {"applied": 0, "no-reply": 1, "rejected": 1, "replied": 2, "interview": 3, "offer": 4}
OPEN_FOR_SYNC = ("applied", "no-reply", "replied", "interview")   # rejected, offer, withdrawn are final here
DATE_FORMAT = "YYYY-MM-DD"
# Phrases in the automatic receipt emails LinkedIn Easy Apply and company career sites send.
RECEIPT_PHRASES = ("your application was sent to", "thank you for applying", "thanks for applying",
                   "we have received your application", "application received")
COMPANY_SUFFIXES = ("ltd", "limited", "inc", "plc", "llc", "gmbh", "group", "uk")
SENIORITY = ("senior", "sr", "lead", "principal", "staff", "junior", "jr", "mid", "level")


def parse_date(text: str | None, today: date) -> date:
    if not text:
        return today
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise WorkflowError(f"date must be {DATE_FORMAT}, got {text!r}")
    try:
        return date.fromisoformat(text)
    except ValueError as e:
        raise WorkflowError(f"date {text!r} is not a real date") from e


def get_application(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM applications WHERE key = ?", (key,)).fetchone()


def _record(conn: sqlite3.Connection, key: str, status: str, when: date, note: str, now: datetime,
            extra: dict[str, Any] | None = None) -> None:
    """Write the application row, the job status and the events for one outcome."""
    app = get_application(conn, key)
    was = db.get_job(conn, key)
    applied_at = when.isoformat() if status == "applied" else (app["applied_at"] if app else None)
    db.set_application(conn, key, applied_at, status, now)
    db.set_status(conn, key, status, note or f"marked {status}", None, now)
    flags = db.job_flags(was)
    if REQUEST_FLAG in flags:   # an outcome the user reports beats a queued tailor request
        db.update_job(conn, key, now=now, flags=[f for f in flags if f != REQUEST_FLAG])
    data = {"status": status, "date": when.isoformat(), "note": note, "before": {   # what `unmark` puts back
        "status": was["status"], "reason": was["reason"] or "", "requested": REQUEST_FLAG in flags,
        "application": [app["applied_at"], app["outcome"]] if app else None}}
    data.update(extra or {})
    db.add_event(conn, key, "outcome", data, now)


def mark(home: Path, key: str, status: str, date_text: str | None = None, note: str = "",
         now: datetime | None = None) -> list[str]:
    """Record an outcome the user reports. Returns the lines to print (the last one is the result)."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    if status not in USER_STATUSES:
        raise WorkflowError(f"status must be one of: {', '.join(USER_STATUSES)}")
    when = parse_date(date_text, now.date())
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        lines = []
        if status == "applied" and job["status"] not in (READY, EXPORTED, *USER_STATUSES):
            lines.append(f"warning: {key} has status {job['status']}, not ready or exported; marked applied anyway")
        app = get_application(conn, key)
        if status != "applied" and not (app and app["applied_at"]):
            lines.append(f"warning: {key} was never marked applied, so stats will not count it; "
                         f"run `jobinthebag mark {key} applied --date YYYY-MM-DD`")
        _record(conn, key, status, when, note, now)
        conn.commit()
        lines.append(f"{key}: marked {status} ({when.isoformat()})")
        return lines
    finally:
        conn.close()


def unmark(home: Path, keys: list[str], now: datetime | None = None) -> list[str]:
    """Take back the last mark on each job, or on none of them when one cannot be taken back. What an email said stays."""
    from jobinthebag.workflow import settled  # late import: workflow reaches this module through the dashboard
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        lines = []
        for key in dict.fromkeys(keys):
            job = db.get_job(conn, key)
            if job is None:
                raise WorkflowError(f"no job {key}")
            event = conn.execute("SELECT id, data FROM events WHERE key = ? AND kind = 'outcome' ORDER BY id DESC", (key,)).fetchone()
            if event is None:
                raise WorkflowError(f"{key} has no mark to take back")
            data = json.loads(event["data"])
            before = data.get("before")
            if data.get("source"):
                raise WorkflowError(f"the last change to {key} came from an email; mark it again instead")
            if not before:
                raise WorkflowError(f"{key} was marked by an older version; mark it again instead")
            if job["status"] != data["status"]:
                raise WorkflowError(f"{key} has changed since it was marked {data['status']}")
            if before["application"]:
                db.set_application(conn, key, *before["application"], now)
            else:
                conn.execute("DELETE FROM applications WHERE key = ?", (key,))
            status, again = settled(conn, key, before["status"])
            flags = db.job_flags(job)
            if (before["requested"] or again) and REQUEST_FLAG not in flags:
                flags = [*flags, REQUEST_FLAG]
            db.update_job(conn, key, now=now, flags=flags, reason=before["reason"] if status == before["status"] else "mark taken back")
            conn.execute("UPDATE jobs SET status = ? WHERE key = ?", (status, key))
            db.add_event(conn, key, "unmarked", {"from": job["status"], "to": status}, now)   # not a `status` event: those say how a job got on
            conn.execute("UPDATE events SET kind = 'outcome-undone' WHERE id = ?", (event["id"],))   # stats read `outcome` only
            lines.append(f"{key}: back to {status}")
        conn.commit()
        return lines
    finally:
        conn.close()


def opened(home: Path, key: str, now: datetime | None = None) -> str:
    """Remember that the user opened this posting to apply, so the dashboard offers Mark applied next."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        flags = db.job_flags(job)
        if db.OPENED_FLAG not in flags:
            db.update_job(conn, key, now=now, flags=[*flags, db.OPENED_FLAG])
            conn.commit()
        return f"{key}: opened to apply"
    finally:
        conn.close()


def mark_stale(home: Path, days: int = 21, now: datetime | None = None) -> list[str]:
    """Set `no-reply` on applied jobs older than `days` days with no later outcome. Returns a heading and one line
    per job, its key first: the desktop app reads the keys, so text from a posting never starts a line."""
    from jobinthebag.workflow import _clean_text  # late import, as in `unmark`
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    if days < 1:
        raise WorkflowError("--days must be at least 1")
    today = now.date()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        lines = []
        rows = conn.execute("SELECT a.key, a.applied_at, j.company, j.role FROM applications a "
                            "JOIN jobs j ON j.key = a.key WHERE a.outcome = 'applied' "
                            f"AND a.applied_at IS NOT NULL AND j.{db.NOT_REMOVED} "
                            "ORDER BY a.applied_at, a.key").fetchall()
        for r in rows:
            try:
                applied = date.fromisoformat(r["applied_at"][:10])
            except ValueError:
                continue
            age = (today - applied).days
            if age <= days:
                continue
            _record(conn, r["key"], "no-reply", today, f"no reply after {age} days", now,
                    {"auto": "mark-stale", "days": age})
            lines.append(f"{r['key']} | {_clean_text(r['company'])} | {_clean_text(r['role'])} | applied {r['applied_at'][:10]} "
                         f"({age} days ago)")
        conn.commit()
        head = f"marked {len(lines)} job(s) no-reply (applied more than {days} days ago, no later outcome)"
        return [head] + lines if lines else [f"no applied jobs older than {days} days without an outcome"]
    finally:
        conn.close()


# ---------------------------------------------------------------- status sync

def _gmail_term(company: str) -> str:
    return '"' + re.sub(r'["\\]', " ", company).strip() + '"'


def _receipt_query(days: int) -> str:
    return f"newer_than:{days}d ({' OR '.join(_gmail_term(p) for p in RECEIPT_PHRASES)}) -from:me"


def sync_plan(home: Path, days: int = 30) -> dict[str, Any]:
    """What Claude needs to check mail: Gmail-style queries and the open applications."""
    home = Path(home)
    if days < 1:
        raise WorkflowError("--days must be at least 1")
    profile = load_profile(home)
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        marks = ",".join("?" for _ in OPEN_FOR_SYNC)
        rows = conn.execute(
            f"SELECT a.key, a.applied_at, a.outcome, j.company, j.role FROM applications a "
            f"JOIN jobs j ON j.key = a.key WHERE a.outcome IN ({marks}) AND a.applied_at IS NOT NULL "
            f"AND j.{db.NOT_REMOVED} ORDER BY a.applied_at, a.key", OPEN_FOR_SYNC).fetchall()
    finally:
        conn.close()
    jobs = [{"key": r["key"], "company": r["company"], "role": r["role"], "applied_at": r["applied_at"],
             "status": r["outcome"]} for r in rows]
    companies = list(dict.fromkeys(j["company"] for j in jobs if j["company"].strip()))
    query = ""
    if companies:
        query = f"newer_than:{days}d ({' OR '.join(_gmail_term(c) for c in companies)}) -from:me"
        senders = (profile.sources.get("email_alerts") or {}).get("senders") or []
        if senders:
            query += f" -from:({' OR '.join(senders)})"
    return {"days": days, "query": query, "jobs": jobs, "statuses": list(SYNC_STATUSES),
            "result_shape": [{"key": "<a key from jobs>", "status": "rejected|replied|interview|offer",
                        "evidence": "<short quote or subject from the email>"}],
            "receipts": {"query": _receipt_query(days),
                         "result_shape": [{"company": "<company as the email states it>",
                                           "role": "<role as the email states it, or empty>",
                                           "date": f"<the email's date, {DATE_FORMAT}>",
                                           "evidence": "<subject or short quote, under 500 characters>"}]}}


def check_sync_items(items: Any) -> list[dict[str, str]]:
    """Validate the sync-apply file. Raises WorkflowError listing every problem."""
    if not isinstance(items, list):
        raise WorkflowError('expected a list: [{"key", "status", "evidence"}]')
    problems = []
    seen: set[str] = set()
    out = []
    for i, e in enumerate(items):
        if not isinstance(e, dict):
            problems.append(f"item {i} is not an object")
            continue
        key, status, ev = e.get("key"), e.get("status"), e.get("evidence")
        if not isinstance(key, str) or not key.strip():
            problems.append(f"item {i} has no text key")
            continue
        if key in seen:
            problems.append(f"{key} appears twice")
        seen.add(key)
        if status not in SYNC_STATUSES:
            problems.append(f"{key}: status must be one of {'|'.join(SYNC_STATUSES)}")
        if not isinstance(ev, str) or not ev.strip():
            problems.append(f"{key}: evidence must be a short quote or subject")
        elif len(ev) > 500:
            problems.append(f"{key}: evidence is over 500 characters; give a short quote or subject")
        if status in SYNC_STATUSES and isinstance(ev, str) and ev.strip():
            out.append({"key": key, "status": status, "evidence": ev.strip()})
    if problems:
        shown = "; ".join(problems[:8]) + (f"; and {len(problems) - 8} more" if len(problems) > 8 else "")
        raise WorkflowError(f"sync result rejected, nothing was changed: {shown}")
    return out


def check_receipts(items: Any, today: date | None = None) -> list[dict[str, str]]:
    """Validate the receipts part of the sync-apply file. Raises WorkflowError listing every problem."""
    today = today or date.today()
    if not isinstance(items, list):
        raise WorkflowError('receipts must be a list: [{"company", "role", "date", "evidence"}]')
    problems = []
    out = []
    for i, e in enumerate(items):
        if not isinstance(e, dict):
            problems.append(f"receipt {i} is not an object")
            continue
        company, role, when, ev = e.get("company"), e.get("role", ""), e.get("date"), e.get("evidence")
        bad = []
        if not isinstance(company, str) or not company.strip():
            bad.append("company must be text")
        if not isinstance(role, str):
            bad.append("role must be text (empty when unknown)")
        if not isinstance(when, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
            bad.append(f"date must be {DATE_FORMAT}")
        else:
            try:
                if date.fromisoformat(when) > today:
                    bad.append("date is in the future")
            except ValueError:
                bad.append("date is not a real date")
        if not isinstance(ev, str) or not ev.strip():
            bad.append("evidence must be a short quote or subject")
        elif len(ev) > 500:
            bad.append("evidence is over 500 characters; give a short quote or subject")
        if bad:
            name = company.strip() if isinstance(company, str) and company.strip() else f"receipt {i}"
            problems.append(f"{name}: {', '.join(bad)}")
        else:
            out.append({"company": company.strip(), "role": role.strip(), "date": when, "evidence": ev.strip()})
    if problems:
        shown = "; ".join(problems[:8]) + (f"; and {len(problems) - 8} more" if len(problems) > 8 else "")
        raise WorkflowError(f"sync result rejected, nothing was changed: {shown}")
    return out


def split_sync_result(data: Any) -> tuple[Any, Any]:
    """(updates, receipts) from the result file: an object, or a bare list that means updates."""
    if isinstance(data, list):
        return data, []
    if isinstance(data, dict):
        extra = sorted(set(data) - {"updates", "receipts"})
        if extra:
            raise WorkflowError(f"sync result rejected, nothing was changed: unknown key(s) {', '.join(extra)}")
        return data.get("updates", []), data.get("receipts", [])
    raise WorkflowError('expected {"updates": [...], "receipts": [...]} or a list of updates')


_WORD = re.compile(r"[^a-z0-9]+")


def norm_company(name: str) -> str:
    words = _WORD.sub(" ", name.lower()).split()
    while words and words[-1] in COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words)


def _role_words(role: str) -> list[str]:
    return [w for w in _WORD.sub(" ", role.lower()).split() if w not in SENIORITY]


def role_matches(receipt_role: str, job_role: str) -> bool:
    a, b = _role_words(receipt_role), _role_words(job_role)
    if not a or not b:
        return False
    if a == b or set(a) == set(b):
        return True
    pa, pb = f" {' '.join(a)} ", f" {' '.join(b)} "
    return pa in pb or pb in pa


def _moves_back(current: str, new: str) -> bool:
    if new == current or current not in RANK:
        return False
    if new == "rejected" and current in ("replied", "interview"):
        return False   # a rejection after a reply or an interview is real news
    return RANK[new] < RANK[current]


def _match_receipts(conn: sqlite3.Connection, receipts: list[dict[str, str]]) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Decide which job each receipt belongs to, before anything is written.

    Returns ({key: receipt}, report lines for the receipts that matched nothing). When two receipts
    land on the same job the earliest date wins and the rest are reported as duplicates."""
    rows = conn.execute("SELECT j.key, j.company, j.role, j.status, a.applied_at, a.outcome FROM jobs j "
                        "LEFT JOIN applications a ON a.key = j.key ORDER BY j.key").fetchall()
    by_company: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        name = norm_company(r["company"])
        if name:   # a blank company never matches anything
            by_company.setdefault(name, []).append(r)
    matched: dict[str, dict[str, str]] = {}
    lines: list[str] = []
    for rc in sorted(receipts, key=lambda r: r["date"]):
        label = f"{rc['company']} | {rc['role']}"
        same = by_company.get(norm_company(rc["company"]) or "\0", [])
        if not same:
            lines.append(f"unmatched: {label}")
            continue
        open_ = [r for r in same if not r["applied_at"]]
        if not open_:
            lines.append(f"already applied: {label}")
            continue
        live = [r for r in open_ if r["status"] != DROPPED]
        pool = live or open_
        if not live and not rc["role"]:   # only filtered-out jobs: too likely a job JobInTheBag never tracked
            lines.append(f"role needed: {label} (only a filtered-out job matches; the receipt names no role)")
            continue
        if len(pool) == 1:
            if rc["role"] and not role_matches(rc["role"], pool[0]["role"]):
                lines.append(f"mismatch: {label} (role does not match {pool[0]['role']})")
                continue
            pick = pool[0]
        else:
            fits = [r for r in pool if rc["role"] and role_matches(rc["role"], r["role"])]
            if len(fits) != 1:
                lines.append(f"ambiguous: {label} ({len(pool)} jobs)")
                continue
            pick = fits[0]
        if pick["key"] in matched:
            lines.append(f"duplicate: {label} (already matched to {pick['key']} by an earlier receipt)")
            continue
        matched[pick["key"]] = {**rc, "status": pick["status"], "outcome": pick["outcome"] or ""}
    return matched, lines


def sync_apply(home: Path, items: Any, force: bool = False, now: datetime | None = None) -> list[str]:
    """Apply sync results (receipts first, then updates). A job never moves backwards unless `force`.
    `items` is the result object or a bare list of updates. Returns the lines to print."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    raw_updates, raw_receipts = split_sync_result(items)
    entries = check_sync_items(raw_updates)
    receipts = check_receipts(raw_receipts, now.date())
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        lines, changed = [], 0
        matched, receipt_notes = _match_receipts(conn, receipts)
        for key, rc in sorted(matched.items(), key=lambda kv: (kv[1]["date"], kv[0])):
            if rc["outcome"]:   # an outcome without a date: fill in the date, never move it back
                db.set_application(conn, key, rc["date"], rc["outcome"], now)
                db.add_event(conn, key, "outcome", {"status": "applied", "date": rc["date"],
                             "note": f"applied date from receipt; kept {rc['outcome']}",
                             "evidence": rc["evidence"], "source": "sync-receipt"}, now)
                lines.append(f"{key}: applied date {rc['date']} set from receipt; kept {rc['outcome']}")
                continue
            _record(conn, key, "applied", date.fromisoformat(rc["date"]), "from application receipt", now,
                    {"evidence": rc["evidence"], "source": "sync-receipt"})
            lines.append(f"{key}: applied {rc['date']} from receipt ({rc['evidence'][:80]})")
            if rc["status"] not in (READY, EXPORTED):
                lines.append(f"warning: {key} had status {rc['status']}, not ready or exported")
        lines += receipt_notes
        for e in entries:
            key, status = e["key"], e["status"]
            app = get_application(conn, key)
            if app is None or not app["applied_at"] and not app["outcome"]:
                lines.append(f"skipped {key}: not marked applied")
                continue
            current = app["outcome"]
            if current == "withdrawn" and not force:
                lines.append(f"skipped {key}: marked withdrawn (use --force to change it)")
            elif current == status:
                lines.append(f"skipped {key}: already {status}")
            elif _moves_back(current, status) and not force:
                lines.append(f"skipped {key}: {current} -> {status} would move it backwards (use --force)")
            else:
                _record(conn, key, status, now.date(), "from status sync", now,
                        {"evidence": e["evidence"], "source": "sync"})
                lines.append(f"{key}: {current or 'applied'} -> {status} ({e['evidence'][:80]})")
                changed += 1
        conn.commit()
        lines.append(f"sync: {len(matched)} applied from receipts, {changed} updated, {len(entries) - changed} skipped")
        return lines
    finally:
        conn.close()
