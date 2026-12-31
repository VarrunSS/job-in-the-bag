"""Recruitee public job board API."""
from __future__ import annotations

from jobinthebag.models import RawJob
from jobinthebag.sources._ats import AtsSource, board_title, parse_iso
from jobinthebag.sources.html_text import html_to_text


class RecruiteeSource(AtsSource):
    name = "recruitee"
    prefix = "rc"
    url_template = "https://{board}.recruitee.com/api/offers/"
    list_key = "offers"

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data["offers"]:
            try:
                text = "\n\n".join(t for t in (html_to_text(item.get(k)) for k in ("description", "requirements")) if t)
                jobs.append(RawJob(
                    key=f"rc:{board}:{item['id']}",
                    source=self.name,
                    company=item.get("company_name") or board_title(board),
                    role=(item.get("title") or "").strip(),
                    location=item.get("location") or "",
                    url=item.get("careers_url") or "",
                    posted_at=parse_iso((item.get("published_at") or "").replace(" UTC", "+00:00")),
                    remote=True if item.get("remote") else None,
                    jd_text=text or None,
                    **_salary(item.get("salary")),
                ))
            except (KeyError, TypeError, AttributeError):
                continue
        return jobs


def _salary(pay) -> dict:
    try:
        low, high = float(pay["min"] or pay["max"]), float(pay["max"] or pay["min"])
    except (KeyError, TypeError, ValueError):
        return {}
    period = str(pay.get("period") or "").lower()
    return {"salary_text": f"{low:,.0f} - {high:,.0f}", "salary_min": low, "salary_max": high, "currency": pay.get("currency") or "",
            "salary_period": period if period in ("year", "day", "hour") else ""}
