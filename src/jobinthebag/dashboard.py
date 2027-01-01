"""`jobinthebag dashboard`: one static, read-only HTML page of every job and its next step.

`collect` reads the database into a plain dict, `render` turns that dict into one self-contained HTML
string (no network, no external files) and `write` saves it. Job text is untrusted and is never
treated as markup or script."""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import shlex
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jobinthebag import db, gaps, stats, wordfile
from jobinthebag.config import (
    Profile,
    bullets_path,
    db_path,
    ensure_dirs,
    facts_path,
    job_out_dir,
    job_work_dir,
    load_profile,
    out_dir,
)
from jobinthebag.errors import JobInTheBagError
from jobinthebag.models import DROPPED, EXPORTED, NEEDS_JD, NEEDS_REVIEW, PASTED, READY, USER_STATUSES

# Plain-language status names shown on the page. Statuses the user never sees named (queued, fetched,
# judge) read as "Waiting": the next run goes on with them.
STATUS_LABELS: dict[str, str] = {
    "ready": "Ready to send", "exported": "Ready to send",
    "needs_review": "Needs your review", "needs_jd": "Needs a description",
    "shortlisted": "Shortlisted", "tailoring": "Being tailored", "tailored": "Being tailored",
    "applied": "Applied", "replied": "Replied", "interview": "Interview", "offer": "Offer",
    "rejected": "Rejected", "no-reply": "No reply", "withdrawn": "Withdrawn",
    "skipped": "Skipped", "closed": "Closed",
    "new": "Waiting", "queued": "Waiting", "fetched": "Waiting", "judge": "Waiting",
    "dropped": "Filtered out",
}
NEXT_STEP_ORDER = ("ready", "review", "jd")
# How a job can be marked before its resume is ready: only that the user applied anyway.
_EARLY_MARKS = {"short": ("applied",), "review": ("applied",), "jd": ("applied",)}
_SAFE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._@+=-]*")   # never a leading dash: it would read as an option
_WEB_URL = re.compile(r"https?://[^\s/\"'<>`]+[^\s\"'<>`]*", re.I)
DOT = "\u00b7"


def _day(text: str | None) -> str:
    try:
        d = datetime.fromisoformat((text or "")[:10])
    except ValueError:
        return ""
    return f"{d.day} {d:%b}"


def _group(status: str, applied: bool) -> str:
    if applied or status in USER_STATUSES:
        return "applied"
    if status in (READY, EXPORTED):
        return "ready"
    return {NEEDS_REVIEW: "review", NEEDS_JD: "jd", DROPPED: "dropped",
            "shortlisted": "short", "tailoring": "short", "tailored": "short"}.get(status, "other")


_CURRENCY = {"GBP": "\u00a3", "USD": "$", "EUR": "\u20ac"}
_PERIOD = {"year": "a year", "day": "a day", "hour": "an hour"}
STALE_DAYS = 30
FOLLOW_UP_DAYS = 14


def _salary(r: sqlite3.Row) -> str:
    text = (r["salary_text"] or "").strip()
    if text:
        return text
    lo, hi = r["salary_min"], r["salary_max"]
    if lo is None and hi is None:
        return ""
    cur = (r["currency"] or "").upper()
    sym = _CURRENCY.get(cur, f"{cur} " if cur else "")
    amounts = [f"{sym}{v:,.0f}" for v in dict.fromkeys(v for v in (lo, hi) if v is not None)]
    period = _PERIOD.get(r["salary_period"] or "", "")
    return " to ".join(amounts) + (f" {period}" if period else "")


def _age_days(text: str | None, now: datetime) -> int | None:
    when = db.parse_ts(text or "")
    if when is None:
        return None
    return max(0, (now.date() - when.date()).days)


def _details(r: sqlite3.Row, group: str, now: datetime) -> tuple[str, bool]:
    """Location, salary and, for jobs not yet applied to, how old the posting is."""
    parts = [p for p in ((r["location"] or "").strip(), _salary(r)) if p]
    stale = False
    age = _age_days(r["posted_at"], now) if group not in ("applied", "dropped") else None
    if age is not None:
        parts.append("Posted today" if age == 0 else f"Posted {_plural(age, 'day', 'days')} ago")
        stale = age > STALE_DAYS
    return f" {DOT} ".join(parts), stale


def _pdf(home: Path, key: str, kind: str = "pdf") -> str:
    """The job's PDF (or its Word file) relative to out/, or ""."""
    try:
        folder = job_out_dir(home, key)
        found = sorted(p.name for p in folder.glob("*." + kind) if p.is_file() and not p.name.startswith("~$"))
        rel = folder.relative_to(out_dir(home)).as_posix()
    except (OSError, ValueError):
        return ""
    return f"{rel}/{found[0]}" if found else ""


def _folder(home: Path, key: str) -> str:
    """The job's resume folder relative to out/, ending in a slash, or "" when it has none yet."""
    try:
        folder = job_out_dir(home, key)
        return folder.relative_to(out_dir(home)).as_posix() + "/" if folder.is_dir() else ""
    except (OSError, ValueError):
        return ""


def _commands(key: str, group: str, status: str, pdf: str, reason: str = "",
              has_plan: bool = True) -> list[dict[str, str]]:
    if not _SAFE_KEY.fullmatch(key):   # never put an odd key in a command the user will paste
        return []
    if group == "dropped":
        return [] if reason.startswith("duplicate of") else [{"label": "Restore", "command": f"jobinthebag restore {key}"}]
    if group == "ready":
        out = [] if pdf else [{"label": "Export", "command": f"jobinthebag export {key}"}]
        return out + [{"label": "Mark applied", "command": f"jobinthebag mark {key} applied"}]
    if group == "review":   # with no plan (tailoring was skipped or failed) there is nothing to check yet
        return ([{"label": "See issues", "command": f"jobinthebag check {key}"}] if has_plan else
                [{"label": "Tailor it", "command": f"jobinthebag tailor {key}"}])
    if group == "jd":
        return [{"label": "Paste description", "command": f"jobinthebag add --key {key} --jd-file FILE"}]
    if status == "fetched" and reason == PASTED:
        return [{"label": "Change description", "command": f"jobinthebag add --key {key} --jd-file FILE"}]
    if status == "shortlisted":
        return [{"label": "Tailor it", "command": f"jobinthebag tailor {key}"}]
    return []


def command_prefix() -> str:
    """What to type in a terminal to run JobInTheBag here: `jobinthebag` when it is installed, else this
    copy's script (or module) run by the same Python."""
    if shutil.which("jobinthebag"):
        return "jobinthebag"
    quoted = (lambda p: f'"{p}"') if sys.platform == "win32" else shlex.quote
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if sys.platform == "win32" and shutil.which("py"):
        python = f"py -{version}"
    elif sys.platform != "win32" and shutil.which(f"python{version}"):
        python = f"python{version}"
    else:
        python = Path(sys.executable).as_posix()
        python = quoted(python) if " " in python else python
    script = Path(__file__).resolve().parents[2] / "scripts" / "jobinthebag.py"
    return f"{python} {quoted(script.as_posix())}" if script.is_file() else f"{python} -m jobinthebag"


def _full_command(command: str, prefix: str) -> str:
    """A `jobinthebag ...` command as it has to be typed on this computer."""
    return prefix + command.removeprefix("jobinthebag")


def collect(conn: sqlite3.Connection, home: Path, profile: Profile, now: datetime) -> dict[str, Any]:
    from jobinthebag.workflow import _issues_for  # imported here: workflow refreshes the page after a run
    home = Path(home)
    st = stats.compute_from(conn, profile)
    applied_at, waiting = {}, set()
    for r in conn.execute("SELECT key, applied_at, outcome FROM applications WHERE applied_at IS NOT NULL"):
        applied_at[r["key"]] = r["applied_at"]
        if r["outcome"] == "applied":
            waiting.add(r["key"])
    from_email: set[str] = set()
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'outcome' ORDER BY id"):
        try:
            data = json.loads(ev["data"])
        except ValueError:
            continue
        if data.get("source") == "sync-receipt" and data.get("status") == "applied":
            from_email.add(ev["key"])
    run = db.last_finished_run(conn)
    found, worked = db.run_jobs(conn, run)

    jobs: list[dict[str, Any]] = []
    for r in conn.execute("SELECT * FROM jobs"):
        key, status = r["key"], r["status"]
        flags = db.job_flags(r)
        removed = db.REMOVED_FLAG in flags
        when = applied_at.get(key)
        group = _group(status, bool(when))
        pdf = _pdf(home, key) if group in ("ready", "applied") and not removed else ""
        wd = job_work_dir(home, key)
        tailored = (group in ("ready", "applied", "review") and not removed and _SAFE_KEY.fullmatch(key)
                    and (wd / "plan.json").is_file() and (wd / "resume.json").is_file())
        changed = bool(pdf) and group == "ready" and wordfile.changed_since_export(wd, job_out_dir(home, key) / Path(pdf).name)
        issues = len(_issues_for(home, r)) if group == "review" else 0
        if group == "dropped":
            note = r["reason"] or ""
        elif issues:
            note = f"{_plural(issues, 'open issue', 'open issues')}, found {_day(r['found_at'])}"
        elif when:
            note = f"Applied {_day(when)}, " + ("from email" if key in from_email else "marked by you")
        else:
            note = f"Found {_day(r['found_at'])}" + (", description added, scored in the next run" if status == "fetched" and r["reason"] == PASTED else "")
        url = (r["url"] or "").strip()
        details, stale = _details(r, group, now)
        quiet = _age_days(when, now) if key in waiting else None
        followup = quiet is not None and quiet > FOLLOW_UP_DAYS and not removed
        has_plan = group != "review" or (wd / "plan.json").is_file()
        commands = _commands(key, group, status, "" if changed else pdf, r["reason"] or "", has_plan)
        if removed:   # struck out on the page; Undo is its only action
            note += ", removed by you"
            commands = [{"label": "Undo", "command": f"jobinthebag unremove {key}"}] if _SAFE_KEY.fullmatch(key) else []
        if followup:
            note += f". No reply after {quiet} days"
            if _SAFE_KEY.fullmatch(key):
                commands.append({"label": "Mark no reply", "command": f"jobinthebag mark {key} no-reply"})
        jobs.append({"key": key, "company": r["company"], "role": r["role"], "score": r["score"],
                     "status": status, "label": STATUS_LABELS.get(status, status), "group": group,
                     "note": note, "url": url if _WEB_URL.fullmatch(url) else "", "pdf": pdf, "changed": changed,
                     "word": bool(tailored), "docx": _pdf(home, key, "docx") if tailored else "",
                     "folder": "" if group == "dropped" or not _SAFE_KEY.fullmatch(key) else _folder(home, key),
                     "commands": commands, "followup": followup, "applied_at": when or "",
                     "from_email": key in from_email, "found_at": r["found_at"] or "",
                     "details": details, "stale": stale, "removed": removed,
                     "run": group != "dropped" and key in found | worked,
                     "new": group != "dropped" and key in found and not removed,
                     "opened": db.OPENED_FLAG in flags})
    rank = {g: i for i, g in enumerate(NEXT_STEP_ORDER)}
    jobs.sort(key=lambda j: (j["removed"], rank.get(j["group"], len(rank)),
                             1 if j["score"] is None else 0, -(j["score"] or 0), j["key"]))

    live = [j for j in jobs if not j["removed"]]
    return {"updated": db.iso(now), "ran_at": run["finished_at"] if run else None,
            "counts": {"ready": sum(j["group"] == "ready" for j in live),
                       "applied": len(set(applied_at) & {j["key"] for j in live}),
                       "replies": st["totals"]["responded"], "interviews": st["totals"]["interviews"]},
            "filters": {f: sum(_in_filter(j, f) for j in live) for f, _ in _FILTERS},
            "command_prefix": command_prefix(), "jobs": jobs, "gaps": gaps.prompt(conn),
            "thresholds": {"shortlist": profile.thresholds.shortlist, "tailor": profile.thresholds.tailor}}


# ---------------------------------------------------------------- the page

CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"

_LIGHT = ("--bg:#f4f5fb;--card:#fff;--text:#14162b;--muted:#585d76;--line:#e3e5f0;--accent:#4f46e5;"
          "--accent-bg:#eef0ff;--btn:#4f46e5;--ok:#116932;--ok-bg:#e3f5ea;--warn:#a15c07;--warn-bg:#fdf1dc;--bad:#b42318;"
          "--bad-bg:#fdeceb;--mute-bg:#eef0f5;--hover:#fafaff;"
          "--on-badge:#fff;--shadow:0 1px 2px rgba(20,22,43,.04),0 6px 20px rgba(20,22,43,.06);color-scheme:light")
_DARK = ("--bg:#0e1020;--card:#181a2f;--text:#eceefb;--muted:#a3a7c2;--line:#2a2d4a;--accent:#9b95ff;"
         "--accent-bg:#26285a;--btn:#5b52ee;--ok:#4ade80;--ok-bg:#12301f;--warn:#fbbf24;--warn-bg:#3a2c0c;--bad:#f87171;"
         "--bad-bg:#3b1515;--mute-bg:#23263f;--hover:#1d2038;"
         "--on-badge:#0e1020;--shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.35);color-scheme:dark")

_CSS = """
:root{@LIGHT@}
:root[data-theme=dark]{@DARK@}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){@DARK@}}
*{box-sizing:border-box}
html{scrollbar-gutter:stable}   /* every tab starts at the same place, with or without a scrollbar */
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
-webkit-font-smoothing:antialiased}
main{max-width:1120px;margin:0 auto;padding:36px 20px 56px}
header{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap}
h1{font-size:30px;line-height:1.2;font-weight:700;letter-spacing:-.015em;margin:0 0 4px;text-wrap:balance}
h2{font-size:16px;font-weight:650;margin:0 0 12px}
.muted{color:var(--muted)}
.small{font-size:13.5px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px}
.card{padding:20px 22px;margin:0 0 18px}
.todo{display:flex;align-items:center;gap:14px;padding:12px 0;border-top:1px solid var(--line)}
.todo:first-of-type{border-top:0;padding-top:4px}
.todo .ico{flex:none;width:36px;height:36px;border-radius:12px;background:var(--accent-bg);color:var(--accent);
display:flex;align-items:center;justify-content:center}
.todo .txt{flex:1;min-width:0}
.todo .what{font-weight:650}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:26px 0 12px}
.bar select,.bar input[type=search]{font:inherit;font-size:14px;padding:7px 12px;border:1px solid var(--line);
border-radius:10px;background:var(--card);color:var(--text)}
.bar select{border-radius:999px;font-weight:550;padding:6px 14px}
.bar input[type=search]{width:190px;border-radius:999px}
.bar label{display:flex;align-items:center;gap:6px}
button,.btn{font:inherit;font-size:13.5px;font-weight:550;color:var(--text);background:var(--card);
border:1px solid var(--line);border-radius:10px;padding:6px 14px;cursor:pointer;text-decoration:none;
display:inline-flex;align-items:center;gap:6px}
button svg,.btn svg{flex:none}
button:hover,.btn:hover{border-color:var(--accent);color:var(--accent)}
button:focus-visible,.btn:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button.primary{background:var(--btn);border-color:transparent;color:#fff}
button.primary:hover{color:#fff;filter:brightness(1.1)}
button[aria-pressed=true]{background:var(--accent);border-color:transparent;color:#fff}
:root[data-theme=dark] button[aria-pressed=true]{color:#0e1020}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]) button[aria-pressed=true]{color:#0e1020}}
.chip{border-radius:999px;padding:5px 12px}
.find{display:flex;gap:8px;margin-left:auto}
.chip .n{opacity:.75;font-weight:500}
.chip[hidden],#bulk[hidden]{display:none}
.prompt{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;margin:22px 0 0;padding:14px 18px;background:var(--accent-bg);
border-radius:14px}
.prompt .txt{flex:1 1 260px}
.prompt strong{font-weight:650}
.prompt .later{background:none;border-color:transparent;color:var(--accent)}
.prompt .later:hover{border-color:var(--accent)}
#bulk{margin:0 0 12px}
#rows{list-style:none;margin:0;padding:0;overflow:clip;background:var(--card);border:1px solid var(--line);border-radius:14px}
#rows:not(:has(>.job:not([hidden]))){display:none}
.job{display:grid;grid-template-columns:38px minmax(0,1fr) 208px 262px;gap:4px 16px;padding:16px 18px;align-items:start;
border-top:1px solid var(--line);overflow-wrap:anywhere}
.job[hidden]{display:none}
.job:first-child{border-top-color:transparent}
.job:hover{background:var(--hover)}
.fit{display:flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:50%;font-weight:700;
font-variant-numeric:tabular-nums;background:var(--mute-bg);color:var(--muted)}
.fit.ok{background:var(--ok);color:var(--on-badge)}
.fit.warn{background:var(--warn);color:var(--on-badge)}
.company{font-weight:500}
.where .muted{margin-top:3px;padding-left:12px}   /* in line with the words in the label above */
.job .acts{justify-content:flex-end}
.job.removed>:not(.acts){opacity:.55}
.job.removed .what,.job.removed .tag{text-decoration:line-through}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.pick{position:relative;display:inline-block;max-width:100%}
.pick::after{content:"";position:absolute;right:12px;top:50%;width:6px;height:6px;margin-top:-5px;border:solid;border-width:0 1.6px 1.6px 0;
transform:rotate(45deg);pointer-events:none}
.pick.ok::after{color:var(--ok)}.pick.warn::after{color:var(--warn)}.pick.accent::after{color:var(--accent)}.pick.bad::after{color:var(--bad)}
.pick::after{color:var(--muted)}
.tag.markas{appearance:none;font:inherit;font-size:13px;line-height:inherit;border:1px solid transparent;padding-right:28px;max-width:100%;
cursor:pointer;field-sizing:content}
.markas:hover{border-color:currentColor}
.markas option{background:var(--card);color:var(--text)}
#size{font:inherit;font-size:13.5px;padding:5px 10px;border:1px solid var(--line);border-radius:999px;
background:var(--card);color:var(--text)}
.stale{color:var(--warn)}
.tag{display:inline-block;white-space:nowrap;border-radius:999px;padding:3px 11px;font-size:13px;font-weight:550;background:var(--mute-bg);color:var(--muted)}
.tag.ok{background:var(--ok-bg);color:var(--ok)}
.tag.warn{background:var(--warn-bg);color:var(--warn)}
.tag.accent{background:var(--accent-bg);color:var(--accent)}
.tag.bad{background:var(--bad-bg);color:var(--bad)}
.acts{display:flex;flex-wrap:nowrap;gap:6px;align-items:center;white-space:nowrap}
.role{display:block;font-size:15.5px;font-weight:650;line-height:1.35;color:var(--text);margin:0 0 2px}
button.role{font-family:inherit;background:none;border:0;padding:0;border-radius:0;text-align:left;cursor:pointer}
.named{display:flex;align-items:baseline;gap:4px 8px;flex-wrap:wrap}
.named .tag{padding:1px 8px;font-size:12px}
a.role,button.role{text-decoration:underline dotted;text-decoration-thickness:1px;text-underline-offset:4px}
a.role:hover,button.role:hover{color:var(--accent);text-decoration-style:solid}
.more{position:relative}
.more summary{list-style:none;cursor:pointer;width:34px;height:32px;display:flex;align-items:center;justify-content:center;
border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--text)}
.more summary::-webkit-details-marker{display:none}
.more summary:hover,.more[open] summary{border-color:var(--accent);color:var(--accent)}
.more summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.more .menu{position:absolute;right:0;top:calc(100% + 4px);z-index:20;min-width:190px;padding:6px;display:flex;
flex-direction:column;gap:2px;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow)}
.menu .item{width:100%;justify-content:flex-start;border:0;background:none;border-radius:8px;padding:7px 10px}
.menu .item:hover{background:var(--accent-bg)}
.menu .danger,.menu .danger:hover{color:var(--bad)}
.menu hr{border:0;border-top:1px solid var(--line);margin:4px 2px}
#theme{white-space:nowrap}
#copied{min-height:1.4em;margin:12px 0 0;color:var(--muted);font-size:13.5px}
#cmdbox{width:100%;margin-top:6px;padding:6px 8px;font:13px ui-monospace,Consolas,monospace}
.needs-js{display:none}
.js .needs-js{display:revert}
.js button.needs-js{display:inline-flex}
.js .bar.needs-js{display:flex}
#pager{align-items:center;justify-content:center;gap:14px;margin:16px 0 0}
.js #pager.needs-js{display:flex}
.js #pager[hidden]{display:none}
:root button:disabled:disabled{background:var(--mute-bg);border-color:var(--line);color:var(--muted);cursor:default;filter:none}   /* over every kind of button */
@media (max-width:900px){
.job{grid-template-columns:38px minmax(0,1fr)}
.job .where,.job .acts{grid-column:2;margin-top:6px}
.job .acts{justify-content:flex-start;flex-wrap:wrap}
.job .where{display:flex;gap:4px 10px;align-items:center;flex-wrap:wrap}
.where .muted{margin:0;padding:0}
.job .acts:has(>.more:only-child){grid-area:1/2;justify-self:end;margin:0}   /* only the menu: beside the title, not on a line of its own */
.job:has(>.acts>.more:only-child) .what{grid-area:1/2;padding-right:44px}
}
@media (max-width:600px){
main{padding:22px 14px 48px}
h1{font-size:25px}
.job{padding:14px 12px;column-gap:10px}
.find{flex:1 1 100%}
.find input[type=search]{flex:1;width:0}
#pager{flex-wrap:wrap}
}
@media (prefers-reduced-motion:no-preference){
button,.btn{transition:background-color .12s,border-color .12s,color .12s}
.more[open] .menu{animation:open .12s ease-out}
@keyframes open{from{opacity:0;transform:translateY(-4px)}}
}
code{font:13px ui-monospace,Consolas,monospace;background:var(--mute-bg);padding:1px 6px;border-radius:6px}
""".replace("@LIGHT@", _LIGHT).replace("@DARK@", _DARK)

_SCRIPT = """
(function(){
var root=document.documentElement;root.classList.add('js');
var rows=Array.prototype.slice.call(document.querySelectorAll('li.job'));
var chips=Array.prototype.slice.call(document.querySelectorAll('[data-filter-chip]'));
var search=document.getElementById('q'),empty=document.getElementById('empty');
var copied=document.getElementById('copied'),box=document.getElementById('cmdbox');
var back='',current='all',SIZES=[10,25,50],PAGE=10,page=0,sortBy='next';
try{var ps=parseInt(localStorage.getItem('jobinthebag-page-size'),10);if(SIZES.indexOf(ps)>=0)PAGE=ps;}catch(e){}
var body=document.getElementById('rows'),sortSel=document.getElementById('sort'),sizeSel=document.getElementById('size');
function num(r,a){return parseFloat(r.getAttribute(a));}
var ORDER={
  next:function(a,b){return num(a,'data-i')-num(b,'data-i');},
  fit:function(a,b){return num(b,'data-score')-num(a,'data-score')||num(a,'data-i')-num(b,'data-i');},
  new:function(a,b){var x=a.getAttribute('data-found'),y=b.getAttribute('data-found');
    return x<y?1:x>y?-1:num(a,'data-i')-num(b,'data-i');},
  company:function(a,b){return a.getAttribute('data-company').localeCompare(b.getAttribute('data-company'))||
    num(a,'data-i')-num(b,'data-i');}
};
var pager=document.getElementById('pager'),info=document.getElementById('pageinfo');
var prev=document.getElementById('prev'),next=document.getElementById('next');
function inFilter(g,f,fu,run){return f==='followup'?!!fu:f==='run'?!!run:f==='all'?g!=='dropped':g===f;}
function apply(){
  rows.sort(function(a,b){   /* removed jobs always last */
    return (a.getAttribute('data-removed')==='1')-(b.getAttribute('data-removed')==='1')||(ORDER[sortBy]||ORDER.next)(a,b);
  });
  rows.forEach(function(r){body.appendChild(r);});
  sizeSel.value=String(PAGE);
  sortSel.value=sortBy;
  var q=(search.value||'').trim().toLowerCase();
  var list=rows.filter(function(r){
    return inFilter(r.getAttribute('data-group'),current,r.getAttribute('data-followup')==='1',r.getAttribute('data-thisrun')==='1')&&(!q||r.getAttribute('data-search').indexOf(q)>=0);
  });
  var pages=Math.max(1,Math.ceil(list.length/PAGE));
  if(page>=pages)page=pages-1;
  if(page<0)page=0;
  rows.forEach(function(r){r.hidden=true;});
  list.slice(page*PAGE,(page+1)*PAGE).forEach(function(r){r.hidden=false;});
  empty.hidden=list.length>0;
  pager.hidden=list.length<=SIZES[0];
  var gone=list.filter(function(r){return r.getAttribute('data-removed')==='1';}).length;
  info.textContent='Page '+(page+1)+' of '+pages+' ('+(list.length-gone)+' jobs'+(gone?', '+gone+' removed':'')+')';
  prev.disabled=page===0;next.disabled=page>=pages-1;
  writeHash(q);
  showChips();
}
function showChips(){
  var bulk=document.getElementById('bulk');
  chips.forEach(function(c){   /* a filter with no jobs is only in the way, unless it is the one in use */
    var f=c.getAttribute('data-filter-chip');
    c.setAttribute('aria-pressed',f===current?'true':'false');
    c.hidden=f!=='all'&&f!==current&&c.querySelector('.n').textContent==='0';
  });
  if(bulk)bulk.hidden=current!=='followup';
}
var FILTERS=chips.map(function(c){return c.getAttribute('data-filter-chip');});
function readHash(){
  var h={};
  (location.hash||'#'+(root.getAttribute('data-hash')||'')).replace(/^#/,'').split('&').forEach(function(kv){
    var i=kv.indexOf('=');if(i>0){try{h[kv.slice(0,i)]=decodeURIComponent(kv.slice(i+1));}catch(e){}}
  });
  if(FILTERS.indexOf(h.f)>=0)current=h.f;
  if(ORDER.hasOwnProperty(h.s))sortBy=h.s;
  if(current==='run'&&ORDER.hasOwnProperty(h.b))back=h.b;
  if(/^[0-9]{1,4}$/.test(h.p||''))page=parseInt(h.p,10)-1;
  if(SIZES.indexOf(parseInt(h.n,10))>=0)PAGE=parseInt(h.n,10);
  if(h.q)search.value=h.q.slice(0,100);
}
function writeHash(q){
  var parts=[];
  if(current!=='all')parts.push('f='+current);
  if(sortBy!=='next')parts.push('s='+sortBy);
  if(back)parts.push('b='+back);
  if(q)parts.push('q='+encodeURIComponent(q));
  if(PAGE!==SIZES[0])parts.push('n='+PAGE);
  if(page>0)parts.push('p='+(page+1));
  root.setAttribute('data-hash',parts.join('&'));
  try{history.replaceState(null,'',parts.length?'#'+parts.join('&'):location.pathname+location.search);}catch(e){}
}
function goPage(d){page+=d;apply();
  var calm=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
  document.getElementById('jobs').scrollIntoView({behavior:calm?'auto':'smooth'});}
prev.addEventListener('click',function(){goPage(-1);});
next.addEventListener('click',function(){goPage(1);});
/* After a change the app sends the page again. Each job is updated where it is: it keeps its place, and stays in the list
   it was in, until the user picks a filter, sorts or searches. */
var ARRANGE=['data-group','data-followup','data-thisrun','data-removed','data-i','data-score','data-search'];
function settle(){
  rows.forEach(function(r){if(r.next)ARRANGE.forEach(function(a){r.setAttribute(a,r.next.getAttribute(a));});r.next=null;});
  page=0;apply();
}
function between(d,fn){   /* what is above the list: the first-time checklist and the gap prompt */
  var n=d.querySelector('header').nextSibling,end=d.getElementById('jobs'),after;
  for(;n&&n!==end;n=after){after=n.nextSibling;fn(n);}
}
document.addEventListener('newpage',function(e){
  var d=e.detail,fresh={},at=document.activeElement,held=at&&at.closest&&at.closest('.job');
  Array.prototype.forEach.call(d.querySelectorAll('li.job'),function(r){fresh[r.getAttribute('data-key')]=r;});
  rows.forEach(function(r){
    var n=fresh[r.getAttribute('data-key')];if(!n)return;
    r.className=n.className;r.next=n;
    ['data-folder','title'].forEach(function(a){if(n.hasAttribute(a))r.setAttribute(a,n.getAttribute(a));else r.removeAttribute(a);});
    var typed=r.querySelector('.paste');if(typed)typed.remove();   /* a description that is not saved yet stays */
    if(r.innerHTML!==n.innerHTML)r.innerHTML=n.innerHTML;
    if(typed&&n.querySelector('[data-paste]'))r.appendChild(typed);
  });
  document.querySelector('header>div').innerHTML=d.querySelector('header>div').innerHTML;
  between(document,function(n){n.remove();});
  between(d,function(n){document.getElementById('jobs').before(document.importNode(n,true));});
  var more=Object.keys(fresh).filter(function(k){return !rows.some(function(r){return r.getAttribute('data-key')===k;});});   /* found by a run */
  more.forEach(function(k){rows.push(document.importNode(fresh[k],true));});
  chips.forEach(function(c,i){c.querySelector('.n').textContent=d.querySelectorAll('[data-filter-chip] .n')[i].textContent;});
  var was=document.getElementById('bulk'),now=d.getElementById('bulk');
  if(was)was.remove();
  if(now)body.before(document.importNode(now,true));
  if(more.length)apply();else showChips();
  if(held&&!held.contains(document.activeElement)){var to=held.querySelector('.acts button,.acts summary');if(to)to.focus({preventScroll:true});}
});
function pick(f){   /* This run opens with the next step first; the user's own sort comes back with another filter */
  if(f==='run'&&current!=='run'){back=sortBy;sortBy='next';}
  else if(f!=='run'&&back){sortBy=back;back='';}
  current=f;settle();
}
chips.forEach(function(c){c.addEventListener('click',function(){pick(c.getAttribute('data-filter-chip'));});});
search.addEventListener('input',settle);
sortSel.addEventListener('change',function(){sortBy=sortSel.value;back='';settle();});
sizeSel.addEventListener('change',function(){PAGE=parseInt(sizeSel.value,10)||SIZES[0];page=0;
  try{localStorage.setItem('jobinthebag-page-size',String(PAGE));}catch(e){}
  apply();});
function done(cmd,ok){
  copied.textContent=ok?('Copied: '+cmd+(cmd.charAt(0)==='/'?'. Paste it in Claude.':'. Paste it in a terminal.')):('Press Ctrl+C to copy: '+cmd);
}
Array.prototype.forEach.call(document.querySelectorAll('[data-cmd]'),function(b){
  b.addEventListener('click',function(){
    var cmd=b.getAttribute('data-cmd');
    if(navigator.clipboard&&navigator.clipboard.writeText){
      navigator.clipboard.writeText(cmd).then(function(){done(cmd,true);},function(){fallback(cmd);});
    }else{fallback(cmd);}
  });
});
function fallback(cmd){
  box.hidden=false;box.value=cmd;box.focus();box.select();
  var ok=false;try{ok=document.execCommand('copy');}catch(e){}
  done(cmd,ok);
}
var THEMES=['auto','light','dark'],themeBtn=document.getElementById('theme');
function showTheme(t){
  if(t==='auto')root.removeAttribute('data-theme');else root.setAttribute('data-theme',t);
  themeBtn.textContent='Theme: '+t.charAt(0).toUpperCase()+t.slice(1);
}
var theme=root.getAttribute('data-theme')||'auto';
try{var saved=localStorage.getItem('jobinthebag-theme');if(THEMES.indexOf(saved)>=0)theme=saved;}catch(e){}
showTheme(theme);
themeBtn.addEventListener('click',function(){
  theme=THEMES[(THEMES.indexOf(theme)+1)%THEMES.length];showTheme(theme);
  try{localStorage.setItem('jobinthebag-theme',theme);}catch(e){}
});
function closeMenus(keep){Array.prototype.forEach.call(document.querySelectorAll('details.more[open]'),
  function(d){if(d!==keep)d.open=false;});}
function place(d){   /* fixed, so nothing can clip it; above the button when there is no room below */
  var m=d.querySelector('.menu'),r=d.querySelector('summary').getBoundingClientRect();
  m.style.position='fixed';m.style.right='auto';
  m.style.left=Math.max(8,r.right-m.offsetWidth)+'px';
  var top=r.bottom+4;if(top+m.offsetHeight>window.innerHeight-8)top=Math.max(8,r.top-4-m.offsetHeight);
  m.style.top=top+'px';
}
document.addEventListener('toggle',function(e){var d=e.target;
  if(d.classList&&d.classList.contains('more')&&d.open){closeMenus(d);place(d);}},true);
document.addEventListener('click',function(e){   /* capture: the app's own click handler stops the event */
  Array.prototype.forEach.call(document.querySelectorAll('details.more[open]'),function(d){
    if(!d.contains(e.target)||(e.target.closest&&e.target.closest('.menu .item')))d.open=false;});
},true);
document.addEventListener('keydown',function(e){if(e.key==='Escape')closeMenus(null);});
window.addEventListener('scroll',function(){closeMenus(null);},true);
document.addEventListener('dblclick',function(e){   /* double-click a row to open its folder */
  var t=e.target,row=t.closest&&t.closest('li.job[data-folder]');
  if(!row||t.closest('button,a,select,summary,.menu,.paste'))return;
  var f=row.querySelector('.menu .folder');if(!f)return;
  if(window.getSelection)window.getSelection().removeAllRanges();
  f.click();
});
readHash();
apply();
})();
"""

# In the desktop app (render(app=True)) the page acts on nothing itself: every button asks the parent
# window, which checks the request and runs the engine. See docs/design/desktop-app.md.
_APP_SCRIPT = """
(function(){
var root=document.documentElement;
function send(m){m.jitb=1;try{parent.postMessage(m,'*');}catch(e){}}
function company(el){var j=el.closest('.job'),c=j&&j.querySelector('.company');return c?c.textContent:'';}
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('[data-apply],[data-run],[data-open],[data-url],[data-cmd],[data-tab],[data-read]');
  if(!b)return;
  e.preventDefault();e.stopPropagation();
  if(b.hasAttribute('data-apply')){var o;try{o=JSON.parse(b.getAttribute('data-apply'));}catch(x){return;}
    send({type:'apply',key:o.key,url:o.url,path:o.path});return;}
  if(b.hasAttribute('data-run')){var a;try{a=JSON.parse(b.getAttribute('data-run'));}catch(x){return;}
    send({type:'run',args:a,label:company(b)});}
  else if(b.hasAttribute('data-read'))send({type:'word',key:b.getAttribute('data-read'),label:company(b)});
  else if(b.hasAttribute('data-open'))send({type:'open',path:b.getAttribute('data-open')});
  else if(b.hasAttribute('data-url'))send({type:'url',url:b.getAttribute('data-url')});
  else if(b.hasAttribute('data-tab'))send({type:'tab',view:b.getAttribute('data-tab')});
  else send({type:'copy',text:b.getAttribute('data-cmd')});
},true);
document.addEventListener('change',function(e){
  var s=e.target;if(!s.classList||!s.classList.contains('markas')||!s.value)return;
  send({type:'run',args:['mark',s.getAttribute('data-key'),s.value],label:company(s)});s.value='';
});
new MutationObserver(function(){
  send({type:'state',theme:root.getAttribute('data-theme')||'auto',hash:root.getAttribute('data-hash')||''});
}).observe(root,{attributes:true,attributeFilter:['data-theme','data-hash']});
window.addEventListener('message',function(e){
  if(e.source!==parent||!e.data||e.data.jitb!==1||e.data.type!=='page')return;
  held='';
  if(e.data.soft&&inUse())held=String(e.data.html);else show(e.data.html);
});
/* A page that comes by itself, after a run, waits until no menu is open. */
var held='';
function show(html){document.dispatchEvent(new CustomEvent('newpage',{detail:new DOMParser().parseFromString(String(html),'text/html')}));}
function inUse(){var a=document.activeElement;return !!document.querySelector('details.more[open]')||!!(a&&a.classList&&(a.classList.contains('markas')||a.closest('.paste')));}
function free(){setTimeout(function(){if(held&&!inUse()){var h=held;held='';show(h);}},0);}
document.addEventListener('toggle',free,true);document.addEventListener('focusout',free);
var y=parseInt(root.getAttribute('data-scroll')||'0',10);if(y>0)window.scrollTo(0,y);   /* back where the user was */
var t;window.addEventListener('scroll',function(){clearTimeout(t);
  t=setTimeout(function(){send({type:'scroll',y:Math.round(window.scrollY)});},150);});
})();
"""

# The box under a job for its description. The text stays in the page until the engine has saved it: a new page that
# comes meanwhile leaves the box where it is.
_PASTE_BOX = """<template id="pastebox"><form class="paste"><label><span>Job description</span>
<textarea rows="8" maxlength="60000" placeholder="Open the posting, copy the whole description and paste it here"></textarea></label>
<p class="why" role="alert"></p><div class="acts"><button type="button" data-box="url">Open posting</button>
<button type="button" data-box="close">Cancel</button><button type="submit" class="primary">Save description</button></div></form></template>
"""
_PASTE_CSS = """.paste{grid-column:2/-1;margin-top:10px}
.paste label span{display:block;font-weight:600;margin-bottom:6px}
.paste textarea{display:block;width:100%;box-sizing:border-box;min-height:140px;resize:vertical;padding:10px 12px;font:inherit;color:inherit;
background:var(--bg);border:1px solid var(--line);border-radius:10px}
.paste .why{margin:8px 0 0;color:var(--bad);font-weight:600}
.paste .why:empty{display:none}
.job .paste .acts{margin-top:10px;justify-content:flex-end}
.paste [data-box=url]{margin-right:auto}
.job:has(>.paste) [data-paste]{display:none}   /* one main button at a time */
"""
_PASTE_SCRIPT = """
(function(){
var unsaved=false;
function send(m){m.jitb=1;try{parent.postMessage(m,'*');}catch(e){}}
function all(s){return Array.prototype.slice.call(document.querySelectorAll(s));}
function tellUnsaved(){
  var now=all('.paste textarea').some(function(t){return t.value.trim()!=='';});
  if(now!==unsaved){unsaved=now;send({type:'dirty',value:now});}
}
function find(key){return all('li.job').filter(function(r){return r.getAttribute('data-key')===key;})[0];}
function wait(f,on){var b=f.querySelector('[type=submit]');b.disabled=on;b.textContent=on?'Saving...':'Save description';}
function shut(f){var b=f.parentNode.querySelector('[data-paste]');f.remove();tellUnsaved();if(b)b.focus({preventScroll:true});}
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('[data-paste],[data-box]');if(!b)return;
  var row=b.closest('li.job'),f=row.querySelector('.paste');
  if(b.getAttribute('data-box')==='close'){shut(f);return;}
  if(b.getAttribute('data-box')==='url'){send({type:'url',url:row.querySelector('.role').getAttribute('data-url')});return;}
  if(f){if(f.querySelector('textarea').value.trim())f.querySelector('textarea').focus();else shut(f);return;}
  row.appendChild(document.importNode(document.getElementById('pastebox').content,true));
  f=row.querySelector('.paste');
  f.querySelector('[data-box=url]').hidden=!row.querySelector('.role').hasAttribute('data-url');
  f.querySelector('textarea').focus();
});
document.addEventListener('input',function(e){
  var f=e.target.closest&&e.target.closest('.paste');if(f){f.querySelector('.why').textContent='';tellUnsaved();}
});
document.addEventListener('submit',function(e){
  var f=e.target,row=f.closest('li.job');e.preventDefault();
  var text=f.querySelector('textarea').value;
  if(!text.trim()){f.querySelector('.why').textContent='Paste the job description first.';f.querySelector('textarea').focus();return;}
  wait(f,true);f.querySelector('.why').textContent='';
  send({type:'describe',key:row.getAttribute('data-key'),text:text,label:row.querySelector('.company').textContent});
});
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||m.type!=='described')return;
  var row=find(String(m.key)),f=row&&row.querySelector('.paste');if(!f)return;
  if(m.error){wait(f,false);f.querySelector('.why').textContent=String(m.error);}else shut(f);
});
document.addEventListener('newpage',tellUnsaved);
})();
"""

# Engine commands the app may run from a button. Everything else (tailor, the gap interview)
# needs Claude, so it stays a copy button.
RUNNABLE = ("mark", "mark-stale", "remove", "unremove", "restore", "export", "check")


def _run_args(command: str) -> list[str] | None:
    words = command.split()
    if len(words) >= 2 and words[0] == "jobinthebag" and words[1] in RUNNABLE:
        return words[1:]
    return None

def _svg(path: str) -> str:
    return ('<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')


_DOTS = '<circle cx="3" cy="8" r=".9"/><circle cx="8" cy="8" r=".9"/><circle cx="13" cy="8" r=".9"/>'
_ACT_ICONS = {
    "Open posting": _svg('<path d="M9 2h5v5M14 2L7 9M12 9.5V13a1 1 0 01-1 1H3a1 1 0 01-1-1V5a1 1 0 011-1h3.5"/>'),
    "Open PDF": _svg('<path d="M9 1.5H4a1 1 0 00-1 1v11a1 1 0 001 1h8a1 1 0 001-1V5.5zM9 1.5v4h4"/>'),
    "Open resume": _svg('<path d="M9 1.5H4a1 1 0 00-1 1v11a1 1 0 001 1h8a1 1 0 001-1V5.5zM9 1.5v4h4M5.5 8.5h5M5.5 11h5"/>'),
    "Open folder": _svg('<path d="M1.5 4a1 1 0 011-1h3.5l1.5 2h6a1 1 0 011 1v6.5a1 1 0 01-1 1h-11a1 1 0 01-1-1z"/>'),
    "Tailor it": _svg('<path d="M11 2l3 3-8.5 8.5H2.5v-3z"/>'),
    "Export": _svg('<path d="M8 2v8M4.5 6.5L8 10l3.5-3.5M2.5 13.5h11"/>'),
    "Mark applied": _svg('<path d="M3 8.5l3.2 3L13 4.5"/>'),
    "See issues": _svg('<path d="M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8z"/><circle cx="8" cy="8" r="2"/>'),
    "Paste description": _svg('<path d="M5 3h6v3H5zM4 5v8a2 2 0 002 2h4a2 2 0 002-2V5"/>'),
    "Change description": _svg('<path d="M11 2l3 3-8.5 8.5H2.5v-3z"/>'),
    "Mark no reply": _svg('<circle cx="8" cy="8" r="6.5"/><path d="M8 4.5V8l2.5 1.5"/>'),
    "Remove": _svg('<path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5a1 1 0 001 .9h4.6a1 1 0 001-.9L12 4"/>'),
    "Undo": _svg('<path d="M2.5 3v3.5H6M2.8 6.5A5.5 5.5 0 113 10"/>'),
    "Restore": _svg('<path d="M2.5 3v3.5H6M2.8 6.5A5.5 5.5 0 113 10"/>'),
}


_FILTERS = (("run", "This run"), ("all", "All"), ("ready", "Send"), ("review", "Review"), ("jd", "Paste description"), ("followup", "Follow up"),
            ("applied", "Applied"), ("dropped", "Filtered out"))
_SORTS = (("next", "Next step first"), ("fit", "Fit, high to low"), ("new", "Newest first"),
          ("company", "Company A to Z"))
_TAG = {"ready": "ok", "exported": "ok", "offer": "ok", "interview": "ok", "replied": "ok",
        "needs_review": "warn", "needs_jd": "warn", "rejected": "bad"}


def _in_filter(j: dict[str, Any], f: str) -> bool:
    """As `inFilter` in the page's script."""
    return j[f] if f in ("followup", "run") else j["group"] != "dropped" if f == "all" else j["group"] == f


def esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _json_block(data: dict[str, Any]) -> str:
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _updated(iso_text: str) -> str:
    when = db.parse_ts(iso_text)
    if when is None:
        return ""
    local = when.astimezone()
    return f"{local.day} {local:%b}, {local:%H:%M}"


def _score(score: Any, th: dict[str, int]) -> str:
    """The fit score: green when it earns a resume, amber when it is on the shortlist, grey below that."""
    if score is None:
        return '<div class="fit" title="Not scored yet"><span class="sr">Not scored yet</span><span aria-hidden="true">-</span></div>'
    cls = "fit ok" if score >= th["tailor"] else "fit warn" if score >= th["shortlist"] else "fit"
    return f'<div class="{cls}" title="Fit score, out of 100"><span class="sr">Fit </span>{esc(int(round(score)))}</div>'


def _marks(j: dict[str, Any]) -> list[str]:
    """The outcomes a job can move to: never its own status, and never applied again once it has been,
    since that would reset the applied date."""
    choices = USER_STATUSES if j["group"] in ("ready", "applied") else _EARLY_MARKS.get(j["group"], ())
    return [s for s in choices if s != j["status"] and not (j["applied_at"] and s == "applied")]


def _status(j: dict[str, Any], app: bool) -> str:
    """The status as a coloured label. In the app it is also the menu that changes it."""
    tag, label = _TAG.get(j["status"], "plain"), esc(j["label"])
    choices = _marks(j) if app and not j["removed"] and _SAFE_KEY.fullmatch(j["key"]) else []
    if not choices:
        return f'<span class="tag {tag}">{label}</span>'
    opts = "".join(f'<option value="{s}">{esc(STATUS_LABELS[s])}</option>' for s in choices)
    return (f'<span class="pick {tag}"><select class="tag {tag} markas" data-key="{esc(j["key"])}" '
            f'aria-label="Status of {esc(j["role"])}" title="Change the status">'
            f'<option value="">{label}</option>{opts}</select></span>')


def _link(j: dict[str, Any], what: str, label: str, app: bool, cls: str = "btn") -> str:
    """A button that opens the posting ("url"), the PDF ("pdf") or the folder ("folder"). The app asks its
    parent window to open it; the file page uses a plain link."""
    value, icon = j[what], _ACT_ICONS[{"url": "Open posting", "pdf": "Open PDF", "folder": "Open folder"}[what]]
    if app:
        attr = "data-url" if what == "url" else "data-open"
        return f'<button type="button" class="{cls} needs-js" {attr}="{esc(value)}">{icon}{label}</button>'
    href = value if what == "url" else quote(value, safe="/")
    blank = ' target="_blank" rel="noopener noreferrer"' if what == "url" else ""
    return f'<a class="{cls}" href="{esc(href)}"{blank}>{icon}{label}</a>'


def _command_button(c: dict[str, str], prefix: str, app: bool, cls: str) -> str:
    run = _run_args(c["command"]) if app else None
    paste = re.fullmatch(r"jobinthebag add --key (\S+) --jd-file FILE", c["command"]) if app else None
    target = (f'data-paste="{esc(paste.group(1))}"' if paste else f'data-run="{esc(json.dumps(run))}"' if run else
              f'data-cmd="{esc(_full_command(c["command"], prefix))}"')
    return (f'<button type="button" class="{cls}" {target}>'
            f'{_ACT_ICONS.get(c["label"], "")}{esc(c["label"])}</button>')


def _resume(j: dict[str, Any], app: bool, cls: str) -> str:
    """The button that opens the Word file. The app makes the file first when there is none yet; a plain page cannot."""
    if app:
        return (f'<button type="button" class="{cls} needs-js" data-read="{esc(j["key"])}" title="Opens the tailored resume in Word">'
                f'{_ACT_ICONS["Open resume"]}Open resume</button>')
    return f'<a class="{cls}" href="{esc(quote(j["docx"], safe="/"))}">{_ACT_ICONS["Open resume"]}Open resume</a>'


def _main_step(j: dict[str, Any], prefix: str, app: bool) -> str:
    """The one step that moves the job on."""
    if app and j["group"] == "ready" and j["pdf"] and not j["changed"] and j["url"] and not j["opened"] and j["commands"]:
        target = json.dumps({"key": j["key"], "url": j["url"], "path": j["folder"]})
        return (f'<button type="button" class="needs-js primary" data-apply="{esc(target)}" '
                f'title="Opens the posting and the folder with your resume">{_ACT_ICONS["Open posting"]}Open to apply</button>')
    if not j["commands"] or j["group"] == "applied" and not j["removed"]:
        return ""
    quiet = j["removed"] or j["group"] == "dropped" or j["status"] == "fetched"
    return _command_button(j["commands"][0], prefix, app, "needs-js" if quiet else "needs-js primary")


def _job_row(j: dict[str, Any], th: dict[str, int], i: int, prefix: str, app: bool = False) -> str:
    """One job: its score, what and where it is, its status, and at most three controls."""
    removed = j["removed"]
    live = not removed and j["group"] != "dropped"
    line, menu = [_main_step(j, prefix, app)], []
    if live and j["pdf"]:
        line.append(_link(j, "pdf", "PDF", app))
    if live and j["word"] and (app or j["docx"]):   # before there is a PDF, reading it is the next thing to do
        (menu if j["pdf"] else line).append(_resume(j, app, "btn item" if j["pdf"] else "btn"))
    if live and not app:   # the app has the status menu for these
        menu += [_command_button(c, prefix, app, "item needs-js") for c in j["commands"][0 if j["group"] == "applied" else 1:]]
    if live and j["folder"]:
        menu.append(_link(j, "folder", "Open folder", app, "btn item folder"))
    if live and _SAFE_KEY.fullmatch(j["key"]):
        menu.append(_command_button({"label": "Remove", "command": f"jobinthebag remove {j['key']}"},
                                    prefix, app, "item danger needs-js"))
    acts = "".join(line) + (f'<details class="more"><summary aria-label="More actions" title="More actions">'
                            f'{_svg(_DOTS)}</summary><div class="menu">{"".join(menu)}</div></details>' if menu else "")
    if j["url"] and app:   # the job title opens the posting
        role = f'<button type="button" class="role" data-url="{esc(j["url"])}">{esc(j["role"])}</button>'
    elif j["url"]:
        role = (f'<a class="role" href="{esc(j["url"])}" target="_blank" rel="noopener noreferrer">'
                f'{esc(j["role"])}</a>')
    else:
        role = f'<div class="role">{esc(j["role"])}</div>'
    if j["new"]:
        role = f'<div class="named">{role}<span class="tag accent">New</span></div>'
    folder_attr = ' data-folder="1" title="Double-click to open the folder"' if live and j["folder"] else ""
    search = f"{j['company']} {j['role']} {j['label']}".lower()
    details = ""
    if j["details"]:
        cls = "muted small stale" if j["stale"] else "muted small"
        tip = ' title="Old posting: it may have closed"' if j["stale"] else ""
        details = f'<div class="{cls}"{tip}>{esc(j["details"])}</div>'
    return (f'<li class="job{" removed" if removed else ""}" data-removed="{1 if removed else 0}" '
            f'data-key="{esc(j["key"])}" data-group="{esc(j["group"])}" data-search="{esc(search)}" data-i="{i}" '
            f'data-score="{esc(-1 if j["score"] is None else j["score"])}" data-found="{esc(j["found_at"])}" '
            f'data-company="{esc((j["company"] or "").lower())}" data-followup="{1 if j["followup"] else 0}" data-thisrun="{1 if j["run"] else 0}"'
            f'{folder_attr}{" hidden" if j["group"] == "dropped" else ""}>'
            f'{_score(j["score"], th)}'
            f'<div class="what">{role}<div class="company">{esc(j["company"] or "(no company)")}</div>{details}</div>'
            f'<div class="where">{_status(j, app)}<div class="muted small">{esc(j["note"])}</div></div>'
            f'<div class="acts">{acts}</div></li>')


def _summary(counts: dict[str, int], ran_at: str | None) -> str:
    """The line under the heading: only the numbers there are."""
    parts = [f"{counts['applied']} applied" if counts["applied"] else "No applications yet"]
    if counts["replies"]:
        parts.append(_plural(counts["replies"], "reply", "replies"))
    if counts["interviews"]:
        parts.append(_plural(counts["interviews"], "interview", "interviews"))
    when = db.parse_ts(ran_at or "")
    return ", ".join(parts) + "." + (f" Last run {when.astimezone().day} {when.astimezone():%b}." if when else "")


def _gap_prompt(g: dict[str, Any], app: bool) -> str:
    if not g["show"]:
        return ""
    one = g["topics"] == 1
    what = f"{_plural(g['topics'], 'skill is', 'skills are')} missing from your resume"
    who = f"{_plural(g['jobs'], 'of your jobs asks', 'of your jobs ask')} for {'it' if one else 'them'}."
    go = 'data-tab="gaps"' if app else 'data-cmd="/jobinthebag:gaps"'
    later = f'<button type="button" class="needs-js later" data-run="{esc(json.dumps(["gaps", "later"]))}">Later</button>' if app else ""
    return (f'<section class="prompt" id="gaps" aria-label="Gaps"><div class="txt"><strong>{esc(what)}</strong>'
            f'<div class="small">{esc(who)}</div></div><div class="acts"><button type="button" class="needs-js" {go}>Answer now</button>{later}</div></section>')


def render(data: dict[str, Any], app: bool = False, setup: str = "", card: bool = True) -> str:
    """The page. `setup` is the checklist the app shows at the top until the first-time setup is finished; `card` says
    whether the app may put the scout's card there. An app that knows no card shows the buttons with `noscout`."""
    from jobinthebag import runpage
    counts, th = data["counts"], data["thresholds"]
    n = counts["ready"]
    heading = (f"{_plural(n, 'resume is', 'resumes are')} ready to send" if n else
               "You are almost ready" if setup else "Nothing to send right now")
    chips = "".join(f'<button type="button" class="chip" data-filter-chip="{f}" aria-pressed="{"true" if f == "all" else "false"}">'
                    f'{esc(label)} <span class="n">{data["filters"][f]}</span></button>' for f, label in _FILTERS)
    stale = {"label": "Mark all as no reply", "command": f"jobinthebag mark-stale --days {FOLLOW_UP_DAYS}"}
    bulk = (f'<div id="bulk" class="needs-js" hidden>{_command_button(stale, data["command_prefix"], app, "")}</div>'
            if data["filters"]["followup"] else "")
    sorts = "".join(f'<option value="{v}">{esc(label)}</option>' for v, label in _SORTS)
    rows = "".join(_job_row(j, th, i, data["command_prefix"], app) for i, j in enumerate(data["jobs"]))
    footer = ("Buttons here run on this computer. Steps that need Claude copy a command to paste in Claude."
              if app else
              f'Updated {_updated(data["updated"])}. Read-only page: changes happen in the terminal; run <code>{esc(data["command_prefix"])} dashboard</code>'
              " to refresh it.")
    scout = '<button type="button" class="noscout" data-cmd="/jobinthebag:scout">Run scout</button>' if app and not setup else ""
    app_script = f"<script>{_APP_SCRIPT}{_PASTE_SCRIPT}{runpage.SCRIPT}</script>\n" if app else ""
    css, slot = (runpage.CSS + _PASTE_CSS, f"{runpage.SLOT}\n" if card else "") if app else ("", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobInTheBag dashboard</title>
<script>try{{var t=localStorage.getItem('jobinthebag-theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}</script>
<style>{_CSS}{css}</style>
</head>
<body>
<main>
{slot}<header>
<div><h1>{heading}</h1>
<div class="muted">{esc(_summary(counts, data["ran_at"]))}</div></div>
<div class="acts">{scout}<button type="button" id="theme" class="needs-js" aria-label="Colour theme">Theme: Auto</button></div>
</header>
{setup}
{_gap_prompt(data["gaps"], app)}
<section id="jobs" aria-label="Jobs">
<div class="bar needs-js">{chips}<div class="find"><select id="sort" aria-label="Sort jobs">{sorts}</select><input type="search" id="q" placeholder="Search" aria-label="Search job, company or status"></div></div>
{bulk}
<ul id="rows">{rows}</ul>
<p id="empty" class="muted" hidden>No jobs match.</p>
<nav id="pager" class="needs-js" aria-label="Pages"><button type="button" id="prev">Previous</button>
<span id="pageinfo" class="muted small" aria-live="polite"></span><button type="button" id="next">Next</button>
<select id="size" aria-label="Jobs per page"><option value="10">10 per page</option><option value="25">25 per page</option><option value="50">50 per page</option></select></nav>
<p id="copied" role="status" aria-live="polite"></p>
<input id="cmdbox" readonly hidden aria-label="Command to copy">
</section>
<p class="muted small">{footer}</p>
</main>
<script>{_SCRIPT}</script>
{_PASTE_BOX if app else ""}{app_script}</body>
</html>
"""


def build(conn: sqlite3.Connection, home: Path, profile: Profile, now: datetime) -> str:
    return render(collect(conn, home, profile, now))


APP_VIEWS = ("jobs", "resume", "bullets", "facts", "gaps", "preferences")   # resume, bullets and facts share the Resume tab; the first-time setup is a view of its own


def _resume_counts(home: Path) -> dict[str, int]:
    """How many bullets and facts there are. A file that cannot be read has no count: its own page says why."""
    from jobinthebag.resume import model
    out = {}
    with contextlib.suppress(JobInTheBagError, OSError):
        out["bullets"] = len(model.load_bullets(bullets_path(home)))
    with contextlib.suppress(JobInTheBagError, OSError):
        out["facts"] = len(model.load_facts(facts_path(home)).skills)
    return out


def _open_gaps(home: Path) -> int:
    conn = db.connect(db_path(home))
    try:
        return gaps.to_answer(conn)
    finally:
        conn.close()


def app_payload(home: Path, now: datetime | None = None, view: str = "jobs") -> dict[str, Any]:
    """What `jobinthebag dashboard --app` prints for the desktop app: one tab's page in app mode and where the
    output folder is (Open PDF paths are relative to it), with the number of open gaps for its tab. Without a profile every view is "setup"."""
    from jobinthebag import mydata, setupedit, setuppage  # they build on this module
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    with contextlib.suppress(JobInTheBagError, OSError, sqlite3.Error):
        mydata.tidy(home, now)      # puts right a clear or restore that was stopped half way
    done, more = setupedit.done(home), {}
    has_resume = done["resume"] or bullets_path(home).is_file() and facts_path(home).is_file()
    if view == "setup" or not done["preferences"]:
        kept = [] if done["preferences"] else mydata.backups(home)
        view, page = "setup", setuppage.render(setupedit.current(home) | {"backups": kept})
        more = {"profile": done["preferences"], "prompt": setupedit.PROMPT}
    elif view in ("resume", "bullets", "facts", "gaps") and not has_resume:
        page = setuppage.first(view)
    elif view == "preferences":
        from jobinthebag import prefspage, profileedit
        page = prefspage.render(profileedit.current(home), mydata.current(home, now))
    elif view == "resume":
        from jobinthebag import resumeedit, resumepage
        try:
            page = resumepage.render(resumeedit.current(home), _resume_counts(home))
        except JobInTheBagError as e:
            page = resumepage.unreadable(str(e), _resume_counts(home))
    elif view == "bullets":
        from jobinthebag import bulletedit, bulletspage
        page = bulletspage.render(bulletedit.current(home), _resume_counts(home))
    elif view == "facts":
        from jobinthebag import factsedit, factspage
        page = factspage.render(factsedit.current(home), _resume_counts(home))
    elif view == "gaps":
        from jobinthebag import gapsedit, gapspage
        page = gapspage.render(gapsedit.current(home, now))
    else:
        profile = load_profile(home)
        conn = db.connect(db_path(home))
        try:
            note = mydata.other_resume(conn) and ('<p class="muted small" id="other-resume">Some jobs here were scored against another resume, '
                                                  "not the one you have now. Their scores may be off.</p>")
            data = collect(conn, home, profile, now)
            if not has_resume:
                data["gaps"]["show"] = False
            page = render(data, app=True, setup=setuppage.checklist(done) + (note or ""),
                          card=done["jobs"] or all(v for k, v in done.items() if k != "jobs"))
        finally:
            conn.close()
    if view != "setup":
        more["gaps"] = _open_gaps(home) if has_resume else 0   # without a resume there is nothing to close them in
    return {"version": 1, "view": view, "html": page, "out_dir": str(out_dir(home)), **more}


def write(home: Path, now: datetime | None = None, conn: sqlite3.Connection | None = None) -> Path:
    """Write <home>/out/dashboard.html (temp file in the same folder, then replace). `conn` lets a command
    that has not committed yet show its own changes; without it the page reads the saved database."""
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    profile = load_profile(home)
    ensure_dirs(home)
    if conn is None:
        own = db.connect(db_path(home))
        try:
            page = build(own, home, profile, now)
        finally:
            own.close()
    else:
        page = build(conn, home, profile, now)
    folder = out_dir(home)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "dashboard.html"
    fd, tmp = tempfile.mkstemp(prefix=".dashboard-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(page)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def refresh(home: Path, now: datetime | None = None, conn: sqlite3.Connection | None = None) -> str | None:
    """Best effort `write` for commands that change state. Returns a warning line, never raises."""
    try:
        write(home, now, conn)
        return None
    except Exception as e:
        first = (str(e).splitlines() or [type(e).__name__])[0] or type(e).__name__
        return f"warning: could not update the dashboard: {first}"
