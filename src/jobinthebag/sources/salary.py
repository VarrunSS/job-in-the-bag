"""Parse a salary string such as "£80K/yr - £95K/yr", "£600/day" or "80-95k".

Returns (min, max, currency, period). Period is "year", "day", "hour" or "". Monthly pay is
converted to a yearly figure. A bare figure with no period and under 10,000 is ambiguous, so no
amount is returned for it.
"""
from __future__ import annotations

import re

_SYMBOLS = {"£": "GBP", "$": "USD", "€": "EUR"}
_CODES = ("GBP", "USD", "EUR")
_AMOUNT = re.compile(r"([£$€])\s?(\d[\d,]*(?:\.\d+)?)\s?([kKmM])?")
_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*([kKmM])?(?![A-Za-z0-9])")
_PREFIX = re.compile(r"(?:[£$€]|\b(?:GBP|USD|EUR))\s*$", re.I)
_RANGE_JOIN = re.compile(r"^\s*(?:-|to)\s*(?:[£$€]|GBP|USD|EUR)?\s*$", re.I)
_DAY = re.compile(r"\bday\b|/\s?d\b|\bp\.?d\b|\bdaily\b|\bper diem\b", re.I)
_HOUR = re.compile(r"\bhour|/\s?hr\b|\bph\b|\bp\.?h\b|\bhourly\b", re.I)
_MONTH = re.compile(r"\bmonth|/\s?mo\b|\bpcm\b", re.I)
_YEAR = re.compile(r"\byear|\bannum|\bannual|/\s?yr\b|\bpa\b|\bp\.a\b|\bpy\b", re.I)


def has_amount(text: str) -> bool:
    return bool(_AMOUNT.search(text))


def parse_salary(text: str) -> tuple[float | None, float | None, str, str]:
    """Return (min, max, currency, period). Unknown parts are None or ""."""
    text = (text or "").replace("\u2013", "-").replace("\u2014", "-")
    currency = ""
    for sym, code in _SYMBOLS.items():
        if sym in text:
            currency = code
            break
    else:
        m = re.search(r"\b(GBP|USD|EUR)\b", text, re.I)
        currency = m.group(1).upper() if m else ""

    has_prefix = any(_PREFIX.search(text[:m.start()]) for m in _NUMBER.finditer(text))
    kept: list[tuple[float, bool]] = []  # (value, had k/m unit)
    last_end = -1
    for m in _NUMBER.finditer(text):
        prefixed = bool(_PREFIX.search(text[:m.start()]))
        joined = last_end >= 0 and bool(_RANGE_JOIN.match(text[last_end:m.start()]))
        if not (prefixed or joined or (not has_prefix and not kept)):
            continue
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        if unit == "k":
            v *= 1000
        elif unit == "m":
            v *= 1_000_000
        kept.append((v, bool(unit)))
        last_end = m.end()
    if not kept:
        return None, None, currency, ""
    if any(u for _, u in kept):  # "80-95k": the unit applies to the whole range
        kept = [(v * 1000 if (not u and v < 1000) else v, u) for v, u in kept]
    values = [v for v, _ in kept]

    if _DAY.search(text):
        period = "day"
    elif _HOUR.search(text):
        period = "hour"
    elif _MONTH.search(text):
        period = "year"
        values = [v * 12 for v in values]
    elif _YEAR.search(text):
        period = "year"
    elif max(values) >= 10000:
        period = "year"
    else:
        return None, None, currency, ""
    return min(values), max(values), currency, period
