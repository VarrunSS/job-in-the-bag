"""Polite HTTP GET shared by the HTTP sources: descriptive User-Agent, 1 s gap per host, 20 s timeout."""
from __future__ import annotations

import time
import urllib.request
from collections.abc import Callable
from urllib.parse import urlparse

try:  # the engine may define the version; fall back for standalone use
    from jobinthebag import __version__ as _VERSION
except Exception:  # pragma: no cover
    _VERSION = "0.1.0"

USER_AGENT = f"jobinthebag/{_VERSION}"
MIN_GAP_SECONDS = 1.0
TIMEOUT_SECONDS = 20

HttpGet = Callable[[str], bytes]


class PoliteHttp:
    """Callable `(url) -> bytes`. Raises on network or HTTP errors."""

    def __init__(self, opener=None, clock=time.monotonic, sleep=time.sleep,
                 gap: float = MIN_GAP_SECONDS, timeout: float = TIMEOUT_SECONDS,
                 accept: str = "application/json", headers: dict[str, str] | None = None) -> None:
        self._open = opener or urllib.request.urlopen
        self._clock = clock
        self._sleep = sleep
        self._gap = gap
        self._timeout = timeout
        self._accept = accept
        self._headers = headers or {}
        self._last: dict[str, float] = {}

    def __call__(self, url: str) -> bytes:
        host = urlparse(url).netloc.lower()
        last = self._last.get(host)
        if last is not None:
            wait = self._gap - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": self._accept, **self._headers})
        try:
            with self._open(request, timeout=self._timeout) as response:
                return response.read()
        finally:
            self._last[host] = self._clock()
