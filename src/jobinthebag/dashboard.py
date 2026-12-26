"""`jobinthebag dashboard`: one static, read-only HTML page of every job and what needs the user.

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
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jobinthebag import db, gaps, stats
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
from jobinthebag.models import DROPPED, EXPORTED, NEEDS_JD, NEEDS_REVIEW, READY, USER_STATUSES

# Plain-language status names shown on the page. Statuses the user never sees named (queued, fetched,
# judge) read as "New".
STATUS_LABELS: dict[str, str] = {
    "ready": "Ready to send", "exported": "Ready to send",
    "needs_review": "Needs your review", "needs_jd": "Needs a JD",
    "shortlisted": "Shortlisted", "tailoring": "Being tailored", "tailored": "Being tailored",
    "applied": "Applied", "replied": "Replied", "interview": "Interview", "offer": "Offer",
    "rejected": "Rejected", "no-reply": "No reply", "withdrawn": "Withdrawn",
    "skipped": "Skipped", "closed": "Closed",
    "new": "New", "queued": "New", "fetched": "New", "judge": "New",
    "dropped": "Filtered out",
}
TODO_ORDER = ("ready", "review", "jd")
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


def _pdf(home: Path, key: str) -> str:
    try:
        folder = job_out_dir(home, key)
        found = sorted(p.name for p in folder.glob("*.pdf") if p.is_file())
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
        return [{"label": "Paste JD", "command": f"jobinthebag add --key {key} --jd-file FILE"}]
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


def _gaps_state(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    d = gaps.due(conn, now)
    return {"open": d["topics"], "due": d["due"]}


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
    synced_at = None
    for ev in conn.execute("SELECT key, at, data FROM events WHERE kind = 'outcome' ORDER BY id"):
        try:
            data = json.loads(ev["data"])
        except ValueError:
            continue
        src = data.get("source")
        if src == "sync-receipt" and data.get("status") == "applied":
            from_email.add(ev["key"])
        if src in ("sync", "sync-receipt"):
            synced_at = ev["at"]
    run = db.last_finished_run(conn)

    jobs: list[dict[str, Any]] = []
    issue_counts: dict[str, int] = {}
    for r in conn.execute("SELECT * FROM jobs"):
        key, status = r["key"], r["status"]
        removed = db.REMOVED_FLAG in db.job_flags(r)
        when = applied_at.get(key)
        group = _group(status, bool(when))
        pdf = _pdf(home, key) if group == "ready" and not removed else ""
        if group == "review":
            issue_counts[key] = len(_issues_for(home, r))
        if group == "dropped":
            note = r["reason"] or ""
        elif group == "review" and issue_counts[key]:
            n = issue_counts[key]
            note = f"{n} open issue{'' if n == 1 else 's'}"
        elif when:
            note = f"Applied {_day(when)} {DOT} " + ("from email" if key in from_email else "marked by you")
        else:
            note = f"Found {_day(r['found_at'])}"
        url = (r["url"] or "").strip()
        details, stale = _details(r, group, now)
        quiet = _age_days(when, now) if key in waiting else None
        followup = quiet is not None and quiet > FOLLOW_UP_DAYS and not removed
        has_plan = group != "review" or (job_work_dir(home, key) / "plan.json").is_file()
        commands = _commands(key, group, status, pdf, r["reason"] or "", has_plan)
        if removed:   # struck out on the page; Undo is its only action
            note += f" {DOT} removed by you"
            commands = [{"label": "Undo", "command": f"jobinthebag unremove {key}"}] if _SAFE_KEY.fullmatch(key) else []
        if followup:
            note += f" {DOT} no reply after {quiet} days"
            if _SAFE_KEY.fullmatch(key):
                commands.append({"label": "Mark no reply", "command": f"jobinthebag mark {key} no-reply"})
        jobs.append({"key": key, "company": r["company"], "role": r["role"], "score": r["score"],
                     "status": status, "label": STATUS_LABELS.get(status, status), "group": group,
                     "note": note, "url": url if _WEB_URL.fullmatch(url) else "", "pdf": pdf,
                     "folder": "" if group == "dropped" or not _SAFE_KEY.fullmatch(key) else _folder(home, key),
                     "commands": commands, "followup": followup, "applied_at": when or "",
                     "from_email": key in from_email, "found_at": r["found_at"] or "",
                     "details": details, "stale": stale, "removed": removed})
    rank = {g: i for i, g in enumerate(TODO_ORDER)}
    jobs.sort(key=lambda j: (j["removed"], rank.get(j["group"], len(rank)),
                             1 if j["score"] is None else 0, -(j["score"] or 0), j["key"]))

    todo = []
    for g in TODO_ORDER:
        rows = [j for j in jobs if j["group"] == g and not j["removed"]]
        if not rows:
            continue
        companies = list(dict.fromkeys(j["company"] for j in rows if j["company"]))[:3]
        issues = sum(issue_counts.get(j["key"], 0) for j in rows) if g == "review" else None
        todo.append({"group": g, "count": len(rows), "companies": companies, "issues": issues or None})
    quiet_rows = [j for j in jobs if j["followup"]]
    if quiet_rows:
        companies = list(dict.fromkeys(j["company"] for j in quiet_rows if j["company"]))[:3]
        todo.append({"group": "followup", "count": len(quiet_rows), "companies": companies, "issues": None})

    f = st["funnel"]
    t = st["totals"]
    funnel = [("found", f["collected"]), ("matched filters", f["collected"] - f["dropped_total"]),
              ("scored", f["scored"]), ("shortlisted", f["shortlisted"]), ("resumes made", f["tailored"]),
              ("applied", f["applied"])]
    live_applied = set(applied_at) - {j["key"] for j in jobs if j["removed"]}
    return {"updated": db.iso(now), "run_id": run["id"] if run else None, "synced_at": synced_at,
            "tiles": {"ready": sum(1 for j in jobs if j["group"] == "ready" and not j["removed"]),
                      "applied": len(live_applied), "from_email": len(from_email & live_applied), "response_rate": t["response_rate"],
                      "responded": t["responded"], "interviews": t["interviews"]},
            "command_prefix": command_prefix(),
            "todo": todo, "funnel": funnel, "jobs": jobs, "gaps": _gaps_state(conn, now),
            "thresholds": {"shortlist": profile.thresholds.shortlist, "tailor": profile.thresholds.tailor}}


# ---------------------------------------------------------------- the page

CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"

_LIGHT = ("--bg:#f4f5fb;--card:#fff;--text:#14162b;--muted:#585d76;--line:#e3e5f0;--accent:#4f46e5;"
          "--accent-bg:#eef0ff;--ok:#157f3c;--ok-bg:#e3f5ea;--warn:#a15c07;--warn-bg:#fdf1dc;--bad:#b42318;"
          "--bad-bg:#fdeceb;--attn:#c2412d;--attn-bg:#fdebe7;--mute-bg:#eef0f5;--on-badge:#fff;"
          "--shadow:0 1px 2px rgba(20,22,43,.04),0 6px 20px rgba(20,22,43,.06);color-scheme:light")
_DARK = ("--bg:#0e1020;--card:#181a2f;--text:#eceefb;--muted:#a3a7c2;--line:#2a2d4a;--accent:#9b95ff;"
         "--accent-bg:#26285a;--ok:#4ade80;--ok-bg:#12301f;--warn:#fbbf24;--warn-bg:#3a2c0c;--bad:#f87171;"
         "--bad-bg:#3b1515;--attn:#ff8f78;--attn-bg:#3d1e19;--mute-bg:#23263f;--on-badge:#0e1020;"
         "--shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.35);color-scheme:dark")

_CSS = """
:root{@LIGHT@;--grad:linear-gradient(135deg,#4f46e5,#7c3aed)}
:root[data-theme=dark]{@DARK@}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){@DARK@}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
-webkit-font-smoothing:antialiased}
main{max-width:1120px;margin:0 auto;padding:36px 20px 56px}
header{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap}
h1{font-size:36px;line-height:1.15;font-weight:750;letter-spacing:-.02em;margin:0 0 6px}
h1 .accent{color:var(--attn)}
h2{font-size:16px;font-weight:650;margin:0 0 12px}
.muted{color:var(--muted)}
.small{font-size:13.5px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:24px 0}
.tile,.card{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow)}
.tile{padding:18px 20px}
.tile .num{font-size:34px;font-weight:750;line-height:1.1;letter-spacing:-.02em}
.tile .lab{color:var(--muted);font-size:13.5px;margin-top:2px}
.tile.hero{background:var(--grad);border-color:transparent;color:#fff}
.tile.hero .lab{color:rgba(255,255,255,.85)}
.tile.zero .num{color:var(--muted);opacity:.7}
.card{padding:20px 22px;margin:0 0 18px}
.duo{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px;align-items:start}
.duo .card{margin:0}
.duo{margin:0 0 18px}
.todo{display:flex;align-items:center;gap:14px;padding:12px 0;border-top:1px solid var(--line)}
.todo:first-of-type{border-top:0;padding-top:4px}
.todo .ico{flex:none;width:36px;height:36px;border-radius:12px;background:var(--accent-bg);color:var(--accent);
display:flex;align-items:center;justify-content:center}
.todo .ico.attn{background:var(--attn-bg);color:var(--attn)}
.todo .txt{flex:1;min-width:0}
.todo .what{font-weight:650}
.prow{display:flex;justify-content:center;margin:0 0 8px}
.prow:last-child{margin:0}
.pbar{min-width:max-content;height:32px;padding:0 14px;border-radius:999px;display:flex;align-items:center;
justify-content:center;gap:5px;font-size:13.5px;color:#fff;background:#4338ca;white-space:nowrap}
.pbar strong{font-size:15px}
.prow:nth-child(3) .pbar{background:#4f46e5}
.prow:nth-child(4) .pbar{background:#6d4aed}
.prow:nth-child(5) .pbar{background:#7c3aed}
.prow:nth-child(6) .pbar{background:#8b5cf6}
.pbar.last{background:var(--ok);color:var(--on-badge)}
.prow .pbar.zero{background:var(--mute-bg);color:var(--muted)}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 12px}
.bar select,.bar input[type=search]{font:inherit;font-size:14px;padding:7px 12px;border:1px solid var(--line);
border-radius:10px;background:var(--card);color:var(--text)}
.bar select{border-radius:999px;font-weight:550;padding:6px 14px}
.bar #status{width:130px}
.bar input[type=search]{margin-left:auto;width:190px;border-radius:999px}
.bar label{display:flex;align-items:center;gap:6px}
button,.btn{font:inherit;font-size:13.5px;font-weight:550;color:var(--text);background:var(--card);
border:1px solid var(--line);border-radius:10px;padding:6px 14px;cursor:pointer;text-decoration:none;
display:inline-flex;align-items:center;gap:6px}
button svg,.btn svg{flex:none}
button:hover,.btn:hover{border-color:var(--accent);color:var(--accent)}
button:focus-visible,.btn:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button.primary{background:var(--grad);border-color:transparent;color:#fff}
button.primary:hover{color:#fff;filter:brightness(1.08)}
button.attn{background:var(--attn-bg);border-color:transparent;color:var(--attn)}
button.attn:hover{border-color:var(--attn);color:var(--attn)}
button[aria-pressed=true]{background:var(--accent);border-color:transparent;color:#fff}
:root[data-theme=dark] button[aria-pressed=true]{color:#0e1020}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]) button[aria-pressed=true]{color:#0e1020}}
.chip{border-radius:999px;padding:5px 14px}
.chip .n{opacity:.75;font-weight:500}
.tablewrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow)}
table{width:100%;border-collapse:collapse}
th{text-align:left;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600;
padding:12px 16px;border-bottom:1px solid var(--line)}
td{padding:14px 16px;border-top:1px solid var(--line);vertical-align:top}
tbody tr:first-child td{border-top:0}
tbody tr:hover td{background:var(--accent-bg)}
tr[hidden]{display:none}
td:first-child{min-width:240px}
.company{font-weight:650}
tr.removed td:not(:last-child){opacity:.5}
tr.removed td:first-child,tr.removed .tag{text-decoration:line-through}
.markas{font:inherit;font-size:13.5px;font-weight:550;padding:5px 10px;border:1px solid var(--line);border-radius:10px;
background:var(--card);color:var(--text)}
#size{font:inherit;font-size:13.5px;padding:5px 10px;border:1px solid var(--line);border-radius:999px;
background:var(--card);color:var(--text)}
.stale{color:var(--warn)}
.badge{display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:50%;
font-weight:700;background:var(--mute-bg);color:var(--muted)}
.badge.ok{background:var(--ok);color:var(--on-badge)}
.badge.warn{background:var(--warn);color:var(--on-badge)}
.tag{display:inline-block;white-space:nowrap;border-radius:999px;padding:3px 11px;font-size:13px;font-weight:550;background:var(--mute-bg);color:var(--muted)}
.tag.ok{background:var(--ok-bg);color:var(--ok)}
.tag.warn{background:var(--warn-bg);color:var(--warn)}
.tag.accent{background:var(--accent-bg);color:var(--accent)}
.tag.bad{background:var(--bad-bg);color:var(--bad)}
.acts{display:flex;flex-wrap:nowrap;gap:6px;align-items:center;white-space:nowrap}
.role{display:block;color:var(--muted);text-decoration:none}
button.role{font:inherit;font-size:15px;background:none;border:0;padding:0;border-radius:0;text-align:left;cursor:pointer}
a.role,button.role{text-decoration:underline dotted;text-decoration-thickness:1px;text-underline-offset:3px}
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
.menu .markas{width:100%}
tr[data-folder]{cursor:default}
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
button:disabled{opacity:.45;cursor:default;border-color:var(--line);color:var(--text);filter:none}
code{font:13px ui-monospace,Consolas,monospace;background:var(--mute-bg);padding:1px 6px;border-radius:6px}
""".replace("@LIGHT@", _LIGHT).replace("@DARK@", _DARK)

_SCRIPT = """
(function(){
var root=document.documentElement;root.classList.add('js');
var data=JSON.parse(document.getElementById('jobs-data').textContent);
var rows=Array.prototype.slice.call(document.querySelectorAll('tr.job'));
var chips=Array.prototype.slice.call(document.querySelectorAll('[data-filter-chip]'));
var search=document.getElementById('q'),empty=document.getElementById('empty');
var copied=document.getElementById('copied'),box=document.getElementById('cmdbox');
var statusSel=document.getElementById('status'),status='';
var current='all',SIZES=[10,25,50],PAGE=10,page=0,sortBy='next';
try{var ps=parseInt(localStorage.getItem('jobinthebag-page-size'),10);if(SIZES.indexOf(ps)>=0)PAGE=ps;}catch(e){}
var body=document.querySelector('tbody'),sortSel=document.getElementById('sort'),sizeSel=document.getElementById('size');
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
function inFilter(g,f,fu){return f==='followup'?!!fu:f==='all'?g!=='dropped':g===f;}
chips.forEach(function(c){
  var f=c.getAttribute('data-filter-chip'),n=0;
  data.jobs.forEach(function(j){if(!j.removed&&inFilter(j.group,f,j.followup))n++;});
  c.querySelector('.n').textContent=String(n);
});
function apply(){
  rows.sort(function(a,b){   /* removed jobs always last */
    return (a.getAttribute('data-removed')==='1')-(b.getAttribute('data-removed')==='1')||(ORDER[sortBy]||ORDER.next)(a,b);
  });
  rows.forEach(function(r){body.appendChild(r);});
  sizeSel.value=String(PAGE);
  sortSel.value=sortBy;
  var q=(search.value||'').trim().toLowerCase();
  var list=rows.filter(function(r){
    return (status?r.getAttribute('data-status')===status:inFilter(r.getAttribute('data-group'),current,r.getAttribute('data-followup')==='1'))&&(!q||r.getAttribute('data-search').indexOf(q)>=0);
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
  statusSel.value=status;
  chips.forEach(function(c){c.setAttribute('aria-pressed',!status&&c.getAttribute('data-filter-chip')===current?'true':'false');});
}
var FILTERS=chips.map(function(c){return c.getAttribute('data-filter-chip');}).concat(['followup']);
function readHash(){
  var h={};
  (location.hash||'#'+(root.getAttribute('data-hash')||'')).replace(/^#/,'').split('&').forEach(function(kv){
    var i=kv.indexOf('=');if(i>0){try{h[kv.slice(0,i)]=decodeURIComponent(kv.slice(i+1));}catch(e){}}
  });
  if(FILTERS.indexOf(h.f)>=0)current=h.f;
  if(ORDER.hasOwnProperty(h.s))sortBy=h.s;
  if(/^[0-9]{1,4}$/.test(h.p||''))page=parseInt(h.p,10)-1;
  if(SIZES.indexOf(parseInt(h.n,10))>=0)PAGE=parseInt(h.n,10);
  if(h.q)search.value=h.q.slice(0,100);
  if(h.st&&Array.prototype.some.call(statusSel.options,function(o){return o.value===h.st;}))status=h.st;
}
function writeHash(q){
  var parts=[];
  if(current!=='all')parts.push('f='+current);
  if(sortBy!=='next')parts.push('s='+sortBy);
  if(status)parts.push('st='+encodeURIComponent(status));
  if(q)parts.push('q='+encodeURIComponent(q));
  if(PAGE!==SIZES[0])parts.push('n='+PAGE);
  if(page>0)parts.push('p='+(page+1));
  root.setAttribute('data-hash',parts.join('&'));
  try{history.replaceState(null,'',parts.length?'#'+parts.join('&'):location.pathname+location.search);}catch(e){}
}
function goPage(d){page+=d;apply();document.getElementById('jobs').scrollIntoView({behavior:'smooth'});}
prev.addEventListener('click',function(){goPage(-1);});
next.addEventListener('click',function(){goPage(1);});
function setFilter(f,scroll){current=f;status='';page=0;apply();if(scroll)document.getElementById('jobs').scrollIntoView({behavior:'smooth'});}
chips.forEach(function(c){c.addEventListener('click',function(){setFilter(c.getAttribute('data-filter-chip'),false);});});
Array.prototype.forEach.call(document.querySelectorAll('[data-show]'),function(b){
  b.addEventListener('click',function(){setFilter(b.getAttribute('data-show'),true);});
});
search.addEventListener('input',function(){page=0;apply();});
statusSel.addEventListener('change',function(){status=statusSel.value;page=0;apply();});
sortSel.addEventListener('change',function(){sortBy=sortSel.value;page=0;apply();});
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
function place(d){   /* fixed, so the table's scroll box cannot clip it; above the button when there is no room below */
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
  var t=e.target,tr=t.closest&&t.closest('tr.job[data-folder]');
  if(!tr||t.closest('button,a,select,summary,.menu'))return;
  var f=tr.querySelector('.menu .folder');if(!f)return;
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
function company(el){var tr=el.closest('tr.job'),c=tr&&tr.querySelector('.company');return c?c.textContent:'';}
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('[data-run],[data-open],[data-url],[data-cmd],[data-tab]');
  if(!b)return;
  e.preventDefault();e.stopPropagation();
  if(b.hasAttribute('data-run')){var a;try{a=JSON.parse(b.getAttribute('data-run'));}catch(x){return;}
    send({type:'run',args:a,label:company(b)});}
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
var y=parseInt(root.getAttribute('data-scroll')||'0',10);if(y>0)window.scrollTo(0,y);   /* back where the user was */
var t;window.addEventListener('scroll',function(){clearTimeout(t);
  t=setTimeout(function(){send({type:'scroll',y:Math.round(window.scrollY)});},150);});
})();
"""

# Engine commands the app may run from a button. Everything else (tailor, paste a JD, the gap interview)
# needs Claude or a file, so it stays a copy button.
RUNNABLE = ("mark", "remove", "unremove", "restore", "export", "check")


def _run_args(command: str) -> list[str] | None:
    words = command.split()
    if len(words) >= 2 and words[0] == "jobinthebag" and words[1] in RUNNABLE:
        return words[1:]
    return None


_ICONS = {
    "ready": '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" '
             'aria-hidden="true"><path d="M2 8l12-5-5 12-2-5z"/></svg>',
    "review": '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" '
              'aria-hidden="true"><path d="M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8z"/><circle cx="8" cy="8" r="2"/></svg>',
    "jd": '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" '
          'aria-hidden="true"><path d="M5 3h6v3H5zM4 5v8a2 2 0 002 2h4a2 2 0 002-2V5"/></svg>',
    "followup": '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" '
                'aria-hidden="true"><circle cx="8" cy="8" r="6.5"/><path d="M8 4.5V8l2.5 1.5"/></svg>',
    "gaps": '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" '
            'aria-hidden="true"><circle cx="8" cy="8" r="6.5"/><path d="M6.2 6.2a1.9 1.9 0 113 1.5c-.8.4-1.2.9-1.2 1.6M8 11.5v.1"/></svg>',
}
def _svg(path: str) -> str:
    return ('<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')


_DOTS = '<circle cx="3" cy="8" r=".9"/><circle cx="8" cy="8" r=".9"/><circle cx="13" cy="8" r=".9"/>'
_ACT_ICONS = {
    "Open posting": _svg('<path d="M9 2h5v5M14 2L7 9M12 9.5V13a1 1 0 01-1 1H3a1 1 0 01-1-1V5a1 1 0 011-1h3.5"/>'),
    "Open PDF": _svg('<path d="M9 1.5H4a1 1 0 00-1 1v11a1 1 0 001 1h8a1 1 0 001-1V5.5zM9 1.5v4h4"/>'),
    "Open folder": _svg('<path d="M1.5 4a1 1 0 011-1h3.5l1.5 2h6a1 1 0 011 1v6.5a1 1 0 01-1 1h-11a1 1 0 01-1-1z"/>'),
    "Tailor it": _svg('<path d="M11 2l3 3-8.5 8.5H2.5v-3z"/>'),
    "Export": _svg('<path d="M8 2v8M4.5 6.5L8 10l3.5-3.5M2.5 13.5h11"/>'),
    "Mark applied": _svg('<path d="M3 8.5l3.2 3L13 4.5"/>'),
    "See issues": _svg('<path d="M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8z"/><circle cx="8" cy="8" r="2"/>'),
    "Paste JD": _svg('<path d="M5 3h6v3H5zM4 5v8a2 2 0 002 2h4a2 2 0 002-2V5"/>'),
    "Mark no reply": _svg('<circle cx="8" cy="8" r="6.5"/><path d="M8 4.5V8l2.5 1.5"/>'),
    "Remove": _svg('<path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5a1 1 0 001 .9h4.6a1 1 0 001-.9L12 4"/>'),
    "Undo": _svg('<path d="M2.5 3v3.5H6M2.8 6.5A5.5 5.5 0 113 10"/>'),
    "Restore": _svg('<path d="M2.5 3v3.5H6M2.8 6.5A5.5 5.5 0 113 10"/>'),
    "Show": _svg('<path d="M3 4h10M3 8h10M3 12h6"/>'),
    "Fill gaps": _svg('<path d="M2 3.5a1 1 0 011-1h10a1 1 0 011 1V10a1 1 0 01-1 1H6l-3 2.5V11H3a1 1 0 01-1-1z"/>'),
}


_FILTERS = (("all", "All"), ("ready", "Ready"), ("review", "Review"), ("jd", "Needs JD"),
            ("applied", "Applied"), ("dropped", "Filtered out"))
_SORTS = (("next", "Next step first"), ("fit", "Fit, high to low"), ("new", "Newest first"),
          ("company", "Company A to Z"))
_TAG = {"ready": "ok", "exported": "ok", "offer": "ok", "interview": "ok", "replied": "ok",
        "needs_review": "warn", "needs_jd": "warn", "applied": "accent", "rejected": "bad"}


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


def _todo_row(g: dict[str, Any]) -> str:
    n, who = g["count"], ", ".join(g["companies"])
    more = f" and {n - len(g['companies'])} more" if n > len(g["companies"]) else ""
    one = n == 1
    if g["group"] == "ready":
        what, detail = f"Send {_plural(n, 'tailored resume', 'tailored resumes')}", who + more
    elif g["group"] == "review":
        what = f"Review {_plural(n, 'resume', 'resumes')} the critic flagged"
        detail = who + more + (f": {_plural(g['issues'], 'open issue', 'open issues')}" if g["issues"] else "")
    elif g["group"] == "followup":
        what = f"Follow up on {_plural(n, 'application', 'applications')}"
        detail = f"No reply after {FOLLOW_UP_DAYS} days: {who}{more}"
    else:
        what = f"Paste {_plural(n, 'job description', 'job descriptions')}"
        detail = "JobInTheBag couldn't read " + ("this page" if one else "these pages") + (f": {who}{more}" if who else "")
    ico = "ico attn" if g["group"] == "followup" else "ico"
    return (f'<div class="todo"><span class="{ico}">{_ICONS[g["group"]]}</span>'
            f'<div class="txt"><div class="what">{esc(what)}</div><div class="muted small">{esc(detail)}</div></div>'
            f'<button type="button" class="needs-js primary" data-show="{g["group"]}">'
            f'{_ACT_ICONS["Show"]}{"Show it" if one else "Show them"}</button></div>')


def _gaps_row(g: dict[str, Any]) -> str:
    detail = ("Interview due: a few questions about what the critic could not find on your resume"
              if g["due"] else "Questions about what the critic could not find on your resume")
    what = "Fill gaps ({})".format(g["open"])
    return (f'<div class="todo"><span class="ico">{_ICONS["gaps"]}</span>'
            f'<div class="txt"><div class="what">{esc(what)}</div>'
            f'<div class="muted small">{esc(detail)}</div></div>'
            f'<button type="button" class="needs-js primary" data-cmd="/jobinthebag:gaps">{_ACT_ICONS["Fill gaps"]}Fill gaps</button></div>')


def _score_badge(score: Any, th: dict[str, int]) -> str:
    if score is None:
        return '<span class="badge" title="Not scored">-</span>'
    cls = "ok" if score >= th["tailor"] else "warn" if score >= th["shortlist"] else ""
    return f'<span class="badge {cls}">{esc(int(round(score)))}</span>'


def _open_button(attr: str, value: str, label: str) -> str:
    return f'<button type="button" class="btn needs-js" {attr}="{esc(value)}">{_ACT_ICONS[label]}{label}</button>'


def _mark_menu(key: str, status: str, applied: bool) -> str:
    """The outcomes a job can move to: never its own status, and never applied again once it has been,
    since that would reset the applied date."""
    choices = [s for s in USER_STATUSES if s != status and not (applied and s == "applied")]
    opts = "".join(f'<option value="{s}">{esc(STATUS_LABELS.get(s, s))}</option>' for s in choices)
    return (f'<select class="markas" data-key="{esc(key)}" aria-label="Mark this job as">'
            f'<option value="">Mark as...</option>{opts}</select>')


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
    target = (f'data-run="{esc(json.dumps(run))}"' if run else
              f'data-cmd="{esc(_full_command(c["command"], prefix))}"')
    return (f'<button type="button" class="{cls}" {target}>'
            f'{_ACT_ICONS.get(c["label"], "")}{esc(c["label"])}</button>')


def _job_row(j: dict[str, Any], th: dict[str, int], i: int, prefix: str, app: bool = False) -> str:
    """One line of actions: the step that moves the job on, the thing opened most, and a menu for the rest."""
    removed = j.get("removed")
    line, menu = [], []
    commands = list(j["commands"])
    for n, c in enumerate(commands):
        if c["label"] == "Mark no reply":
            line.append(_command_button(c, prefix, app, "needs-js attn"))
        elif n == 0:
            line.append(_command_button(c, prefix, app, "needs-js primary"))
        else:
            menu.append(_command_button(c, prefix, app, "item needs-js"))
    live = not removed and j["group"] != "dropped"
    if live and app and j["group"] == "applied" and _SAFE_KEY.fullmatch(j["key"]):
        line.append(_mark_menu(j["key"], j["status"], bool(j["applied_at"])))
    if live and j["pdf"]:
        line.append(_link(j, "pdf", "PDF", app))
    if live and j["url"]:   # where the user applies and uploads the PDF
        if j["pdf"]:
            menu.insert(0, _link(j, "url", "Open posting", app, "btn item"))
        else:
            line.append(_link(j, "url", "Posting", app))
    if live and j.get("folder"):
        menu.append(_link(j, "folder", "Open folder", app, "btn item folder"))
    if live and app and j["group"] == "ready" and _SAFE_KEY.fullmatch(j["key"]):
        menu.append(_mark_menu(j["key"], j["status"], bool(j["applied_at"])))
    if live and _SAFE_KEY.fullmatch(j["key"]):
        if menu:
            menu.append('<hr>')
        menu.append(_command_button({"label": "Remove", "command": f"jobinthebag remove {j['key']}"},
                                    prefix, app, "item danger needs-js"))
    if j["status"] == "applied" and not j.get("followup") and not removed and not app:
        line.append('<span class="muted small">Waiting for a reply</span>')
    acts = line + ([f'<details class="more"><summary aria-label="More actions" title="More actions">'
                    f'{_svg(_DOTS)}</summary><div class="menu">{"".join(menu)}</div></details>'] if menu else [])
    tag = _TAG.get(j["status"], "")
    if j["url"] and app:   # the job title opens the posting
        role = f'<button type="button" class="role" data-url="{esc(j["url"])}">{esc(j["role"])}</button>'
    elif j["url"]:
        role = (f'<a class="role" href="{esc(j["url"])}" target="_blank" rel="noopener noreferrer">'
                f'{esc(j["role"])}</a>')
    else:
        role = f'<div class="muted">{esc(j["role"])}</div>'
    folder_attr = (' data-folder="1" title="Double-click to open the folder"'
                   if j.get("folder") and not removed and j["group"] != "dropped" else "")
    search = f"{j['company']} {j['role']}".lower()
    hidden = " hidden" if j["group"] == "dropped" else ""
    score = -1 if j["score"] is None else j["score"]
    details = ""
    if j.get("details"):
        cls = "muted small stale" if j.get("stale") else "muted small"
        tip = ' title="Old posting: it may have closed"' if j.get("stale") else ""
        details = f'<div class="{cls}"{tip}>{esc(j["details"])}</div>'
    return (f'<tr class="job{" removed" if removed else ""}" data-removed="{1 if removed else 0}" '
            f'data-group="{esc(j["group"])}" data-status="{esc(j["label"])}" data-search="{esc(search)}" data-i="{i}" '
            f'data-score="{esc(score)}" data-found="{esc(j["found_at"])}" '
            f'data-company="{esc((j["company"] or "").lower())}" data-followup="{1 if j.get("followup") else 0}"'
            f'{folder_attr}'
            f'{hidden}>'
            f'<td><div class="company">{esc(j["company"] or "(no company)")}</div>'
            f'{role}{details}</td>'
            f'<td>{_score_badge(j["score"], th)}</td>'
            f'<td><span class="tag {tag}">{esc(j["label"])}</span><div class="muted small">{esc(j["note"])}</div></td>'
            f'<td><div class="acts">{"".join(acts)}</div></td></tr>')


def _status_menu(jobs: list[dict[str, Any]]) -> str:
    """The Status menu: only labels that live jobs have, in pipeline order, with counts."""
    counts = Counter(j["label"] for j in jobs if not j["removed"])
    known = list(dict.fromkeys(STATUS_LABELS.values()))
    labels = [x for x in known if x in counts] + sorted(x for x in counts if x not in known)
    opts = "".join(f'<option value="{esc(x)}">{esc(x)} ({counts[x]})</option>' for x in labels)
    return f'<select id="status" aria-label="Filter by status"><option value="">Any status</option>{opts}</select>'


def render(data: dict[str, Any], app: bool = False, setup: str = "") -> str:
    """The page. `setup` is the checklist the app shows at the top until the first-time setup is finished."""
    t, th = data["tiles"], data["thresholds"]
    gaps_state = data.get("gaps") or {"open": 0, "due": False}
    need = sum(g["count"] for g in data["todo"]) + (1 if gaps_state["due"] else 0)
    heading = (esc("You are almost ready.") if setup and not need else esc("Nothing needs you right now.") if not need else
               esc(f"{need} {'thing needs' if need == 1 else 'things need'} you ") + '<span class="accent">today.</span>')
    sub = [f"Updated {_updated(data['updated'])}" + (f" after run {data['run_id']}" if data["run_id"] else "")]
    if data["synced_at"]:
        sub.append(f"applications synced from email {_updated(data['synced_at'])}")
    rate = "None yet" if t["response_rate"] is None else f"{t['response_rate'] * 100:.0f}%"
    rate_note = f", {t['responded']} of {t['applied']}" if t["applied"] else ""
    tiles = [(t["ready"], "Ready to send"),
             (t["applied"], "Applied" + (f", {t['from_email']} found in email" if t["from_email"] else "")),
             (rate, f"Response rate{rate_note}"), (t["interviews"], "Interviews")]
    def tile_cls(i: int, n: Any) -> str:
        if n in (0, "0%", "None yet"):
            return "tile zero"
        return "tile hero" if i == 0 else "tile"
    tile_html = "".join(f'<div class="{tile_cls(i, n)}"><div class="num">{esc(n)}</div>'
                        f'<div class="lab">{esc(label)}</div></div>' for i, (n, label) in enumerate(tiles))
    todo_html = ""
    gap_html = _gaps_row(gaps_state) if gaps_state["open"] else ""
    if data["todo"] or gap_html:
        todo_html = '<section class="card" id="todo"><h2>Your to-do</h2>' + gap_html + "".join(
            _todo_row(g) for g in data["todo"]) + "</section>"
    last, stages = len(data["funnel"]) - 1, []
    for i, (name, n) in enumerate(data["funnel"]):   # a funnel shape: each stage a step narrower
        name = "resume made" if name == "resumes made" and n == 1 else name
        cls = "pbar" + (" last" if i == last else "") + (" zero" if not n else "")
        stages.append(f'<div class="prow"><div class="{cls}" style="width:{100 - 10 * i}%">'
                      f'<strong>{esc(n)}</strong> {esc(name)}</div></div>')
    pipe_html = ('<section class="card" aria-label="Pipeline"><h2>Pipeline</h2>' + "".join(stages) + "</section>")
    top_html = f'<div class="duo">{todo_html}{pipe_html}</div>' if todo_html else pipe_html
    chips = "".join(f'<button type="button" class="chip" data-filter-chip="{f}" aria-pressed="{"true" if f == "all" else "false"}">'
                    f'{esc(label)} <span class="n"></span></button>' for f, label in _FILTERS)
    sorts = "".join(f'<option value="{v}">{esc(label)}</option>' for v, label in _SORTS)
    rows = "".join(_job_row(j, th, i, data["command_prefix"], app) for i, j in enumerate(data["jobs"]))
    footer = ("Buttons here run on this computer. Steps that need Claude copy a command to paste in Claude."
              if app else
              f'Read-only page. Changes happen in the terminal; run <code>{esc(data["command_prefix"])} dashboard</code>'
              " to refresh it.")
    scout = '<button type="button" data-cmd="/jobinthebag:scout">Run scout</button>' if app and not setup else ""
    app_script = f"<script>{_APP_SCRIPT}</script>\n" if app else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobInTheBag dashboard</title>
<script>try{{var t=localStorage.getItem('jobinthebag-theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}</script>
<style>{_CSS}</style>
</head>
<body>
<main>
<header>
<div><h1>{heading}</h1>
<div class="muted small">{esc(f" {DOT} ".join(sub))}</div></div>
<div class="acts">{scout}<button type="button" id="theme" class="needs-js" aria-label="Colour theme">Theme: Auto</button></div>
</header>
{setup}
<section class="tiles" aria-label="Summary">{tile_html}</section>
{top_html}
<section id="jobs" aria-label="Jobs">
<h2>Jobs</h2>
<div class="bar needs-js">{chips}{_status_menu(data["jobs"])}<select id="sort" aria-label="Sort jobs">{sorts}</select><input type="search" id="q" placeholder="Search company or role" aria-label="Search company or role"></div>
<div class="tablewrap"><table>
<thead><tr><th>Job</th><th>Fit</th><th>Status</th><th>Next step</th></tr></thead>
<tbody>{rows}</tbody>
</table></div>
<p id="empty" class="muted" hidden>No jobs match.</p>
<nav id="pager" class="needs-js" aria-label="Pages"><button type="button" id="prev">Previous</button>
<span id="pageinfo" class="muted small" aria-live="polite"></span><button type="button" id="next">Next</button>
<select id="size" aria-label="Jobs per page"><option value="10">10 per page</option><option value="25">25 per page</option><option value="50">50 per page</option></select></nav>
<p id="copied" role="status" aria-live="polite"></p>
<input id="cmdbox" readonly hidden aria-label="Command to copy">
</section>
<p class="muted small">{footer}</p>
</main>
<script type="application/json" id="jobs-data">{_json_block(data)}</script>
<script>{_SCRIPT}</script>
{app_script}</body>
</html>
"""


def build(conn: sqlite3.Connection, home: Path, profile: Profile, now: datetime) -> str:
    return render(collect(conn, home, profile, now))


APP_VIEWS = ("jobs", "preferences", "bullets", "facts", "gaps")   # the tabs; the first-time setup is a view of its own


def app_payload(home: Path, now: datetime | None = None, view: str = "jobs") -> dict[str, Any]:
    """What `jobinthebag dashboard --app` prints for the desktop app: one tab's page in app mode and where the
    output folder is (Open PDF paths are relative to it). Without a profile every view is "setup"."""
    from jobinthebag import mydata, setupedit, setuppage  # they build on this module
    home = Path(home)
    now = db.to_utc(now) if now else db.utcnow()
    with contextlib.suppress(JobInTheBagError, OSError, sqlite3.Error):
        mydata.tidy(home, now)      # puts right a clear or restore that was stopped half way
    done, more = setupedit.done(home), {}
    if view == "setup" or not done["preferences"]:
        kept = [] if done["preferences"] else mydata.backups(home)
        view, page = "setup", setuppage.render(setupedit.current(home) | {"backups": kept})
        more = {"profile": done["preferences"], "prompt": setupedit.PROMPT}
    elif view in ("bullets", "facts", "gaps") and not done["resume"] and not (bullets_path(home).is_file() and facts_path(home).is_file()):
        page = setuppage.first(view)
    elif view == "preferences":
        from jobinthebag import prefspage, profileedit
        page = prefspage.render(profileedit.current(home), mydata.current(home, now))
    elif view == "bullets":
        from jobinthebag import bulletedit, bulletspage
        page = bulletspage.render(bulletedit.current(home))
    elif view == "facts":
        from jobinthebag import factsedit, factspage
        page = factspage.render(factsedit.current(home))
    elif view == "gaps":
        from jobinthebag import gapsedit, gapspage
        page = gapspage.render(gapsedit.current(home, now))
    else:
        profile = load_profile(home)
        conn = db.connect(db_path(home))
        try:
            note = mydata.other_resume(conn) and ('<p class="muted small" id="other-resume">Some jobs here were scored against another resume, '
                                                  "not the one you have now. Their scores may be off.</p>")
            page = render(collect(conn, home, profile, now), app=True, setup=setuppage.checklist(done) + (note or ""))
        finally:
            conn.close()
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
