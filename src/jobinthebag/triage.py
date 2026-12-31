"""Pure filter, ranking and duplicate-detection rules. No I/O."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from functools import lru_cache
from typing import Any

from jobinthebag.config import Profile
from jobinthebag.db import parse_ts, to_utc
from jobinthebag.models import DROPPED, JUDGE, QUEUED
from jobinthebag.sources.reed import NEAR
from jobinthebag.sources.salary import parse_salary

_LEGAL_SUFFIXES = {"ltd", "limited", "inc", "incorporated", "llc", "llp", "lp", "plc", "gmbh",
                   "corp", "corporation", "co"}
# Words that name a region, not a country: a remote job naming only these is kept.
_REGION_WORDS = {"emea", "europe", "worldwide", "global", "anywhere", "international"}


# ---------------------------------------------------------------- field access

def _field(job: Any, name: str, default: Any = None) -> Any:
    """Read a field from a dict, sqlite3.Row or RawJob."""
    try:
        v = job[name]
    except (KeyError, IndexError, TypeError):
        v = getattr(job, name, default)
    return default if v is None else v


def _flags(job: Any) -> list[str]:
    f = _field(job, "flags", [])
    if isinstance(f, str):
        try:
            f = json.loads(f or "[]")
        except ValueError:
            f = []
    return [str(x).lower() for x in f] if isinstance(f, list) else []


def _is_remote(job: Any) -> bool:
    remote = _field(job, "remote", None)
    if remote is None:
        remote = "remote" in _flags(job)
    return bool(remote) or "remote" in str(_field(job, "location", "")).lower()


def ref_time(job: Any) -> datetime | None:
    return parse_ts(_field(job, "posted_at", None)) or parse_ts(_field(job, "found_at", None))


# ---------------------------------------------------------------- normalization

def _ascii(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize_company(name: str) -> str:
    """Lowercase letters and digits only, without trailing legal words such as Ltd or Inc."""
    s = _ascii(name or "").lower().replace("&", " and ")
    tokens = re.findall(r"[a-z0-9]+", s)
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return "".join(tokens)


def normalize_title(title: str) -> str:
    s = _ascii(title or "").lower().replace("&", " and ")
    for a, b in (("c#", "csharp"), ("f#", "fsharp"), ("c++", "cpp"), (".net", "dotnet")):
        s = s.replace(a, b)
    s = re.sub(r"\b(sr|snr)\b\.?", "senior", s)
    return re.sub(r"[^a-z0-9]", "", s)


def same_job(company1: str, title1: str, company2: str, title2: str) -> bool:
    c1, c2 = normalize_company(company1), normalize_company(company2)
    t1, t2 = normalize_title(title1), normalize_title(title2)
    return bool(c1 and t1 and c1 == c2 and t1 == t2)


def _place_words(location: str) -> str:
    s = re.sub(r"\([^)]*\)", " ", _ascii(location or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", s))


def same_place(loc1: str, loc2: str) -> bool:
    """Two locations name the same place: equal, or the same first part ("London, England" and "London"),
    ignoring case, accents and a bracketed note like "(Hybrid)". An empty location matches anything."""
    a, b = _place_words(loc1), _place_words(loc2)
    if not a or not b or a == b:
        return True
    return _place_words((loc1 or "").split(",")[0]) == _place_words((loc2 or "").split(",")[0])


# ---------------------------------------------------------------- term matching

@lru_cache(maxsize=512)
def _term_re(term: str) -> re.Pattern[str] | None:
    parts = [p for p in re.split(r"[\s-]+", term.strip().lower()) if p]
    if not parts:
        return None
    body = r"[- ]?".join(re.escape(p) for p in parts)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])", re.I)


def has_term(text: str, term: str) -> bool:
    pat = _term_re(term)
    return bool(pat and pat.search(text or ""))


def first_term(text: str, terms: list[str]) -> str:
    return next((t for t in terms if has_term(text, t)), "")


# ---------------------------------------------------------------- rules

def _stated_pay(job: Any, profile: Profile) -> tuple[str, float | None, str]:
    """(period, top figure, currency) of a job's stated pay. Period is "" when none is stated."""
    lo, hi = _field(job, "salary_min", None), _field(job, "salary_max", None)
    cur, period = _field(job, "currency", ""), _field(job, "salary_period", "")
    if lo is None and hi is None:
        lo, hi, parsed_cur, period = parse_salary(_field(job, "salary_text", ""))
        cur = cur or parsed_cur
    elif not period and max(v for v in (lo, hi) if v is not None) >= 10000:
        period = "year"
    if lo is None and hi is None:
        return "", None, cur
    return period, (hi if hi is not None else lo), cur


def _salary_drop(job: Any, profile: Profile) -> str:
    s = profile.search
    period, top, cur = _stated_pay(job, profile)
    if period != "year" or top is None or not s.salary_floor:
        return ""  # day and hour rates are never compared; a missing salary passes
    if cur and s.currency and cur.upper() != s.currency.upper():
        return ""
    if top < s.salary_floor:
        return f"salary below floor ({top:,.0f})"
    return ""


def _location_drop(job: Any, profile: Profile) -> str:
    s = profile.search
    loc = str(_field(job, "location", "")).strip()
    if not s.locations or not loc or NEAR in _flags(job):
        return ""
    if first_term(loc, s.locations):
        return ""
    if _is_remote(job):
        if s.remote_ok:
            rest = re.sub(r"\bremote(ly)?\b|\bhybrid\b|\bwork from home\b|\bwfh\b", " ", loc, flags=re.I)
            words = {w for w in re.findall(r"[a-z]+", rest.lower())}
            if not s.remote_countries or not words or words <= _REGION_WORDS \
                    or first_term(rest, s.remote_countries):
                return ""
            return f"location outside search area ({loc})"
        return "remote roles not wanted"
    return f"location outside search area ({loc})"


# Only what clearly states the terms: "(contract)", "- contract", "6 month contract", or before a job title. "Contract
# Lifecycle Engineer" or "Contractor Portal Engineer" may be the work itself, so scoring decides those.
_TERM = r"(?:contract(?:or)?|ftc|freelance|fixed[ -]term(?: contract)?)"
_TECH = r"(?:(?:c\+\+|c#|\.net)|(?:java|python|react|angular|node|php|ruby|golang|scala|kotlin|devops|full[ -]?stack|front[ -]?end|back[ -]?end|web|cloud)\b)"
_JOB = rf"(?:(?:senior|lead|principal|staff|junior|mid)\b|{_TECH}|(?:software )?(?:engineer|developer|architect|tester|analyst)\b)"
_CONTRACT = re.compile(rf"\bday[ -]rate\b|\b(?:inside|outside) (?:of )?ir35\b|\bir35 *(?:$|[)\]])|\d ?(?:pd|p/d)\b"
                       rf"|\b\d+[ +-]*(?:month|week|mth)s?[ -]+{_TERM}\b"
                       rf"|[(\[] *(?:(?:remote|hybrid|initial|onsite|on-site)[ ,/-]+)?{_TERM}(?: (?:role|position|basis|only))? *(?:[)\],/]| - )"
                       rf"|(?:[|/,:]| - ) *{_TERM}(?: (?:role|position|basis))? *(?:$|[|)\]]| - |inside\b|outside\b)|^{_TERM} *(?:[|:]| - )"
                       rf"|(?<!smart )(?<!smart-)(?<!data )\b{_TERM} *(?:$|{_JOB})", re.I)
_PERMANENT = re.compile(r"(?<!not )(?<!non-)(?<!non )\bperm(?:anent)?\b|\bno contract", re.I)
_DAY_PAY = re.compile(r"\d ?(?:pd|p/d)\b", re.I)


def _is_contract(job: Any, profile: Profile) -> bool:
    """The title says so, or the pay is stated by the day. A permanent job can pay by the hour."""
    title = str(_field(job, "role", "")).strip()
    return bool(_CONTRACT.search(title) and not _PERMANENT.search(title)) or bool(
        _DAY_PAY.search(str(_field(job, "salary_text", "")))) or _stated_pay(job, profile)[0] == "day"


def apply_rules(job: Any, profile: Profile) -> tuple[str, str]:
    """Return (status, reason): `dropped`, `judge` or `queued`."""
    s = profile.search
    title = str(_field(job, "role", ""))
    company = normalize_company(str(_field(job, "company", "")))
    if company and any(normalize_company(b) == company for b in s.blocked_companies):
        return DROPPED, "blocked company"
    if "applied" in _flags(job):
        return DROPPED, "already applied"
    why = _location_drop(job, profile)
    if why:
        return DROPPED, why
    why = _salary_drop(job, profile)
    if why:
        return DROPPED, why
    if not s.contracts_ok and _is_contract(job, profile):
        return DROPPED, "contract roles not wanted"
    word = first_term(title, s.exclude_titles)
    if word:
        return DROPPED, f"excluded title word ({word})"
    lang = first_term(title, s.exclude_languages)
    judge_word = first_term(title, s.judge_titles)
    if lang:
        if first_term(title, s.stack_words):
            return JUDGE, f"title names {lang} and a wanted stack"
        return DROPPED, f"excluded language ({lang})"
    if judge_word:
        return JUDGE, f"title has {judge_word}"
    return QUEUED, ""


# The reasons `apply_rules` gives a drop. A job dropped for one of these says nothing about a later,
# similar posting, so it is never a duplicate twin.
RULE_REASONS = ("blocked company", "already applied", "location outside search area",
                "remote roles not wanted", "salary below floor", "contract roles not wanted",
                "excluded title word", "excluded language")


def is_rule_drop(status: str, reason: str) -> bool:
    return status == DROPPED and reason_category(reason or "") in RULE_REASONS


def reason_category(reason: str) -> str:
    """Group reasons for the report: text before any '(' or ':'."""
    return re.split(r"\s*[(:]", reason, maxsplit=1)[0].strip() or "other"


# ---------------------------------------------------------------- ranking and age

def is_star(job: Any, profile: Profile) -> bool:
    """The title has a level word and a stack word."""
    title = str(_field(job, "role", ""))
    s = profile.search
    return bool(first_term(title, s.include_titles) and first_term(title, s.stack_words))


def has_ranked_pay(job: Any, profile: Profile) -> bool:
    """A stated annual salary at or above the floor (any stated annual salary when there is no floor), or a
    stated day rate when `rank_day_rate_first` is on. Needs `rank_salary_first`. A salary in another currency
    than the profile's never counts."""
    s = profile.search
    if not s.rank_salary_first:
        return False
    period, top, cur = _stated_pay(job, profile)
    if top is None or (cur and s.currency and cur.upper() != s.currency.upper()):
        return False
    if period == "year":
        return top >= s.salary_floor
    return period == "day" and s.rank_day_rate_first


def rank(jobs: list[Any], profile: Profile) -> list[Any]:
    """With `rank_salary_first`, jobs that state good pay come first. Then star titles, then jobs the judge
    marked strong, then newest posting first."""
    def key(job: Any) -> tuple[Any, ...]:
        ts = ref_time(job)
        return (not has_ranked_pay(job, profile), not is_star(job, profile), "strong" not in _flags(job),
                -(ts.timestamp() if ts else 0.0), str(_field(job, "key", "")))
    return sorted(jobs, key=key)


def is_aged_out(job: Any, profile: Profile, now: datetime) -> bool:
    ref = ref_time(job)
    if ref is None:
        return False
    return (to_utc(now) - ref).total_seconds() / 3600 >= profile.search.max_age_hours
