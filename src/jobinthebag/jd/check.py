"""Sanity check shared by every fetched JD: long enough, and not a login page."""
from __future__ import annotations

MIN_CHARS = 400
LOGIN_PAGE = "looks like a login page"
_LOGIN_MARKERS = ("sign in", "join now", "authwall")


def looks_like_jd(text: str) -> str:
    """Empty when the text looks like a job description, else a short reason."""
    body = (text or "").strip()
    head = body[:300].lower()
    if any(m in head for m in _LOGIN_MARKERS) and "about the job" not in body.lower():
        return LOGIN_PAGE
    if len(body) < MIN_CHARS:
        return f"too short ({len(body)} characters)"
    return ""
