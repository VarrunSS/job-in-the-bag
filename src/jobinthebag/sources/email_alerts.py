"""Job alert emails, from `<home>/inbox/` (Gmail FULL_CONTENT JSON or .eml) or, in `imap` mode, straight
from the mailbox.

LinkedIn (`li:<id>`) and Totaljobs (`tj:<id>`) alerts are parsed. The JD is not in the
email, so `fetch_jd` returns None and the engine's enrich step looks for it elsewhere.
Nothing here opens a link: URLs are rebuilt from the job id.

IMAP mode never lets a model see mail. It logs in over TLS, opens the folder read-only (EXAMINE), searches
FROM each sender and SINCE a date, fetches with BODY.PEEK[] (so nothing is marked as read) and parses the
raw message with the same code as an .eml file. It never stores, deletes, moves or flags a message and
writes nothing to disk. The highest UID read is remembered in the database (see `mail_account`).
"""
from __future__ import annotations

import email
import email.policy
import email.utils
import hashlib
import html
import imaplib
import json
import os
import re
import shutil
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources._ats import to_utc
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.html_text import html_to_text
from jobinthebag.sources.salary import has_amount, parse_salary

LINKEDIN = "linkedin"
TOTALJOBS = "totaljobs"
DEFAULT_IMAP_HOST = "imap.gmail.com"
DEFAULT_IMAP_FOLDER = "INBOX"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SAFE_SENDER = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\Z")


@dataclass
class _Message:
    sender: str       # lower-case address, "" when unknown
    date: datetime | None
    text: str
    html: str


def _default_connect(host: str):
    """A TLS connection to the mail server (certificate checked, 30 second timeout)."""
    return imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=30)


def _imap_date(when: datetime) -> str:
    return f"{when.day:02d}-{_MONTHS[when.month - 1]}-{when.year}"   # not strftime: month names must be English


def _imap_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class EmailAlertsSource:
    name = "email_alerts"

    def __init__(self, home: Path, senders: list[str] | None = None, mode: str = "agent", *,
                 imap: dict | None = None, imap_connect=None, env=None) -> None:
        """`imap` holds the imap_* settings of the profile. `imap_connect(host)` returns a connection and
        `env` is the environment to read the password from; both are replaced in tests (no network)."""
        self.home = Path(home)
        self.inbox = self.home / "inbox"
        self.senders = [s.strip().lower() for s in (senders or []) if s and s.strip()]
        self.mode = mode
        self.imap = dict(imap or {})
        self._connect = imap_connect or _default_connect
        self._env = os.environ if env is None else env
        self.mail_state: tuple[str, int] = ("", 0)            # (UIDVALIDITY, highest UID read), set by the engine
        self.new_mail_state: tuple[str, int] | None = None    # the same after this collect, for the engine to save
        self.parsed = 0
        self.skipped = 0
        self.failed = 0
        self.skipped_old = 0
        self.skipped_unknown = 0
        self.errors: list[str] = []

    @property
    def mail_account(self) -> str:
        """Key of the mailbox in the database, or "" when this source does not read a mailbox."""
        if self.mode != "imap":
            return ""
        return "|".join((self.imap.get("imap_host") or DEFAULT_IMAP_HOST, self.imap.get("imap_user", ""),
                         self.imap.get("imap_folder") or DEFAULT_IMAP_FOLDER))

    # -- Source interface -------------------------------------------------

    def collect(self, since: datetime) -> list[RawJob]:
        self.parsed = self.skipped = self.failed = 0
        self.skipped_old = self.skipped_unknown = 0
        self.errors = []
        self.unread = ""      # why the mailbox, or part of it, was not read
        self.new_mail_state = None
        cutoff = to_utc(since)
        jobs: dict[str, RawJob] = {}
        if self.mode == "imap":
            self._collect_imap(cutoff, jobs)
            return list(jobs.values())
        if not self.inbox.is_dir():
            return []
        for path in sorted(self.inbox.iterdir()):
            if not path.is_file() or path.suffix.lower() not in (".json", ".eml"):
                continue
            try:
                outcome, found = self._parse_message(_read_message(path), cutoff)
            except Exception as exc:  # a bad file never stops the run
                self.failed += 1
                self.errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
                self._move(path, "failed")
                continue
            if outcome == "unknown":
                continue   # left in place so a later config change can pick it up
            for job in found:
                jobs.setdefault(job.key, job)
            self._move(path, "done")
        return list(jobs.values())

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        return None

    # -- helpers ----------------------------------------------------------

    def _parse_message(self, msg: _Message, cutoff: datetime) -> tuple[str, list[RawJob]]:
        """("parsed" | "unknown" | "old", jobs). Counts the message in parsed, skipped or skipped_old."""
        kind = self._classify(msg)
        if kind is None:
            self.skipped += 1
            self.skipped_unknown += 1
            return "unknown", []
        if msg.date is not None and msg.date < cutoff:
            self.skipped += 1
            self.skipped_old += 1
            return "old", []
        found = _parse_linkedin(msg) if kind == LINKEDIN else _parse_totaljobs(msg)
        self.parsed += 1
        return "parsed", found

    def _collect_imap(self, cutoff: datetime, jobs: dict[str, RawJob]) -> None:
        """Read new alert emails from the mailbox. Problems go to `errors`; what was read before a problem
        is kept and the saved position stops just before it, so the rest is read next time."""
        host = self.imap.get("imap_host") or DEFAULT_IMAP_HOST
        user = self.imap.get("imap_user", "")
        env_name = self.imap.get("imap_password_env", "")
        folder = self.imap.get("imap_folder") or DEFAULT_IMAP_FOLDER
        if not user or not env_name or not self.senders:
            self.unread = "the imap settings are not complete"
            self.errors.append("imap mode needs imap_user, imap_password_env and senders in profile.toml")
            return
        password = self._env.get(env_name, "")
        if not password:
            self.unread = f"the environment variable {env_name} is not set"
            self.errors.append(f"environment variable {env_name} is not set; it must hold the mailbox "
                               f"app password (see docs/architecture.md)")
            return
        senders = [x for x in self.senders if _SAFE_SENDER.match(x)]
        for bad in set(self.senders) - set(senders):
            self.errors.append(f"sender {bad!r} is not a plain address; skipped")
        conn = None
        try:
            conn = self._connect(host)
            conn.login(user, password)
            typ, _ = conn.select(_imap_quote(folder), readonly=True)    # EXAMINE: the mailbox is never changed
            if typ != "OK":
                raise SourceError(f"cannot open folder {folder} read-only")
            validity = _uid_validity(conn)
            old_validity, last_uid = self.mail_state
            if old_validity and validity and validity != old_validity:
                last_uid = 0    # the server renumbered the mailbox: older UIDs mean nothing now
            uids: set[int] = set()
            for sender in senders:
                typ, data = conn.uid("SEARCH", None, "FROM", sender, "SINCE", _imap_date(cutoff),
                                     "UID", f"{last_uid + 1}:*")
                if typ != "OK":
                    raise SourceError(f"the search for {sender} failed")
                uids.update(int(x) for x in (data[0] or b"").split())
            highest = last_uid
            for uid in sorted(u for u in uids if u > last_uid):   # `n:*` always includes the newest message
                try:
                    raw = _fetch_peek(conn, uid)
                except Exception as exc:
                    self.unread = "a message could not be loaded"
                    self.errors.append(f"message {uid}: fetch failed, {type(exc).__name__}")
                    break
                try:
                    outcome, found = self._parse_message(_message_from_bytes(raw), cutoff)
                    for job in found:
                        jobs.setdefault(job.key, job)
                except Exception as exc:   # a bad message never stops the run
                    self.failed += 1
                    self.errors.append(f"message {uid}: {type(exc).__name__}: {exc}")
                highest = uid
            self.new_mail_state = (validity, highest)
        except Exception as exc:
            self.unread = "the mailbox could not be opened or searched"
            self.errors.append(f"mailbox {host}: {type(exc).__name__}: {str(exc).replace(password, '***')}")
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass

    def _classify(self, msg: _Message) -> str | None:
        if msg.sender:
            if self.senders and msg.sender not in self.senders:
                return None
            domain = msg.sender.rsplit("@", 1)[-1]
            if domain == "linkedin.com" or domain.endswith(".linkedin.com"):
                return LINKEDIN
            if domain in ("totaljobs.com", "totaljobsmail.com") or domain.endswith(".totaljobs.com"):
                return TOTALJOBS
            return None
        # No usable From header: sniff the content.
        if "linkedin.com/comm/jobs/view/" in msg.text:
            return LINKEDIN
        if "totaljobs" in msg.html.lower() and "font-size:18px" in msg.html:
            return TOTALJOBS
        return None

    def _move(self, path: Path, folder: str) -> None:
        target_dir = self.inbox / folder
        try:
            target_dir.mkdir(exist_ok=True)
            target = target_dir / path.name
            n = 1
            while target.exists():
                target = target_dir / f"{path.stem}.{n}{path.suffix}"
                n += 1
            shutil.move(str(path), str(target))
        except OSError as exc:
            self.errors.append(f"{path.name}: could not move to {folder}/: {exc}")


# -- reading ---------------------------------------------------------------

def _parse_date(value) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.isdigit():  # epoch milliseconds (Gmail internalDate)
        try:
            return datetime.fromtimestamp(int(text) / 1000, tz=UTC)
        except (ValueError, OverflowError, OSError):
            return None
    try:
        return to_utc(email.utils.parsedate_to_datetime(text))
    except (TypeError, ValueError):
        pass
    try:
        return to_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return None


def _address(value) -> str:
    if not value:
        return ""
    return email.utils.parseaddr(str(value))[1].strip().lower()


def _read_message(path: Path) -> _Message:
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a Gmail message object")
        text = data.get("plaintextBody") or ""
        markup = data.get("htmlBody") or ""
        if not text and not markup:
            raise ValueError("no plaintextBody or htmlBody")
        if not text:
            text = html_to_text(markup)
        sender = _address(data.get("from") or data.get("sender") or data.get("From"))
        date = _parse_date(data.get("date")) or _parse_date(data.get("internalDate"))
        return _Message(sender, date, text, markup)
    return _message_from_bytes(path.read_bytes())


def _message_from_bytes(data: bytes) -> _Message:
    """A raw RFC 822 message (an .eml file, or what the mail server sent)."""
    msg = email.message_from_bytes(data, policy=email.policy.default)
    plain = msg.get_body(preferencelist=("plain",))
    rich = msg.get_body(preferencelist=("html",))
    if plain is None and rich is None:
        raise ValueError("no text/plain or text/html part")
    markup = rich.get_content() if rich is not None else ""
    text = plain.get_content() if plain is not None else html_to_text(markup)
    return _Message(_address(msg.get("From")), _parse_date(msg.get("Date")), text, markup)


def _uid_validity(conn) -> str:
    try:
        _, data = conn.response("UIDVALIDITY")
        value = data[0] if data else b""
        return value.decode("ascii", "replace") if isinstance(value, (bytes, bytearray)) else str(value or "")
    except Exception:
        return ""


def _fetch_peek(conn, uid: int) -> bytes:
    """One whole message, fetched with BODY.PEEK[] so the server does not mark it as read."""
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
    if typ != "OK":
        raise SourceError("the server refused the fetch")
    for part in data or []:
        if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
            return bytes(part[1])
    raise SourceError("the server sent no message body")


# -- LinkedIn --------------------------------------------------------------

_LI_VIEW = re.compile(r"View job:\s*https://www\.linkedin\.com/comm/jobs/view/(\d+)")
_LI_NOISE = re.compile(
    r"^(your job alert|\d+\+? new jobs?|easy apply|actively recruiting|be an early applicant|"
    r"\d+ (school alumni|connections?|applicants?)|promoted|new$|top applicant|"
    r"this company is actively hiring|apply with resume|"
    r"(hi|hello|dear)\b[^,]{0,60},$|"          # greeting: "Hi <name>,"
    r".{1,120}? is hiring for an? .+)", re.I)   # lead-in: "<Company> is hiring for a <Role> role. ..."


def _parse_linkedin(msg: _Message) -> list[RawJob]:
    jobs = []
    for block in re.split(r"-{20,}", msg.text):
        m = _LI_VIEW.search(block)
        if not m:
            continue
        # "\u00c2" before a space is a badly decoded non-breaking space, already in the email.
        head = re.sub(r"\u00c2?\u00a0|\u00c2(?=\s)", " ", block[:m.start()])
        lines = [" ".join(ln.split()) for ln in head.splitlines() if ln.strip()]
        lines = [ln for ln in lines if not _LI_NOISE.match(ln)]
        if not lines:
            continue
        salary = next((ln for ln in lines[3:] if has_amount(ln)), "")
        low, high, cur, period = parse_salary(salary)
        jid = m.group(1)
        jobs.append(RawJob(
            key=f"li:{jid}", source="email_alerts", company=lines[1] if len(lines) > 1 else "",
            role=lines[0], location=lines[2] if len(lines) > 2 else "",
            url=f"https://www.linkedin.com/jobs/view/{jid}/", salary_text=salary,
            salary_min=low, salary_max=high, currency=cur, salary_period=period,
            posted_at=msg.date))
    return jobs


# -- Totaljobs ---------------------------------------------------------------

def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _tj_field(seg: str, alt: str) -> str:
    m = re.search(r'alt="' + alt + r'".*?<span style="color:#0C2577"[^>]*>(.*?)</td>', seg, re.S | re.I)
    return _plain(m.group(1)) if m else ""


_TJ_ID = re.compile(r"totaljobs\.com/job/[^\s\"'?#]*?(\d{6,})(?=[/?#\"'\s]|$)", re.I)


def _parse_totaljobs(msg: _Message) -> list[RawJob]:
    markup = msg.html
    titles = list(re.finditer(r'<strong style="font-size:18px[^>]*>(.*?)</strong>', markup, re.S | re.I))
    jobs = []
    for i, t in enumerate(titles):
        end = titles[i + 1].start() if i + 1 < len(titles) else len(markup)
        seg = markup[t.end():end]
        company = _tj_field(seg, "company")
        if not company:
            continue  # header or non-job block
        title = _plain(t.group(1))
        location = _tj_field(seg, "location")
        salary = _tj_field(seg, "salary")
        m = _TJ_ID.search(seg)
        if m:
            jid, url = m.group(1), f"https://www.totaljobs.com/job/{m.group(1)}"
        else:  # tracking links only: derive a stable id from the visible fields
            jid = hashlib.sha1(f"{company}|{title}|{location}".lower().encode()).hexdigest()[:10]
            url = ""
        low, high, cur, period = parse_salary(salary)
        jobs.append(RawJob(
            key=f"tj:{jid}", source="email_alerts", company=company, role=title, location=location,
            url=url, salary_text=salary, salary_min=low, salary_max=high, currency=cur,
            salary_period=period, posted_at=msg.date))
    return jobs
