"""Looking further back than the last run: a date the user picks for one run, kept until everything since then was read.

It is stored in the `meta` table, apart from the run, so a run that fails or is never continued does not lose it. The run
that uses it has it in its counts under RUN. `workflow` starts such a run and brings jobs back that were dropped for age."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from jobinthebag import db, triage
from jobinthebag.config import Profile
from jobinthebag.errors import JobInTheBagError

MAX_DAYS = 30                       # how far back a date may be
WEEK = timedelta(days=7)            # how much mail one helper reads
WAITS = timedelta(days=44)          # a marked job waits this long after its posting, so at least two weeks
WRITES = timedelta(days=14)         # an older one gets no resume by itself: the posting may be closed
FLAG = "looked-back"                # the mark of a job that a run with a date found waiting or brought back
RUN, BACK = "_look_back", "_brought_back"       # in runs.counts: the date, and how many jobs came back
_META = "look_back"


def parse(text: str, now: datetime) -> datetime:
    """The start of that day where the user is."""
    try:
        day = date.fromisoformat(text) if len(text) == 10 else None
    except ValueError:
        day = None
    if day is None:
        raise JobInTheBagError("write the date as YYYY-MM-DD")
    today = db.to_utc(now).astimezone().date()
    if day > today:
        raise JobInTheBagError("the date is in the future")
    if day < today - timedelta(days=MAX_DAYS):
        raise JobInTheBagError(f"choose a date in the last {MAX_DAYS} days")
    return db.to_utc(datetime(day.year, day.month, day.day).astimezone())


def save(conn: sqlite3.Connection, since: datetime) -> None:
    conn.execute("INSERT INTO meta (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value", (_META, db.iso(since)))


def read(conn: sqlite3.Connection) -> datetime | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE name = ?", (_META,)).fetchone()
    except sqlite3.OperationalError:      # a database from before the table, opened only to read
        return None
    return db.parse_ts(row["value"]) if row else None


def forget(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM meta WHERE name = ?", (_META,))


def weeks(since: datetime, until: datetime) -> list[list[int]]:
    """[from, to] in seconds for each week, newest first. The newest has no end: 0."""
    out, end = [], until
    while end > since:
        begin = max(since, end - WEEK)
        out.append([int(begin.timestamp()), int(end.timestamp()) if out else 0])
        end = begin
    return out or [[int(since.timestamp()), 0]]


def _marked(job: Any) -> bool:
    return FLAG in db.job_flags(job)


def aged_out(job: sqlite3.Row, profile: Profile, now: datetime) -> bool:
    if _marked(job):
        return older(job, now, WAITS)
    return triage.is_aged_out(job, profile, now)


def older(job: sqlite3.Row, now: datetime, than: timedelta) -> bool:
    ref = triage.ref_time(job)
    return ref is not None and now - ref > than


def too_old_to_write(job: sqlite3.Row, now: datetime) -> bool:
    return _marked(job) and older(job, now, WRITES)


def missed(conn: sqlite3.Connection, usual: datetime, now: datetime) -> tuple[datetime, datetime] | None:
    """The latest days that no run has read, and that the next one, which looks back to `usual`, would leave out too."""
    spans = [(usual, now)]
    for run in db.finished_runs(conn):
        counts, since, began = json.loads(run["counts"]), db.parse_ts(run["since"]), db.parse_ts(run["started_at"])
        if since and began and counts.get("_collected") and not counts.get("_unread") and not counts.get("_pages_only"):
            spans.append((since, began))
    gap, reach = None, None
    for since, until in sorted(spans):
        if reach is not None and since - reach > timedelta(hours=12):
            gap = (reach, since)
        reach = max(reach or until, until)
    first = now - timedelta(days=MAX_DAYS)
    return (max(gap[0], first), gap[1]) if gap and gap[1] > first else None
