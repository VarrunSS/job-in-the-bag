"""The "Your data" card at the end of the Preferences page: clear your profile or everything, and the backups.

It only asks. The app checks each request, confirms a restore or a delete in its own window, and runs
`jobinthebag data`."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard
from jobinthebag.dashboard import esc

CSS = """
#data{margin:0 0 18px}
#data h3{font-size:14px;margin:22px 0 0}
#data .line{display:flex;gap:10px 16px;align-items:center;flex-wrap:wrap;padding:14px 0;border-top:1px solid var(--line)}
#data h2+p{margin:0 0 14px}
#data h3+.line{border-top:0}
#data .line:last-child{padding-bottom:0}
#data .line>div:first-child{flex:1 1 240px;min-width:0;overflow-wrap:anywhere}
#data .line p{margin:0}
.btns{display:flex;gap:8px;flex-wrap:wrap}
button.away{color:var(--bad)}
button.solid{color:#fff;background:#b42318;border-color:transparent}
button.solid:hover{color:#fff;filter:brightness(1.1)}
dialog{width:min(480px,calc(100vw - 32px));border:1px solid var(--line);border-radius:16px;padding:22px;background:var(--card);
color:var(--text);box-shadow:var(--shadow)}
dialog::backdrop{background:rgba(10,12,28,.5)}
dialog h2{margin:0 0 8px}
dialog p{margin:0 0 10px;overflow-wrap:anywhere}
dialog ul{margin:0 0 12px;padding-left:20px}
dialog label{display:block;font-weight:600;font-size:14px;margin:0 0 6px}
dialog input{font:inherit;width:100%;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
#clearmsg{min-height:24px;margin:6px 0 10px;color:var(--bad);font-weight:600}
"""

SCRIPT = """
(function(){
var data=JSON.parse(document.getElementById('mydata').textContent),box=document.getElementById('clearbox');
var word=document.getElementById('clearword'),msg=document.getElementById('clearmsg'),kind='',from=null;
function send(m){m.jitb=1;m.type='data';try{parent.postMessage(m,'*');}catch(e){}}
function say(text){msg.textContent=text;}
function open(what,button){
  kind=what;from=button;say('');word.value='';
  document.getElementById('cleartitle').textContent=what==='all'?'Clear everything?':'Clear your profile?';
  var list=document.getElementById('clearlist');list.textContent='';
  data.clear[what].forEach(function(t){var li=document.createElement('li');li.textContent=t;list.appendChild(li);});
  var stays=(what==='all'?(data.key?'Your Reed key is deleted, and is not in the backup. ':''):'Your jobs and the resumes made for them stay. ')+(data.outside.length?'These stay too, as they are not in your profile folder: '+data.outside.join(', ')+'. ':'')+
    (document.getElementById('savebar').hidden?'':'Your unsaved changes on this page are lost.');
  document.getElementById('clearstays').textContent=stays;
  box.showModal();word.focus();
}
function clear(){
  if(word.value.trim().toUpperCase()!=='CLEAR'){say('Type CLEAR first.');word.focus();return;}
  say('');send({act:'clear',what:kind});
}
document.querySelectorAll('[data-clear]').forEach(function(b){b.onclick=function(){
  if(data.running){document.getElementById('datamsg').textContent='A scout run is not finished. Let it finish in Claude, then choose Refresh.';return;}
  open(b.getAttribute('data-clear'),b);};});
document.querySelectorAll('[data-act]').forEach(function(b){b.onclick=function(){
  send({act:b.getAttribute('data-act'),id:b.getAttribute('data-id')});};});
document.getElementById('clearyes').onclick=clear;
document.getElementById('clearno').onclick=function(){box.close();};
box.addEventListener('close',function(){if(from)from.focus();});
word.addEventListener('input',function(){say('');});
word.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();clear();}});
window.addEventListener('message',function(e){
  if(e.source===parent&&e.data&&e.data.jitb===1&&e.data.type==='data'&&box.open)say(String(e.data.error||'Something went wrong.'));
});
})();
"""


def size(n: int) -> str:
    return f"{max(1, round(n / 1024)):,} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:,.0f} MB"


def _backup(b: dict[str, Any]) -> str:
    ref = f'data-id="{esc(b["id"])}" aria-label="%s the backup from {esc(b["when"])}"'
    holds = f": {b['holds']}" if b["holds"] else ""
    return (f'<div class="line"><div><p>{esc(b["when"])}</p><p class="muted small">{esc(b["what"] + holds)} ({size(b["size"])})</p></div>'
            f'<div class="btns"><button type="button" data-act="restore" {ref % "Restore"}>Restore</button>'
            f'<button type="button" class="away" data-act="delete" {ref % "Delete"}>Delete for good</button></div></div>')


def card(state: dict[str, Any]) -> str:
    """For `mydata.current(home)`: the card, its question and its data."""
    kept = "".join(_backup(b) for b in state["backups"])
    data = dashboard._json_block({k: state[k] for k in ("clear", "outside", "running", "key")})
    return f"""<section class="card" id="data"><h2>Your data</h2>
<p class="muted small">Clearing makes a backup on this computer first, so you can bring it back.</p>
<div class="line"><div><p>Clear my profile</p><p class="muted small">Preferences, resume, bullets, facts and gap answers. Your jobs stay.</p></div>
<button type="button" class="away" data-clear="profile">Clear my profile...</button></div>
<div class="line"><div><p>Clear everything</p><p class="muted small">Your profile, your jobs and the resumes made for them.</p></div>
<button type="button" class="away" data-clear="all">Clear everything...</button></div>
<p id="datamsg" role="status"></p>
{kept and f"<h3>Backups</h3>{kept}"}</section>
<dialog id="clearbox" aria-labelledby="cleartitle"><h2 id="cleartitle"></h2><p>This will be moved to a backup:</p><ul id="clearlist"></ul>
<p class="muted small" id="clearstays"></p>
<label for="clearword">Type CLEAR to go on</label><input type="text" id="clearword" autocomplete="off" spellcheck="false" aria-describedby="clearmsg">
<p id="clearmsg" role="status" aria-live="polite"></p>
<div class="btns"><button type="button" class="solid" id="clearyes">Back up and clear</button><button type="button" id="clearno">Cancel</button></div></dialog>
<script type="application/json" id="mydata">{data}</script>"""
