"""`boards` resolver: find the company's public board by name, on the sites of `sources.BOARDS`, and take
the JD of the posting with the same title. Found boards and misses are cached in the `boards` table."""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
from datetime import datetime, timedelta

from jobinthebag import db, triage
from jobinthebag.jd.base import Blocked, Job
from jobinthebag.models import JDResult
from jobinthebag.sources import board_classes
from jobinthebag.sources.http import HttpGet
from jobinthebag.sources.smartrecruiters import PAGE, SmartRecruitersSource

_KINDS = board_classes()
_NAMED = {"workable", "smartrecruiters", "recruitee"}      # here the board must also have the company's name
_SEEN = ",".join(_KINDS)     # kept with a miss: a company is looked up again when there are new kinds of board
_TRAILING = {"ai", "labs", "io", "hq"}       # "Sample AI" is often just "sample" on a board
MISS_DAYS = 14
_NO_BOARD: list = []   # sentinel: checked with `is`
MAX_TOKENS = 4


def _words(company: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", triage._ascii(company or "").lower().replace("&", " and "))
    while len(words) > 1 and words[-1] in triage._LEGAL_SUFFIXES:
        words.pop()
    return words


def _fallback_token(company: str) -> str:
    """The name without a trailing "AI" or "Labs" ("Sample AI" -> sample), or ''. A board found only under
    this shorter name may belong to another company, so its postings must name the company."""
    words = _words(company)
    return "".join(words[:-1]) if len(words) > 1 and words[-1] in _TRAILING else ""


def board_tokens(company: str) -> list[str]:
    """Likely board names for a company: "Sample Ledger Ltd" -> sampleledger, sample-ledger."""
    words = _words(company)
    if not words:
        return []
    tokens = ["".join(words)]
    if len(words) > 1:
        tokens.append("-".join(words))
    tokens.append(_fallback_token(company))
    return list(dict.fromkeys(t for t in tokens if t))[:MAX_TOKENS]


class BoardsResolver:
    name = "boards"

    def __init__(self, conn: sqlite3.Connection, http_get: HttpGet, now: datetime) -> None:
        self.conn, self.http_get, self.now = conn, http_get, now

    def applies(self, job: Job) -> bool:
        return bool(triage.normalize_company(job["company"]))

    def resolve(self, job: Job) -> JDResult | None:
        company = triage.normalize_company(job["company"])
        cached = db.get_board(self.conn, company)
        if cached is not None:
            if cached["kind"]:
                postings = self._postings(cached["kind"], cached["token"])
                if postings is not _NO_BOARD:
                    return self._match(cached["kind"], cached["token"], postings or [], job["role"])
                # The board is gone: the company may have moved to another one, so look again.
            else:
                checked = db.parse_ts(cached["checked_at"])
                if checked is not None and cached["token"] == _SEEN and self.now - checked < timedelta(days=MISS_DAYS):
                    return None
        fallback = _fallback_token(job["company"])
        unsure = False
        for token in board_tokens(job["company"]):
            for kind in _KINDS:
                postings = self._postings(kind, token)
                if postings is None:
                    unsure = True
                    continue
                if postings is _NO_BOARD:
                    continue
                if (token == fallback or kind in _NAMED) and not any(triage.normalize_company(p.company) == company
                                                 for p in postings):
                    continue   # a board that is not this company's
                db.set_board(self.conn, company, kind, token, self.now)
                return self._match(kind, token, postings, job["role"])
        if not unsure:   # only a clean "no such board" everywhere is cached as a miss
            db.set_board(self.conn, company, "", _SEEN, self.now)
        return None

    def _postings(self, kind: str, token: str):
        """The board's postings; _NO_BOARD when there is no such board (404, not JSON, wrong shape);
        None after a temporary failure (5xx, timeout), which is not cached. A 429 raises Blocked."""
        cls = _KINDS[kind]
        try:
            data = json.loads(self.http_get(cls.url_template.format(board=token)))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise Blocked(f"{kind} HTTP 429") from e
            return _NO_BOARD if e.code in (400, 404, 410) else None
        except ValueError:
            return _NO_BOARD
        except OSError:
            return None
        if not cls.is_board(data):
            return _NO_BOARD
        try:
            return cls([], self.http_get).parse(token, data)
        except (KeyError, TypeError, AttributeError):
            return _NO_BOARD


    def _match(self, kind: str, token: str, postings: list, role: str) -> JDResult | None:
        """The board is the company's own, so the title alone decides."""
        want, src = triage.normalize_title(role), _KINDS[kind]([], self.http_get)
        same = [p for p in postings if want and triage.normalize_title(p.role) == want]
        try:
            if want and not same and len(postings) >= PAGE and isinstance(src, SmartRecruitersSource):
                same = [p for p in src.search(token, role) if triage.normalize_title(p.role) == want]
            found = (src.fetch_jd(p) for p in same)
            return next((jd for jd in found if jd is not None and jd.open), None)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise Blocked(f"{kind} HTTP 429") from e
            return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
