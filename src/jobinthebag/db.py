"""SQLite state: schema, migrations and small helpers. Every status change writes an events row."""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jobinthebag.errors import DBError

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE jobs (
        key TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        company TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '',
        salary_text TEXT NOT NULL DEFAULT '',
        salary_min REAL,
        salary_max REAL,
        currency TEXT NOT NULL DEFAULT '',
        salary_period TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL DEFAULT '',
        posted_at TEXT,
        found_at TEXT NOT NULL,
        status TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        score REAL,
        band TEXT NOT NULL DEFAULT '',
        track TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        jd_path TEXT NOT NULL DEFAULT '',
        flags TEXT NOT NULL DEFAULT '[]',
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_jobs_status ON jobs(status);
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT NOT NULL,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_events_key ON events(key);
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        since TEXT NOT NULL,
        counts TEXT NOT NULL DEFAULT '{}',
        notes TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        submitted_at TEXT,
        result TEXT
    );
    CREATE TABLE applications (
        key TEXT PRIMARY KEY,
        applied_at TEXT,
        outcome TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    );
    """,
    2: """
    CREATE TABLE mail_state (
        account TEXT PRIMARY KEY,
        uidvalidity TEXT NOT NULL DEFAULT '',
        last_uid INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    );
    """,
    3: """
    CREATE TABLE boards (
        company TEXT PRIMARY KEY,
        kind TEXT NOT NULL DEFAULT '',
        token TEXT NOT NULL DEFAULT '',
        checked_at TEXT NOT NULL
    );
    ALTER TABLE jobs ADD COLUMN jd_tried_at TEXT NOT NULL DEFAULT '';
    """,
    4: """
    CREATE TABLE gaps (
        id INTEGER PRIMARY KEY,
        key TEXT NOT NULL,
        text TEXT NOT NULL,
        topic_key TEXT,
        seen_at TEXT NOT NULL,
        UNIQUE (key, text)
    );
    CREATE TABLE gap_topics (
        key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL,
        answered_at TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE meta (
        name TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
}

JOB_COLUMNS = (
    "key", "source", "company", "role", "location", "salary_text", "salary_min", "salary_max",
    "currency", "salary_period", "url", "posted_at", "found_at", "status", "reason", "score",
    "band", "track", "notes", "jd_path", "flags", "updated_at", "jd_tried_at",
)


# ---------------------------------------------------------------- time

def utcnow() -> datetime:
    return datetime.now(UTC)


def to_utc(dt: datetime) -> datetime:
    """Treat a naive datetime as UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def iso(dt: datetime) -> str:
    return to_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return to_utc(value)
    try:
        return to_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


# ---------------------------------------------------------------- connection and migrations

def migrate(conn: sqlite3.Connection, migrations: dict[int, str] | None = None) -> int:
    """Bring the database to the newest version in `migrations`. Returns the version reached."""
    migrations = MIGRATIONS if migrations is None else migrations
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_version (version) VALUES (0)")
        conn.commit()
        current = 0
    else:
        current = row[0]
    latest = max(migrations, default=0)
    if current > latest:
        raise DBError(f"database schema version {current} is newer than this JobInTheBag supports "
                      f"({latest}); upgrade JobInTheBag")
    for version in sorted(v for v in migrations if v > current):
        try:
            conn.executescript(f"BEGIN;\n{migrations[version]}\n"
                               f"UPDATE schema_version SET version = {version};\nCOMMIT;")
        except sqlite3.Error as e:
            if conn.in_transaction:
                conn.rollback()
            raise DBError(f"migration to version {version} failed: {e}") from e
    return max(current, latest)


def schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return row[0] if row else 0


def connect(path: Path | str, migrations: dict[int, str] | None = None) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(str(path))
    except sqlite3.Error as e:
        raise DBError(f"cannot open database {path}: {e}") from e
    conn.row_factory = sqlite3.Row
    try:
        migrate(conn, migrations)
    except BaseException:
        conn.close()      # an open file cannot be moved on Windows
        raise
    return conn


# ---------------------------------------------------------------- company boards (JD chain cache)

def get_board(conn: sqlite3.Connection, company: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM boards WHERE company = ?", (company,)).fetchone()


def set_board(conn: sqlite3.Connection, company: str, kind: str, token: str, now: datetime) -> None:
    """Record a company's public board (`kind` greenhouse, lever or ashby), or a miss with kind ''."""
    conn.execute("INSERT OR REPLACE INTO boards (company, kind, token, checked_at) VALUES (?, ?, ?, ?)",
                 (company, kind, token, iso(now)))


# ---------------------------------------------------------------- events

def add_event(conn: sqlite3.Connection, key: str, kind: str, data: dict[str, Any] | None = None,
              now: datetime | None = None) -> None:
    conn.execute("INSERT INTO events (key, at, kind, data) VALUES (?, ?, ?, ?)",
                 (key, iso(now or utcnow()), kind, json.dumps(data or {}, ensure_ascii=False)))


# ---------------------------------------------------------------- jobs

def get_job(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM jobs WHERE key = ?", (key,)).fetchone()


def insert_job(conn: sqlite3.Connection, job: dict[str, Any], now: datetime | None = None) -> None:
    """Insert a job with status `new` (unless given) and write a `found` event."""
    now = now or utcnow()
    row = {c: job.get(c) for c in JOB_COLUMNS}
    row["status"] = row["status"] or "new"
    row["found_at"] = row["found_at"] or iso(now)
    row["updated_at"] = iso(now)
    row["flags"] = json.dumps(job.get("flags") or [])
    for text_col in ("company", "role", "location", "salary_text", "currency", "salary_period",
                     "url", "reason", "band", "track", "notes", "jd_path", "jd_tried_at"):
        row[text_col] = row[text_col] or ""
    cols = ", ".join(JOB_COLUMNS)
    marks = ", ".join("?" for _ in JOB_COLUMNS)
    conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({marks})", [row[c] for c in JOB_COLUMNS])
    add_event(conn, row["key"], "found", {"source": row["source"], "status": row["status"]}, now)


def update_job(conn: sqlite3.Connection, key: str, now: datetime | None = None, **fields: Any) -> None:
    """Update fields other than status (use set_status for that)."""
    if "status" in fields:
        raise ValueError("use set_status to change status")
    bad = [f for f in fields if f not in JOB_COLUMNS or f == "key"]
    if bad:
        raise ValueError(f"unknown job fields: {bad}")
    if "flags" in fields and not isinstance(fields["flags"], str):
        fields["flags"] = json.dumps(fields["flags"])
    fields["updated_at"] = iso(now or utcnow())
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE jobs SET {sets} WHERE key = ?", [*fields.values(), key])


def set_status(conn: sqlite3.Connection, key: str, status: str, reason: str = "",
               run_id: int | None = None, now: datetime | None = None, **fields: Any) -> None:
    """Change a job's status, set its reason and any other fields, and write an event."""
    job = get_job(conn, key)
    if job is None:
        raise KeyError(key)
    old = job["status"]
    update_job(conn, key, now=now, reason=reason, **fields)
    conn.execute("UPDATE jobs SET status = ? WHERE key = ?", (status, key))
    add_event(conn, key, "status",
              {"from": old, "to": status, "reason": reason, "run": run_id}, now)


BROUGHT_BACK = "looked back"      # the reason of a job that a run with a date brought back
OPENED_FLAG = "opened-to-apply"   # the app opened the posting to apply, so the next step is Mark applied
REMOVED_FLAG = "removed"   # set by `jobinthebag remove`: runs, counts and stats leave the job alone
NOT_REMOVED = "flags NOT LIKE '%\"removed\"%'"   # SQL condition on the jobs table


def jobs_by_status(conn: sqlite3.Connection, status: str) -> list[sqlite3.Row]:
    """Jobs in a status, oldest first. Jobs the user removed are left out."""
    return conn.execute(f"SELECT * FROM jobs WHERE status = ? AND {NOT_REMOVED} ORDER BY found_at, key",
                        (status,)).fetchall()


def job_flags(job: sqlite3.Row | dict[str, Any]) -> list[str]:
    try:
        flags = json.loads(job["flags"] or "[]")
    except (TypeError, ValueError):
        return []
    return [str(f) for f in flags] if isinstance(flags, list) else []


# ---------------------------------------------------------------- runs

def start_run(conn: sqlite3.Connection, since: datetime, now: datetime | None = None) -> int:
    cur = conn.execute("INSERT INTO runs (started_at, since, counts) VALUES (?, ?, '{}')",
                       (iso(now or utcnow()), iso(since)))
    conn.commit()
    return int(cur.lastrowid)


def get_run(conn: sqlite3.Connection, run_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def open_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs WHERE finished_at IS NULL ORDER BY id DESC").fetchone()


def last_finished_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC").fetchone()


def run_jobs(conn: sqlite3.Connection, run: sqlite3.Row | None) -> tuple[set[str], set[str]]:
    """The jobs a run found, and those it scored, wrote a resume for or brought back."""
    if run is None:
        return set(), set()
    until = run["finished_at"] or "9"      # ISO timestamps sort as text
    found = {r["key"] for r in conn.execute("SELECT key FROM jobs WHERE found_at >= ? AND found_at <= ?", (run["started_at"], until))}
    worked = set()
    for r in conn.execute("SELECT key, data FROM events WHERE kind = 'status' AND at >= ?", (run["started_at"],)):
        data = json.loads(r["data"])
        if data.get("run") == run["id"] and data.get("to") in ("shortlisted", "skipped", "ready", "needs_review", "exported") or data.get("run") == run["id"] and data.get("reason") == BROUGHT_BACK:
            worked.add(r["key"])
    return found, worked


def finished_runs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Newest first."""
    return conn.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC").fetchall()


def finish_run(conn: sqlite3.Connection, run_id: int, now: datetime | None = None, note: str = "") -> None:
    if note:
        conn.execute("UPDATE runs SET finished_at = ?, notes = ? WHERE id = ?",
                     (iso(now or utcnow()), note, run_id))
    else:
        conn.execute("UPDATE runs SET finished_at = ? WHERE id = ?", (iso(now or utcnow()), run_id))


def get_counts(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    row = get_run(conn, run_id)
    return json.loads(row["counts"]) if row else {}


def _save_counts(conn: sqlite3.Connection, run_id: int, counts: dict[str, Any]) -> None:
    conn.execute("UPDATE runs SET counts = ? WHERE id = ?",
                 (json.dumps(counts, ensure_ascii=False), run_id))


def set_count(conn: sqlite3.Connection, run_id: int, name: str, value: Any) -> None:
    counts = get_counts(conn, run_id)
    counts[name] = value
    _save_counts(conn, run_id, counts)


def bump(conn: sqlite3.Connection, run_id: int, name: str, n: int = 1, sub: str | None = None) -> None:
    """Add n to counts[name], or to counts[name][sub] when sub is given."""
    counts = get_counts(conn, run_id)
    if sub is None:
        counts[name] = counts.get(name, 0) + n
    else:
        counts.setdefault(name, {})
        counts[name][sub] = counts[name].get(sub, 0) + n
    _save_counts(conn, run_id, counts)


def append_count(conn: sqlite3.Connection, run_id: int, name: str, item: Any) -> None:
    counts = get_counts(conn, run_id)
    counts.setdefault(name, []).append(item)
    _save_counts(conn, run_id, counts)


# ---------------------------------------------------------------- actions

def create_action(conn: sqlite3.Connection, run_id: int, kind: str, payload: dict[str, Any],
                  now: datetime | None = None) -> int:
    cur = conn.execute("INSERT INTO actions (run_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
                       (run_id, kind, json.dumps(payload, ensure_ascii=False), iso(now or utcnow())))
    return int(cur.lastrowid)


def set_action_payload(conn: sqlite3.Connection, action_id: int, payload: dict[str, Any]) -> None:
    conn.execute("UPDATE actions SET payload = ? WHERE id = ?",
                 (json.dumps(payload, ensure_ascii=False), action_id))


def get_action(conn: sqlite3.Connection, action_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()


def open_action(conn: sqlite3.Connection, run_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM actions WHERE run_id = ? AND submitted_at IS NULL "
                        "ORDER BY id LIMIT 1", (run_id,)).fetchone()


def close_action(conn: sqlite3.Connection, action_id: int, result: Any,
                 now: datetime | None = None) -> None:
    conn.execute("UPDATE actions SET submitted_at = ?, result = ? WHERE id = ?",
                 (iso(now or utcnow()), json.dumps(result, ensure_ascii=False), action_id))


def last_action_of_kind(conn: sqlite3.Connection, kind: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM actions WHERE kind = ? ORDER BY id DESC", (kind,)).fetchone()


# ---------------------------------------------------------------- applications

def set_application(conn: sqlite3.Connection, key: str, applied_at: str | None = None,
                    outcome: str = "", now: datetime | None = None) -> None:
    conn.execute(
        "INSERT INTO applications (key, applied_at, outcome, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET applied_at = excluded.applied_at, "
        "outcome = excluded.outcome, updated_at = excluded.updated_at",
        (key, applied_at, outcome, iso(now or utcnow())))


# ---------------------------------------------------------------- mail state (IMAP)

def get_mail_state(conn: sqlite3.Connection, account: str) -> tuple[str, int]:
    """(UIDVALIDITY, highest UID already read) for a mailbox account, or ("", 0) when never read."""
    row = conn.execute("SELECT uidvalidity, last_uid FROM mail_state WHERE account = ?", (account,)).fetchone()
    return (row["uidvalidity"], int(row["last_uid"])) if row else ("", 0)


def set_mail_state(conn: sqlite3.Connection, account: str, uidvalidity: str, last_uid: int,
                   now: datetime | None = None) -> None:
    conn.execute(
        "INSERT INTO mail_state (account, uidvalidity, last_uid, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(account) DO UPDATE SET uidvalidity = excluded.uidvalidity, "
        "last_uid = excluded.last_uid, updated_at = excluded.updated_at",
        (account, uidvalidity, int(last_uid), iso(now or utcnow())))
