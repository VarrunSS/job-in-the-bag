"""Workable public job board API."""
from __future__ import annotations

from jobinthebag.models import RawJob
from jobinthebag.sources._ats import AtsSource, board_title, parse_iso
from jobinthebag.sources.html_text import html_to_text


class WorkableSource(AtsSource):
    name = "workable"
    prefix = "wk"
    url_template = "https://apply.workable.com/api/v1/widget/accounts/{board}?details=true"

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data["jobs"]:
            try:
                jobs.append(RawJob(
                    key=f"wk:{board}:{item['shortcode']}",
                    source=self.name,
                    company=data.get("name") or board_title(board),
                    role=(item.get("title") or "").strip(),
                    location=", ".join(p for p in (item.get("city"), item.get("country")) if p),
                    url=item.get("url") or "",
                    posted_at=parse_iso(item.get("published_on")),
                    remote=True if item.get("telecommuting") else None,
                    jd_text=html_to_text(item.get("description")) or None,
                ))
            except (KeyError, TypeError, AttributeError):
                continue
        return jobs
