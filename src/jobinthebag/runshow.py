"""What the app's scout card shows: which state the run is in, its five steps, and what to say about the end. Only reads."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from jobinthebag import db, lookback, runlock, runner, workflow
from jobinthebag.config import Profile, db_path, load_profile
from jobinthebag.errors import JobInTheBagError

STEPS = ("Read job alerts", "Get job descriptions", "Score them", "Write and check resumes", "Finish the report")
_STEP_OF = {"save_emails": 0, "judge_titles": 0, "fetch_pages": 1, "score": 2, "report": 4, **dict.fromkeys(workflow.TAILOR_KINDS, 3)}
_FRESH = timedelta(hours=12)      # how long the end of a run that never began is worth showing


def show(home: Path, now: datetime, seen: str = "", check: bool = False) -> dict[str, Any]:
    """`seen` is when the run started whose result the user closed; its number may come again after Clear everything. `check` also asks Claude whether it is signed in, when nothing runs."""
    home, state = Path(home), runlock.read_state(home)
    info: dict[str, Any] = {
        "state": "ready", "run": None, "started": "", "moved": "", "took": 0, "why": "", "resets": "", "redo": "", "steps": [], "ready": 0,
        "shortlisted": 0, "new": 0, "jobs": 0, "pages_waiting": 0, "undescribed": 0, "walled": "", "notes": [], "can_take_over": False, "watcher_lost": False, "bill": "", "last": None, "back": _back(None, now), "looked": "", "brought": 0}
    held = runlock.held(home)
    conn = _open(home)
    try:
        profile = _profile(home)
        run = _run(conn, info, state, held, profile, home, now, seen) if conn and profile else None
    finally:
        if conn:
            conn.close()
    if held:
        info["state"] = "quiet" if run and _quiet(state, info["moved"], now) >= runner.QUIET else "running"
        info["started"] = _text(state.get("started")) or info["started"]
        info["steps"] = info["steps"] or _steps(0, [""] * 5)
        return info
    if info["state"] != "ready":
        return info
    ended = db.parse_ts(_text(state.get("ended")) or None)
    if state and not ended:
        return {**info, "state": "paused", "why": "ended", "watcher_lost": True}
    later = info["last"] and db.parse_ts(info["last"]["when"]) >= ended if ended else False      # a run was finished since
    if ended and not later and state.get("end") not in ("", "stopped") and now - ended < _FRESH:
        return {**info, "state": "paused", "why": _text(state["end"]), "resets": _text(state.get("resets"))}
    if why := runner.missing(home, check=False):
        return {**info, "state": "blocked", "why": why}
    if check:
        claude = runner.find_claude(os.environ)
        yes, info["bill"] = runner.signed_in(claude) if claude else (False, "")
        if not yes:
            return {**info, "state": "blocked", "why": "signed_out"}
    info["state"] = "ready" if runner.agreed(home) else "first"
    return info


def _open(home: Path) -> sqlite3.Connection | None:
    """The database, only to read: nothing is made or brought up to date."""
    if not db_path(home).is_file():
        return None
    conn = sqlite3.connect(f"{db_path(home).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _profile(home: Path) -> Profile | None:
    try:
        return load_profile(home)
    except JobInTheBagError:
        return None


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _run(conn: sqlite3.Connection, info: dict[str, Any], state: dict[str, Any], held: bool, profile: Profile, home: Path, now: datetime,
         seen: str) -> sqlite3.Row | None:
    """Fill in what the database says about the run to show. Returns that run, if any."""
    info["back"] = _back(conn, now)
    waiting = [j for j in db.jobs_by_status(conn, workflow.NEEDS_JD) if db.REMOVED_FLAG not in db.job_flags(j)]
    info.update(undescribed=len(waiting), walled=_walled(conn, waiting, now))
    last = db.last_finished_run(conn)
    if last is not None:
        c = json.loads(last["counts"])
        info["last"] = {"when": last["finished_at"], "new": _new(c), "ready": c.get("ready", 0)}
    run = db.open_run(conn)
    if run is not None and workflow._is_stale(run, profile, now) and not held:
        run = None      # the next run closes it
    leaving = run is None and held and last is not None and last["finished_at"] > _text(state.get("started"))     # the report is in, Claude is not gone yet
    if leaving:
        run = last
    if run is None:
        ours = last is not None and state.get("run") == last["id"] and state.get("ended") and not state.get("end")
        if held or not ours or last["started_at"] == seen:
            return None
        info["state"] = "finished"
        began, ended = db.parse_ts(_text(state.get("started")) or None), db.parse_ts(_text(state.get("ended")))
        info["took"] = int((ended - began).total_seconds()) if began and ended else 0
        run = last
    counts = json.loads(run["counts"])
    moved = runner.last_moved(conn, run)
    info.update(run=run["id"], started=run["started_at"], moved=db.iso(moved), new=_new(counts), ready=counts.get("ready", 0),
                shortlisted=counts.get("shortlisted", 0), pages_waiting=workflow.waiting_pages(conn, profile), notes=_notes(counts, state, profile),
                looked=_day(db.parse_ts(counts[lookback.RUN]) or now) if counts.get(lookback.RUN) else "", brought=counts.get(lookback.BACK, 0))
    if info["state"] == "finished":
        info["jobs"] = sum(r["status"] != "dropped" and db.REMOVED_FLAG not in db.job_flags(r)
                           for k in set().union(*db.run_jobs(conn, run)) if (r := db.get_job(conn, k)) is not None)
    info["steps"] = _steps(5 if info["state"] == "finished" else 4 if leaving else _at(conn, home, profile, run, counts, now), _details(conn, home, profile, run, counts, now))
    if held or info["state"] == "finished":
        return run
    if workflow.is_paused(run):
        info.update(state="paused", why=_text(state.get("end")) or "ended", resets=_text(state.get("resets")), redo=_text(state.get("redo")))
    elif workflow.driver_of(run) == "app":
        info.update(state="paused", why="ended", watcher_lost=True)
    else:
        info.update(state="elsewhere", can_take_over=now - moved >= runner.TAKE_OVER)
    return run


def _walled(conn: sqlite3.Connection, waiting: list[sqlite3.Row], now: datetime) -> str:
    """What a job site did when Claude last tried to read job pages, or "" when it let it, or that was over a week ago."""
    for r in conn.execute("SELECT counts FROM runs WHERE started_at >= ? ORDER BY id DESC", (db.iso(now - timedelta(days=7)),)):
        counts = json.loads(r["counts"])
        stopped = str(counts.get("_browser_stopped") or "")
        if not stopped and not counts.get("jd_browser"):
            continue      # this run read no pages
        site = "LinkedIn" if all(j["key"].startswith("li:") for j in waiting) else "The job site"
        if re.search(r"sign.?in|log.?in|join|auth.?wall", stopped, re.I):
            return f"{site} asked for a sign-in"
        return f"{site} blocked the page reader" if re.search(r"security|verif|human|captcha|429|too many", stopped, re.I) else ""
    return ""


def _back(conn: sqlite3.Connection | None, now: datetime) -> dict[str, Any]:
    """Since when the next run looks: as usual, the date the user picked, days that no run has read, and the days to choose from."""
    usual = workflow._since(conn, now) if conn else now - timedelta(days=3)
    asked, gap = (lookback.read(conn), lookback.missed(conn, usual, now)) if conn else (None, None)
    today = now.astimezone().date()
    return {"usual": _day(usual), "asked": _day(asked) if asked else "", "missed": [_day(t) for t in gap] if gap else [],
            "week": (today - timedelta(days=7)).isoformat(), "fortnight": (today - timedelta(days=14)).isoformat(),
            "first": (today - timedelta(days=lookback.MAX_DAYS)).isoformat(), "today": today.isoformat()}


def _day(at: datetime) -> str:
    return at.astimezone().date().isoformat()


def _quiet(state: dict[str, Any], moved: str, now: datetime) -> timedelta:
    """How long nothing moved, without the time the computer slept since."""
    since, asleep = db.parse_ts(moved), 0.0
    for nap in state.get("asleep") if isinstance(state.get("asleep"), list) else ():  # type: ignore[union-attr]
        woke = db.parse_ts(nap[0])
        if woke and since and woke > since:
            asleep += nap[1]
    return now - since - timedelta(seconds=asleep) if since else timedelta()


def _new(counts: dict[str, Any]) -> int:
    return max(0, counts.get("collected", 0) - counts.get("duplicates", 0))


def _at(conn: sqlite3.Connection, home: Path, profile: Profile, run: sqlite3.Row, counts: dict[str, Any], now: datetime) -> int:
    """The step the run is on: the one of the open action, else the first with something left to do."""
    act = db.open_action(conn, run["id"])
    if act is not None:
        return _STEP_OF.get(act["kind"], 0)
    if not counts.get("_collected") or not counts.get("_pages_only") and db.jobs_by_status(conn, workflow.JUDGE):
        return 0
    if not counts.get("_fetched"):
        return 1
    if db.jobs_by_status(conn, workflow.FETCHED):
        return 2
    return 3 if any(workflow.tailor_queue(conn, home, profile, counts, now)) else 4


def _steps(at: int, details: list[str]) -> list[dict[str, str]]:
    return [{"name": name, "mark": "done" if i < at else "now" if i == at else "todo",
             "detail": detail or ("nothing new" if i < at and i < 4 else "")} for i, (name, detail) in enumerate(zip(STEPS, details, strict=True))]


def _details(conn: sqlite3.Connection, home: Path, profile: Profile, run: sqlite3.Row, counts: dict[str, Any], now: datetime) -> list[str]:
    new, got, short = _new(counts), counts.get("fetched", 0), counts.get("shortlisted", 0)
    waiting = len(db.jobs_by_status(conn, workflow.NEEDS_JD))
    jds = ", ".join(t for t in (f"{got} ready" if got else "", f"{waiting} waiting" if waiting else "") if t)
    back = f"{counts[lookback.BACK]} brought back" if counts.get(lookback.BACK) else ""
    found = ", ".join(t for t in (f"{new} new job{'' if new == 1 else 's'}" if new else "", back) if t)
    return [found or ("not read" if counts.get(workflow._MAIL_WHY) else ""), jds,
            f"{short} shortlisted" if short else "none shortlisted" if counts.get("scored") else "", _resumes(conn, home, profile, run, counts, now), ""]


def _resumes(conn: sqlite3.Connection, home: Path, profile: Profile, run: sqlite3.Row, counts: dict[str, Any], now: datetime) -> str:
    begun = counts.get("tailor_started", 0)
    if run["finished_at"]:
        return f"{counts.get('ready', 0)} ready" if begun else ""
    asked, auto = workflow.tailor_queue(conn, home, profile, counts, now)
    total = begun + len(asked) + len(auto)
    if not total or not begun:
        return f"{total} to write" if total and counts.get("_fetched") else ""
    act = db.open_action(conn, run["id"])
    job = db.get_job(conn, json.loads(act["payload"])["key"]) if act is not None and act["kind"] in workflow.TAILOR_KINDS else None
    return f"{begun} of {total}" + (f", {workflow._clean_text(job['company'])}" if job is not None else "")


def _notes(counts: dict[str, Any], state: dict[str, Any], profile: Profile) -> list[dict[str, Any]]:
    refused = [n for n in state.get("refused") or [] if isinstance(n, str)] if isinstance(state.get("refused"), list) else []
    mail = "mailbox" if profile.sources.get("email_alerts", {}).get("mode") == "imap" else "mail"
    notes: list[dict[str, Any]] = [{"code": mail, "why": _text(counts[workflow._MAIL_WHY])}] if counts.get(workflow._MAIL_WHY) else [{"code": "source"}] if counts.get(workflow._UNREAD) else []
    if counts.get(workflow._BOARDS_FAILED):
        notes.append({"code": "boards", "names": [_text(n) for n in counts[workflow._BOARDS_FAILED]]})
    return notes + ([{"code": "refused", "names": refused}] if refused else []) + ([{"code": "budget"}] if counts.get(workflow._BUDGET) else [])
