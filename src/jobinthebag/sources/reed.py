"""Reed, a UK job site: its Jobseeker API, with the user's own key.

A search returns only the start of each description, so the whole one is a request of its own, made for jobs that pass the
filters. The salary filter and nearby places are explained in docs/design/job-sources.md."""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources._ats import to_utc
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.html_text import html_to_text
from jobinthebag.sources.http import HttpGet, PoliteHttp

API = "https://www.reed.co.uk/api/1.0/"
PAGE, PAGES = 100, 3         # results in one request, and requests for one search at most
NEW = 50                     # new jobs from one search
REQUESTS = 60                # for all searches of a run
FAILURES = 3                 # this many failed requests in a row end it for the run
NEAR = "near"                # the flag of a job that Reed found near a place the user set
_NO_PLACE = {"remote", "anywhere", "hybrid", "work from home", "home"}
_ALL_UK = {"uk", "united kingdom", "great britain", "gb"}
_REMOTE = re.compile(r"\bremote(ly)?\b|\bwork(ing)? from home\b", re.I)
_NOT_REMOTE = re.compile(r"\b(no|not|non|isn.t|without)\b[\s-]+(\w+\s+){0,3}(remote|work(ing)? from home)", re.I)


class _Stay(urllib.request.HTTPRedirectHandler):
    """Never go on to another address, because the key would go with it."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class _Stop(Exception):
    """No more requests in this run."""


def http_for(key: str, opener: Any = None) -> HttpGet:
    """A client that sends the key, and only to Reed."""
    token = base64.b64encode(f"{key}:".encode()).decode()
    get = PoliteHttp(opener or urllib.request.build_opener(_Stay).open, headers={"Authorization": f"Basic {token}"})

    def only_reed(url: str) -> bytes:
        parts = urlsplit(url)
        if (parts.scheme, parts.netloc) != ("https", "www.reed.co.uk"):
            raise ValueError("the Reed key goes only to Reed")
        return get(url)
    return only_reed


def key_path(home: Path) -> Path:
    return Path(home) / "reed.key"


def read_key(home: Path) -> str:
    try:
        return key_path(home).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _day(value: Any) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%d/%m/%Y").replace(tzinfo=UTC)
    except ValueError:
        return None


def _over(value: Any) -> bool:
    """Is this the date of a day that has passed?"""
    day = _day(value)
    return day is not None and day + timedelta(days=1) < datetime.now(UTC)


class ReedSource:
    name = "reed"

    def __init__(self, searches: list[str], key: str, places: list[str], remote: bool = False, contracts: bool = True, agencies: bool = True,
                 http_get: HttpGet | None = None) -> None:
        self.searches, self.key = [s.strip() for s in searches if s.strip()], key
        self.places = [p for p in places if p.strip().lower() not in _NO_PLACE]
        self.everywhere = not self.places or any(p.strip().lower() in _ALL_UK for p in self.places)
        self.remote = remote and not self.everywhere
        self.contracts, self.agencies = contracts, agencies
        self.http_get = http_get or http_for(key)
        self.known: Callable[[str], bool] = lambda key: False      # the run says which jobs it has already
        self.errors: list[str] = []
        self.stopped = False
        self.requests = self.failures = 0

    def _get(self, path: str) -> Any:
        try:
            data = json.loads(self.http_get(API + path))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise _Stop("Reed did not accept the key. Check it in Preferences") from e
            if e.code == 429:
                raise _Stop("Reed has had too many requests for now. The next run tries again") from e
            if e.code == 404:
                return {}
            why: Exception = e
        except (OSError, ValueError) as e:
            why = e
        else:
            self.failures = 0
            return data if isinstance(data, dict) else {}
        self.failures += 1
        if self.failures >= FAILURES:
            raise _Stop(f"Reed could not be reached ({type(why).__name__})") from why
        raise why

    def _queries(self) -> Iterator[tuple[str, str, bool]]:
        """(search, place, keep only remote jobs)"""
        for term in self.searches:
            for place in [""] if self.everywhere else self.places:
                yield term, place, False
            if self.remote:
                yield f"{term} remote", "", True

    def _search(self, term: str, place: str, take: int, skip: int) -> dict[str, Any]:
        query: dict[str, Any] = {"keywords": term, "resultsToTake": take, "resultsToSkip": skip}
        if place:
            query["locationName"] = place
        if not self.contracts:
            query["permanent"] = "true"
        if not self.agencies:
            query["postedByDirectEmployer"] = "true"
        self.requests += 1
        return self._get("search?" + urlencode(query))

    def count(self) -> list[dict[str, Any]]:
        """How many jobs each search finds now, over all the places. Raises SourceError."""
        found = {term: 0 for term in self.searches}
        try:
            for term, place, far in self._queries():
                if not far and self.requests < REQUESTS:
                    found[term] += int(self._search(term, place, 1, 0).get("totalResults") or 0)
        except (_Stop, OSError, ValueError) as e:
            raise SourceError(str(e) if isinstance(e, _Stop) else f"Reed could not be reached ({type(e).__name__})") from e
        return [{"search": term, "jobs": n} for term, n in found.items()]

    def collect(self, since: datetime) -> list[RawJob]:
        self.errors, self.stopped, self.requests, self.failures = [], False, 0, 0
        if not self.key:
            raise SourceError("there is no Reed key. Add it in Preferences")
        jobs: dict[str, RawJob] = {}
        worked = 0
        for term, place, far in self._queries():
            if self.requests >= REQUESTS:
                self.errors.append(f"stopped after {REQUESTS} requests, so some searches were left out. Use fewer titles or places")
                break
            try:
                self._one(term, place, far, to_utc(since), jobs)
                worked += 1
            except _Stop as e:
                self.stopped = True
                self.errors.append(str(e))
                break
            except (OSError, ValueError) as e:
                self.errors.append(f"the search for {term} failed ({type(e).__name__})")
        if self.errors and not worked:
            raise SourceError(self.errors[0])
        return list(jobs.values())

    def _one(self, term: str, place: str, far: bool, since: datetime, jobs: dict[str, RawJob]) -> None:
        new = 0
        for page in range(PAGES):
            if self.requests >= REQUESTS:
                return
            data = self._search(term, place, PAGE, page * PAGE)
            results = data.get("results") or []
            for item in results:
                try:
                    job = self._job(item, far)
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
                if job is None or job.key in jobs or self.known(job.key) or (job.posted_at and job.posted_at < since):
                    continue
                jobs[job.key] = job
                new += 1
                if new >= NEW:
                    return
            if len(results) < PAGE or (page + 1) * PAGE >= int(data.get("totalResults") or 0):
                return

    def _job(self, item: dict[str, Any], far: bool) -> RawJob | None:
        title, where = (item.get("jobTitle") or "").strip(), item.get("locationName") or ""
        if not title or _over(item.get("expirationDate")):
            return None
        text = f"{title}\n{where}\n{item.get('jobDescription') or ''}"
        remote = bool(_REMOTE.search(text)) and not _NOT_REMOTE.search(text)
        if far and not remote:
            return None
        low, high = (float(item[k]) if item.get(k) else None for k in ("minimumSalary", "maximumSalary"))
        pay = [v for v in (low, high) if v is not None]
        return RawJob(
            key=f"rd:{int(item['jobId'])}", source=self.name, company=(item.get("employerName") or "").strip(), role=title, location=where,
            url=item.get("jobUrl") or f"https://www.reed.co.uk/jobs/{int(item['jobId'])}",
            salary_text=" - ".join(f"{v:,.0f}" for v in dict.fromkeys(pay)), salary_min=low, salary_max=high,
            currency=(item.get("currency") or "GBP") if pay else "", salary_period="year" if pay and max(pay) >= 10000 else "",
            posted_at=_day(item.get("date")), remote=True if remote else None, flags=[] if far else [NEAR])

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        number = job.key.removeprefix("rd:")
        if self.stopped or not self.key or not number.isdigit():
            return None
        try:
            data = self._get(f"jobs/{number}")
        except _Stop as e:
            self.stopped = True
            raise SourceError(str(e)) from e
        text = html_to_text(data.get("jobDescription"))
        if not data.get("jobTitle") or _over(data.get("expirationDate")):
            return JDResult(text=text, open=False)
        return JDResult(text="\n\n".join(p for p in (_terms(data), text) if p)) if text else None


def _terms(data: dict[str, Any]) -> str:
    """The contract and the pay, which the description itself often leaves out."""
    pay = list(dict.fromkeys(f"{v:,.0f}" for v in (data.get("minimumSalary"), data.get("maximumSalary")) if v))
    per = re.search(r"hour|day|week|month|annum|year", str(data.get("salaryType") or ""), re.I)
    said = [f"Contract: {data['contractType']}" if data.get("contractType") else "",
            f"Pay: {' to '.join(pay)} {data.get('currency') or ''}".rstrip() + (f" per {per[0].lower()}" if per else "") if pay else ""]
    return "\n".join(s for s in said if s)
