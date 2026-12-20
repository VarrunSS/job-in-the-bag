"""Shared plumbing for the ATS board sources (Greenhouse, Lever, Ashby)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.http import HttpGet, PoliteHttp


def to_utc(value: datetime) -> datetime:
    """Aware UTC datetime; a naive value is taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_iso(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return to_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def from_millis(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def board_title(token: str) -> str:
    return token.replace("-", " ").replace("_", " ").title()


class AtsSource:
    """Base class: subclasses set `name`, `prefix`, `url_template` and implement `parse`."""

    name = ""
    prefix = ""
    url_template = ""

    def __init__(self, boards: list[str], http_get: HttpGet | None = None) -> None:
        self.boards = [b.strip() for b in boards if b and b.strip()]
        self.http_get = http_get or PoliteHttp()
        self.errors: list[str] = []

    def parse(self, board: str, data) -> list[RawJob]:
        raise NotImplementedError

    def collect(self, since: datetime) -> list[RawJob]:
        self.errors = []
        cutoff = to_utc(since)
        jobs: list[RawJob] = []
        failed = 0
        for board in self.boards:
            try:
                data = json.loads(self.http_get(self.url_template.format(board=board)))
                found = self.parse(board, data)
            except Exception as exc:  # one failing board never stops the others
                failed += 1
                self.errors.append(f"{self.name}:{board}: {type(exc).__name__}: {exc}")
                continue
            for job in found:
                if job.posted_at is not None and to_utc(job.posted_at) < cutoff:
                    continue
                jobs.append(job)
        if self.boards and failed == len(self.boards):
            raise SourceError(f"{self.name}: every board failed ({'; '.join(self.errors)})")
        return jobs

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        if job.jd_text:
            return JDResult(text=job.jd_text)
        return None
