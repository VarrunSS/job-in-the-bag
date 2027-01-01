"""Shared data types. Engine core and sources both import these; keep them small and stable."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# Pipeline statuses the engine sets.
NEW = "new"
PASTED = "JD pasted"       # the reason of a job whose description was pasted and that is not scored yet
DROPPED = "dropped"
JUDGE = "judge"
QUEUED = "queued"
NEEDS_JD = "needs_jd"
FETCHED = "fetched"
SHORTLISTED = "shortlisted"
SKIPPED = "skipped"
CLOSED = "closed"

# Tailoring and export.
TAILORING = "tailoring"          # a tailor or fix action is open for this job
TAILORED = "tailored"            # the plan passes the check; a critique is pending
READY = "ready"                  # recheck says send and the check passes
NEEDS_REVIEW = "needs_review"    # the user must look: open issues are listed
EXPORTED = "exported"            # rendered into out/<key>/

REQUEST_FLAG = "tailor-requested"   # job flag set by `jobinthebag tailor KEY`, cleared when it starts or on `mark`

# Statuses the user owns (set by hand or by sync-status).
USER_STATUSES = ("applied", "replied", "interview", "offer", "rejected", "no-reply", "withdrawn")


@dataclass
class RawJob:
    """One posting as a source found it, before triage."""

    key: str                      # stable unique id, e.g. "li:1000000001", "gh:examplecorp:123"
    source: str                   # source name, e.g. "email_alerts", "greenhouse"
    company: str
    role: str
    location: str = ""
    url: str = ""
    salary_text: str = ""         # as shown, e.g. "£80K/yr - £95K/yr" or "£600/day"
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str = ""            # ISO code, e.g. "GBP"
    salary_period: str = ""       # "year", "day", "hour" or ""
    posted_at: datetime | None = None
    remote: bool | None = None    # True when the posting says remote, None when unknown
    jd_text: str | None = None    # full description when the source has it
    flags: list[str] = field(default_factory=list)  # e.g. ["applied"] from an alert email


@dataclass
class JDResult:
    """A fetched job description."""

    text: str
    open: bool = True             # False when the posting is closed
    contact: str = ""             # recruiter or poster, when shown
