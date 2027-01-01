"""Run lifecycle and the next/submit action protocol. See docs/architecture.md."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from jobinthebag import costs, db, gaps, lookback, triage, wordfile
from jobinthebag.config import (
    Profile,
    Track,
    bullets_path,
    db_path,
    ensure_dirs,
    facts_path,
    inbox_dir,
    jd_dir,
    job_out_dir,
    job_work_dir,
    key_safe,
    load_profile,
    out_dir,
    profile_path,
    track_json_path,
    track_path,
    work_dir,
)
from jobinthebag.errors import JobInTheBagError, ResumeError, WorkflowError
from jobinthebag.jd.check import LOGIN_PAGE, looks_like_jd
from jobinthebag.models import (
    CLOSED,
    DROPPED,
    EXPORTED,
    FETCHED,
    JUDGE,
    NEEDS_JD,
    NEEDS_REVIEW,
    PASTED,
    QUEUED,
    READY,
    REQUEST_FLAG,
    SHORTLISTED,
    SKIPPED,
    TAILORED,
    TAILORING,
    USER_STATUSES,
    JDResult,
    RawJob,
)
from jobinthebag.resume import base, picked, tracer
from jobinthebag.resume import build as rbuild
from jobinthebag.resume import docx_convert as rconvert
from jobinthebag.resume import docx_template as rtemplate
from jobinthebag.resume import model as rmodel
from jobinthebag.resume import render as rrender
from jobinthebag.resume.look import chosen
from jobinthebag.sources import LABELS

ATS_PREFIXES = ("gh:", "lv:", "ab:", "wk:", "sr:", "rc:")
DONE_WINDOW = timedelta(hours=1)
AGED = ("aged out", "aged out, no JD")      # why a job that waited too long was dropped
TWIN_WINDOW = timedelta(days=60)    # an earlier posting only makes a new one a duplicate within this time
TEXT_LIMIT = 150                    # longest title, company or location shown to a model
DATA_CHANGED = ("profile data changed while the action was open; check it and resubmit with "
                "--accept-data-change")
# Run state markers kept in runs.counts; the report ignores keys starting with "_".
_EMAIL, _COLLECTED, _FETCHED, _REPORT, _DONE = "_email", "_collected", "_fetched", "_report", "_done_sent"
_DRIVER, _PAUSED = "_driver", "_paused"   # who asked for the last step ("app" or "chat"); when the run was paused, or ""
_UNREAD = "_unread"   # a source that is switched on could not be read, so the next run looks back past this one
_BOARDS_FAILED = "_boards_failed"   # what people call the boards that could not be read; the mail is not read again for them
_STOPPED = "this run was stopped in the meantime; do not go on with it"
_MAIL_WHY = "_mail_unread"   # why the mail could not be read
_WEEKS = "_weeks"   # the weeks of mail still to read, when a run looks further back
_PAGES_ONLY = "_pages_only"   # a run that only reads the pages that the app's run left waiting
_PAGES = "_pages"   # the fetch_pages (browser) action was considered this run
_TAILOR_N, _TAILOR_SKIP = "_tailor_started", "_tailor_skipped"   # auto tailors begun this run; data problem seen
_BUDGET, _BUDGET_TAILOR = "_budget_hit", "_budget_tailor_left"   # the per-run cost cap stopped model work
MAX_TRIES = 3                       # tries per tailor or fix action before a job goes to needs_review
TAILOR_KINDS = ("tailor", "critique", "fix", "recheck")
RELEASED = {"released": True}        # result of a step put back by a pause: it is issued again
SET_ASIDE = "set_aside"             # result key of a step closed because the user marked or removed its job


# ---------------------------------------------------------------- JD files

def jd_file_name(key: str) -> str:
    return key_safe(key) + ".txt"


def save_jd(home: Path, row: dict[str, Any], text: str) -> str:
    """Write the JD with a short header. Returns the path relative to home, with forward slashes."""
    folder = jd_dir(home)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / jd_file_name(row["key"])
    if path.resolve().parent != folder.resolve():
        raise WorkflowError(f"unsafe file name for job {row['key']!r}")
    header = (f"Key: {row['key']}\nURL: {row.get('url') or ''}\nCompany: {row.get('company') or ''}\n"
              f"Title: {row.get('role') or ''}\nLocation: {row.get('location') or ''}\n"
              f"Salary: {row.get('salary_text') or ''}\n\n")
    path.write_text(header + (text or "").strip() + "\n", encoding="utf-8")
    return path.relative_to(Path(home)).as_posix()


JD_COPY_NAME = "Job description.txt"   # the copy kept beside the resume, for interview prep


def _copy_jd(home: Path, jd_path: str, folder: Path) -> None:
    """Put a copy of the cached job description in the job's folder. A missing JD or a failed copy is not an
    error: the resume matters more, and the next run tries again."""
    src = Path(home) / jd_path if jd_path else None
    if src is None or not src.is_file() or src.resolve().parent != jd_dir(home).resolve():
        return
    try:
        shutil.copyfile(src, folder / JD_COPY_NAME)
    except OSError:
        pass


def _backfill_jd_copies(conn: sqlite3.Connection, home: Path) -> None:
    """Add the job description to every job folder that lacks one (folders made before this was done)."""
    jds = {key_safe(r["key"]): r["jd_path"] for r in conn.execute("SELECT key, jd_path FROM jobs WHERE jd_path != ''")}
    try:
        months = [d for d in out_dir(home).iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}", d.name)]
        folders = [d for m in months for d in m.iterdir() if d.is_dir()]
    except OSError:
        return
    for folder in folders:
        if (folder / JD_COPY_NAME).exists():
            continue
        m = re.search(r"\(([^()]+)\)$", folder.name)
        tag = (m.group(1) if m else folder.name).removesuffix("-adhoc")
        if tag in jds:
            _copy_jd(home, jds[tag], folder)


def _jd_exists(home: Path, job: sqlite3.Row) -> bool:
    return bool(job["jd_path"]) and (Path(home) / job["jd_path"]).is_file()


def manual_key(url: str) -> str:
    return "mn:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- helpers

def _raw_to_row(raw: RawJob, now: datetime) -> dict[str, Any]:
    lo, hi, cur, period = raw.salary_min, raw.salary_max, raw.currency, raw.salary_period
    if lo is None and hi is None and raw.salary_text:
        lo, hi, parsed_cur, period = triage.parse_salary(raw.salary_text)
        cur = cur or parsed_cur
    flags = list(raw.flags)
    if raw.remote and "remote" not in flags:
        flags.append("remote")
    return dict(key=raw.key, source=raw.source, company=raw.company, role=raw.role,
                location=raw.location, url=raw.url, salary_text=raw.salary_text, salary_min=lo,
                salary_max=hi, currency=cur, salary_period=period,
                posted_at=db.iso(raw.posted_at) if raw.posted_at else None,
                found_at=db.iso(now), flags=flags)


def _raw_from_row(job: sqlite3.Row) -> RawJob:
    return RawJob(key=job["key"], source=job["source"], company=job["company"], role=job["role"],
                  location=job["location"], url=job["url"], salary_text=job["salary_text"],
                  salary_min=job["salary_min"], salary_max=job["salary_max"],
                  currency=job["currency"], salary_period=job["salary_period"],
                  posted_at=db.parse_ts(job["posted_at"]), flags=db.job_flags(job))


def _twin_entry(key: str, location: str, found_at: Any, status: str, reason: str) -> dict[str, Any]:
    return {"key": key, "location": location or "", "found": db.parse_ts(found_at), "status": status,
            "reason": reason or ""}


def _title_index(conn: sqlite3.Connection) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Existing jobs by normalized (company, title), oldest first, with what is needed to judge a twin."""
    index: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in conn.execute("SELECT key, company, role, location, found_at, status, reason FROM jobs "
                          "ORDER BY found_at, rowid"):
        k = (triage.normalize_company(r["company"]), triage.normalize_title(r["role"]))
        if k[0] and k[1]:
            index.setdefault(k, []).append(_twin_entry(r["key"], r["location"], r["found_at"], r["status"],
                                                       r["reason"]))
    return index


def _find_twin(entries: list[dict[str, Any]], location: str, now: datetime) -> str | None:
    """The first earlier job with the same company and title that makes this one a duplicate: same place (or
    either has none), found within 60 days, and not dropped by a rule."""
    for t in entries:
        if triage.is_rule_drop(t["status"], t["reason"]) or not triage.same_place(t["location"], location):
            continue
        if t["found"] is not None and now - t["found"] > TWIN_WINDOW:
            continue
        return t["key"]
    return None


def set_look_back(home: Path, text: str, now: datetime | None = None) -> str:
    """Let the next run look back to the start of a day, YYYY-MM-DD, or to the usual date with "off"."""
    home, now = Path(home), db.to_utc(now) if now else db.utcnow()
    since = None if text == "off" else lookback.parse(text, now)
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is not None and not _is_stale(run, profile, now):
            raise WorkflowError("a scout run is not finished. Let it finish first, then look further back")
        if since is None:
            lookback.forget(conn)
        else:
            lookback.save(conn, since)
        conn.commit()
    finally:
        conn.close()
    return "the next run looks back as usual" if since is None else f"the next run looks back to {text}"


def _begin(conn: sqlite3.Connection, now: datetime) -> int:
    """Start a run that reads the sources, from the date the user picked when that is earlier than the usual one."""
    usual, asked = _since(conn, now), lookback.read(conn)
    rid = db.start_run(conn, min(usual, asked) if asked else usual, now)
    if asked:
        db.set_count(conn, rid, lookback.RUN, db.iso(asked))
    return rid


def _bring_back(conn: sqlite3.Connection, home: Path, run_id: int, since: datetime, now: datetime) -> None:
    """Mark the waiting jobs posted since the date, so that their age does not drop them, and bring back the ones that
    only their age had dropped, unless the same job is in the list already. The newest copy comes back."""
    def posted_since(job: sqlite3.Row) -> bool:
        ref = triage.ref_time(job)
        return ref is not None and ref >= since and lookback.FLAG not in db.job_flags(job)

    for status in (JUDGE, QUEUED, FETCHED, NEEDS_JD):
        for job in db.jobs_by_status(conn, status):
            if posted_since(job):
                db.update_job(conn, job["key"], now=now, flags=[*db.job_flags(job), lookback.FLAG])
    listed: dict[tuple[str, str], list[str]] = {}
    for r in conn.execute("SELECT company, role, location FROM jobs WHERE status != ?", (DROPPED,)):
        listed.setdefault((triage.normalize_company(r["company"]), triage.normalize_title(r["role"])), []).append(r["location"])
    aged = [j for j in db.jobs_by_status(conn, DROPPED) if triage.reason_category(j["reason"] or "") in AGED and posted_since(j)]
    for job in sorted(aged, key=lambda j: triage.ref_time(j) or now, reverse=True):
        places = listed.setdefault((triage.normalize_company(job["company"]), triage.normalize_title(job["role"])), [])
        if any(triage.same_place(p, job["location"]) for p in places):
            continue
        places.append(job["location"])
        status = FETCHED if _jd_exists(home, job) else NEEDS_JD if job["reason"] == AGED[1] else QUEUED
        db.set_status(conn, job["key"], status, db.BROUGHT_BACK, run_id, now, flags=[*db.job_flags(job), lookback.FLAG])
        db.bump(conn, run_id, lookback.BACK)


def _since(conn: sqlite3.Connection, now: datetime) -> datetime:
    """From a day before the last run that read every source, so a run that was stopped early or could not read the
    mail hides nothing. At most 7 days."""
    since = now - timedelta(days=3)
    for run in db.finished_runs(conn):
        counts = json.loads(run["counts"])
        if counts.get(_PAGES_ONLY):
            continue
        if counts.get(_COLLECTED) and not counts.get(_UNREAD):
            since = db.parse_ts(run["started_at"]) - timedelta(days=1)
            break
        since = db.parse_ts(run["since"])   # no run read everything: where the oldest one began to look
    return max(since, now - timedelta(days=7))


# ---------------------------------------------------------------- deterministic steps

def _error(conn: sqlite3.Connection, run_id: int, text: str) -> None:
    db.append_count(conn, run_id, "errors", text)


_RESULTS = "sources"     # in the meta table: what the last run got from each source


def source_results(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """For each source by name: when it was last read ("at"), jobs "found" and "new", an "error" or "", and the boards that "failed"."""
    try:
        row = conn.execute("SELECT value FROM meta WHERE name = ?", (_RESULTS,)).fetchone()
        return json.loads(row["value"]) if row else {}
    except (sqlite3.OperationalError, ValueError):       # a database from before the table
        return {}


def _keep_result(conn: sqlite3.Connection, src: Any, now: datetime, found: int, new: int, error: str) -> None:
    results = source_results(conn)
    results[getattr(src, "name", "source")] = {"at": db.iso(now), "found": found, "new": new, "error": error, "failed": f if isinstance(f := getattr(src, "failed", []), list) else []}
    conn.execute("INSERT INTO meta (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value", (_RESULTS, json.dumps(results)))


def _collect(conn: sqlite3.Connection, home: Path, profile: Profile, run: sqlite3.Row,
             sources: list[Any], now: datetime) -> None:
    run_id = run["id"]
    since = db.parse_ts(run["since"])
    further = bool(db.get_counts(conn, run_id).get(lookback.RUN))      # read the mail again
    index = _title_index(conn)
    for src in sources:
        web = LABELS.get(getattr(src, "name", ""), "")       # not the mail
        if hasattr(src, "known"):
            src.known = lambda key: db.get_job(conn, key) is not None
        account = getattr(src, "mail_account", "")
        if account:   # a mailbox source resumes after the highest message it already read
            before = db.get_mail_state(conn, account)
            src.mail_state = (before[0], 0) if further else before
        try:
            # Known jobs are skipped, so looking further back makes up for a run in which a board could not be read.
            raws = list(src.collect(min(since, now - timedelta(hours=profile.search.max_age_hours)) if web else since))
        except Exception as e:  # a failing source is reported, the run goes on
            _error(conn, run_id, f"{getattr(src, 'name', 'source')}: {type(e).__name__}: {e}")
            if web:
                db.append_count(conn, run_id, _BOARDS_FAILED, web)
            else:
                db.set_count(conn, run_id, _UNREAD, True)
            _keep_result(conn, src, now, 0, 0, str(e) or type(e).__name__)
            conn.commit()
            continue
        new = sum(db.get_job(conn, key) is None for key in {raw.key for raw in raws})
        for raw in raws:
            try:
                _ingest(conn, home, profile, run_id, raw, index, now)
                conn.commit()
            except Exception as e:   # one bad job is reported and skipped, never blocks the run
                conn.rollback()
                _error(conn, run_id, f"{raw.key}: skipped, {type(e).__name__}: {e}")
                conn.commit()
        new_state = getattr(src, "new_mail_state", None)
        if account and new_state:
            db.set_mail_state(conn, account, new_state[0], max(new_state[1], before[1]) if new_state[0] == before[0] else new_state[1], now)
        stats = {k: getattr(src, k) for k in ("parsed", "skipped", "skipped_old", "skipped_unknown",
                                              "failed") if isinstance(getattr(src, k, None), int)}
        if stats:
            db.set_count(conn, run_id, "email", stats)
        if getattr(src, "unread", ""):
            _mail_unread(conn, run_id, src.unread)
        errors = getattr(src, "errors", None) or []
        for msg in errors:
            _error(conn, run_id, f"{getattr(src, 'name', 'source')}: {msg}")
        if web and errors:
            db.append_count(conn, run_id, _BOARDS_FAILED, web)
        unread = "" if web else getattr(src, "unread", "") or db.get_counts(conn, run_id).get(_MAIL_WHY, "")
        why = f"your email was not read: {unread}" if unread else errors[0] if web and errors else ""
        _keep_result(conn, src, now, len(raws), new, why)
        conn.commit()


def _ingest(conn: sqlite3.Connection, home: Path, profile: Profile, run_id: int, raw: RawJob,
            index: dict[tuple[str, str], list[dict[str, Any]]], now: datetime) -> None:
    db.bump(conn, run_id, "collected")
    if db.get_job(conn, raw.key):
        db.bump(conn, run_id, "duplicates")
        return
    row = _raw_to_row(raw, now)
    ck = (triage.normalize_company(raw.company), triage.normalize_title(raw.role))
    twin = _find_twin(index.get(ck, []), row["location"], now) if ck[0] and ck[1] else None
    if twin:
        status, reason = DROPPED, f"duplicate of {twin}"
    else:
        status, reason = triage.apply_rules(row, profile)
    db.insert_job(conn, row, now)
    if raw.jd_text and (status != DROPPED or twin):
        row["jd_path"] = save_jd(home, row, raw.jd_text)
        db.update_job(conn, raw.key, now=now, jd_path=row["jd_path"])
        if twin:
            t = db.get_job(conn, twin)
            if t is not None and not _jd_exists(home, t) and t["status"] in (JUDGE, QUEUED, NEEDS_JD):
                db.update_job(conn, twin, now=now, jd_path=row["jd_path"])
                db.add_event(conn, twin, "enriched", {"from": raw.key, "run": run_id}, now)
                if t["status"] == NEEDS_JD:
                    db.set_status(conn, twin, FETCHED, "JD from " + raw.key, run_id, now)
    db.set_status(conn, raw.key, status, reason, run_id, now)
    if twin:
        db.bump(conn, run_id, "duplicates")
        t = db.get_job(conn, twin)
        if t is not None and t["status"] == NEEDS_JD and raw.source in LABELS:      # its double can lend a description, so try again now
            db.update_job(conn, twin, now=now, jd_tried_at="")
    else:
        if ck[0] and ck[1]:
            index.setdefault(ck, []).append(_twin_entry(raw.key, row["location"], row["found_at"], status, reason))
        if status == DROPPED:
            db.bump(conn, run_id, "dropped", sub=triage.reason_category(reason))


def _enrich(conn: sqlite3.Connection, home: Path, job: sqlite3.Row) -> str:
    """JD path of an ATS job with the same company and title, or ''."""
    for r in conn.execute("SELECT * FROM jobs WHERE jd_path != '' AND key != ?", (job["key"],)):
        if r["key"].startswith(ATS_PREFIXES) and _jd_exists(home, r) \
                and triage.same_job(job["company"], job["role"], r["company"], r["role"]):
            return r["jd_path"]
    return ""


RESTORED_FLAG = "restored"   # set by `jobinthebag restore`: the user brought this job back, so it never ages out


def restore(home: Path, key: str, now: datetime | None = None) -> str:
    """Bring a filtered-out job back: to scoring when its JD is saved, else to needs_jd."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        if job["status"] != DROPPED:
            raise WorkflowError(f"{key} is not filtered out (status {job['status']})")
        reason = job["reason"] or ""
        if reason.startswith("duplicate of ") and db.get_job(conn, reason.removeprefix("duplicate of ")) is not None:
            raise WorkflowError(f"{key} is a {job['reason']}; restore that one instead")
        flags = db.job_flags(job)
        if RESTORED_FLAG not in flags:
            flags.append(RESTORED_FLAG)
        db.update_job(conn, key, now=now, flags=flags)
        if _jd_exists(home, job):
            db.set_status(conn, key, FETCHED, "restored by you", None, now)
            line = f"{key}: restored; it will be scored in the next run"
        else:
            db.set_status(conn, key, NEEDS_JD, "restored by you", None, now)
            line = (f"{key}: restored; it needs a JD: paste it with "
                    f"jobinthebag add --key {key} --jd-file FILE, or the next run will try to fetch it")
        db.add_event(conn, key, "restored", {"from": job["reason"] or ""}, now)
        conn.commit()
        return line
    finally:
        conn.close()


def remove(home: Path, key: str, now: datetime | None = None) -> str:
    """Soft delete: keep the job and its status, but leave it out of runs, counts and stats."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        if job["status"] == DROPPED:
            raise WorkflowError(f"{key} is already filtered out")
        flags = db.job_flags(job)
        if db.REMOVED_FLAG in flags:
            raise WorkflowError(f"{key} is already removed; undo it with jobinthebag unremove {key}")
        db.update_job(conn, key, now=now, flags=flags + [db.REMOVED_FLAG])
        db.add_event(conn, key, "removed", {"status": job["status"]}, now)
        conn.commit()
        return f"{key}: removed; runs and counts leave it out. Undo with jobinthebag unremove {key}"
    finally:
        conn.close()


def unremove(home: Path, key: str, now: datetime | None = None) -> str:
    """Undo `remove`: the job comes back exactly as it was."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        flags = db.job_flags(job)
        if db.REMOVED_FLAG not in flags:
            raise WorkflowError(f"{key} is not removed")
        db.update_job(conn, key, now=now, flags=[f for f in flags if f != db.REMOVED_FLAG])
        db.add_event(conn, key, "unremoved", {"status": job["status"]}, now)
        conn.commit()
        return f"{key}: back in your list ({job['status']})"
    finally:
        conn.close()


def _age_out_needs_jd(conn: sqlite3.Connection, profile: Profile, run_id: int, now: datetime) -> None:
    """Jobs still waiting for a pasted JD age out like queued ones. Runs before this run's fetch step, so
    only jobs from earlier runs are touched."""
    for job in db.jobs_by_status(conn, NEEDS_JD):
        if RESTORED_FLAG not in db.job_flags(job) and lookback.aged_out(job, profile, now):
            db.set_status(conn, job["key"], DROPPED, AGED[1], run_id, now)
            db.bump(conn, run_id, "dropped", sub=AGED[1])
    conn.commit()


def _fetch_one(conn: sqlite3.Connection, home: Path, run_id: int, job: sqlite3.Row, get_sources: Any,
               now: datetime, chain: list[Any] | None = None, blocked: set[str] | None = None) -> None:
    key = job["key"]
    if _jd_exists(home, job):
        db.set_status(conn, key, FETCHED, "JD already saved", run_id, now)
        db.bump(conn, run_id, "fetched")
        return
    path = _enrich(conn, home, job)
    if path:
        db.set_status(conn, key, FETCHED, "JD matched from a watched board", run_id, now, jd_path=path)
        db.bump(conn, run_id, "fetched")
        db.bump(conn, run_id, "enriched")
        return
    result: JDResult | None = None
    note = ""
    src = next((s for s in get_sources() if getattr(s, "name", None) == job["source"]), None)
    if src is not None:
        try:
            result = src.fetch_jd(_raw_from_row(job))
        except Exception as e:
            note = f"JD fetch failed: {type(e).__name__}: {e}"
            _error(conn, run_id, f"{key}: {note}")
    if result is None:
        result = _from_double(conn, run_id, key, get_sources())
    found_by = ""
    if result is None and chain:
        result, found_by, tried = _run_chain(conn, run_id, job, chain, blocked if blocked is not None else set())
        if result is None and tried:
            note = "no JD from " + ", ".join(tried)
    if result is None:
        db.update_job(conn, key, now=now, jd_tried_at=db.iso(now))
        if job["status"] == NEEDS_JD:
            db.update_job(conn, key, now=now, reason=note or "no JD available")
        else:
            db.set_status(conn, key, NEEDS_JD, note or "no JD available", run_id, now)
            db.bump(conn, run_id, "needs_jd")
    elif not result.open:
        db.set_status(conn, key, CLOSED, "posting closed", run_id, now)
        db.bump(conn, run_id, "closed")
    else:
        path = save_jd(home, dict(job), result.text)
        db.set_status(conn, key, FETCHED, f"JD from {found_by}" if found_by else "", run_id, now, jd_path=path)
        db.bump(conn, run_id, "fetched")
        if found_by:
            db.bump(conn, run_id, "jd_" + found_by)


def _from_double(conn: sqlite3.Connection, run_id: int, key: str, sources: list[Any]) -> JDResult | None:
    """The description of the same job on a site that gives one, such as Reed's copy of a job from an alert email."""
    for r in conn.execute("SELECT * FROM jobs WHERE status = ? AND reason = ?", (DROPPED, f"duplicate of {key}")).fetchall():
        src = next((s for s in sources if r["source"] in LABELS and getattr(s, "name", None) == r["source"]), None)
        try:
            got = src.fetch_jd(_raw_from_row(r)) if src is not None else None
        except Exception as e:
            _error(conn, run_id, f"{r['key']}: JD fetch failed: {type(e).__name__}: {e}")
            continue
        if got is not None and got.open and got.text:
            return got
    return None


def _run_chain(conn: sqlite3.Connection, run_id: int, job: sqlite3.Row, chain: list[Any],
               blocked: set[str]) -> tuple[JDResult | None, str, list[str]]:
    """Try each resolver in order. Returns (result, the resolver that found it, the resolvers tried).
    A resolver that raises Blocked is added to `blocked` and skipped for the rest of the run."""
    from jobinthebag.jd.base import Blocked
    tried: list[str] = []
    for r in chain:
        if r.name in blocked or not r.applies(job):
            continue
        tried.append(r.name)
        try:
            result = r.resolve(job)
        except Blocked as e:
            blocked.add(r.name)
            _error(conn, run_id, f"{r.name}: blocked at {job['key']} ({e}); skipped for the rest of this run")
            continue
        except Exception as e:   # a JD source never stops the run
            _error(conn, run_id, f"{job['key']}: {r.name} failed, {type(e).__name__}: {e}")
            continue
        if result is not None:
            return result, r.name, tried
    return None, "", tried


RETRY_AFTER = timedelta(hours=20)   # "once a day", with slack so a daily run a little early still retries


def _due_for_retry(job: sqlite3.Row, now: datetime) -> bool:
    tried = db.parse_ts(job["jd_tried_at"])
    return tried is None or now - tried >= RETRY_AFTER


def _fetch_step(conn: sqlite3.Connection, home: Path, profile: Profile, run_id: int,
                get_sources: Any, get_chain: Any, now: datetime) -> None:
    """Fetch JDs for queued jobs, then retry jobs still waiting for a JD (once a day), within
    `fetch_per_run` together. Jobs with no JD source left become `needs_jd`."""
    ranked = triage.rank(db.jobs_by_status(conn, QUEUED), profile)
    cap = profile.limits.fetch_per_run
    todo, rest = ranked[:cap], ranked[cap:]
    chain = get_chain() or []
    if len(todo) < cap:       # without a chain, only a job whose double was just found
        due = [j for j in db.jobs_by_status(conn, NEEDS_JD) if (_due_for_retry(j, now) if chain else not j["jd_tried_at"])]
        todo += triage.rank(due, profile)[:cap - len(todo)]
    counts = db.get_counts(conn, run_id)
    blocked: set[str] = set(counts.get("_blocked", []))
    for r in chain:   # a resolver's per-run limits survive a restart of `next` within the run
        if hasattr(r, "restore"):
            r.restore(counts.get("_state_" + r.name, {}))
    db.set_count(conn, run_id, "_jd_chain", [r.name for r in chain])
    for job in todo:
        try:
            _fetch_one(conn, home, run_id, job, get_sources, now, chain, blocked)
        except Exception as e:   # one bad job is reported and parked, never blocks the run
            conn.rollback()
            _error(conn, run_id, f"{job['key']}: fetch step failed, {type(e).__name__}: {e}")
            db.set_status(conn, job["key"], NEEDS_JD, "fetch step failed", run_id, now)
        db.set_count(conn, run_id, "_blocked", sorted(blocked))
        for r in chain:
            if hasattr(r, "snapshot"):
                db.set_count(conn, run_id, "_state_" + r.name, r.snapshot())
        conn.commit()
    for job in rest:
        if lookback.aged_out(job, profile, now):
            db.set_status(conn, job["key"], DROPPED, AGED[0], run_id, now)
            db.bump(conn, run_id, "dropped", sub=AGED[0])
    conn.commit()


# ---------------------------------------------------------------- actions

def _job_lines(rows: list[sqlite3.Row]) -> list[str]:
    return [f"- {r['company']} | {r['role']} | {r['url']}" for r in rows]


def build_report(conn: sqlite3.Connection, run: sqlite3.Row, home: Path | None = None,
                 profile: Profile | None = None) -> str:
    c = json.loads(run["counts"])
    if profile is None:
        try:
            profile = load_profile(home) if home is not None else Profile()
        except JobInTheBagError:
            profile = Profile()
    rid = run["id"]
    lines = [f"JobInTheBag run {rid}, since {run['since']}"]
    lines.append(f"Collected: {c.get('collected', 0)} (duplicates: {c.get('duplicates', 0)})")
    dropped = c.get("dropped", {})
    detail = ", ".join(f"{k} {v}" for k, v in sorted(dropped.items(), key=lambda kv: -kv[1]))
    lines.append(f"Dropped: {sum(dropped.values())}" + (f" ({detail})" if detail else ""))
    lines.append(f"Judged: {c.get('judged', 0)}")
    lines.append(f"JD fetched: {c.get('fetched', 0)}, needs JD: {c.get('needs_jd', 0)}, "
                 f"closed: {c.get('closed', 0)}")
    waiting = len(db.jobs_by_status(conn, QUEUED))
    if waiting:
        lines.append(f"Waiting for the next run: {waiting} (fetch_per_run is "
                     f"{profile.limits.fetch_per_run})")
    chain_names = c.get("_jd_chain") or []
    if chain_names:
        parts = [f"{n} {c.get('jd_' + n, 0)}" for n in chain_names]
        parts.append(f"still need a JD {len(db.jobs_by_status(conn, NEEDS_JD))}")
        lines.append("JD sources: " + ", ".join(parts))
        for n in c.get("_blocked") or []:
            lines.append(f"{n}: blocked this run; its remaining jobs went to the next source")
        if c.get("_browser_stopped"):
            lines.append(f"browser: stopped {c['_browser_stopped']}")
            if "signed in to LinkedIn" in c["_browser_stopped"]:
                lines.append("Sign out of LinkedIn in the Claude browser pane; JobInTheBag reads job pages only signed out.")
    lines.append(f"Scored: {c.get('scored', 0)}, shortlisted: {c.get('shortlisted', 0)}, "
                 f"skipped: {c.get('skipped', 0)}")
    em = c.get("email")
    if em:
        lines.append("Email alerts: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in em.items()))
    if c.get(_MAIL_WHY):
        lines.append(f"Your email was not read: {c[_MAIL_WHY]}")
    keys = []
    score_reason: dict[str, str] = {}
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'status' ORDER BY id"):
        d = json.loads(ev["data"])
        if d.get("run") == rid and d.get("to") == SHORTLISTED:
            keys.append(ev["key"])
            score_reason[ev["key"]] = d.get("reason", "")
    lines.append("")
    lines.append("Shortlisted:" if keys else "Shortlisted: none")
    for k in dict.fromkeys(keys):
        j = db.get_job(conn, k)
        if j is not None and db.REMOVED_FLAG not in db.job_flags(j):
            score = f"{j['score']:g}" if j["score"] is not None else "?"
            lines.append(f"- {j['company']} | {j['role']} | score {score} | track {j['track']} | "
                         f"{score_reason.get(k, j['reason'])} | {j['url']}")
    need_all = db.jobs_by_status(conn, NEEDS_JD)
    need = [r for r in need_all if r["found_at"] >= run["started_at"]]   # ISO timestamps sort as text
    if need:
        lines.append("")
        lines.append("Need a JD pasted (jobinthebag add --key KEY --jd-file FILE):")
        lines += [f"- {r['key']} | {r['company']} | {r['role']} | {r['url']}" for r in need]
    if len(need_all) > len(need):
        lines.append("")
        lines.append(f"{len(need_all) - len(need)} older job(s) still need a JD (see `jobinthebag status --status needs_jd`)")
    lines += _tailoring_report(conn, run, c, home)
    if c.get("errors"):
        lines.append("")
        lines.append("Source errors:")
        lines += [f"- {e}" for e in c["errors"]]
    if c.get(_BUDGET):
        left = len(db.jobs_by_status(conn, JUDGE)) + len(db.jobs_by_status(conn, FETCHED)) \
            + int(c.get(_BUDGET_TAILOR, 0))
        lines += ["", f"Budget reached: {left} jobs left for the next run"]
    lines += _gaps_report(conn, run, c)
    lines += ["", f"Estimated model cost this run: {costs.money(costs.run_estimate(conn, rid, profile))} "
                  f"(estimates from [costs]; tune them in profile.toml)"]
    return "\n".join(lines)


def _gaps_report(conn: sqlite3.Connection, run: sqlite3.Row, c: dict[str, Any]) -> list[str]:
    """The gap interview reminder, and gaps the critic still sees on topics the user answered yes."""
    out = []
    when = db.parse_ts(run["finished_at"]) if run["finished_at"] else db.utcnow()
    d = gaps.due(conn, when)
    if d["due"]:
        out.append(f"Gap interview due: {d['topics']} topic(s) from {d['jobs']} job(s). "
                   f"Run /jobinthebag:gaps or open the Gaps tab in the dashboard app.")
    for note in c.get("_gap_after_yes", []):
        out.append(f"The critic still sees a gap in {note}; the answer you gave was not used there.")
    return [""] + out if out else []


def _new_action(conn: sqlite3.Connection, run_id: int, kind: str, payload: dict[str, Any],
                now: datetime) -> sqlite3.Row:
    if db.get_counts(conn, run_id).get(_PAUSED):      # stopped while this `next` was at work
        raise WorkflowError(_STOPPED)
    aid = db.create_action(conn, run_id, kind, payload, now)
    action = db.get_action(conn, aid)
    return action


def _render(action: sqlite3.Row) -> dict[str, Any]:
    payload = {k: v for k, v in json.loads(action["payload"]).items() if not k.startswith("_")}
    return {"action": action["kind"], "id": action["id"], "run_id": action["run_id"], **payload}


def _clean_text(value: Any, limit: int = TEXT_LIMIT) -> str:
    """Text from an outside source, made safe to show a model: control and format characters removed
    (line breaks and tabs become spaces), spaces collapsed, cut to `limit` characters."""
    out = []
    for ch in str(value or ""):
        cat = unicodedata.category(ch)
        if ch in "\t\n\r\x0b\x0c" or cat in ("Zl", "Zp", "Zs"):
            out.append(" ")
        elif not cat.startswith("C"):
            out.append(ch)
    return " ".join("".join(out).split())[:limit].strip()


def _sha(path: Path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def _data_hashes(home: Path, profile: Profile, track_name: str | None) -> dict[str, str]:
    """SHA-256 of the files a tailor or fix result depends on."""
    return {"facts": _sha(facts_path(home)), "bullets": _sha(bullets_path(home)),
            "track": _sha(_track_file(home, profile, track_name or "")), "profile": _sha(profile_path(home))}


def _score_hashes(home: Path, profile: Profile) -> dict[str, str]:
    """SHA-256 of the profile and every track file a score result depends on."""
    out = {"profile": _sha(profile_path(home))}
    for t in profile.tracks:
        out[f"track:{t.name}"] = _sha(track_json_path(home, t) if _edited(home, t) else track_path(home, t))
    return out


def _edited(home: Path, track: Track) -> dict[str, Any] | None:
    """The track's main resume when it was edited in the app. The text the user gave at setup is then out of date."""
    try:
        data = rmodel.load_track(track_json_path(home, track))
    except ResumeError:
        return None
    return data if base.edited(data) else None


def _scored_resumes(home: Path, profile: Profile, folder: Path) -> list[dict[str, str]]:
    """What the scorer reads for each track: the user's own file, or the edited main resume as text in `folder`."""
    out = []
    for i, t in enumerate(profile.tracks, 1):
        path, track = track_path(home, t), _edited(home, t)
        if track:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"resume-{i}.txt"
            path.write_text(rrender.render_text(base.fill(track, rmodel.load_bullets(bullets_path(home)))), encoding="utf-8")
        out.append({"name": t.name, "label": t.label, "resume_path": str(path)})
    return out


def refresh_open_hashes(conn: sqlite3.Connection, home: Path, before: dict[str, str]) -> int:
    """After a gap interview answer (facts and bullets only grew: one that changes a bullet waits for these steps), take the new facts and bullets as the
    state open tailor and fix actions rest on. Only actions whose saved facts and bullets hashes equal
    `before` (the files just before the answer) are updated, and only those two hashes: any other change
    made while the action was open is still caught. Returns how many were updated."""
    run = db.open_run(conn)
    if run is None:
        return 0
    n = 0
    for a in conn.execute("SELECT * FROM actions WHERE run_id = ? AND submitted_at IS NULL", (run["id"],)).fetchall():
        payload = json.loads(a["payload"])
        saved = payload.get("_hashes")
        if isinstance(saved, dict) and all(saved.get(k) == before.get(k) for k in ("facts", "bullets")):
            saved.update({"facts": _sha(facts_path(home)), "bullets": _sha(bullets_path(home))})
            db.set_action_payload(conn, a["id"], payload)
            n += 1
    conn.commit()
    return n


def _check_data_unchanged(payload: dict[str, Any], current: dict[str, str], accept: bool) -> None:
    """Reject a result when the user's data changed while its action was open (a model that was
    steered by a job description could have edited it). With `accept`, take the new state and go on."""
    saved = payload.get("_hashes")
    if saved is None or saved == current:
        return
    if not accept:
        raise WorkflowError(DATA_CHANGED)
    payload["_hashes"] = current


def _email_settings(profile: Profile) -> dict[str, Any] | None:
    em = profile.sources.get("email_alerts")
    if em and em.get("enabled", True) and em.get("mode", "agent") == "agent" and em.get("senders"):
        return em
    return None


def _is_stale(run: sqlite3.Row, profile: Profile, now: datetime) -> bool:
    started = db.parse_ts(run["started_at"])
    return started is not None and now - started > timedelta(hours=profile.run.stale_hours)


def _cycle_start(conn: sqlite3.Connection, key: str) -> tuple[str, bool]:
    """(status before the latest tailor cycle began, whether that cycle was a manual request)."""
    for ev in conn.execute("SELECT data FROM events WHERE key = ? AND kind = 'status' ORDER BY id DESC", (key,)):
        d = json.loads(ev["data"])
        if d.get("to") == TAILORING and d.get("reason") in ("manual tailor", "tailor action issued"):
            prev = d.get("from") or SHORTLISTED
            return (SHORTLISTED if prev in (TAILORING, TAILORED) else prev), d["reason"] == "manual tailor"
    return SHORTLISTED, False


def settled(conn: sqlite3.Connection, key: str, status: str) -> tuple[str, bool]:
    """Where a job that was in `status` can go back to, and whether to queue its tailor request again. A job cannot
    go back to a tailoring step that was closed in the meantime: it goes to where that cycle began."""
    if status not in (TAILORING, TAILORED):
        return status, False
    payloads = conn.execute(f"SELECT payload FROM actions WHERE submitted_at IS NULL AND kind IN ({','.join('?' * len(TAILOR_KINDS))})", TAILOR_KINDS)
    if any(json.loads(a["payload"]).get("key") == key for a in payloads):
        return status, False
    return _cycle_start(conn, key)


def _user_decision(job: sqlite3.Row | None) -> str:
    """What the user decided about a job that ends the run's work on it, or ""."""
    if job is None:
        return ""
    if db.REMOVED_FLAG in db.job_flags(job):
        return "you removed it"
    return f"you marked it {job['status']}" if job["status"] in USER_STATUSES else ""


def _set_aside(conn: sqlite3.Connection, action: sqlite3.Row, now: datetime) -> str:
    """Close an open tailoring step whose job the user has marked or removed since it was issued, and say why.
    Returns "" and does nothing for any other action. The step is not closed as skipped: its work may be
    done, so it still counts in the cost estimate."""
    if action["kind"] not in TAILOR_KINDS:
        return ""
    key = json.loads(action["payload"]).get("key", "")
    job = db.get_job(conn, key)
    why = _user_decision(job)
    if not why:
        return ""
    if job["status"] in (TAILORING, TAILORED):      # removed: `unremove` must not bring back a job stuck mid-step
        db.set_status(conn, key, _cycle_start(conn, key)[0], why, action["run_id"], now)
    db.close_action(conn, action["id"], {SET_ASIDE: why}, now)
    conn.commit()
    return _set_aside_message(key, why)


def _set_aside_message(key: str, why: str) -> str:
    return f"{key}: {why}, so this step was closed and its result is not used"


def _release(conn: sqlite3.Connection, action: sqlite3.Row, now: datetime, reason: str, result: dict[str, Any]) -> str:
    """Close an open step without its result and put its work back, so the engine issues it again. Never settles a job
    into a final status, as `skip` does. Returns the key of the job whose resume starts again, or ""."""
    if _set_aside(conn, action, now):
        return ""
    rid, kind, again = action["run_id"], action["kind"], ""
    if kind == "save_emails":
        db.set_count(conn, rid, _EMAIL, False)
    elif kind == "fetch_pages":
        db.set_count(conn, rid, _PAGES, False)
        db.set_count(conn, rid, "_jd_chain", [n for n in db.get_counts(conn, rid).get("_jd_chain") or [] if n != "browser"])
    elif kind == "report":
        db.set_count(conn, rid, _REPORT, False)
    elif kind in TAILOR_KINDS:
        key = json.loads(action["payload"])["key"]
        job = db.get_job(conn, key)
        if job is not None and job["status"] in (TAILORING, TAILORED):
            again = key
            prev, manual = _cycle_start(conn, key)
            db.set_status(conn, key, prev, reason, rid, now, flags=_flags(job, add=REQUEST_FLAG if manual else None))
            for name in ("tailor_started", *(() if manual else (_TAILOR_N,)), *(() if kind == "tailor" else ("tailored",))):
                db.set_count(conn, rid, name, max(0, db.get_counts(conn, rid).get(name, 0) - 1))
    db.close_action(conn, action["id"], result, now)
    return again


def pause(home: Path, now: datetime | None = None, driver: str = "") -> str:
    """Stop the open run where it is, to be continued: its open step is put back and the user's files can be edited
    again. `driver` takes the run from who had it. Returns the key of the job whose resume will be written again, or ""."""
    now = db.to_utc(now) if now else db.utcnow()
    if not db_path(home).is_file():
        return ""
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is None:
            return ""
        act = db.open_action(conn, run["id"])
        again = _release(conn, act, now, "run stopped, the resume starts again", RELEASED) if act is not None else ""
        db.set_count(conn, run["id"], _PAUSED, db.iso(now))
        if driver:
            db.set_count(conn, run["id"], _DRIVER, driver)
        conn.commit()
        return again
    finally:
        conn.close()


def is_paused(run: sqlite3.Row) -> bool:
    return bool(json.loads(run["counts"]).get(_PAUSED))


def driver_of(run: sqlite3.Row) -> str:
    return json.loads(run["counts"]).get(_DRIVER) or "chat"


def use_up_done(conn: sqlite3.Connection) -> None:
    """Count the last run's `done` as given, so that the next `next` starts a run."""
    last = db.last_finished_run(conn)
    if last is not None:
        db.set_count(conn, last["id"], _DONE, True)
        conn.commit()


def data_changed(home: Path) -> bool:
    """Did the user's files change while the open step was out? The engine then refuses its result."""
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        act = db.open_action(conn, run["id"]) if run is not None else None
        payload = json.loads(act["payload"]) if act is not None else {}
        if payload.get("_hashes") is None:
            return False
        profile = load_profile(home)
        now = _score_hashes(home, profile) if act["kind"] == "score" else _data_hashes(home, profile, payload["track"])  # type: ignore[index]
        return now != payload["_hashes"]
    except (JobInTheBagError, KeyError):
        return True      # a file that cannot be read any more
    finally:
        conn.close()


def end_paused(home: Path, now: datetime) -> None:
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is not None and is_paused(run):
            db.finish_run(conn, run["id"], now, "stopped, then closed by a clear or restore")
            conn.commit()
    finally:
        conn.close()


def _close_stale_run(conn: sqlite3.Connection, run: sqlite3.Row, now: datetime) -> None:
    """Close a run that was left open too long. Its open actions are closed as skipped without settling
    their jobs into final statuses; jobs that were mid-tailoring go back to where the cycle began (a manual
    request is queued again), so they are redone in the fresh run. Jobs waiting in `judge` or `fetched` stay
    as they are: the next run issues their actions again."""
    rid = run["id"]
    for a in conn.execute("SELECT * FROM actions WHERE run_id = ? AND submitted_at IS NULL ORDER BY id",
                          (rid,)).fetchall():
        _release(conn, a, now, "run closed as stale, redone", {"skipped": True})
    db.finish_run(conn, rid, now, "closed as stale")
    conn.commit()


def _request_time(conn: sqlite3.Connection, key: str) -> datetime | None:
    row = conn.execute("SELECT at FROM events WHERE key = ? AND kind = 'tailor_requested' ORDER BY id DESC",
                       (key,)).fetchone()
    return db.parse_ts(row["at"]) if row else None


def _may_say_done(conn: sqlite3.Connection, last: sqlite3.Row, now: datetime) -> bool:
    """True when the last finished run just ended and nothing new asks for another one. Tailor requests
    still waiting after a run that stopped on the budget do not count (they would stop it again), unless
    they were made after that run finished."""
    counts = json.loads(last["counts"])
    fin = db.parse_ts(last["finished_at"])
    if counts.get(_DONE) or not fin or abs(now - fin) >= DONE_WINDOW:
        return False
    pending = _requested_jobs(conn)
    if counts.get(_BUDGET):
        pending = [j for j in pending if (_request_time(conn, j["key"]) or fin) > fin]
    return not pending


PAGES_WINDOW = timedelta(hours=1)
_PAGES_REQUEST = "pages_request"       # in the meta table


def waiting_pages(conn: sqlite3.Connection, profile: Profile) -> int:
    """Jobs whose page a chat could read. 0 when page reading is off."""
    return sum(1 for j in db.jobs_by_status(conn, NEEDS_JD) if _page_url(j)) if "browser" in profile.jd.chain else 0


def request_pages(home: Path, now: datetime | None = None) -> str:
    """Make the next run of a chat read the waiting pages and nothing else, with what the last run left of the limits."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        if run is not None and not _is_stale(run, profile, now):
            raise WorkflowError("a scout run is not finished")
        waiting = waiting_pages(conn, profile)
        if not waiting:
            raise WorkflowError("no jobs wait for a page to be read")
        last = db.last_finished_run(conn)
        used = {"at": db.iso(now), "tailored": 0, "cost": 0.0}
        if last is not None:
            used["tailored"] = db.get_counts(conn, last["id"]).get(_TAILOR_N, 0)
            used["cost"] = costs.spent(conn, last["id"], profile)
        conn.execute("INSERT INTO meta (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                     (_PAGES_REQUEST, json.dumps(used)))
        conn.commit()
        return f"{waiting} job page{'' if waiting == 1 else 's'} can be read in a Claude chat"
    finally:
        conn.close()


def _take_pages_request(conn: sqlite3.Connection, now: datetime) -> dict[str, Any] | None:
    """The request, once. An old one lapses."""
    row = conn.execute("SELECT value FROM meta WHERE name = ?", (_PAGES_REQUEST,)).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM meta WHERE name = ?", (_PAGES_REQUEST,))
    asked = json.loads(row["value"])
    return asked if abs(now - db.parse_ts(asked["at"])) < PAGES_WINDOW else None


def _need_a_resume(home: Path, profile: Profile) -> None:
    """There is nothing to score a job against after the resume was cleared, or before it was added."""
    if not bullets_path(home).is_file() and not any(f(home, t).is_file() for t in profile.tracks for f in (track_path, track_json_path)):
        raise WorkflowError("add your resume first, in the dashboard app under Resume or with /jobinthebag:setup")


def next_action(home: Path, sources: list[Any] | None = None,
                now: datetime | None = None, resolvers: list[Any] | None = None, driver: str = "chat") -> dict[str, Any]:
    """Do every deterministic step, then return the first action that needs Claude.
    `resolvers` replaces the JD chain in tests. When `sources` is given (tests, the demo) and
    `resolvers` is not, the chain is empty, so nothing touches the network.
    `driver` is "app" for the run the dashboard app started, else "chat"; it also takes a paused run on."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        run = db.open_run(conn)
        fresh = False
        if run is not None and _is_stale(run, profile, now):
            _close_stale_run(conn, run, now)
            run, fresh = None, True
        asked = _take_pages_request(conn, now) if run is None and driver != "app" else None
        if asked is not None:
            _need_a_resume(home, profile)
            rid = db.start_run(conn, _since(conn, now), now)
            for name in (_EMAIL, _COLLECTED, _FETCHED, _PAGES_ONLY):
                db.set_count(conn, rid, name, True)
            db.set_count(conn, rid, _TAILOR_N, asked["tailored"])
            db.set_count(conn, rid, costs.BEFORE, asked["cost"])
            run = db.get_run(conn, rid)
        if run is None:
            last = db.last_finished_run(conn)
            if last is not None and not fresh and _may_say_done(conn, last, now):
                db.set_count(conn, last["id"], _DONE, True)
                conn.commit()
                return {"action": "done"}
            _need_a_resume(home, profile)
            run = db.get_run(conn, _begin(conn, now))
        rid = run["id"]
        was = db.get_counts(conn, rid)
        if was.get(_DRIVER) != driver or was.get(_PAUSED):
            db.set_count(conn, rid, _DRIVER, driver)
            db.set_count(conn, rid, _PAUSED, "")
            conn.commit()
        _backfill_jd_copies(conn, home)

        cached: list[Any] = []

        chain_live = resolvers is not None or sources is None

        def get_chain() -> list[Any]:
            if resolvers is not None:
                return list(resolvers)
            if sources is not None:
                return []
            from jobinthebag.jd import build_chain
            return build_chain(profile, home, conn, now=now)

        def get_sources() -> list[Any]:
            if not cached:
                if sources is not None:
                    cached.extend(sources)
                else:
                    from jobinthebag.sources import build_sources
                    settings = {k: v for k, v in profile.sources.items() if k != "manual"}
                    cached.extend(build_sources(settings, home, search=profile.search))
            return cached

        while True:
            act = db.open_action(conn, rid)
            if act is not None:
                if _set_aside(conn, act, now):
                    continue
                if driver == "app" and act["kind"] == "fetch_pages":     # only a chat has the browser pane
                    _release(conn, act, now, "", RELEASED)
                    conn.commit()
                    continue
                return _render(act)
            state = db.get_counts(conn, rid)

            em = _email_settings(profile)
            if em and not state.get(_EMAIL):
                since = db.parse_ts(run["since"])
                left = state.get(_WEEKS) or (lookback.weeks(since, db.parse_ts(run["started_at"])) if state.get(lookback.RUN)
                                             else [[int(since.timestamp()), 0]])
                begin, end = left[0]
                db.set_count(conn, rid, _WEEKS, left[1:])
                db.set_count(conn, rid, _EMAIL, len(left) == 1)
                after = datetime.fromtimestamp(begin, UTC) - timedelta(days=1)
                query = f"from:({' OR '.join(em['senders'])}) after:{after:%Y/%m/%d}"
                until = {}
                if end:
                    query += f" before:{datetime.fromtimestamp(end, UTC) + timedelta(days=2):%Y/%m/%d}"
                    until = {"before_epoch": end}
                _new_action(conn, rid, "save_emails", {"query": query, "since_epoch": begin, **until, "inbox_dir": str(inbox_dir(home))}, now)
                conn.commit()
                continue

            if not state.get(_COLLECTED):
                try:
                    srcs = get_sources()
                except JobInTheBagError as e:
                    srcs = []
                    _error(conn, rid, f"sources: {e}")
                    db.set_count(conn, rid, _UNREAD, True)
                _collect(conn, home, profile, run, srcs, now)
                if further := db.parse_ts(state.get(lookback.RUN)):
                    _bring_back(conn, home, rid, further, now)
                    if not db.get_counts(conn, rid).get(_UNREAD):
                        lookback.forget(conn)
                db.set_count(conn, rid, _COLLECTED, True)
                conn.commit()
                continue

            judge = [] if state.get(_PAGES_ONLY) else db.jobs_by_status(conn, JUDGE)[:profile.limits.judge_per_action]
            if judge:
                if costs.affordable(conn, rid, profile, profile.costs.judge_titles, 1):
                    _new_action(conn, rid, "judge_titles", {
                        "jobs": [{"key": j["key"], "title": _clean_text(j["role"]),
                                  "company": _clean_text(j["company"]),
                                  "location": _clean_text(j["location"])} for j in judge],
                        "rules": profile.search.title_guidance}, now)
                    conn.commit()
                    continue
                db.set_count(conn, rid, _BUDGET, True)   # the jobs stay `judge` for the next run

            if not state.get(_FETCHED):
                _age_out_needs_jd(conn, profile, rid, now)
                _fetch_step(conn, home, profile, rid, get_sources, get_chain, now)
                db.set_count(conn, rid, _FETCHED, True)
                conn.commit()
                continue

            if driver != "app" and chain_live and "browser" in profile.jd.chain and not state.get(_PAGES):
                db.set_count(conn, rid, _PAGES, True)
                names = db.get_counts(conn, rid).get("_jd_chain") or []
                db.set_count(conn, rid, "_jd_chain", names + ["browser"])
                waiting = [j for j in triage.rank(db.jobs_by_status(conn, NEEDS_JD), profile) if _page_url(j)]
                waiting = waiting[:profile.jd.browser["max_per_run"]]
                if waiting:
                    a = _new_action(conn, rid, "fetch_pages", {}, now)
                    folder = work_dir(home) / str(a["id"])
                    db.set_action_payload(conn, a["id"], {"gap_seconds": profile.jd.browser["gap_seconds"], "jobs": [
                        {"key": j["key"], "company": _clean_text(j["company"]), "role": _clean_text(j["role"]),
                         "url": _page_url(j), "out_path": str(folder / jd_file_name(j["key"]))}
                        for j in waiting]})
                conn.commit()
                continue

            fetched = triage.rank(db.jobs_by_status(conn, FETCHED), profile)
            fetched = fetched[:profile.limits.score_per_action]
            fit = costs.affordable(conn, rid, profile, profile.costs.score, len(fetched))
            if fit < len(fetched):
                db.set_count(conn, rid, _BUDGET, True)   # the rest stay `fetched` for the next run
                fetched = fetched[:fit]
            if fetched:
                a = _new_action(conn, rid, "score", {}, now)
                payload = {
                    "jobs": [{"key": j["key"], "jd_path": str(Path(home) / j["jd_path"]),
                              "company": _clean_text(j["company"]), "role": _clean_text(j["role"])} for j in fetched],
                    "tracks": _scored_resumes(home, profile, work_dir(home) / str(a["id"])),
                    "out_path": str(work_dir(home) / str(a["id"]) / "scores.json"),
                    "_hashes": _score_hashes(home, profile),
                }
                db.set_action_payload(conn, a["id"], payload)
                conn.commit()
                continue

            if _start_tailoring(conn, home, profile, rid, now):
                continue

            if not state.get(_REPORT):
                db.set_count(conn, rid, _REPORT, True)
                run = db.get_run(conn, rid)
                _new_action(conn, rid, "report", {"text": build_report(conn, run, home)}, now)
                conn.commit()
                continue
            raise WorkflowError("run is in an unexpected state; run `jobinthebag skip` on the open action")
    finally:
        conn.close()


# ---------------------------------------------------------------- submit

def _problems(items: list[str]) -> WorkflowError:
    shown = "; ".join(items[:6]) + (f"; and {len(items) - 6} more" if len(items) > 6 else "")
    return WorkflowError(f"result rejected, the action stays open: {shown}")


def _waiting_in(job: sqlite3.Row | None, status: str) -> bool:
    """A batch result applies to this job: it still exists, is still in `status` and was not removed."""
    return job is not None and job["status"] == status and db.REMOVED_FLAG not in db.job_flags(job)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_keys(entries: list[Any], expected: list[str], problems: list[str]) -> dict[str, dict]:
    seen: dict[str, dict] = {}
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            problems.append(f"item {i} is not an object")
            continue
        k = e.get("key")
        if not isinstance(k, str):
            problems.append(f"item {i} has no text key")
        elif k not in expected:
            problems.append(f"{k} is not one of this action's jobs")
        elif k in seen:
            problems.append(f"{k} appears twice")
        else:
            seen[k] = e
    for k in expected:
        if k not in seen and not any(k in p for p in problems):
            problems.append(f"{k} is missing")
    return seen


def _submit_save_emails(result: Any, conn: sqlite3.Connection, action: sqlite3.Row, **_: Any) -> str:
    if not isinstance(result, dict) or not isinstance(result.get("saved"), int) \
            or isinstance(result.get("saved"), bool) or result["saved"] < 0:
        raise _problems(['expected {"saved": <whole number, 0 or more>}'])
    if "unread" in result:
        why = " ".join(result["unread"].split())[:120] if isinstance(result["unread"], str) else ""
        if not why:
            raise _problems(['unread must be a short reason, such as "no mail tool"'])
        _mail_unread(conn, action["run_id"], why)
        if "no mail tool" in why.lower():      # the other weeks would go the same way
            db.set_count(conn, action["run_id"], _EMAIL, True)
        return f"your email was not read: {why}"
    return f"{result['saved']} emails saved"


def _mail_unread(conn: sqlite3.Connection, run_id: int, why: str) -> None:
    db.set_count(conn, run_id, _UNREAD, True)
    db.set_count(conn, run_id, _MAIL_WHY, why)


def _submit_judge(conn, home, profile, action, payload, result, now, **_) -> str:
    problems: list[str] = []
    if not isinstance(result, dict) or not isinstance(result.get("decisions"), list):
        raise _problems(['expected {"decisions": [{"key", "keep", "reason"}]}'])
    expected = [j["key"] for j in payload["jobs"]]
    seen = _check_keys(result["decisions"], expected, problems)
    for k, d in seen.items():
        if not isinstance(d.get("keep"), bool):
            problems.append(f"{k}: keep must be true or false")
        if not isinstance(d.get("reason", ""), str):
            problems.append(f"{k}: reason must be text")
        elif d.get("keep") is False and not d.get("reason", "").strip():
            problems.append(f"{k}: a drop needs a reason")
        if "strong" in d and not isinstance(d["strong"], bool):
            problems.append(f"{k}: strong must be true or false")
    if problems:
        raise _problems(problems)
    kept = dropped = 0
    for k, d in seen.items():
        job = db.get_job(conn, k)
        if not _waiting_in(job, JUDGE):
            continue
        reason = d.get("reason", "").strip()
        if d["keep"]:
            flags = db.job_flags(job)
            if d.get("strong") and "strong" not in flags:
                flags.append("strong")
            db.set_status(conn, k, QUEUED, reason or "kept by judge", action["run_id"], now,
                          flags=json.dumps(flags))
            kept += 1
        else:
            db.set_status(conn, k, DROPPED, reason, action["run_id"], now)
            db.bump(conn, action["run_id"], "dropped", sub="judge")
            dropped += 1
    db.bump(conn, action["run_id"], "judged", kept + dropped)
    return f"judged {kept + dropped} titles: {kept} kept, {dropped} dropped"


def _submit_score(conn, home, profile, action, payload, result, now, accept_data_change=False, **_) -> str:
    problems: list[str] = []
    if not isinstance(result, list):
        raise _problems(['expected a list: [{"key", "score", "band", "track", "reason", "flags"}]'])
    expected = [j["key"] for j in payload["jobs"]]
    names = [t["name"] for t in payload["tracks"]]
    seen = _check_keys(result, expected, problems)
    for k, e in seen.items():
        if not _is_num(e.get("score")) or not 0 <= e["score"] <= 100:
            problems.append(f"{k}: score must be a number from 0 to 100")
        if not isinstance(e.get("band"), str):
            problems.append(f"{k}: band must be text")
        if e.get("track") not in names:
            problems.append(f"{k}: track must be one of {names}")
        if not isinstance(e.get("reason"), str):
            problems.append(f"{k}: reason must be text")
        fl = e.get("flags", [])
        if not (isinstance(fl, list) and all(isinstance(x, str) for x in fl)):
            problems.append(f"{k}: flags must be a list of text values")
        if "closed" in e and not isinstance(e["closed"], bool):
            problems.append(f"{k}: closed must be true or false")
    if problems:
        raise _problems(problems)
    _check_data_unchanged(payload, _score_hashes(home, profile), accept_data_change)
    db.set_action_payload(conn, action["id"], payload)
    short = skip = shut = 0
    for k, e in seen.items():
        job = db.get_job(conn, k)
        if not _waiting_in(job, FETCHED):
            continue
        closed = e.get("closed") is True or "closed" in e.get("flags", [])
        status = CLOSED if closed else SHORTLISTED if e["score"] >= profile.thresholds.shortlist else SKIPPED
        flags = db.job_flags(job)
        flags += [f for f in e.get("flags", []) if f not in flags]
        db.set_status(conn, k, status, e["reason"], action["run_id"], now, score=float(e["score"]),
                      band=e["band"], track=e["track"], flags=json.dumps(flags))
        if status == SHORTLISTED:
            short += 1
        elif status == CLOSED:
            shut += 1
        else:
            skip += 1
    rid = action["run_id"]
    db.bump(conn, rid, "scored", short + skip + shut)
    db.bump(conn, rid, "shortlisted", short)
    db.bump(conn, rid, "skipped", skip)
    if shut:
        db.bump(conn, rid, "closed", shut)
    return (f"scored {short + skip + shut} jobs: {short} shortlisted, {skip} skipped"
            + (f", {shut} closed" if shut else ""))


def _submit_report(conn, home, profile, action, payload, result, now, **_) -> str:
    if not isinstance(result, dict):
        raise _problems(["expected {}"])
    db.finish_run(conn, action["run_id"], now)
    from jobinthebag import dashboard  # imported here: dashboard imports this module
    warning = dashboard.refresh(home, now, conn)
    return f"run {action['run_id']} finished\n" + (warning or f"dashboard: {out_dir(home) / 'dashboard.html'}")


def _page_url(job: sqlite3.Row) -> str:
    """The page the browser agent may open: LinkedIn's job page for `li:` keys, else the job's own
    http(s) URL. Anything else (file:, javascript:, empty) is never sent to the browser."""
    from jobinthebag.jd.linkedin import view_url
    url = view_url(job["key"]) or (job["url"] or "").strip()
    return url if re.match(r"https?://[^\s/]+", url, re.I) else ""


def _submit_fetch_pages(conn, home, profile, action, payload, result, now, **_) -> str:
    """Jobs the browser agent read. Each saved page must pass the JD check; one that does not stays
    `needs_jd` with the reason, and the rest go through. The JD text is never echoed."""
    if not isinstance(result, dict):
        raise _problems(['expected {"saved": [keys], "closed": [keys], "failed": [{"key", "reason"}]}'])
    saved, closed, failed = result.get("saved", []), result.get("closed", []), result.get("failed", [])
    problems: list[str] = []
    if not (isinstance(saved, list) and isinstance(closed, list) and isinstance(failed, list)):
        raise _problems(["saved, closed and failed must be lists"])
    stopped = result.get("stopped")
    if stopped is not None and not isinstance(stopped, str):
        raise _problems(["stopped must be a short text reason"])
    stopped = " ".join((stopped or "").split())[:120]
    paths = {j["key"]: Path(j["out_path"]) for j in payload["jobs"]}
    if not all(isinstance(k, str) for k in [*saved, *closed]):
        raise _problems(["saved and closed must list job keys as plain strings"])
    fails = {}
    for f in failed:
        if isinstance(f, dict) and isinstance(f.get("key"), str):
            fails[f["key"]] = str(f.get("reason") or "not read")
        else:
            problems.append("each failed entry needs a key and a reason")
    for k in [*saved, *closed, *fails]:
        if k not in paths:
            problems.append(f"{k} is not one of this action's jobs")
    for k in saved:
        if k in paths and not paths[k].is_file():
            fails.setdefault(k, "no file saved")
    saved = [k for k in saved if k not in fails]
    if problems:
        raise _problems(problems)
    rid = action["run_id"]
    got = 0
    for k in paths:
        job = db.get_job(conn, k)
        if not _waiting_in(job, NEEDS_JD):
            continue
        if k in saved:
            text = paths[k].read_text(encoding="utf-8", errors="replace")
            why = looks_like_jd(text)
            if why:
                db.update_job(conn, k, now=now, reason=f"browser: {why}")
                continue
            path = save_jd(home, dict(job), text)
            db.set_status(conn, k, FETCHED, "JD from browser", rid, now, jd_path=path)
            db.bump(conn, rid, "fetched")
            db.bump(conn, rid, "jd_browser")
            got += 1
        elif k in closed:
            db.set_status(conn, k, CLOSED, "posting closed (browser)", rid, now)
            db.bump(conn, rid, "closed")
        elif k in fails:
            db.update_job(conn, k, now=now, reason=f"browser: {fails[k]}")
    msg = f"browser: {got} JD(s) saved, {len(closed)} closed, {len(paths) - got - len(closed)} still need a JD"
    if stopped:
        db.set_count(conn, rid, "_browser_stopped", f"after {len(saved) + len(closed)} page(s) ({stopped})")
        msg += f"; stopped: {stopped}"
    return msg


_HANDLERS = {"fetch_pages": _submit_fetch_pages, "save_emails": _submit_save_emails, "judge_titles": _submit_judge,
             "score": _submit_score, "report": _submit_report,
             "tailor": lambda **kw: _submit_plan("tailor", **kw), "fix": lambda **kw: _submit_plan("fix", **kw),
             "critique": lambda **kw: _submit_review("critique", **kw),
             "recheck": lambda **kw: _submit_review("recheck", **kw)}


def submit(home: Path, action_id: int, result: Any, now: datetime | None = None,
           render_kw: dict[str, Any] | None = None, accept_data_change: bool = False) -> str:
    """Apply an action's result. `render_kw` (runner, which, exists, env) replaces the PDF programs in tests.
    `accept_data_change` takes a changed facts, bullets, track or profile file as it is now (the user's call)."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        action = db.get_action(conn, int(action_id))
        if action is None:
            raise WorkflowError(f"no action {action_id}")
        if action["submitted_at"]:
            closed = json.loads(action["result"] or "null")
            if isinstance(closed, dict) and SET_ASIDE in closed:    # the user decided while this was being done
                return _set_aside_message(json.loads(action["payload"])["key"], closed[SET_ASIDE])
            raise WorkflowError(f"action {action_id} was already submitted")
        aside = _set_aside(conn, action, now)
        if aside:
            return aside
        payload = json.loads(action["payload"])
        msg = _HANDLERS[action["kind"]](conn=conn, home=home, profile=profile, action=action,
                                        payload=payload, result=result, now=now,
                                        render_kw=render_kw, accept_data_change=accept_data_change)
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")      # nobody can pause the run between this look and the commit
        if db.get_action(conn, action["id"])["submitted_at"]:  # type: ignore[index]
            raise WorkflowError(_STOPPED)
        db.close_action(conn, action["id"], result, now)
        conn.commit()
        return msg
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def skip(home: Path, action_id: int, now: datetime | None = None) -> str:
    """Close an action without a result and settle its jobs so it is not issued again."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    conn = db.connect(db_path(home))
    try:
        action = db.get_action(conn, int(action_id))
        if action is None:
            raise WorkflowError(f"no action {action_id}")
        if action["submitted_at"]:
            raise WorkflowError(f"action {action_id} was already submitted")
        aside = _set_aside(conn, action, now)
        if aside:
            return aside
        payload = json.loads(action["payload"])
        rid = action["run_id"]
        if action["kind"] == "judge_titles":
            for j in payload["jobs"]:
                if _waiting_in(db.get_job(conn, j["key"]), JUDGE):
                    db.set_status(conn, j["key"], QUEUED, "judge skipped, kept", rid, now)
        elif action["kind"] == "score":
            for j in payload["jobs"]:
                if _waiting_in(db.get_job(conn, j["key"]), FETCHED):
                    db.set_status(conn, j["key"], SKIPPED, "scoring skipped", rid, now)
        elif action["kind"] == "save_emails":
            _mail_unread(conn, rid, "the step was skipped")
        elif action["kind"] == "report":
            db.finish_run(conn, rid, now)
        elif action["kind"] in TAILOR_KINDS:
            _needs_review(conn, home, payload["key"], rid, now, [f"the {action['kind']} action was skipped"],
                          "action skipped")
        db.close_action(conn, action["id"], {"skipped": True}, now)
        conn.commit()
        return f"action {action_id} skipped"
    finally:
        conn.close()


# ---------------------------------------------------------------- manual add

def add_manual(home: Path, url: str = "", company: str = "", role: str = "", location: str = "",
               jd_text: str | None = None, key: str = "", now: datetime | None = None) -> str:
    """Add a job by hand, or paste a JD for an existing job. No rules are applied."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    if not key and not url:
        raise WorkflowError("add needs --url, or --key of an existing job")
    key = key or manual_key(url)
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is not None:
            if jd_text is None:
                raise WorkflowError(f"{key} already exists with status {job['status']}")
            if job["status"] not in (NEEDS_JD, QUEUED, JUDGE, FETCHED):
                raise WorkflowError(f"{key} has status {job['status']}; its JD was not changed")
            path = save_jd(home, dict(job), jd_text)
            db.update_job(conn, key, now=now, jd_path=path)
            if job["status"] in (NEEDS_JD, QUEUED):
                db.set_status(conn, key, FETCHED, PASTED, None, now)
            else:
                db.add_event(conn, key, "jd_replaced", {}, now)
            conn.commit()
            return f"{key}: JD saved, status fetched" if job["status"] in (NEEDS_JD, QUEUED) \
                else f"{key}: JD saved"
        if not url:
            raise WorkflowError(f"no job {key}; give --url to add a new one")
        host = urlparse(url).netloc or "unknown"
        row = dict(key=key, source="manual", company=company or host, role=role or "Unknown role",
                   location=location, url=url, found_at=db.iso(now), flags=[])
        db.insert_job(conn, row, now)
        if jd_text is not None:
            db.update_job(conn, key, now=now, jd_path=save_jd(home, row, jd_text))
            db.set_status(conn, key, FETCHED, "added with a JD", None, now)
            status = FETCHED
        else:
            db.set_status(conn, key, NEEDS_JD, "added without a JD", None, now)
            status = NEEDS_JD
        conn.commit()
        return f"{key}: added, status {status}"
    finally:
        conn.close()


MIN_PASTED, MAX_PASTED = 200, 60_000
_WHOLE_PAGE = 1500         # a text this long is the whole page with its menu, where "Sign in" means nothing


def describe(home: Path, key: str, text: str, now: datetime | None = None) -> str:
    """Save the description that the user pasted for a waiting job, or a better one while it is not scored yet.
    Says what is wrong with a text that is no description."""
    text = (text or "").strip()
    if not text:
        raise WorkflowError("Paste the job description first")
    if re.fullmatch(r"(https?://|www\.)\S+", text, re.I):
        raise WorkflowError("that is only a link. Open it, then copy the text of the job description")
    if len(text) < MIN_PASTED:
        raise WorkflowError(f"that is only {len(text)} characters. Copy the whole job description")
    if len(text) < _WHOLE_PAGE and looks_like_jd(text) == LOGIN_PAGE:
        raise WorkflowError("that looks like a sign-in page, not the job. Open the job first, then copy its description")
    if len(text) > MAX_PASTED:
        raise WorkflowError("that is too long for one job description. Copy only the description")
    conn = db.connect(db_path(Path(home)))
    try:
        job = db.get_job(conn, key)
    finally:
        conn.close()
    if job is None:
        raise WorkflowError(f"no job {key}")
    if job["score"] is not None or job["status"] in (SHORTLISTED, SKIPPED):
        raise WorkflowError("this job has already been scored, so its description was not changed")
    if job["status"] not in (NEEDS_JD, FETCHED):
        raise WorkflowError("this job no longer waits for a description")
    add_manual(home, key=key, jd_text=text, now=now)
    return f"{key}: description saved. The next run scores it"


def last_report(home: Path) -> str | None:
    conn = db.connect(db_path(Path(home)))
    try:
        a = db.last_action_of_kind(conn, "report")
        return json.loads(a["payload"])["text"] if a else None
    finally:
        conn.close()


# ================================================================ tailoring, critique and export

@dataclass
class TailorData:
    track_name: str
    track_file: Path
    track: dict[str, Any]
    bullets: list[rmodel.Bullet]
    facts: rmodel.Facts
    template: rtemplate.Template | None = None   # the track's DOCX template, when it has one and is allowed
    template_error: str = ""                     # why it cannot be used (changed since import, unreadable)
    template_sha: str = ""                       # SHA-256 of the DOCX file when a template is in use, else ""
    template_behind: list[str] = field(default_factory=list)   # what was changed in the app since its import, so it is not used
    most: dict[str, int] = field(default_factory=dict)   # the most bullets of each company on a resume


def _track_file(home: Path, profile: Profile, track_name: str) -> Path:
    tr = next((t for t in profile.tracks if t.name == track_name), profile.tracks[0])
    return track_json_path(home, tr)


def _load_tailor_data(home: Path, profile: Profile, track_name: str, plan_in: Path | None = None) -> TailorData:
    """The user's resume data for a track, with the main resume and the bullets as the plan in the work folder `plan_in` had them.
    Raises ResumeError naming the file that is wrong."""
    tr = next((t for t in profile.tracks if t.name == track_name), profile.tracks[0])
    tfile = track_json_path(home, tr)
    kept = picked.base_for(plan_in) if plan_in else None
    bank = rmodel.load_bullets(bullets_path(home))
    track = kept or base.fill(rmodel.load_track(tfile), bank)
    template, error, sha, behind = None, "", "", []
    docx = tfile.with_suffix(".docx")
    if profile.render.template == "auto" and rtemplate.map_path(docx).is_file():
        sha = _sha(docx)        # the file's own hash, so a template changed after the import still shows as changed
        if behind := base.out_of_step(track, rtemplate.import_id(docx)):
            sha = ""
        else:
            try:
                template = rtemplate.load_template(docx)
            except rtemplate.TemplateError as e:
                error = str(e)
    return TailorData(tr.name, tfile, track, picked.bank_for(plan_in, bank) if plan_in else bank,
                      rmodel.load_facts(facts_path(home)), template, error, sha, behind,
                      rmodel.load_most(bullets_path(home)).get(tr.name, {}))


def keep_all(home: Path) -> None:
    """Before the bullet bank or a main resume changes: every tailored resume keeps what it was built from.
    Not while the database is locked for an answer: this reads it."""
    profile = load_profile(home)
    bank = rmodel.load_bullets(bullets_path(home))
    tracks: dict[str, str] = {}
    if db_path(home).is_file():
        conn = db.connect(db_path(home))
        try:
            tracks = {job_work_dir(home, r["key"]).name: r["track"] or "" for r in conn.execute("SELECT key, track FROM jobs")}
        finally:
            conn.close()

    def main(work: Path) -> picked.Main:
        file = _track_file(home, profile, tracks.get(work.name, ""))
        return file, base.fill(rmodel.load_track(file), bank)
    picked.keep_all(work_dir(home), bullets_path(home), bank, main)


def _main_resume(wd: Path, track: dict[str, Any]) -> str:
    """The main resume as a file for the tailor to read, with its bullets filled in. Returns its path."""
    rbuild.write_json(wd / "main-resume.json", track)
    return str(wd / "main-resume.json")


def _evaluate(profile: Profile, data: TailorData, plan_file: Path,
              pages: float | None = None,
              new_plan: bool = False) -> tuple[dict[str, Any] | None, tracer.Report]:
    """Build the resume from a plan file and run every check. The resume is None when it cannot be built.
    A `new_plan` (a tailor or fix result) must say how its headline and summary answer the job."""
    try:
        plan = rbuild.load_plan(plan_file)
    except ResumeError as e:
        rep = tracer.Report()
        rep.add("FAIL", "plan", str(e))
        return None, rep
    rep = tracer.run_checks(data.track, plan, data.bullets, data.facts, pages=pages,
                            paper=profile.export.paper, look=chosen(profile.render), track_name=data.track_name, require_top=new_plan, most=data.most if new_plan else None,
                            template_lines=data.template.fixed_lines() if data.template else None)
    if data.template_error:
        rep.add("FAIL", "template", data.template_error)
    try:
        return rbuild.build_resume(data.track, plan, data.bullets, data.track_name), rep
    except ResumeError:
        return None, rep


def _save_outputs(wd: Path, resume: dict[str, Any] | None, rep: tracer.Report, suffix: str = "") -> None:
    """Write check.json, resume.json and resume.txt. `suffix` ("-adhoc") keeps the files of an ad-hoc plan
    apart from the critiqued ones."""
    wd.mkdir(parents=True, exist_ok=True)
    rbuild.write_json(wd / f"check{suffix}.json", rep.to_dict())
    if resume is not None:
        rbuild.write_json(wd / f"resume{suffix}.json", resume)
        (wd / f"resume{suffix}.txt").write_text(rrender.render_text(resume), encoding="utf-8")


def _flags(job: sqlite3.Row, add: str | None = None, drop: str | None = None) -> str:
    flags = [f for f in db.job_flags(job) if f != drop]
    if add and add not in flags:
        flags.append(add)
    return json.dumps(flags)


REQUESTABLE = (SHORTLISTED, SKIPPED, FETCHED, NEEDS_REVIEW, READY, EXPORTED)


def _requested_jobs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Jobs with a pending `jobinthebag tailor` request that can still be started. A job whose status the user
    owns (applied, interview, ...) or that is no longer in a startable state is left alone."""
    rows = conn.execute("SELECT * FROM jobs WHERE flags LIKE ? ORDER BY found_at, key",
                        (f'%"{REQUEST_FLAG}"%',)).fetchall()
    return [r for r in rows if REQUEST_FLAG in db.job_flags(r) and db.REMOVED_FLAG not in db.job_flags(r)
            and r["status"] not in USER_STATUSES and r["status"] in REQUESTABLE]


def _needs_review(conn: sqlite3.Connection, home: Path, key: str, run_id: int | None, now: datetime,
                  issues: list[str], why: str) -> None:
    wd = job_work_dir(home, key)
    wd.mkdir(parents=True, exist_ok=True)
    rbuild.write_json(wd / "issues.json", {"issues": issues})
    job = db.get_job(conn, key)
    db.set_status(conn, key, NEEDS_REVIEW, f"{why}: {issues[0][:140]}" if issues else why, run_id, now,
                  flags=_flags(job, drop=REQUEST_FLAG) if job is not None else "[]")
    if run_id:
        db.bump(conn, run_id, "needs_review")
    if job is not None:
        _word_ready(conn, home, job, run_id)


# ---------------------------------------------------------------- starting a tailor

def tailor_queue(conn: sqlite3.Connection, home: Path, profile: Profile, state: dict[str, Any], now: datetime) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """The jobs that still get a resume in this run: the ones asked for, and the best shortlisted ones there is room for."""
    room = 0 if state.get(_TAILOR_SKIP) else max(0, profile.limits.tailor_per_run - state.get(_TAILOR_N, 0))
    auto = [j for j in db.jobs_by_status(conn, SHORTLISTED)
            if j["score"] is not None and j["score"] >= profile.thresholds.tailor and _jd_exists(home, j) and not lookback.too_old_to_write(j, now)] if room else []
    requested = _requested_jobs(conn)
    asked = {j["key"] for j in requested}
    return requested, sorted((j for j in auto if j["key"] not in asked), key=lambda j: (-j["score"], j["found_at"], j["key"]))[:room]


def _start_tailoring(conn: sqlite3.Connection, home: Path, profile: Profile, rid: int,
                     now: datetime) -> bool:
    """Issue a tailor action for the next job: manual requests first (no cap), then shortlisted jobs
    at or above thresholds.tailor, up to limits.tailor_per_run for the run. True when one was issued."""
    state = db.get_counts(conn, rid)
    job, manual = None, False
    requested, auto = tailor_queue(conn, home, profile, state, now)
    if requested:
        job, manual = requested[0], True
    elif auto:
        job = auto[0]
    if job is None:
        return False
    if not costs.affordable(conn, rid, profile, profile.costs.tailor, 1):
        db.set_count(conn, rid, _BUDGET, True)
        db.set_count(conn, rid, _BUDGET_TAILOR, len(requested) + len(auto))
        conn.commit()
        return False
    try:
        data = _load_tailor_data(home, profile, job["track"])
    except ResumeError as e:
        if manual:
            _needs_review(conn, home, job["key"], rid, now, [str(e)], "resume data problem")
        else:
            db.set_count(conn, rid, _TAILOR_SKIP, True)
            _error(conn, rid, f"tailoring skipped, fix with `jobinthebag validate-profile-data`: {e}")
        conn.commit()
        return True if manual else False
    key = job["key"]
    wd = job_work_dir(home, key)
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "issues.json").unlink(missing_ok=True)
    payload = {"key": key, "company": _clean_text(job["company"]), "role": _clean_text(job["role"]), "track": data.track_name,
               "jd_path": str(Path(home) / job["jd_path"]), "track_path": _main_resume(wd, data.track),
               "bullets_path": str(bullets_path(home)), "facts_path": str(facts_path(home)), "most": data.most,
               "plan_out": str(wd / "plan.json"), "attempt": 1, "max_attempts": MAX_TRIES,
               "check_fails": [], "_hashes": _data_hashes(home, profile, data.track_name)}
    db.set_status(conn, key, TAILORING, "manual tailor" if manual else "tailor action issued", rid, now,
                  flags=json.dumps([f for f in db.job_flags(job) if f not in (REQUEST_FLAG, db.OPENED_FLAG)]))   # a new resume: apply with it afresh
    _new_action(conn, rid, "tailor", payload, now)
    db.bump(conn, rid, "tailor_started")
    if not manual:
        db.bump(conn, rid, _TAILOR_N)
    conn.commit()
    return True


def request_tailor(home: Path, key: str, now: datetime | None = None) -> str:
    """Queue a manual tailor for `key`. It runs on the next `jobinthebag next`, outside limits.tailor_per_run."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    ensure_dirs(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        ok = REQUESTABLE
        if job["status"] in (TAILORING, TAILORED):
            raise WorkflowError(f"{key} is already being tailored (status {job['status']})")
        if job["status"] not in ok:
            raise WorkflowError(f"{key} has status {job['status']}; it needs a saved JD first "
                                f"(jobinthebag add --key {key} --jd-file FILE)")
        if not _jd_exists(home, job):
            raise WorkflowError(f"{key} has no saved JD; run jobinthebag add --key {key} --jd-file FILE")
        _load_tailor_data(home, profile, job["track"])
        db.update_job(conn, key, now=now, flags=_flags(job, add=REQUEST_FLAG))
        db.add_event(conn, key, "tailor_requested", {"status": job["status"]}, now)
        conn.commit()
        return f"{key}: tailor queued; run `jobinthebag next` (or the scout command) to start it"
    finally:
        conn.close()


# ---------------------------------------------------------------- tailor and fix results

def _check_failed(fails: list[str], attempt: int) -> WorkflowError:
    shown = "; ".join(fails[:6]) + (f"; and {len(fails) - 6} more" if len(fails) > 6 else "")
    return WorkflowError(f"check failed (try {attempt} of {MAX_TRIES}), the action stays open and "
                         f"`jobinthebag next` lists check_fails: {shown}")


def _reworded(home: Path, plan_file: Path) -> list[dict[str, str]]:
    """Every bullet of the plan whose text differs from its source in the bullet bank, so the critic can
    judge the rewording (a drift in meaning is invisible in the rendered resume alone)."""
    plan = rbuild.load_plan(plan_file)
    bank = rbuild.bullet_index(rmodel.load_bullets(bullets_path(home)))
    out = []
    for role, entries in plan["roles"].items():
        for e in entries:
            src = bank.get(e["id"])
            if src is not None and "text" in e and " ".join(e["text"].split()) != " ".join(src.text.split()):
                out.append({"id": e["id"], "role": role, "source": src.text, "text": e["text"].strip()})
    return out


def _no_topics(home: Path) -> list[str]:
    """Gap topics the user answered no: the critic must not list them again."""
    conn = db.connect(db_path(home))
    try:
        return [t["topic"] for t in gaps.list_topics(conn, include_all=True) if t["status"] == "no"]
    finally:
        conn.close()


def _review_payload(home: Path, job: sqlite3.Row, payload: dict[str, Any], kind: str,
                    out_name: str) -> dict[str, Any]:
    wd = job_work_dir(home, job["key"])
    p = {"key": job["key"], "company": _clean_text(job["company"]), "role": _clean_text(job["role"]),
         "jd_path": payload["jd_path"], "resume_path": str(wd / "resume.txt"),
         "facts_path": payload["facts_path"], "critique_out": str(wd / out_name),
         "reworded": _reworded(home, wd / "plan.json"), "no_topics": _no_topics(home),
         "top": rbuild.load_plan(wd / "plan.json").get("top", []),
         "pages": rmodel.read_json(wd / "check.json").get("pages")}
    if kind == "recheck":
        p["previous_critique_path"] = str(wd / "critique.json")
        p["fixes_applied"] = payload.get("fixes", [])
    return p


def _submit_plan(stage: str, conn, home, profile, action, payload, result, now, render_kw=None,
                 accept_data_change=False, **_) -> str:
    """Result of a tailor or fix action: build, check, and either ask for a critique or go back."""
    if not isinstance(result, dict) or not isinstance(result.get("plan"), str):
        raise _problems(['expected {"plan": "<path to the plan JSON file>"}'])
    plan_file = Path(result["plan"])
    if not plan_file.is_file():
        raise _problems([f"plan file {plan_file} does not exist"])
    key, rid = payload["key"], action["run_id"]
    job = db.get_job(conn, key)
    if job is None:
        raise WorkflowError(f"no job {key}")
    _check_data_unchanged(payload, _data_hashes(home, profile, payload["track"]), accept_data_change)
    db.set_action_payload(conn, action["id"], payload)
    data = _load_tailor_data(home, profile, payload["track"])
    resume, rep = _evaluate(profile, data, plan_file, new_plan=True)
    wd = job_work_dir(home, key)
    canonical = wd / "plan.json"
    if plan_file.resolve() == canonical.resolve():
        picked.keep(wd, bullets_path(home), data.bullets)
        picked.keep_base(wd, (data.track_file, data.track))
    if stage == "tailor" or rep.passed:
        _save_outputs(wd, resume, rep)
    else:
        wd.mkdir(parents=True, exist_ok=True)
        rbuild.write_json(wd / "check.json", rep.to_dict())
    if not rep.passed:
        fails = [r.as_text() for r in rep.fails]
        attempt = int(payload.get("attempt", 1))
        if attempt < MAX_TRIES:
            payload.update(attempt=attempt + 1, check_fails=fails)
            db.set_action_payload(conn, action["id"], payload)
            conn.commit()   # the retry state survives the rejection below
            raise _check_failed(fails, attempt)
        _needs_review(conn, home, key, rid, now, fails, f"the check still fails after {attempt} tries")
        return f"{key}: needs_review, the check still fails after {attempt} tries"
    if stage == "fix" and canonical.is_file():
        shutil.copyfile(canonical, wd / "plan-v1.json")
    if plan_file.resolve() != canonical.resolve():
        shutil.copyfile(plan_file, canonical)
        picked.keep(wd, bullets_path(home), data.bullets)
        picked.keep_base(wd, (data.track_file, data.track))
    if stage == "tailor":
        db.bump(conn, rid, "tailored")
    if stage == "fix":
        skip_why = _recheck_skip_reason(profile, wd)
        if skip_why:
            db.bump(conn, rid, "recheck_skipped")
            msg = _make_ready(conn, home, profile, job, rid, now, render_kw, notes=[skip_why],
                              reason=f"fix applied, check passes; {skip_why}")
            return f"{key}: {skip_why}; {msg.split(': ', 1)[-1]}"
    kind, out = ("critique", "critique.json") if stage == "tailor" else ("recheck", "recheck.json")
    db.set_status(conn, key, TAILORED, "check passed" if stage == "tailor" else "fix applied, check passed",
                  rid, now)
    _new_action(conn, rid, kind, _review_payload(home, job, payload, kind, out), now)
    note = f", {len(rep.warns)} warning(s)" if rep.warns else ""
    return f"{key}: plan built, check passed{note}; {kind} next"


# ---------------------------------------------------------------- critique and recheck results

def _recheck_skip_reason(profile: Profile, wd: Path) -> str:
    """Why the recheck after a fix is skipped (review.recheck), or "" when it must run."""
    mode = profile.review.recheck
    if mode == "always":
        return ""
    try:
        first = float(json.loads((wd / "critique.json").read_text(encoding="utf-8"))["score"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""                      # no readable first score: be safe and recheck
    shown = f"first critique score {first:g}"
    if mode == "never":
        return f"recheck skipped: {shown} (review.recheck = never)"
    limit = profile.thresholds.tailor
    if first >= limit:
        return f"recheck skipped: {shown} >= {limit} (review.recheck = low_score)"
    return ""


def _gap_ok(item: Any) -> bool:
    if isinstance(item, str):
        return bool(item.strip())
    return (isinstance(item, dict) and all(isinstance(item.get(k), str) and item[k].strip()
                                           for k in ("topic", "text")))


def _gap_text(item: Any) -> str:
    return item["text"] if isinstance(item, dict) else item


def _collect_gaps(conn: sqlite3.Connection, home: Path, job: sqlite3.Row, rid: int, items: list,
                  now: datetime) -> None:
    """Store the critic's gaps for the gap interview. A gap on a topic the user already answered yes
    is noted in the report: the tailor did not use the answer."""
    try:
        facts = rmodel.load_facts(facts_path(home))
    except ResumeError:
        facts = None
    for row in gaps.collect(conn, job["key"], items, now, facts):
        if row["status"] == "yes":
            note = f"{row['topic']} for {_clean_text(job['company'])} ({job['key']})"
            if note not in db.get_counts(conn, rid).get("_gap_after_yes", []):
                db.append_count(conn, rid, "_gap_after_yes", note)


def _review_problems(result: Any) -> list[str]:
    if not isinstance(result, dict):
        return ['expected {"score", "verdict", "fixes", "gaps"}']
    out = []
    if not _is_num(result.get("score")) or not 0 <= result["score"] <= 100:
        out.append("score must be a number from 0 to 100")
    if result.get("verdict") not in ("send", "fix"):
        out.append('verdict must be "send" or "fix"')
    v = result.get("fixes", [])
    if not (isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)):
        out.append("fixes must be a list of text values")
    v = result.get("gaps", [])
    if not (isinstance(v, list) and all(_gap_ok(x) for x in v)):
        out.append('gaps must be a list of text values or {"topic", "text"} objects')
    if not out and result["verdict"] == "fix" and not result.get("fixes"):
        out.append('a "fix" verdict needs at least one entry in fixes')
    return out


def _submit_review(kind: str, conn, home, profile, action, payload, result, now, render_kw=None,
                   **_) -> str:
    problems = _review_problems(result)
    if problems:
        raise _problems(problems)
    key, rid = payload["key"], action["run_id"]
    job = db.get_job(conn, key)
    if job is None:
        raise WorkflowError(f"no job {key}")
    verdict, fixes = result["verdict"], list(result.get("fixes", []))
    saved = {"score": result["score"], "verdict": verdict, "fixes": fixes, "gaps": list(result.get("gaps", []))}
    rbuild.write_json(Path(payload["critique_out"]), saved)
    _collect_gaps(conn, home, job, rid, saved["gaps"], now)
    wd = job_work_dir(home, key)
    if kind == "critique" and (verdict == "fix" or fixes):
        db.set_status(conn, key, TAILORING, f"critique score {result['score']:g}: {len(fixes)} fix(es)", rid, now)
        _new_action(conn, rid, "fix", {
            "key": key, "company": _clean_text(job["company"]), "role": _clean_text(job["role"]), "track": payload.get("track") or job["track"],
            "jd_path": payload["jd_path"], "track_path": _main_resume(wd, _load_tailor_data(home, profile, payload.get("track") or job["track"]).track),
            "bullets_path": str(bullets_path(home)), "facts_path": payload["facts_path"],
            "most": rmodel.load_most(bullets_path(home)).get(payload.get("track") or job["track"], {}),
            "plan_path": str(wd / "plan.json"), "critique_path": payload["critique_out"],
            "plan_out": str(wd / "plan-fix.json"), "fixes": fixes, "gaps": [_gap_text(g) for g in saved["gaps"]],
            "pages": rmodel.read_json(wd / "check.json").get("pages"),
            "attempt": 1, "max_attempts": MAX_TRIES, "check_fails": [],
            "_hashes": _data_hashes(home, profile, payload.get("track") or job["track"])}, now)
        return f"{key}: critique asked for {len(fixes)} fix(es); fix next"
    if verdict == "send":
        return _make_ready(conn, home, profile, job, rid, now, render_kw, notes=fixes)
    _needs_review(conn, home, key, rid, now, fixes, f"recheck says fix (score {result['score']:g})")
    return f"{key}: needs_review, the recheck still asks for fixes"


def _make_ready(conn, home: Path, profile: Profile, job: sqlite3.Row, rid: int, now: datetime,
                render_kw: dict[str, Any] | None, notes: list[str] | None = None,
                reason: str = "critique says send, check passes") -> str:
    """The critic said send. Check once more; only a passing tracer makes a job ready."""
    key = job["key"]
    wd = job_work_dir(home, key)
    try:
        data = _load_tailor_data(home, profile, job["track"], wd)
    except ResumeError as e:
        _needs_review(conn, home, key, rid, now, [str(e)], "resume data problem")
        return f"{key}: needs_review, {e}"
    resume, rep = _evaluate(profile, data, wd / "plan.json")
    _save_outputs(wd, resume, rep)
    if not rep.passed or resume is None:
        fails = [r.as_text() for r in rep.fails]
        _needs_review(conn, home, key, rid, now, fails, "the final check failed")
        return f"{key}: needs_review, the final check failed"
    db.set_status(conn, key, READY, reason, rid, now)
    db.add_event(conn, key, "ready", {"run": rid, **_approval_hashes(home, data, wd)}, now)
    rbuild.write_json(wd / "ready-notes.json", {"notes": list(notes or [])})
    db.bump(conn, rid, "ready")
    msg = f"{key}: ready"
    _word_ready(conn, home, job, rid)
    if profile.export.auto_export and (job["score"] or 0) >= max(profile.export.auto_score, profile.thresholds.tailor):
        try:
            res = _export(conn, home, profile, db.get_job(conn, key), resume, rid, now, render_kw, data)
            msg += f", exported to {res.pdf_path or res.html_path}"
        except Exception as e:  # the job stays ready; the report shows why
            _error(conn, rid, f"{key}: auto export failed: {type(e).__name__}: {e}")
            msg += f"; auto export failed: {e}"
    return msg


# ---------------------------------------------------------------- render and export

def _word_file(home: Path, profile: Profile, job: sqlite3.Row, resume: dict[str, Any], data: TailorData | None,
               fresh: bool = False, suffix: str = "") -> wordfile.WordFile:
    """The job's Word file, made when it is not there yet, with the job description beside it."""
    folder = job_out_dir(home, job["key"] + suffix, job["company"] or "", job["role"] or "")
    res = wordfile.ensure(folder, job_work_dir(home, job["key"]), rrender.file_stem(resume, profile.export.file_name), resume,
                          data.template if data else None, profile.export.paper, fresh, suffix,
                          tracer.settled(resume, profile.export.paper, chosen(profile.render)))
    _copy_jd(home, job["jd_path"], folder)
    return res


def _word_ready(conn: sqlite3.Connection, home: Path, job: sqlite3.Row, rid: int | None) -> None:
    """After tailoring: put the resume in the job's folder as a Word file, for the user to read. The status stands when
    that fails; the file is made when the user opens it."""
    wd = job_work_dir(home, job["key"])
    if not (wd / "plan.json").is_file():
        return
    try:
        profile = load_profile(home)
        data = _load_tailor_data(home, profile, job["track"], wd)
        resume, _rep = _evaluate(profile, data, wd / "plan.json")
        if resume is not None:
            _word_file(home, profile, job, resume, data, fresh=True)
    except (JobInTheBagError, OSError) as e:
        if rid:
            _error(conn, rid, f"{job['key']}: no Word file yet: {e}")


def word_file(home: Path, key: str) -> tuple[Path, bool]:
    """The job's Word file, and whether it had to be made just now."""
    profile, job, data, wd, plan, _ = _job_context(home, key, None, None)
    there = job_out_dir(Path(home), key) / str(wordfile.made_from(wd).get("name") or "")
    there_now = there.is_file()
    if there_now and (wordfile.is_changed(wd, there) or there.with_suffix(".pdf").is_file()):
        return there, False      # as it is: opening never changes what the user wrote or sent
    resume, rep = _evaluate(profile, data, plan)
    if resume is None:
        raise WorkflowError("the resume cannot be built: " + "; ".join(r.as_text() for r in rep.fails)[:300])
    try:
        res = _word_file(Path(home), profile, job, resume, data)
    except (JobInTheBagError, OSError):
        if there_now:            # open in Word, say: the one that is there will do
            return there, False
        raise
    return res.path, res.made


def _render_resume(home: Path, profile: Profile, job: sqlite3.Row, resume: dict[str, Any],
                   render_kw: dict[str, Any] | None, adhoc: bool = False,
                   data: TailorData | None = None) -> rrender.RenderResult:
    """Make the PDF from the job's Word file, as the user left it, with Word or LibreOffice. With neither, the PDF is of
    the built-in layout."""
    suffix, wd = "-adhoc" if adhoc else "", job_work_dir(home, job["key"])
    kw = dict(render_kw or {})
    docx_kw = {k[5:]: kw.pop(k) for k in [k for k in kw if k.startswith("docx_")]}   # docx_runner -> runner, ...
    doc = _word_file(home, profile, job, resume, data, suffix=suffix)
    folder, pdf = doc.path.parent, doc.path.with_suffix(".pdf")
    says = []
    if data and data.template_behind:
        changed = ", ".join(base.WORD_PARTS.get(p, p) for p in data.template_behind)
        says.append(f"note: this is the built-in layout: your Word file does not have the changes made in the app ({changed}). "
                    "Change it in Word and import it again to use it")
    if wordfile.is_open(doc.path):
        says.append(f"warning: {doc.path.name} is open in Word. Changes you did not save are not in the PDF: save, then export again")
    try:
        how = "none" if profile.export.renderer == "html" and not (data and data.template) else profile.render.docx_converter
        conv = rconvert.convert(doc.path, pdf, how, **docx_kw)
        if conv.pdf is not None:
            if doc.edited:
                says.append("note: the PDF has the changes you made in Word. They were not checked against your facts")
            res = rrender.RenderResult(conv.converter, None, conv.pdf, rrender.count_pdf_pages(conv.pdf) or None, "", conv.tried)
        elif doc.edited and conv.failed:
            raise WorkflowError(f"your changed Word file could not be made into a PDF ({'; '.join(conv.tried)}). "
                                f"Try again, or open {doc.path.name} in Word and save it as a PDF in the same folder")
        else:
            res = rrender.render_files(resume, folder, pdf.name, paper=profile.export.paper, renderer=profile.export.renderer,
                                       look=tracer.settled(resume, profile.export.paper, chosen(profile.render)), **kw)
            res.tried = conv.tried + res.tried
            why = "The PDF, if any, is from the built-in resume layout, not your template. " if data and data.template else ""
            res.note = f"The Word file is {doc.path.name}; {conv.note or 'no DOCX converter was used'}. {why}{res.note}".strip()
            if res.pdf_path and res.html_path:      # it was only the way to the PDF
                res.html_path.unlink(missing_ok=True)
                res.html_path = None
            if doc.edited:
                says.append(f"warning: {'the PDF' if res.pdf_path else 'the web page'} does not have the changes you made in Word: that needs "
                            f"Word or LibreOffice here. Open {doc.path.name} and save it as a PDF in the same folder")
    except PermissionError as e:
        raise WorkflowError(f"{pdf.name} is open in another program. Close it there, then try again") from e
    res.docx_path, res.docx_checks, res.says = doc.path, doc.checks, says
    if res.pdf_path:
        wordfile.exported(wd, doc.path, suffix)
    return res


def _record_docx_checks(wd: Path, res: rrender.RenderResult, suffix: str = "") -> None:
    """Add the DOCX read-back results to check.json, so the file shows what was verified."""
    if not res.docx_checks:
        return
    f = wd / f"check{suffix}.json"
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    doc["results"] = [r for r in doc.get("results", []) if r.get("name") != "docx-text"] + \
        [{"level": r.level, "name": r.name, "detail": r.detail} for r in res.docx_checks]
    rbuild.write_json(f, doc)


def _export(conn, home: Path, profile: Profile, job: sqlite3.Row, resume: dict[str, Any],
            rid: int | None, now: datetime, render_kw: dict[str, Any] | None,
            data: TailorData | None = None) -> rrender.RenderResult:
    res = _render_resume(home, profile, job, resume, render_kw, adhoc=False, data=data)
    _record_docx_checks(job_work_dir(home, job["key"]), res)
    where = res.pdf_path or res.docx_path or res.html_path
    if not _user_decision(db.get_job(conn, job["key"])):    # marked or removed while the PDF was being made
        db.set_status(conn, job["key"], EXPORTED, f"exported: {where}", rid, now)
    if rid:
        db.bump(conn, rid, "exported")
    return res


def _job_context(home: Path, key: str, plan_file: str | Path | None, track_name: str | None):
    """(profile, job row, data, work dir, plan path, ad-hoc) for a command that works on one job.

    A plan given with --plan is copied to `plan-adhoc.json`; the job's own `plan.json` (the one the critic
    saw) is never touched by these commands."""
    home = Path(home)
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
    finally:
        conn.close()
    if job is None:
        raise WorkflowError(f"no job {key}")
    wd = job_work_dir(home, key)
    data = _load_tailor_data(home, profile, track_name or job["track"] or profile.tracks[0].name, None if plan_file else wd)
    wd.mkdir(parents=True, exist_ok=True)
    if plan_file:
        src = Path(plan_file)
        if not src.is_file():
            raise WorkflowError(f"plan file {src} does not exist")
        dest = wd / "plan-adhoc.json"
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        return profile, job, data, wd, dest, True
    if not (wd / "plan.json").is_file():
        raise WorkflowError(f"no plan for {key}; run `jobinthebag tailor {key}` or pass --plan FILE")
    return profile, job, data, wd, wd / "plan.json", False


def check_job(home: Path, key: str, plan_file: str | Path | None = None,
              track_name: str | None = None) -> tracer.Report:
    """Run the tracer on the job's plan and write check.json, resume.json and resume.txt. With a plan file the
    results go to check-adhoc.json, resume-adhoc.json and resume-adhoc.txt instead."""
    profile, job, data, wd, plan, adhoc = _job_context(home, key, plan_file, track_name)
    resume, rep = _evaluate(profile, data, plan)
    _save_outputs(wd, resume, rep, "-adhoc" if adhoc else "")
    return rep


def render_job(home: Path, key: str, plan_file: str | Path | None = None, track_name: str | None = None,
               render_kw: dict[str, Any] | None = None) -> tuple[rrender.RenderResult, tracer.Report]:
    """Render the job's resume into out/<key>/ (HTML, and a PDF when a renderer is available). With a plan
    file it goes to out/<key>-adhoc/ and the job's critiqued files stay as they are."""
    profile, job, data, wd, plan, adhoc = _job_context(home, key, plan_file, track_name)
    suffix = "-adhoc" if adhoc else ""
    resume, rep = _evaluate(profile, data, plan)
    if resume is None:
        raise WorkflowError("cannot render: " + "; ".join(r.as_text() for r in rep.fails)[:300])
    _save_outputs(wd, resume, rep, suffix)
    res = _render_resume(Path(home), profile, job, resume, render_kw, adhoc, data)
    if res.pages:   # the real page count replaces the estimate
        resume, rep = _evaluate(profile, data, plan, pages=float(res.pages))
        _save_outputs(wd, resume, rep, suffix)
    rep.results.extend(res.docx_checks)
    _record_docx_checks(wd, res, suffix)
    return res, rep


def _approval_hashes(home: Path, data: TailorData, wd: Path) -> dict[str, str]:
    """SHA-256 of everything the critic's approval rests on: the plan and the data it was built from."""
    return {"plan": _sha(wd / "plan.json"), "track": picked.track_sha(wd, data.track_file), "base": _sha(wd / picked.BASE),
            "picked": _sha(wd / picked.NAME), "facts": _sha(facts_path(home)), "template": data.template_sha}


def _approval(conn: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT data FROM events WHERE key = ? AND kind = 'ready' ORDER BY id DESC",
                       (key,)).fetchone()
    return json.loads(row["data"]) if row else None


def export_job(home: Path, key: str, force: bool = False, now: datetime | None = None,
               render_kw: dict[str, Any] | None = None) -> str:
    """Make the PDF from the job's Word file and set the job to `exported`. Needs status ready (or exported, to do it again
    after a change in Word), or --force with a passing check."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    conn = db.connect(db_path(home))
    try:
        job = db.get_job(conn, key)
        if job is None:
            raise WorkflowError(f"no job {key}")
        if job["status"] not in (READY, EXPORTED) and not (force and job["status"] in (TAILORED, NEEDS_REVIEW)):
            hint = "" if force else " (a tailored job that has not passed the critic needs --force)"
            raise WorkflowError(f"{key} has status {job['status']}, not ready{hint}")
        wd = job_work_dir(home, key)
        if not (wd / "plan.json").is_file():
            raise WorkflowError(f"no plan for {key}; run `jobinthebag tailor {key}` first")
        data = _load_tailor_data(home, profile, job["track"], wd)
        warnings: list[str] = []
        approved = _approval(conn, key) if job["status"] in (READY, EXPORTED) else None
        if approved:
            now_hashes = _approval_hashes(home, data, wd)
            if approved.get("plan") and now_hashes["plan"] != approved["plan"]:
                raise WorkflowError(f"{key}: the plan differs from the one the critic approved (not even "
                                    f"--force exports it); run `jobinthebag tailor {key}` to review it again")
            if "template" in approved and now_hashes["template"] != approved["template"]:
                raise WorkflowError(f"{key}: the DOCX template changed since the critic approved this job (not even "
                                    f"--force exports it); run `jobinthebag tailor {key}` to review it again")
            if approved.get("picked") and now_hashes["picked"] != approved["picked"]:
                raise WorkflowError(f"{key}: the bullets kept with the plan differ from those the critic approved (not even "
                                    f"--force exports it); run `jobinthebag tailor {key}` to review it again")
            if approved.get("base") and now_hashes["base"] != approved["base"]:
                raise WorkflowError(f"{key}: the main resume kept with the plan differs from the one the critic approved (not even "
                                    f"--force exports it); run `jobinthebag tailor {key}` to review it again")
            for name, label in (("track", data.track_file.name), ("facts", "facts.toml")):
                if approved.get(name) and now_hashes[name] != approved[name]:
                    warnings.append(f"warning: {label} changed since the critic approved this job; "
                                    f"read the resume before you send it")
            # an approval from before bullets were kept: did the bank change before this job's were?
            if not approved.get("picked") and approved.get("bullets") not in (None, "", picked.bank_sha(wd, bullets_path(home))):
                warnings.append("warning: bullets.toml changed since the critic approved this job; "
                                "read the resume before you send it")
        resume, rep = _evaluate(profile, data, wd / "plan.json")
        _save_outputs(wd, resume, rep)
        if not rep.passed or resume is None:
            raise WorkflowError(f"{key}: the check fails ({'; '.join(r.name for r in rep.fails)}); "
                                f"run `jobinthebag check {key}` to see why")
        res = _export(conn, home, profile, job, resume, None, now, render_kw, data)
        conn.commit()
        return "\n".join([_render_message(key, res), *res.says, *warnings])
    finally:
        conn.close()


def _render_message(key: str, res: rrender.RenderResult) -> str:
    pages = f", {res.pages} page(s)" if res.pages else ", page count not readable"
    head = f"PDF {res.pdf_path} ({res.renderer}{pages})" if res.pdf_path else f"no PDF; HTML {res.html_path}"
    return f"{key}: {head}; DOCX {res.docx_path}" + (f". {res.note}" if res.note else "")


# ---------------------------------------------------------------- report sections

def _issues_for(home: Path | None, job: sqlite3.Row) -> list[str]:
    if home is not None:
        f = job_work_dir(home, job["key"]) / "issues.json"
        try:
            items = json.loads(f.read_text(encoding="utf-8")).get("issues", [])
            if items:
                return [str(i) for i in items]
        except (OSError, ValueError, AttributeError):
            pass
    return [job["reason"]] if job["reason"] else []


def _notes_for(home: Path | None, job: sqlite3.Row) -> list[str]:
    """Fixes the last critic listed but still said "send": shown to the user instead of dropped."""
    if home is None:
        return []
    try:
        items = json.loads((job_work_dir(home, job["key"]) / "ready-notes.json").read_text(encoding="utf-8"))
        return [str(n) for n in items.get("notes", [])][:8]
    except (OSError, ValueError, AttributeError):
        return []


def _exported_path(home: Path | None, job: sqlite3.Row) -> str:
    if home is None:
        return job["reason"]
    folder = job_out_dir(home, job["key"])
    pdfs = sorted(folder.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
    if pdfs:
        return str(pdfs[0])
    docs = sorted(folder.glob("*.docx"), key=lambda p: p.stat().st_mtime, reverse=True)
    if docs:
        return f"{docs[0]} (DOCX: open it in Word and save as PDF)"
    return str(folder)


def _tailoring_report(conn: sqlite3.Connection, run: sqlite3.Row, c: dict[str, Any],
                      home: Path | None) -> list[str]:
    rid = run["id"]
    moved: dict[str, list[str]] = {NEEDS_REVIEW: [], EXPORTED: []}
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'status' ORDER BY id"):
        d = json.loads(ev["data"])
        if d.get("run") == rid and d.get("to") in moved:
            moved[d["to"]].append(ev["key"])

    def this_run(status: str) -> list[sqlite3.Row]:
        jobs = [db.get_job(conn, k) for k in dict.fromkeys(moved[status])]
        return [j for j in jobs if j is not None and j["status"] == status]

    ready, review, exported = db.jobs_by_status(conn, READY), this_run(NEEDS_REVIEW), this_run(EXPORTED)
    if not (c.get("tailor_started") or ready or review or exported):
        return []
    lines = ["", f"Tailoring: started {c.get('tailor_started', 0)}, ready {c.get('ready', 0)}, "
                 f"needs review {c.get('needs_review', 0)}, exported {c.get('exported', 0)}"
                 + (f", recheck skipped {c['recheck_skipped']}" if c.get("recheck_skipped") else "")]
    if ready:
        lines.append("Ready to send (render with `jobinthebag export KEY`):")
        for j in ready:
            score = f"{j['score']:g}" if j["score"] is not None else "?"
            lines.append(f"- {j['key']} | {j['company']} | {j['role']} | score {score} | {j['url']}")
            lines += [f"    - note: {n}" for n in _notes_for(home, j)]
    if review:
        lines.append("Needs review (with open issues):")
        for j in review:
            lines.append(f"- {j['key']} | {j['company']} | {j['role']} | {j['url']}")
            lines += [f"    - {i}" for i in _issues_for(home, j)[:8]]
    if exported:
        lines.append("Exported (PDF paths):")
        for j in exported:
            lines.append(f"- {j['company']} | {j['role']} | {_exported_path(home, j)}")
            lines += [f"    - note: {n}" for n in _notes_for(home, j)]
    return lines
