"""SmartRecruiters public job board API. The list has no descriptions: each one is a request of its own, made only for
jobs that pass the filters. An unknown company is answered like one without jobs."""
from __future__ import annotations

import json
import re
import urllib.error
from datetime import datetime
from urllib.parse import quote

from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources._ats import AtsSource, board_title, parse_iso
from jobinthebag.sources.html_text import html_to_text

PAGE = 100
MAX_PAGES = 10


class SmartRecruitersSource(AtsSource):
    name = "smartrecruiters"
    prefix = "sr"
    url_template = "https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100&offset=0"
    list_key = "content"

    @classmethod
    def is_board(cls, data) -> bool:
        return super().is_board(data) and bool(data["content"])

    def load(self, board: str, cutoff: datetime):
        """The pages, newest jobs first, until the jobs are older than the cutoff."""
        first = self.url_template.format(board=board)
        content: list = []
        for page in range(MAX_PAGES):
            data = json.loads(self.http_get(first.replace("offset=0", f"offset={page * PAGE}")))
            content += data["content"]
            last = parse_iso(data["content"][-1].get("releasedDate")) if data["content"] else None
            if len(content) >= data.get("totalFound", 0) or not data["content"] or (last and last < cutoff):
                break
        return {"content": content}

    def search(self, board: str, title: str) -> list[RawJob]:
        """The jobs that a search by title finds, for a company with more than a page of them."""
        return self.parse(board, json.loads(self.http_get(self.url_template.format(board=board) + "&q=" + quote(title))))

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data["content"]:
            try:
                company, place = item.get("company") or {}, item.get("location") or {}
                parts = [p.strip() for p in (place.get("fullLocation") or place.get("city") or "").split(",")]
                jobs.append(RawJob(
                    key=f"sr:{board.lower()}:{item['id']}",
                    source=self.name,
                    company=company.get("name") or board_title(board),
                    role=(item.get("name") or "").strip(),
                    location=", ".join(p for p in parts if p),
                    url=f"https://jobs.smartrecruiters.com/{company.get('identifier') or board}/{item['id']}",
                    posted_at=parse_iso(item.get("releasedDate")),
                    remote=True if place.get("remote") else None,
                ))
            except (KeyError, TypeError, AttributeError):
                continue
        return jobs

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        m = re.fullmatch(r"sr:([^:/]+):([\w-]+)", job.key)
        if not m:
            return None
        try:
            data = json.loads(self.http_get(f"https://api.smartrecruiters.com/v1/companies/{m[1]}/postings/{m[2]}"))
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return JDResult(text="", open=False)
            raise
        sections = (data.get("jobAd") or {}).get("sections") or {}
        text = "\n\n".join(t for t in (html_to_text(s.get("text")) for s in sections.values() if isinstance(s, dict)) if t)
        if data.get("active") is False:
            return JDResult(text=text, open=False)
        return JDResult(text=text) if text else None
