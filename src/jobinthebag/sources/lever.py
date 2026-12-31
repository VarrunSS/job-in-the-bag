"""Lever public postings API."""
from __future__ import annotations

from jobinthebag.models import RawJob
from jobinthebag.sources._ats import AtsSource, board_title, from_millis
from jobinthebag.sources.html_text import html_to_text


class LeverSource(AtsSource):
    name = "lever"
    prefix = "lv"
    url_template = "https://api.lever.co/v0/postings/{board}?mode=json"

    @classmethod
    def is_board(cls, data) -> bool:
        return isinstance(data, list)

    def parse(self, board: str, data) -> list[RawJob]:
        jobs = []
        for item in data:
            try:
                cats = item.get("categories") or {}
                location = cats.get("location") or ", ".join(cats.get("allLocations") or [])
                jobs.append(RawJob(
                    key=f"lv:{board}:{item['id']}",
                    source=self.name,
                    company=board_title(board),  # Lever does not return the company name
                    role=(item.get("text") or "").strip(),
                    location=location,
                    url=item.get("hostedUrl") or "",
                    posted_at=from_millis(item.get("createdAt")),
                    remote=True if (item.get("workplaceType") or "").lower() == "remote" else None,
                    jd_text=_description(item) or None,
                    **_salary(item.get("salaryRange")),
                ))
            except (KeyError, TypeError, AttributeError):
                continue
        return jobs


def _description(item: dict) -> str:
    parts = [item.get("description") or ""]
    for block in item.get("lists") or []:
        parts.append(f"<h3>{block.get('text', '')}</h3><ul>{block.get('content', '')}</ul>")
    parts.append(item.get("additional") or "")
    text = html_to_text("".join(parts))
    return text or (item.get("descriptionPlain") or "").strip()


def _salary(rng) -> dict:
    if not isinstance(rng, dict) or rng.get("min") is None:
        return {}
    low, high = float(rng["min"]), float(rng.get("max") or rng["min"])
    cur = rng.get("currency") or ""
    interval = (rng.get("interval") or "").lower()
    period = "year" if "year" in interval else "hour" if "hour" in interval else \
        "day" if "day" in interval else ""
    text = f"{cur} {low:,.0f} - {high:,.0f}".strip()
    if period:
        text += f" per {period}"
    return {"salary_text": text, "salary_min": low, "salary_max": high,
            "currency": cur, "salary_period": period}
