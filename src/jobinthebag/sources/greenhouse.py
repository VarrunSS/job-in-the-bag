"""Greenhouse public job board API."""
from __future__ import annotations

from jobinthebag.models import RawJob
from jobinthebag.sources._ats import AtsSource, board_title, parse_iso
from jobinthebag.sources.html_text import html_to_text


class GreenhouseSource(AtsSource):
    name = "greenhouse"
    prefix = "gh"
    url_template = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data["jobs"]:
            try:
                location = (item.get("location") or {}).get("name") or ""
                salary = _pay(item.get("pay_input_ranges"))
                jobs.append(RawJob(
                    key=f"gh:{board}:{item['id']}",
                    source=self.name,
                    company=item.get("company_name") or board_title(board),
                    role=(item.get("title") or "").strip(),
                    location=location,
                    url=item.get("absolute_url") or "",
                    posted_at=parse_iso(item.get("first_published")) or parse_iso(item.get("updated_at")),
                    remote=True if "remote" in location.lower() else None,
                    jd_text=html_to_text(item.get("content")) or None,
                    **salary,
                ))
            except (KeyError, TypeError, AttributeError):
                continue  # skip one bad posting
        return jobs


def _pay(ranges) -> dict:
    """Greenhouse `pay_input_ranges` (present only when the board publishes pay)."""
    if not ranges:
        return {}
    r = ranges[0]
    try:
        low, high = r["min_cents"] / 100, r["max_cents"] / 100
        cur = r.get("currency_type") or ""
    except (KeyError, TypeError):
        return {}
    return {"salary_text": f"{cur} {low:,.0f} - {high:,.0f}".strip(), "salary_min": low,
            "salary_max": high, "currency": cur, "salary_period": "year"}
