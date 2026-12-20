"""The interface every job source implements. See docs/architecture.md, "Sources"."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol

from jobinthebag.models import JDResult, RawJob


class Source(Protocol):
    name: str

    def collect(self, since: datetime) -> list[RawJob]:
        """Return postings new since `since`. Never raise on one bad item: skip it."""
        ...

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        """Return the full description, or None when this source cannot fetch it."""
        ...


class SourceError(Exception):
    """A source failed as a whole (network down, bad config). The run reports it and goes on."""
