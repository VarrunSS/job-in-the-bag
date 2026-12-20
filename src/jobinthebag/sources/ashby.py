"""Ashby public job board API."""
from __future__ import annotations

from jobinthebag.models import RawJob
from jobinthebag.sources._ats import AtsSource, board_title, parse_iso
from jobinthebag.sources.html_text import html_to_text


class AshbySource(AtsSource):
    name = "ashby"
    prefix = "ab"
    url_template = "https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data["jobs"]:
            try:
                if item.get("isListed") is False:
                    continue
                remote = item.get("isRemote")
                if remote is None and (item.get("workplaceType") or "").lower() == "remote":
                    remote = True
                jobs.append(RawJob(
                    key=f"ab:{board}:{item['id']}",
                    source=self.name,
                    company=board_title(board),  # Ashby does not return the company name
                    role=(item.get("title") or "").strip(),
                    location=item.get("location") or "",
                    url=item.get("jobUrl") or "",
                    posted_at=parse_iso(item.get("publishedAt")),
                    remote=True if remote else None,
                    jd_text=(html_to_text(item.get("descriptionHtml"))
                             or (item.get("descriptionPlain") or "").strip() or None),
                    **_salary(item.get("compensation")),
                ))
            except (KeyError, TypeError, AttributeError):
                continue
        return jobs


def _salary(comp) -> dict:
    if not isinstance(comp, dict):
        return {}
    text = comp.get("scrapeableCompensationSalarySummary") or comp.get("compensationTierSummary") or ""
    for c in comp.get("summaryComponents") or []:
        if c.get("compensationType") == "Salary" and c.get("minValue") is not None:
            interval = (c.get("interval") or "").upper()
            period = "year" if "YEAR" in interval else "hour" if "HOUR" in interval else \
                "day" if "DAY" in interval else ""
            low, high = float(c["minValue"]), float(c.get("maxValue") or c["minValue"])
            return {"salary_text": text or f"{low:,.0f} - {high:,.0f}", "salary_min": low,
                    "salary_max": high, "currency": c.get("currencyCode") or "", "salary_period": period}
    return {"salary_text": text} if text else {}
