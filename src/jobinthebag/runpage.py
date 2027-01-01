"""The scout's card in the dashboard app: a section at the top of the Jobs tab and at the end of the setup.

`card` draws one state of `runshow.show`. The app fetches it and hands it to the page, which swaps it in place (SCRIPT).
A page shows it only when the app says that it knows the card, with `data-scout` on its root."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from jobinthebag import runner
from jobinthebag.dashboard import _updated, esc

SAID = '<p id="scoutsaid" class="sr" role="status" aria-live="polite"></p>'
SLOT = '<section id="scout"></section>' + SAID

CSS = """
#scout{display:none}
:root[data-scout] .noscout{display:none}
:root[data-scout] #scout:not(:empty){display:block;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin:0 0 26px}
#scout:focus{outline:0}
#scout h2{margin:0 0 2px}
#scout p{margin:0}
#scout ul{margin:10px 0;padding-left:20px}
#scout .top{display:flex;gap:10px 20px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}
#scout .txt{flex:1 1 300px;min-width:0;overflow-wrap:anywhere}
#scout .acts{flex-wrap:wrap}
#scout .note{margin-top:10px;padding:8px 12px;border-radius:10px;background:var(--warn-bg);color:var(--warn);font-size:13.5px;overflow-wrap:anywhere}
#scout .folded{display:none}
:root[data-scout=later] #scout .ask{display:none}
:root[data-scout=later] #scout .folded{display:flex}
#scout .back{display:none;margin-top:10px;font-size:14px}
:root[data-back] #scout .back{display:block}
#scout .back summary{cursor:pointer;color:var(--accent);font-weight:550;width:fit-content}
#scout .back label{display:flex;align-items:center;gap:4px 8px;padding:5px 0;width:fit-content;cursor:pointer}
#scout .back input[type=radio]{accent-color:var(--accent);margin:0;width:16px;height:16px;flex:none}
#scout .back label:last-child{flex-wrap:wrap}
#scout .back input[type=date]{font:inherit;padding:4px 10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--text)}
#scout .back fieldset{border:0;margin:6px 0 0;padding:0}
#scout ol{list-style:none;margin:16px 0 0;padding:0;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px 16px;font-size:14px}
#scout li[data-mark]{display:flex;gap:9px;color:var(--muted);line-height:1.35;overflow-wrap:anywhere}
#scout li b{display:block;font-weight:550}
#scout li small{font-size:13px}
#scout li i{flex:none;width:18px;height:18px;border:2px solid var(--line);border-radius:50%;font:700 11px/14px system-ui,sans-serif;text-align:center}
#scout [data-mark=done] i{border-color:var(--ok);color:var(--ok)}
#scout [data-mark=now] b{color:var(--text);font-weight:650}
#scout [data-mark=now] i{border-color:var(--accent)}
#scout .going [data-mark=now] i{border-color:var(--line);border-top-color:var(--accent);animation:scout 1s linear infinite}
@keyframes scout{to{transform:rotate(360deg)}}
@media (max-width:900px){#scout ol{grid-template-columns:minmax(0,1fr);gap:9px}}
@media (max-width:600px){:root[data-scout] #scout:not(:empty){padding:16px 14px}}
@media (prefers-reduced-motion:reduce){#scout .going [data-mark=now] i{animation:none;border-color:var(--accent)}}
"""

# Every button asks the app, which decides. Three only change what this page shows.
SCRIPT = """
(function(){
var rootEl=document.documentElement;
function tell(act,since){var m={jitb:1,type:'scout',act:act};if(since)m.since=since;try{parent.postMessage(m,'*');}catch(e){}}
function picked(){   /* the day to look back to; null when a date is asked for and none is there */
  var c=document.getElementById('scout'),r=c&&c.querySelector('.back input[type=radio]:checked');if(!r)return '';
  if(r.value!=='date')return r.value;
  var d=c.querySelector('.back input[type=date]');if(d.value&&d.checkValidity())return d.value;
  d.focus();if(d.reportValidity)d.reportValidity();return null;
}
document.addEventListener('input',function(e){
  var t=e.target,c=t.closest&&t.closest('.back');if(!c)return;
  if(t.type==='date')c.querySelector('input[value=date]').checked=true;
  var r=c.querySelector('input[type=radio]:checked'),v=r.value==='date'?c.querySelector('input[type=date]').value:r.value;
  document.getElementById('lookfrom').textContent=v?new Date(v+'T12:00:00').toLocaleDateString('en-GB',{day:'numeric',month:'short'}):r.value==='date'?'the date you pick':r.getAttribute('data-day');
});
function to(act){var c=document.getElementById('scout'),b=c&&c.querySelector('button[data-scout="'+act+'"]');if(b)b.focus();}
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('button[data-scout]');if(!b)return;
  var act=b.getAttribute('data-scout');
  if(act==='later'||act==='open'){rootEl.setAttribute('data-scout',act==='open'?'1':'later');to(act==='open'?'allow':'open');}
  if(act==='see'||act==='describe'){var chip=document.querySelector(act==='see'?'[data-filter-chip=run]':'[data-filter-chip=jd]'),q=document.getElementById('q');if(chip){q.value='';chip.click();chip.focus({preventScroll:true});chip.scrollIntoView({block:'start'});return;}}
  if(act==='start'){var since=picked();if(since!==null)tell(act,since);return;}
  tell(act);
});
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||m.type!=='card')return;
  var was=document.getElementById('scout'),now=new DOMParser().parseFromString(String(m.html),'text/html').getElementById('scout');
  if(!was||!now||was.outerHTML===now.outerHTML)return;
  if(was.querySelector('.back[open]')&&now.querySelector('.back'))return;   /* the user is choosing a date */
  var at=document.activeElement,inside=at&&was.contains(at),act=inside&&at.getAttribute('data-scout'),said=now.getAttribute('data-said');
  now=document.importNode(now,true);
  was.replaceWith(now);
  if(!rootEl.getAttribute('data-scout'))rootEl.setAttribute('data-scout','1');
  if(inside)((act&&now.querySelector('button[data-scout="'+act+'"]'))||now).focus({preventScroll:true});
  if(said&&said!==was.getAttribute('data-said'))document.getElementById('scoutsaid').textContent=said;
});
})();
"""

_FIX = {     # what stands in the way: the heading, how to fix it, and the buttons
    "no_profile": ("Set up your profile first", "The scout needs to know where you will work and what pays enough.", ("setup",)),
    "no_resume": ("Add your resume first", "The scout writes every resume from your own jobs, bullets and skills.", ("setup",)),
    "no_source": ("Choose where your jobs come from", "The scout reads job alert emails, company job boards or both.", ("setup",)),
    "no_claude": ("The scout needs Claude Code's command line",
                  "Install it to run the scout from this app. You can also copy the command and paste it in a Claude chat.", ("again", "guide", "copy")),
    "signed_out": ("Sign in to Claude's command line",
                   "Open a terminal, run claude and sign in. You can also copy the command and paste it in a Claude chat.", ("again", "copy")),
}
_ENDED = "Claude ended before the report was in."
_WHY = {
    "stopped": "You stopped it.",
    "limit": "Your Claude limit was reached.",
    "signed_out": "Claude is signed out. Open a terminal, run claude and sign in.",
    "offline": "There was no internet connection.",
    "no_skill": "Claude could not load JobInTheBag. Update the plugin, then try again.",
    "changed": "Your profile files changed during the run.",
}
_NOTES = {
    "mail": "Your email was not read. Connect Gmail in Claude's settings, or use the imap mode, which needs no connector.",
    "mailbox": "Your mailbox was not read. Check the password variable and the imap settings in profile.toml. The report of the run says what went wrong.",
    "source": "One of your job sources could not be read. The next run looks back far enough to make up for it.",
    "budget": "The run reached its cost limit. The jobs that are left wait for the next run.",
}
_TOOLS = {"Bash": "run another command", "PowerShell": "run another command", "Write": "write outside its folders", "Edit": "write outside its folders",
          "Read": "read outside its folders", "WebFetch": "open a web page", "WebSearch": "search the web"}
_LABELS = {"allow": "Allow and run", "later": "Not now", "open": "Run scout", "start": "Run scout", "stop": "Stop", "continue": "Continue",
           "takeover": "Take over", "pages": "Continue in Claude", "describe": "Add descriptions", "close": "Close", "again": "Try again", "see": "See this run",
           "setup": "Continue setup", "asusual": "Look back as usual", "guide": "How to install it", "copy": "Copy the command"}
_MAIN = ("allow", "open", "start", "continue", "again", "see", "setup", "describe")


def card(info: dict[str, Any]) -> str:
    """One state of the run as a section. Text that comes from a job or from Claude is only ever text."""
    body = {"first": _first, "ready": _ready, "running": _going, "quiet": _going, "elsewhere": _going, "paused": _paused, "finished": _finished,
            "blocked": _blocked}[info["state"]](info)
    now = next((i for i, s in enumerate(info["steps"], 1) if s["mark"] == "now"), 0)
    said = {"finished": "The scout is finished", "paused": "The scout stopped early"}.get(
        info["state"], f"{info['steps'][now - 1]['name']}, step {now} of {len(info['steps'])}" if now else "")
    return f'<section id="scout" tabindex="-1" aria-label="Scout" data-said="{esc(said)}">{body}</section>'


def _n(count: int, one: str, many: str = "") -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def _top(title: str, lines: list[str], acts: tuple[str, ...], cls: str = "") -> str:
    """The heading and what is under it, with the buttons beside it. `lines` are ready to go on the page."""
    text = "".join(f'<p class="muted">{line}</p>' for line in lines if line)
    first = next((a for a in acts if a in _MAIN), "")
    buttons = "".join(f'<button type="button"{" class=" + chr(34) + "primary" + chr(34) if a == first else ""} data-scout="{a}">{_LABELS[a]}</button>' for a in acts)
    return f'<div class="top{cls}"><div class="txt"><h2>{title}</h2>{text}</div>' + (f'<div class="acts">{buttons}</div>' if acts else "") + "</div>"


def _steps(info: dict[str, Any], going: bool = False) -> str:
    rows = []
    for s in info["steps"]:
        done, now = s["mark"] == "done", s["mark"] == "now"
        detail = f'<small>{esc(s["detail"])}</small>' if s["detail"] else ""
        rows.append(f'<li data-mark="{s["mark"]}"{" aria-current=" + chr(34) + "step" + chr(34) if now else ""}><i aria-hidden="true">{chr(0x2713) if done else ""}</i>'
                    f'<span><b>{esc(s["name"])}{"<span class=sr>, done</span>" if done else ""}</b>{detail}</span></li>')
    return f'<ol{" class=going" if going else ""}>{"".join(rows)}</ol>' if rows else ""


def _note(text: str) -> str:
    return f'<p class="note">{text}</p>'


def _window() -> str:
    return "" if runner.OUTLIVES else "Keep this window open while it runs."


def _first(info: dict[str, Any]) -> str:
    bill = {"plan": "It uses your Claude plan.", "key": "It uses your API key, which is billed."}.get(
        info["bill"], "It uses your Claude plan, or your API key if that is how Claude's command line is signed in.")
    asks = ("Search and read your job alert emails.", "Score jobs and write resumes in your JobInTheBag folder.", "Never applies, sends mail or signs in anywhere.")
    items = "".join(f"<li>{a}</li>" for a in asks)
    return (f'<div class="ask"><h2>Let the scout run from this app?</h2><p class="muted">It finds jobs in the background while you do something else.</p><ul>{items}</ul>'
            f'<p class="muted small">{" ".join(t for t in (bill, _window()) if t)}</p><div class="acts" style="margin-top:14px">'
            f'<button type="button" class="primary" data-scout="allow">{_LABELS["allow"]}</button>'
            f'<button type="button" data-scout="later">{_LABELS["later"]}</button></div></div>' + _top("Find new jobs", [_last(info)], ("open",), " folded"))


def _last(info: dict[str, Any]) -> str:
    last = info["last"]
    if not last:
        return "The scout has not run yet."
    found = [_n(last["new"], "new job") if last["new"] else "no new jobs"] + ([_n(last["ready"], "resume") + " written"] if last["ready"] else [])
    return f"Last run {_updated(last['when'])}: {', '.join(found)}."


def _day(text: str) -> str:
    day = date.fromisoformat(text)
    return f"{day.day} {day:%b}"


def _ready(info: dict[str, Any]) -> str:
    b = info["back"]
    if b["asked"]:
        return _top("Find new jobs", [_last(info), f"Looks for jobs since {_day(b['asked'])}, as you asked. That day is kept until everything since then was read."],
                    ("start", "asusual"))
    gap = f"{_day(b['missed'][0])} to {_day(b['missed'][1])}" if b["missed"] else ""
    lines = [_last(info), f'Looks for jobs since <span id="lookfrom">{_day(b["usual"])}</span>.' + (f" No run has read the days from {gap}." if gap else "")]
    blocked = info["walled"] and info["undescribed"]      # a Claude chat tried to read their pages
    return _top("Find new jobs", lines, ("start", "describe") if blocked else ("start",)) + _further(b, gap) + (_undescribed(info) if blocked else "")


def _further(b: dict[str, Any], gap: str) -> str:
    """The choice of an earlier day. An app that cannot pass it on does not show it."""
    days = [("", f"Since the last run, {_day(b['usual'])}")]
    if gap:
        days.append((b["missed"][0], f"Since {_day(b['missed'][0])}, to read the days that were missed"))
    days += [(b[k], f"{name}, since {_day(b[k])}") for k, name in (("week", "7 days"), ("fortnight", "14 days")) if b[k] < b["usual"]]
    rows = "".join(f'<label><input type="radio" name="back" value="{v}" data-day="{_day(v or b["usual"])}"{"" if v else " checked"}>{text}</label>' for v, text in days)
    return (f'<details class="back"><summary>Look further back</summary><fieldset aria-label="Look for jobs since">{rows}'
            f'<label><input type="radio" name="back" value="date">Since a date<input type="date" aria-label="The date" min="{b["first"]}" max="{b["today"]}"></label></fieldset>'
            '<p class="muted small">For this run only. Jobs dropped only for their age come back. Old postings may be closed, '
            'so one from over 14 days ago gets no resume by itself.</p></details>')


def _going(info: dict[str, Any]) -> str:
    if info["state"] == "elsewhere":
        lines, acts = [f"Started in a Claude chat. Last moved {_updated(info['moved'])}."], ("takeover",) if info["can_take_over"] else ()
    else:
        since = f" Looks for jobs since {_day(info['looked'])}." if info["looked"] else ""
        lines, acts = [f"Started {_updated(info['started'])}.{since} {_window()}".strip()], ("stop",)
    quiet = _note(f"Nothing has moved for {int(runner.QUIET.total_seconds()) // 60} minutes. It may be stuck.") if info["state"] == "quiet" else ""
    return _top("The scout is running", lines, acts) + _steps(info, going=info["state"] == "running") + quiet


def _paused(info: dict[str, Any]) -> str:
    at = next((s["name"] for s in info["steps"] if s["mark"] == "now"), "")
    why = _WHY.get(info["why"], _ENDED)
    if info["why"] == "limit" and _updated(info["resets"]):
        why += f" It resets {_updated(info['resets'])}."
    lines = [f"{why} It was at this step: {esc(at)}." if at else why, f"The resume for {esc(info['redo'])} will be written again." if info["redo"] else ""]
    return _top("The scout stopped early", lines, ("continue",) if info["run"] else ("again",)) + _steps(info)


def _took(seconds: int) -> str:
    minutes = round(seconds / 60)
    return "less than a minute" if seconds < 60 else _n(minutes, "minute") if minutes < 60 else f"{_n(minutes // 60, 'hour')} {_n(minutes % 60, 'minute')}"


def _undescribed(info: dict[str, Any]) -> str:
    n = info["undescribed"]
    jobs = _n(n, "job has", "jobs have") + " no description"
    why = f"{info['walled']}, so {jobs}." if info["walled"] else f"{jobs}, so {'it was' if n == 1 else 'they were'} not scored."
    return _note(f"{why} " + ("Paste it here, and the next run scores it." if n == 1 else "Paste it for the ones you like, and the next run scores them."))


def _finished(info: dict[str, Any]) -> str:
    unread = any(n["code"] in ("mail", "mailbox", "source") for n in info["notes"])
    found = [_n(info["ready"], "resume") + " written"] if info["ready"] else []
    found.append(_n(info["new"], "new job") if info["new"] else ("no" if found else "No") + " new jobs" + ("" if unread else f" since {_day(info['looked'])}" if info["looked"] else " since the last run"))
    if info["brought"]:
        found.append(_n(info["brought"], "older job") + " brought back")
    wait = 0 if info["walled"] else info["pages_waiting"]
    paste = bool(info["undescribed"]) and not wait
    notes = [_note(f"{_n(wait, 'job waits', 'jobs wait')} for {'its' if wait == 1 else 'their'} page to be read. That works only in a Claude chat.")] if wait else []
    if paste:
        notes.append(_undescribed(info))
    for n in info["notes"]:
        if n["code"] == "refused":
            what = " or ".join(dict.fromkeys(_TOOLS.get(name) or f"use {esc(name)}" for name in n["names"]))
            notes.append(_note(f"Claude was not allowed to {what}, so it went on without that."))
        elif n["code"] == "boards":
            notes.append(_note(f"Not everything could be read from {esc(' and '.join(dict.fromkeys(n['names'])))}. Job sources in Preferences says why, and the next run tries again."))
        elif n["code"] == "mail" and not re.search(r"no mail tool|connect|sign", n["why"], re.I):
            notes.append(_note(f"Your email was not read: {esc(n['why'].rstrip('.'))}. The next run looks back over those days."))
        elif n["code"] in _NOTES:
            notes.append(_note(_NOTES[n["code"]]))
    acts = (("see",) if info["jobs"] else ()) + (("pages",) if wait else ("describe",) if paste else ()) + ("close",)
    return _top("The scout is finished", [f"{', '.join(found)}. It took {_took(info['took'])}."], acts) + _steps(info) + "".join(notes)


def _blocked(info: dict[str, Any]) -> str:
    title, text, acts = _FIX.get(info["why"], _FIX["no_profile"])
    return _top(title, [text], acts)
