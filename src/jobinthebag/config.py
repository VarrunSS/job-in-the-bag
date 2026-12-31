"""Profile loading and validation, and the paths inside the profile folder."""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from jobinthebag.errors import ProfileError
from jobinthebag.resume.look import COLORS, FONTS, KINDS, RANGES, SPACINGS, Own, own_problems

DEFAULT_TITLE_GUIDANCE = """\
Keep hands-on software engineering roles.
Drop roles that are mainly QA, support, sales, pure DevOps/SRE, data science research,
or management with no engineering. Keep anything uncertain.
"""

DEFAULT_SOURCES: dict[str, dict[str, Any]] = {
    "email_alerts": {
        "enabled": True,
        "mode": "agent",
        "senders": ["jobalerts-noreply@linkedin.com"],
    },
    "greenhouse": {"boards": []},
    "lever": {"boards": []},
    "ashby": {"boards": []},
    "workable": {"boards": []},
    "smartrecruiters": {"boards": []},
    "recruitee": {"boards": []},
    "reed": {"enabled": False, "searches": [], "agencies": True},
}
MAX_REED_SEARCHES = 10


@dataclass
class Candidate:
    name: str = "Sam Example"


@dataclass
class Search:
    locations: list[str] = field(default_factory=lambda: ["Remote"])
    remote_ok: bool = True
    remote_countries: list[str] = field(default_factory=list)   # empty means any country
    salary_floor: float = 0.0      # 0 means off
    currency: str = "USD"
    contracts_ok: bool = True
    max_age_hours: int = 96
    include_titles: list[str] = field(
        default_factory=lambda: ["senior", "lead", "staff", "principal", "founding"])
    stack_words: list[str] = field(default_factory=lambda: [
        "python", "typescript", "java", "go", "react", "cloud", "data", "ai"])
    exclude_titles: list[str] = field(
        default_factory=lambda: ["graduate", "intern", "internship", "apprentice"])
    judge_titles: list[str] = field(default_factory=lambda: [
        "qa", "test", "support", "data scientist", "devops", "sre", "sales", "manager"])
    exclude_languages: list[str] = field(default_factory=list)
    title_guidance: str = DEFAULT_TITLE_GUIDANCE
    blocked_companies: list[str] = field(default_factory=list)
    rank_salary_first: bool = False     # a stated pay at or above the floor ranks above title matches
    rank_day_rate_first: bool = False   # with rank_salary_first: a stated day rate counts as well


@dataclass
class Thresholds:
    shortlist: int = 55
    tailor: int = 70


@dataclass
class Limits:
    fetch_per_run: int = 15
    judge_per_action: int = 40
    score_per_action: int = 15
    tailor_per_run: int = 3


RECHECKS = ("always", "low_score", "never")
PAPERS = ("A4", "Letter")
RENDERERS = ("auto", "chromium", "typst", "html")


@dataclass
class Export:
    auto_export: bool = False      # render the PDF as soon as a job is ready
    auto_score: int = 75           # with auto_export: only jobs scoring this or more, and never below thresholds.tailor
    paper: str = "A4"              # "A4" or "Letter"
    renderer: str = "auto"         # "auto", "chromium", "typst" or "html"
    file_name: str = ""            # exported file name without extension; "" means <Name>_Resume


DOCX_CONVERTERS = ("auto", "libreoffice", "word", "none")
TEMPLATES = ("auto", "builtin")


@dataclass
class Render:
    template: str = "auto"         # "auto": a track's DOCX template when it has one; "builtin": always the built-in look
    docx_converter: str = "auto"   # "auto", "libreoffice", "word" or "none"
    color: str = "blue"            # how the built-in look looks, see resume/look.py
    font: str = "calibri"
    spacing: str = "normal"
    look: str = "choices"          # "choices": the three above; "file": the look of a Word file, in [look]
    own: Own = field(default_factory=Own, repr=False)      # [look]


@dataclass
class Review:
    recheck: str = "low_score"     # after a fix: "always" recheck, only on a "low_score" first critique, or "never"


JD_RESOLVERS = ("boards", "linkedin", "browser")
_JD_TABLES = {"linkedin": {"max_per_run": 30, "gap_seconds": 3}, "browser": {"max_per_run": 15, "gap_seconds": 20}}


@dataclass
class JD:
    """Where job descriptions come from, tried in `chain` order (see docs/decisions/0002-jd-chain.md)."""
    chain: list[str] = field(default_factory=lambda: ["boards"])   # the rest is opt-in
    linkedin: dict[str, Any] = field(default_factory=lambda: dict(_JD_TABLES["linkedin"]))
    browser: dict[str, Any] = field(default_factory=lambda: dict(_JD_TABLES["browser"]))


def _load_jd(data: Any, errors: list[str], warnings: list[str]) -> JD:
    jd = JD()
    if data is None:
        return jd
    if not isinstance(data, dict):
        errors.append("[jd] must be a table")
        return jd
    for key in data:
        if key not in ("chain",) + tuple(_JD_TABLES):
            warnings.append(f"unknown key jd.{key} ignored")
    if "chain" in data:
        chain = data["chain"]
        if not _is_str_list(chain):
            errors.append("jd.chain must be a list of names")
        else:
            unknown = [n for n in chain if n not in JD_RESOLVERS]
            if unknown:
                errors.append(f"jd.chain has unknown name {unknown[0]!r}; known: {', '.join(JD_RESOLVERS)}")
            elif len(set(chain)) != len(chain):
                errors.append("jd.chain lists a name twice")
            else:
                jd.chain = list(chain)
    for name, defaults in _JD_TABLES.items():
        table = data.get(name)
        if table is None:
            continue
        if not isinstance(table, dict):
            errors.append(f"[jd.{name}] must be a table")
            continue
        merged = dict(defaults)
        for key, value in table.items():
            if key not in defaults:
                warnings.append(f"unknown key jd.{name}.{key} ignored")
            elif key == "gap_seconds":
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0.5:
                    errors.append(f"jd.{name}.gap_seconds must be a number of at least 0.5")
                else:
                    merged[key] = value
            elif isinstance(value, bool) or not isinstance(value, int) or value < 1:
                errors.append(f"jd.{name}.{key} must be a whole number of at least 1")
            else:
                merged[key] = value
        setattr(jd, name, merged)
    return jd


@dataclass
class Costs:
    """Estimated US dollars per model action. They are estimates you tune, not a bill."""
    judge_titles: float = 0.01     # per judge_titles action
    score: float = 0.05            # per job scored
    tailor: float = 0.60           # per tailor action (one job)
    critique: float = 0.15         # per critique action
    fix: float = 0.30              # per fix action
    recheck: float = 0.15          # per recheck action
    max_per_run: float = 0.0       # stop starting model work above this estimate; 0 means no limit


@dataclass
class Run:
    stale_hours: int = 12          # an open run older than this is closed as stale and a fresh one starts


@dataclass
class Stats:
    min_sample: int = 15           # applications a score band needs before `stats` suggests a change


@dataclass
class Track:
    name: str = ""
    label: str = ""
    resume: str = ""


def _default_tracks() -> list[Track]:
    return [Track("main", "Software engineer", "tracks/main.txt")]


@dataclass
class Profile:
    candidate: Candidate = field(default_factory=Candidate)
    search: Search = field(default_factory=Search)
    thresholds: Thresholds = field(default_factory=Thresholds)
    limits: Limits = field(default_factory=Limits)
    run: Run = field(default_factory=Run)
    export: Export = field(default_factory=Export)
    render: Render = field(default_factory=Render)
    review: Review = field(default_factory=Review)
    jd: JD = field(default_factory=JD)
    costs: Costs = field(default_factory=Costs)
    stats: Stats = field(default_factory=Stats)
    tracks: list[Track] = field(default_factory=_default_tracks)
    sources: dict[str, dict[str, Any]] = field(
        default_factory=lambda: copy.deepcopy(DEFAULT_SOURCES))
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- paths

def get_home() -> Path:
    env = os.environ.get("JOBINTHEBAG_HOME", "").strip()
    return Path(env).expanduser() if env else Path.home() / ".jobinthebag"


def profile_path(home: Path) -> Path:
    return Path(home) / "profile.toml"


def db_path(home: Path) -> Path:
    return Path(home) / "jobinthebag.db"


def jd_dir(home: Path) -> Path:
    return Path(home) / "cache" / "jd"


def inbox_dir(home: Path) -> Path:
    return Path(home) / "inbox"


def work_dir(home: Path) -> Path:
    return Path(home) / "work"


def out_dir(home: Path) -> Path:
    return Path(home) / "out"


_RESERVED_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                   *(f"lpt{i}" for i in range(1, 10))}
_NAME_MAX = 80


def key_safe(key: str) -> str:
    """A job key as one safe file or folder name, used everywhere a key becomes a path.

    Only A-Z a-z 0-9 . _ - survive. ':' becomes '_' (so `li:123` is `li_123`). Any other character is
    replaced by '_', '..' is collapsed, and leading or trailing dots and dashes are removed. When anything
    beyond the ':' was changed, or the name was shortened or is a reserved Windows name, a short hash of the
    original key is appended, so two different odd keys never share a name.
    """
    raw = str(key)
    base = raw.replace(":", "_")
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    clean = re.sub(r"\.{2,}", ".", clean).strip(".-")
    changed = clean != base
    if len(clean) > _NAME_MAX:
        clean, changed = clean[:_NAME_MAX].rstrip(".-"), True
    if clean.split(".", 1)[0].lower() in _RESERVED_NAMES:
        changed = True
    if not clean:
        clean, changed = "job", True
    if changed:
        digest = hashlib.sha1(raw.encode("utf-8", "surrogatepass")).hexdigest()[:8]
        clean = f"{clean}-{digest}"
    return clean


def job_work_dir(home: Path, key: str) -> Path:
    return work_dir(home) / key_safe(key)


_PART_MAX = 40
_MONTH_DIR = re.compile(r"\d{4}-\d{2}")


def _name_part(text: str) -> str:
    """Company or role as part of a folder name: no path or Windows-reserved characters, one space, short."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    return clean[:_PART_MAX].rstrip(" .,;-")


def _role_part(role: str, company: str) -> str:
    """The role without the company name a board sometimes appends ("Engineer - Acme" for Acme)."""
    role, company = str(role or "").strip(), str(company or "").strip()
    if company and len(role) > len(company) and role.lower().endswith(company.lower()):
        role = role[:-len(company)].rstrip(" -|,@").removesuffix(" at").rstrip(" -|,@")
    return _name_part(role)


def _find_out_dir(out: Path, tag: str) -> Path | None:
    """The folder already made for this key in any month, if there is one."""
    end = f"({tag})"
    try:
        months = sorted(d for d in out.iterdir() if d.is_dir() and _MONTH_DIR.fullmatch(d.name))
    except OSError:
        return None
    for month in months:
        for d in sorted(month.iterdir()):
            if d.is_dir() and (d.name == tag or d.name.endswith(" " + end)):
                return d
    return None


def job_out_dir(home: Path, key: str, company: str | None = None, role: str | None = None,
                when: date | None = None) -> Path:
    """Where a job's resume files go: out/<YYYY-MM>/<Company> - <Role> (<key>)/.

    The month is the month the folder is first made, and a folder once made is reused in later months. Without
    company and role this only looks the folder up: the month folder if there is one, else the old flat
    out/<key>/. With them, an old flat folder is moved into the new layout.
    """
    out = out_dir(home)
    tag = key_safe(key)
    found = _find_out_dir(out, tag)
    if found is not None:
        return found
    flat = out / tag
    if company is None and role is None:
        return flat
    parts = [p for p in (_name_part(company or ""), _role_part(role or "", company or "")) if p]
    name = f"{' - '.join(parts)} ({tag})" if parts else tag
    target = out / (when or date.today()).strftime("%Y-%m") / name
    if flat.is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
        flat.rename(target)
    return target


def bullets_path(home: Path) -> Path:
    return Path(home) / "bullets.toml"


def facts_path(home: Path) -> Path:
    return Path(home) / "facts.toml"


def ensure_dirs(home: Path) -> None:
    for d in (Path(home), jd_dir(home), inbox_dir(home), work_dir(home), Path(home) / "tracks"):
        d.mkdir(parents=True, exist_ok=True)


def track_path(home: Path, track: Track) -> Path:
    p = Path(track.resume)
    return p if p.is_absolute() else Path(home) / p


def track_docx_path(home: Path, track: Track) -> Path:
    """Where a track's DOCX template lives: its JSON file's name with .docx (tracks/a.json: tracks/a.docx)."""
    return track_json_path(home, track).with_suffix(".docx")


def track_json_path(home: Path, track: Track) -> Path:
    """The JSON Resume file of a track: its `resume` path when that is .json, else the same name with .json."""
    p = track_path(home, track)
    return p if p.suffix.lower() == ".json" else p.with_suffix(".json")


# ---------------------------------------------------------------- validation

def _is_str_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _check(value: Any, default: Any, where: str, errors: list[str]) -> Any:
    """Return the value when it has the type of the default, else record an error."""
    if isinstance(default, bool):
        ok, want = isinstance(value, bool), "true or false"
    elif isinstance(default, int):
        ok, want = isinstance(value, int) and not isinstance(value, bool), "a whole number"
    elif isinstance(default, float):
        ok, want = isinstance(value, (int, float)) and not isinstance(value, bool), "a number"
    elif isinstance(default, str):
        ok, want = isinstance(value, str), "text"
    else:
        ok, want = _is_str_list(value), "a list of text values"
    if not ok:
        errors.append(f"{where} must be {want}, got {value!r}")
        return default
    return float(value) if isinstance(default, float) else value


def _load_section(cls: type, data: Any, name: str, errors: list[str], warnings: list[str]) -> Any:
    obj = cls()
    if data is None:
        return obj
    if not isinstance(data, dict):
        errors.append(f"[{name}] must be a table")
        return obj
    known = {f.name for f in dataclasses.fields(cls)}
    for key, value in data.items():
        if key not in known:
            warnings.append(f"unknown key {name}.{key} ignored")
            continue
        setattr(obj, key, _check(value, getattr(obj, key), f"{name}.{key}", errors))
    return obj


def _load_look(data: Any, errors: list[str], warnings: list[str]) -> Own:
    """[look]: the look of a Word file, as the app read it."""
    usual = {f.name: getattr(Own(), f.name) for f in dataclasses.fields(Own)}
    if data is None:
        return Own()
    if not isinstance(data, dict):
        errors.append("[look] must be a table")
        return Own()
    before, values = len(errors), {}
    for key, value in data.items():
        if key in usual:
            default = float(usual[key]) if key in RANGES else usual[key]
            values[key] = _check(value, default, f"look.{key}", errors)
        else:
            warnings.append(f"unknown key look.{key} ignored")
    if len(errors) == before:
        errors += [f"look.{x}" for x in own_problems(values)]
    return Own(**values) if len(errors) == before else Own()


EMAIL_MODES = ("agent", "imap", "dir")
IMAP_DEFAULTS = {"imap_host": "imap.gmail.com", "imap_folder": "INBOX"}
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?\Z")
_SENDER = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\Z")


def _check_reed_settings(reed: dict[str, Any], errors: list[str]) -> None:
    """Validate [sources.reed]. A key is never echoed."""
    where = "sources.reed"
    for key in ("key", "api_key"):
        if key in reed:
            errors.append(f"{where}.{key}: never store a key in profile.toml; add it in the app under Preferences, Job sources")
    for key in ("enabled", "agencies"):
        if key in reed and not isinstance(reed[key], bool):
            errors.append(f"{where}.{key} must be true or false")
    if "searches" in reed and not (_is_str_list(reed["searches"]) and len(reed["searches"]) <= MAX_REED_SEARCHES):
        errors.append(f"{where}.searches must be a list of at most {MAX_REED_SEARCHES} text values")


def _check_email_settings(em: dict[str, Any], errors: list[str]) -> None:
    """Validate [sources.email_alerts]. Values are never echoed for the password-related keys."""
    where = "sources.email_alerts"
    if "mode" in em and em["mode"] not in EMAIL_MODES:
        errors.append(f'{where}.mode must be "agent", "imap" or "dir"')
    senders_ok = "senders" not in em or _is_str_list(em["senders"])
    if not senders_ok:
        errors.append(f"{where}.senders must be a list of text values")
    for key in ("imap_password", "password"):
        if key in em:
            errors.append(f"{where}.{key}: never store a password in profile.toml; put it in an environment "
                          f"variable and name that variable in imap_password_env")
    for key in ("imap_host", "imap_user", "imap_password_env", "imap_folder"):
        if key in em and not isinstance(em[key], str):
            errors.append(f"{where}.{key} must be text")
    if em.get("mode") != "imap":
        return
    host = em.get("imap_host", IMAP_DEFAULTS["imap_host"])
    user = em.get("imap_user", "")
    env = em.get("imap_password_env", "")
    folder = em.get("imap_folder", IMAP_DEFAULTS["imap_folder"])
    if isinstance(host, str) and not _HOST.match(host):
        errors.append(f"{where}.imap_host must be a host name like imap.gmail.com")
    if isinstance(user, str) and (not user.strip() or re.search(r"[\x00-\x1f\"\\]", user)):
        errors.append(f"{where}.imap_user is required in imap mode (your mailbox address)")
    if isinstance(env, str) and not env.strip():
        errors.append(f"{where}.imap_password_env is required in imap mode: the NAME of the environment "
                      f"variable that holds your app password")
    elif isinstance(env, str) and not _ENV_NAME.match(env):
        errors.append(f"{where}.imap_password_env must be the NAME of an environment variable "
                      f"(letters, digits, underscore), not the password itself")
    if isinstance(folder, str) and (not folder.strip() or re.search(r"[\x00-\x1f]", folder)):
        errors.append(f"{where}.imap_folder must be a folder name like INBOX")
    if senders_ok:
        senders = em.get("senders", [])
        if not senders:
            errors.append(f"{where}.senders must list at least one address in imap mode")
        for sender in senders:
            if not _SENDER.match(sender.strip()):
                errors.append(f"{where}.senders entry {sender!r} must be a plain address like alerts@example.com")


def parse_profile(data: dict[str, Any]) -> Profile:
    """Build a Profile from parsed TOML. Raises ProfileError listing every problem found."""
    errors: list[str] = []
    warnings: list[str] = []
    top = {"candidate", "search", "thresholds", "limits", "run", "export", "render", "review", "costs", "stats",
           "tracks", "sources", "jd", "look"}
    for key in data:
        if key not in top:
            warnings.append(f"unknown section {key} ignored")
    p = Profile()
    p.candidate = _load_section(Candidate, data.get("candidate"), "candidate", errors, warnings)
    p.search = _load_section(Search, data.get("search"), "search", errors, warnings)
    p.thresholds = _load_section(Thresholds, data.get("thresholds"), "thresholds", errors, warnings)
    p.limits = _load_section(Limits, data.get("limits"), "limits", errors, warnings)
    p.run = _load_section(Run, data.get("run"), "run", errors, warnings)
    p.export = _load_section(Export, data.get("export"), "export", errors, warnings)
    p.render = _load_section(Render, data.get("render"), "render", errors, warnings)
    p.render.own = _load_look(data.get("look"), errors, warnings)
    p.review = _load_section(Review, data.get("review"), "review", errors, warnings)
    p.jd = _load_jd(data.get("jd"), errors, warnings)
    p.costs = _load_section(Costs, data.get("costs"), "costs", errors, warnings)
    p.stats = _load_section(Stats, data.get("stats"), "stats", errors, warnings)

    if "tracks" in data:
        raw = data["tracks"]
        if not isinstance(raw, list) or not all(isinstance(t, dict) for t in raw):
            errors.append("tracks must be a list of [[tracks]] tables")
        else:
            tracks = []
            for i, t in enumerate(raw, start=1):
                where = f"tracks[{i}]"
                for key in t:
                    if key not in ("name", "label", "resume"):
                        warnings.append(f"unknown key {where}.{key} ignored")
                tr = Track()
                for key in ("name", "label", "resume"):
                    if key in t:
                        setattr(tr, key, _check(t[key], "", f"{where}.{key}", errors))
                if not tr.name.strip():
                    errors.append(f"{where}.name is required")
                if not tr.resume.strip():
                    errors.append(f"{where}.resume is required")
                if not tr.label:
                    tr.label = tr.name
                tracks.append(tr)
            names = [t.name for t in tracks]
            if len(set(names)) != len(names):
                errors.append("track names must be unique")
            if not tracks:
                errors.append("at least one [[tracks]] entry is required")
            p.tracks = tracks

    if "sources" in data:
        raw = data["sources"]
        if not isinstance(raw, dict) or not all(isinstance(v, dict) for v in raw.values()):
            errors.append("sources must be a table of tables, like [sources.greenhouse]")
        else:
            p.sources = copy.deepcopy(raw)
            em = raw.get("email_alerts")
            if em is not None:
                if "enabled" in em and not isinstance(em["enabled"], bool):
                    errors.append("sources.email_alerts.enabled must be true or false")
                _check_email_settings(em, errors)
            if "reed" in raw:
                _check_reed_settings(raw["reed"], errors)

    s, th, lim = p.search, p.thresholds, p.limits
    if s.max_age_hours <= 0:
        errors.append("search.max_age_hours must be above 0")
    if p.run.stale_hours < 1:
        errors.append("run.stale_hours must be at least 1")
    if s.salary_floor < 0:
        errors.append("search.salary_floor must not be negative")
    for key in ("shortlist", "tailor"):
        if not 0 <= getattr(th, key) <= 100:
            errors.append(f"thresholds.{key} must be between 0 and 100")
    if p.review.recheck not in RECHECKS:
        errors.append(f"review.recheck must be one of {list(RECHECKS)}")
    if not 0 <= p.export.auto_score <= 100:
        errors.append("export.auto_score must be between 0 and 100")
    if p.export.paper not in PAPERS:
        errors.append(f"export.paper must be one of {list(PAPERS)}")
    if p.export.renderer not in RENDERERS:
        errors.append(f"export.renderer must be one of {list(RENDERERS)}")
    if p.render.docx_converter not in DOCX_CONVERTERS:
        errors.append(f"render.docx_converter must be one of {list(DOCX_CONVERTERS)}")
    for key, can in (("color", tuple(COLORS)), ("font", FONTS), ("spacing", SPACINGS), ("look", KINDS)):
        if getattr(p.render, key) not in can:
            errors.append(f"render.{key} must be one of {list(can)}")
    if p.render.template not in TEMPLATES:
        errors.append(f"render.template must be one of {list(TEMPLATES)}")
    for f in dataclasses.fields(Limits):
        if getattr(lim, f.name) < 1:
            errors.append(f"limits.{f.name} must be at least 1")

    for f in dataclasses.fields(Costs):
        if getattr(p.costs, f.name) < 0:
            errors.append(f"costs.{f.name} must not be negative")
    if p.stats.min_sample < 1:
        errors.append("stats.min_sample must be at least 1")

    if errors:
        raise ProfileError("invalid profile: " + "; ".join(errors))
    p.warnings = warnings
    return p


def load_profile(home: Path | None = None) -> Profile:
    home = Path(home) if home is not None else get_home()
    path = profile_path(home)
    if not path.is_file():
        raise ProfileError(f"no profile at {path}; run `jobinthebag init` first")
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(f"{path} is not valid TOML: {e}") from e
    return parse_profile(data)
