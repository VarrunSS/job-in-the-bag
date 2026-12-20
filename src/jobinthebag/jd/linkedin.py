"""`linkedin` resolver: reads the public LinkedIn job page for jobs from LinkedIn alerts.
Off unless "linkedin" is in [jd] chain: LinkedIn's terms forbid automated access (docs/decisions/0002-jd-chain.md).
It sends JobInTheBag's own User-Agent, never retries, and stops for the run at the first block."""
from __future__ import annotations

import re
import urllib.error

from jobinthebag.jd.base import Blocked, Job
from jobinthebag.jd.check import looks_like_jd
from jobinthebag.models import JDResult
from jobinthebag.sources.html_text import html_to_text
from jobinthebag.sources.http import HttpGet

VIEW_URL = "https://www.linkedin.com/jobs/view/{}/"
EMPTY_LIMIT = 3          # this many pages or failed requests in a row with nothing means we are walled or the page changed
_MARKUP = re.compile(r'<div[^>]*class="[^"]*show-more-less-html__markup[^"]*"[^>]*>', re.I)
_DIV = re.compile(r"<(/?)div\b", re.I)
_CLOSED = re.compile(r"no longer accepting applications", re.I)
_LOGIN = re.compile(r'authwall|session_password|<title>[^<]*(sign in|log ?in)', re.I)


def view_url(key: str) -> str | None:
    """The public job page for an `li:<id>` key, or None for anything else."""
    m = re.fullmatch(r"li:(\d+)", key or "")
    return VIEW_URL.format(m.group(1)) if m else None


def _description(page: str) -> str:
    """Text of the description block (nested divs allowed), or ''."""
    m = _MARKUP.search(page)
    if not m:
        return ""
    depth, pos = 1, m.end()
    for d in _DIV.finditer(page, pos):
        depth += -1 if d.group(1) else 1
        if depth == 0:
            return html_to_text(page[m.end():d.start()])
    return html_to_text(page[m.end():])


class LinkedInResolver:
    name = "linkedin"

    def __init__(self, http_get: HttpGet, max_per_run: int) -> None:
        self.http_get, self.max_per_run = http_get, max_per_run
        self.requests = 0
        self.empty_in_a_row = 0

    def applies(self, job: Job) -> bool:
        return str(job["key"]).startswith("li:")

    def resolve(self, job: Job) -> JDResult | None:
        url = view_url(job["key"])
        if url is None or self.requests >= self.max_per_run:
            return None
        self.requests += 1
        try:
            page = self.http_get(url).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 403, 999):   # rate limit, forbidden, LinkedIn's "request denied"
                raise Blocked(f"HTTP {e.code}") from e
            if e.code in (404, 410):
                return JDResult(text="", open=False)
            return self._nothing(f"HTTP {e.code}")
        except OSError as e:
            return self._nothing(type(e).__name__)
        text = _description(page)
        if _CLOSED.search(page):
            self.empty_in_a_row = 0
            return JDResult(text=text, open=False)
        if text and not looks_like_jd(text):
            self.empty_in_a_row = 0
            return JDResult(text=text)
        if _LOGIN.search(page):
            raise Blocked("login wall")
        return self._nothing("no description")

    def _nothing(self, why: str) -> None:
        """A page with no usable description, or a failed request. Too many in a row stops the resolver."""
        self.empty_in_a_row += 1
        if self.empty_in_a_row >= EMPTY_LIMIT:
            raise Blocked(f"{EMPTY_LIMIT} pages in a row gave nothing (last: {why})")
        return None

    def snapshot(self) -> dict[str, int]:
        return {"requests": self.requests, "empty_in_a_row": self.empty_in_a_row}

    def restore(self, state: dict) -> None:
        self.requests = int(state.get("requests", 0))
        self.empty_in_a_row = int(state.get("empty_in_a_row", 0))
