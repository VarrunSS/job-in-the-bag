"""Shared plumbing for the company board sources (Greenhouse, Lever, Ashby and the others)."""
from __future__ import annotations

import json
from datetime import UTC, datetime

from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.http import HttpGet, PoliteHttp


def to_utc(value: datetime) -> datetime:
    """Aware UTC datetime; a naive value is taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_iso(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return to_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def from_millis(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def board_title(token: str) -> str:
    return token.replace("-", " ").replace("_", " ").title()


class AtsSource:
    """Base class: subclasses set `name`, `prefix`, `url_template` and implement `parse`."""

    name = ""
    prefix = ""
    url_template = ""
    list_key = "jobs"        # where the answer has its list of jobs

    def __init__(self, boards: list[str], http_get: HttpGet | None = None) -> None:
        self.boards = [b.strip() for b in boards if b and b.strip()]
        self.http_get = http_get or PoliteHttp()
        self.errors: list[str] = []
        self.failed: list[str] = []      # the boards that could not be read

    @classmethod
    def is_board(cls, data) -> bool:
        """Is this the answer for a company that has a board here?"""
        return isinstance(data, dict) and isinstance(data.get(cls.list_key), list)

    def load(self, board: str, cutoff: datetime):
        return json.loads(self.http_get(self.url_template.format(board=board)))

    def parse(self, board: str, data) -> list[RawJob]:
        raise NotImplementedError

    def collect(self, since: datetime) -> list[RawJob]:
        self.errors, self.failed = [], []
        cutoff = to_utc(since)
        jobs: list[RawJob] = []
        for board in self.boards:
            try:
                found = self.parse(board, self.load(board, cutoff))
            except Exception as exc:  # one failing board never stops the others
                self.failed.append(board)
                self.errors.append(f"{self.name}:{board}: {type(exc).__name__}: {exc}")
                continue
            for job in found:
                if job.posted_at is not None and to_utc(job.posted_at) < cutoff:
                    continue
                jobs.append(job)
        if self.boards and len(self.failed) == len(self.boards):
            raise SourceError(f"{self.name}: every board failed ({'; '.join(self.errors)})")
        return jobs

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        if job.jd_text:
            return JDResult(text=job.jd_text)
        return None
