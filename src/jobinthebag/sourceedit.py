"""Where jobs come from, for the Job sources card in Preferences: the settings in [sources], the Reed key, and the questions
the card asks before anything is saved (is this a company board, does the key work, how much does a search find).

The Reed key has a file of its own in the profile folder. It is never in profile.toml, a backup, a page or an error."""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import sqlite3
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from jobinthebag import db, fileedit, tomledit, workflow
from jobinthebag.config import DEFAULT_SOURCES, MAX_REED_SEARCHES, Profile, db_path, load_profile
from jobinthebag.errors import JobInTheBagError
from jobinthebag.sources import BOARDS, board_classes, reed_source
from jobinthebag.sources._ats import board_title
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.http import HttpGet
from jobinthebag.sources.reed import http_for, key_path, read_key

NAMES = ("email_on", "reed_on", "reed_searches", "reed_agencies", "boards")      # of profileedit.FIELDS
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_HOSTS = {"boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse", "jobs.lever.co": "lever", "jobs.ashbyhq.com": "ashby",
          "apply.workable.com": "workable", "jobs.smartrecruiters.com": "smartrecruiters", "careers.smartrecruiters.com": "smartrecruiters"}
_NO_KEY = "add your Reed key first"
_NO_SEARCH = "add at least one search for Reed, such as a job title"


# ---------------------------------------------------------------- company boards

def board(link: str) -> tuple[str, str]:
    """(source, board name) from the address of a company's job board, or of one job on it."""
    try:
        url = urlsplit(link if "://" in link else "https://" + link)
    except ValueError:
        url = urlsplit("")
    host, parts = (url.hostname or "").lower(), [p for p in url.path.split("/") if p]
    kind, token = _HOSTS.get(host, ""), parts[0] if parts else ""
    own = re.fullmatch(r"([a-z0-9-]+)\.(workable|recruitee)\.com", host)
    if own and not kind and own[1] not in ("www", "api", "app", "help", "jobs", "support"):
        token, kind = own[1], own[2]
    elif kind == "greenhouse" and token == "embed":
        token = parse_qs(url.query).get("for", [""])[0]
    elif kind == "workable" and token == "j":
        raise JobInTheBagError("this short Workable link does not say which company it is. Open the job, choose the company's other jobs, and copy that address")
    elif kind == "smartrecruiters" and parts[:2] == ["oneclick-ui", "company"]:
        token = parts[2] if len(parts) > 2 else ""
    if not kind or not _TOKEN.fullmatch(token):
        shown = link if len(link) <= 70 else link[:67] + "..."
        *most, last = BOARDS.values()
        raise JobInTheBagError(f"this link is not a {', '.join(most)} or {last} job board: {shown} Open one of the company's jobs and copy the address "
                               "of the page where you would apply")
    return kind, token


def parse_boards(value: Any) -> dict[str, list[str]]:
    """The boards the page sends: "lever:testco,workable:sampleworks"."""
    if not isinstance(value, str):
        raise JobInTheBagError("the app could not read the companies")
    out: dict[str, list[str]] = {}
    for item in filter(None, value.split(",")):
        kind, _, token = item.partition(":")
        if kind not in BOARDS or not _TOKEN.fullmatch(token):
            raise JobInTheBagError("the app could not read the companies")
        have = out.setdefault(kind, [])
        if token.casefold() not in (t.casefold() for t in have):
            have.append(token)
    if sum(map(len, out.values())) > fileedit.MAX_ITEMS:
        raise JobInTheBagError(f"Company job boards can hold at most {fileedit.MAX_ITEMS} entries")
    return out


def _join(boards: dict[str, list[str]]) -> str:
    return ",".join(f"{kind}:{token}" for kind in BOARDS for token in boards.get(kind, []))


# ---------------------------------------------------------------- the settings

def value(profile: Profile, name: str) -> Any:
    mail, reed = profile.sources.get("email_alerts") or {}, profile.sources.get("reed") or {}
    if name == "email_on":
        return bool(mail) and mail.get("enabled", True)
    if name == "reed_on":
        return bool(reed) and reed.get("enabled", True)
    if name == "reed_searches":
        return list(reed.get("searches", []))
    if name == "reed_agencies":
        return reed.get("agencies", True)
    return _join({kind: (profile.sources.get(kind) or {}).get("boards", []) for kind in BOARDS})


def clean(name: str, new: Any) -> Any:
    """What the page sent, checked for its kind."""
    if name == "boards":
        return _join(parse_boards(new))
    if name == "reed_searches":
        words = fileedit.words("Searches", new)
        if len(words) > MAX_REED_SEARCHES:
            raise JobInTheBagError(f"Reed can have at most {MAX_REED_SEARCHES} searches")
        return words
    if not isinstance(new, bool):
        raise JobInTheBagError("the app could not read the switches")
    return new


def write(home: Path, text: str, profile: Profile, data: dict[str, Any], changes: dict[str, Any]) -> str:
    """The profile's text with these settings changed. `data` is the file as it is now."""
    tables: dict[str, dict[str, Any]] = {}
    have = data.get("sources") or {}
    if "email_on" in changes or not have:      # without a [sources] table the mail is on, and the first table would turn it off
        mail = {} if "email_alerts" in have else copy.deepcopy(DEFAULT_SOURCES["email_alerts"])
        tables["email_alerts"] = {**mail, "enabled": changes.get("email_on", value(profile, "email_on"))}
    reed = {key: changes[name] for name, key in (("reed_on", "enabled"), ("reed_searches", "searches"), ("reed_agencies", "agencies")) if name in changes}
    if reed:
        tables["reed"] = reed if "reed" in have else {"enabled": False, **reed}
    if "boards" in changes:
        wanted = parse_boards(changes["boards"])
        for kind in BOARDS:
            now = (have.get(kind) or {}).get("boards", [])
            if wanted.get(kind, []) != now:
                tables[kind] = {"boards": wanted.get(kind, [])}
    for name, values in tables.items():
        text = tomledit.set_table(text, ("sources", name), values) if name in have else tomledit.add_table(text, ("sources", name), values, "")
    if changes.get("reed_on") or ("reed_searches" in changes and changes.get("reed_on", value(profile, "reed_on"))):
        if not read_key(home):
            raise JobInTheBagError(_NO_KEY)
        if not changes.get("reed_searches", value(profile, "reed_searches")):
            raise JobInTheBagError(_NO_SEARCH)
    return text


# ---------------------------------------------------------------- what the card shows

def info(home: Path, profile: Profile) -> dict[str, Any]:
    """Is there a key, what to call each company, and what the last run got: {"key", "names", "last"}."""
    boards = parse_boards_kept(profile)
    names = {f"{kind}:{token}": [board_title(token), BOARDS[kind]] for kind, tokens in boards.items() for token in tokens}
    return {"key": bool(read_key(home)), "names": names, "last": _last(home, boards)}


def parse_boards_kept(profile: Profile) -> dict[str, list[str]]:
    return {kind: list((profile.sources.get(kind) or {}).get("boards", [])) for kind in BOARDS}


def _last(home: Path, boards: dict[str, list[str]]) -> dict[str, Any]:
    """Only reads, and a missing or busy database is no reason to fail."""
    try:
        with contextlib.closing(sqlite3.connect(f"{db_path(home).resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            results = workflow.source_results(conn)
    except sqlite3.Error:
        return {}
    out = {}
    for card, name in (("mail", "email_alerts"), ("reed", "reed")):
        if r := results.get(name):
            out[card] = _line(r["at"], r["found"], r["new"], r["error"])
    mine = {k: results[k] for k in BOARDS if boards[k] and k in results}
    if mine:
        gone = [f"{board_title(t)} ({BOARDS[k]})" for k, r in mine.items() for t in r["failed"] if t in boards[k]]
        out["boards"] = _line(max(r["at"] for r in mine.values()), sum(r["found"] for r in mine.values()), sum(r["new"] for r in mine.values()), "",
                              f"Could not read {', '.join(gone)}" if gone else "")
    return out


def _line(at: str, found: int, new: int, error: str, more: str = "") -> dict[str, Any]:
    day = (db.parse_ts(at) or datetime.now(UTC)).astimezone()
    said = error if error and not found else f"{found:,} {'job' if found == 1 else 'jobs'}, {new:,} new"
    said += f". {error}" if error and found else ""
    said += f". {more}" if more else ""
    return {"text": f"{day.day} {day:%b}: {said.rstrip('.')}.", "bad": bool(error or more)}


# ---------------------------------------------------------------- questions that need the web

def ask(home: Path, question: Any, http_get: HttpGet | None = None) -> dict[str, Any]:
    """One of {"board": "<link>"}, {"key": "<Reed key, or empty to remove it>"} or {"try": {"searches": [...], "agencies": true}}.
    Only the key is saved."""
    asks = {"board": _ask_board, "key": _ask_key, "try": _ask_try}
    if not isinstance(question, dict) or len(question) != 1 or next(iter(question)) not in asks:
        raise JobInTheBagError("the app asked something this version does not know. Update JobInTheBag")
    (kind, value), = question.items()
    return asks[kind](Path(home), value, http_get)


def _ask_board(home: Path, link: Any, http_get: HttpGet | None) -> dict[str, Any]:
    if not isinstance(link, str) or len(link) > 1000:
        raise JobInTheBagError("paste a link to one of the company's jobs")
    kind, token = board(link.strip())
    src = board_classes()[kind]([], http_get)
    try:
        data = json.loads(src.http_get(src.url_template.format(board=token)))
        jobs = src.parse(token, data)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404, 410):
            raise JobInTheBagError(f"{BOARDS[kind]} has no job board named {token}") from e
        raise JobInTheBagError(f"{BOARDS[kind]} could not be reached now (error {e.code}). Try again later") from e
    except OSError as e:
        raise JobInTheBagError(f"{BOARDS[kind]} could not be reached now. Try again later") from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise JobInTheBagError(f"{BOARDS[kind]} has no job board named {token}") from e
    count = data.get("totalFound", len(jobs)) if isinstance(data, dict) else len(jobs)
    return {"id": f"{kind}:{token}", "name": jobs[0].company if jobs else board_title(token), "kind": BOARDS[kind], "jobs": count}


def _ask_key(home: Path, key: Any, http_get: HttpGet | None) -> dict[str, Any]:
    path = key_path(home)
    if key == "":
        path.unlink(missing_ok=True)
        return {"key": False, "checked": True}
    key = key.strip() if isinstance(key, str) else ""
    if not re.fullmatch(r"[!-9;-~]{1,200}", key):
        raise JobInTheBagError("that does not look like a Reed key. Copy it again from Reed's email")
    checked = True
    try:
        (http_get or http_for(key))("https://www.reed.co.uk/api/1.0/search?keywords=developer&resultsToTake=1")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise JobInTheBagError("Reed did not accept the key, so it was not saved. Copy it again from Reed's email") from None
        checked = False
    except (OSError, ValueError):
        checked = False
    fileedit._write(path, key.encode("utf-8"))      # made for this user alone, as mkstemp does
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return {"key": True, "checked": checked}


def _ask_try(home: Path, wanted: Any, http_get: HttpGet | None) -> dict[str, Any]:
    if not isinstance(wanted, dict):
        raise JobInTheBagError("the app could not read the searches")
    searches, agencies = clean("reed_searches", wanted.get("searches")), clean("reed_agencies", wanted.get("agencies"))
    if not read_key(home):
        raise JobInTheBagError(_NO_KEY)
    if not searches:
        raise JobInTheBagError(_NO_SEARCH)
    try:
        return {"found": reed_source({"searches": searches, "agencies": agencies}, home, load_profile(home).search, http_get).count()}
    except SourceError as e:
        raise JobInTheBagError(str(e)) from e
