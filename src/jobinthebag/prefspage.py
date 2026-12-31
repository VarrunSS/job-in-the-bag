"""The Preferences page of the desktop app: a form over the search settings in profile.toml.

Like the dashboard in app mode, the page changes nothing itself. It sends what changed to its parent window,
which runs `jobinthebag profile set`, and shows the reason when a save is refused."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard, datapage, lookcard, scoreline, sourcescard
from jobinthebag.dashboard import esc
from jobinthebag.fileedit import MAX_ITEM_LENGTH
from jobinthebag.profileedit import FIELDS

_HINTS = {
    "locations": "Empty means anywhere, so remote is then always fine.",
    "remote_countries": "Empty means any country.",
    "salary_floor": "Per year. 0 means no minimum.",
    "include_titles": "A title with one of these and one of your stack words comes first.",
    "exclude_titles": "Jobs with these words in the title are dropped.",
    "exclude_languages": "A title naming one is dropped, unless it also names a stack word.",
    "blocked_companies": "Always dropped.",
    "email_on": "Claude reads the alerts from your mailbox. Turn them on at LinkedIn or Totaljobs.",
    "reed_on": "A UK job site. It searches in the places you set above.",
    "reed_searches": "One job title each, such as Senior .NET Developer. At most 10.",
    "reed_agencies": "The same job can then show more than once, from different agencies.",
    "read_pages": "Slowly, signed out of LinkedIn, and only in a Claude chat.",
    "max_age_hours": "Older jobs that are still waiting are dropped.",
}
_CARDS = (
    ("Where and what", ("locations", "remote_ok", "contracts_ok", "salary_floor", "currency")),
    ("Titles and companies", ("include_titles", "exclude_titles", "blocked_companies")),
)
_MORE = ("stack_words", "exclude_languages", "remote_countries", "max_age_hours", "read_pages")

_CSS = """
main{padding-bottom:110px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px;align-items:start;margin:22px 0 18px}
.cards .card{margin:0}
.fields{display:flex;flex-wrap:wrap;gap:18px}
.field{flex:1 1 100%;min-width:0}
.field.half{flex:1 1 130px}
.field label{display:block;font-weight:600;font-size:14px;margin:0 0 6px}
.hint{color:var(--muted);font-size:13px;margin:5px 0 0}
.field input[type=text],.field input[type=number]{font:inherit;width:100%;padding:8px 12px;border:1px solid var(--line);
border-radius:10px;background:var(--bg);color:var(--text)}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chips:not(:empty){margin:0 0 8px}
.pill{display:inline-flex;align-items:center;gap:4px;max-width:100%;padding:3px 4px 3px 12px;border-radius:999px;
background:var(--accent-bg);color:var(--accent);font-weight:550;font-size:14px;overflow-wrap:anywhere}
.pill button{width:26px;height:26px;padding:0;justify-content:center;border:0;border-radius:50%;background:none;color:inherit}
.pill button:hover{background:var(--card)}
.adder{display:flex;gap:8px}
.adder button{flex:none}
.field.switch{display:flex;align-items:center;justify-content:space-between;gap:4px 12px;flex-wrap:wrap}
.field.switch label{margin:0}
.field.switch .hint{flex:1 1 100%;margin:0}
.switch input{appearance:none;flex:none;width:44px;height:26px;margin:0;border-radius:999px;background:var(--muted);cursor:pointer;
position:relative;transition:background .15s}
.switch input::after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;
transition:transform .15s}
.switch input:checked{background:#4f46e5}
.switch input:checked::after{transform:translateX(18px)}
@media (prefers-reduced-motion: reduce){.switch input,.switch input::after{transition:none}}
details.card summary{cursor:pointer;font-size:16px;font-weight:650}
details.card[open] summary{margin:0 0 16px}
#savebar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);box-shadow:var(--shadow)}
#savebar[hidden]{display:none}
#savebar div{max-width:1120px;margin:0 auto;padding:12px 20px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
#savemsg{flex:1 1 240px;font-weight:600}
#savemsg.bad{color:var(--bad)}
"""

_SCRIPT = """
(function(){
var state=JSON.parse(document.getElementById('state').textContent),saved=state.values,now={},saving=false;
var form=document.getElementById('prefs'),bar=document.getElementById('savebar'),msg=document.getElementById('savemsg');
function el(name){return document.getElementById('f-'+name);}
function send(m){m.jitb=1;try{parent.postMessage(m,'*');}catch(e){}}
function same(a,b){return JSON.stringify(a)===JSON.stringify(b);}
function label(name){return document.querySelector('label[for="f-'+name+'"]').textContent;}
function changed(){return Object.keys(saved).filter(function(n){return !same(now[n],saved[n]);});}
function lists(){return Object.keys(saved).filter(function(n){return Array.isArray(saved[n]);});}
function show(){
  var c=changed(),n=c.filter(function(k){return k!=='own'||c.indexOf('look')<0;}).length+lists().filter(function(l){return el(l).value.trim();}).length;   /* a new file and its choice are one; typed, not added yet */
  bar.hidden=!n;msg.className='';msg.textContent=n===1?'1 unsaved change':n+' unsaved changes';
  send({type:'dirty',value:n>0});
  window.scoreline();window.look();window.places();
}
function focus(name){var d=el(name).closest('details');if(d)d.open=true;el(name).focus();}
function refuse(text){bar.hidden=false;msg.className='bad';msg.textContent='Not saved: '+text;}
function chips(name){
  var box=document.getElementById('c-'+name);box.textContent='';
  now[name].forEach(function(word,i){
    var s=document.createElement('span'),b=document.createElement('button');
    s.className='pill';s.textContent=word;b.type='button';b.textContent='\\u00d7';b.setAttribute('aria-label','Remove '+word);
    b.onclick=function(){now[name].splice(i,1);chips(name);show();el(name).focus();};
    s.appendChild(b);box.appendChild(s);
  });
}
function add(name){
  var input=el(name),word=input.value.trim();input.value='';
  if(word&&!now[name].some(function(w){return w.toLowerCase()===word.toLowerCase();})){now[name].push(word);chips(name);}
  show();
}
function fill(){
  Object.keys(saved).forEach(function(name){
    var v=saved[name],input=el(name);now[name]=Array.isArray(v)?v.slice():v;
    if(Array.isArray(v)){input.value='';chips(name);}
    else if(typeof v==='boolean')input.checked=v;
    else input.value=v;
  });
  show();
}
Object.keys(saved).forEach(function(name){
  var v=saved[name],input=el(name);
  if(Array.isArray(v)){
    input.addEventListener('keydown',function(e){if(e.key==='Enter'&&input.value.trim()){e.preventDefault();add(name);}});
    input.addEventListener('input',show);
    input.addEventListener('change',function(){add(name);});
    document.getElementById('a-'+name).onclick=function(){add(name);input.focus();};
  }else if(typeof v==='boolean')input.addEventListener('change',function(){now[name]=input.checked;show();});
  else input.addEventListener('input',function(){
    now[name]=typeof v==='number'?(input.value===''||!isFinite(input.value)?null:Number(input.value)):input.value;show();});
});
function busy(on){saving=on;form.inert=on;}
/* Not a form submit: the app's frame is sandboxed without allow-forms, so a submit never happens there. */
function save(){
  if(saving)return;
  lists().forEach(add);
  var names=changed(),changes={},empty=names.filter(function(n){return now[n]===null;})[0];
  if(!names.length)return;
  if(empty){refuse(label(empty)+' needs a number.');focus(empty);return;}
  names.forEach(function(n){changes[n]=now[n];});
  busy(true);msg.className='';msg.textContent='Saving...';
  send({type:'save',what:'preferences',data:{base:state.base,changes:changes}});
}
document.getElementById('save').onclick=save;
form.addEventListener('keydown',function(e){
  if(e.key==='Enter'&&!e.defaultPrevented&&e.target.matches('input:not([type=checkbox])')){e.preventDefault();save();}
});
document.getElementById('discard').onclick=fill;
var undo=document.getElementById('undo');
if(undo)undo.onclick=function(){send({type:'undo',what:'preferences'});};
window.addEventListener('message',function(e){
  if(e.source!==parent||!e.data||e.data.jitb!==1||e.data.type!=='saved')return;
  busy(false);
  if(e.data.ok===false){refuse(String(e.data.error||'something went wrong.'));document.getElementById('save').focus();}
});
fill();
})();
"""


def _field(name: str, value: Any) -> str:
    label = f'<label for="f-{name}">{esc(FIELDS[name][2])}</label>'
    hint = f'<p class="hint" id="h-{name}">{esc(_HINTS[name])}</p>' if name in _HINTS else ""
    ref = f' aria-describedby="h-{name}"' if hint else ""
    if isinstance(value, bool):
        return f'<div class="field switch">{label}<input type="checkbox" role="switch" id="f-{name}"{ref}>{hint}</div>'
    if isinstance(value, list):
        return (f'<div class="field">{label}<div class="chips" id="c-{name}"></div><div class="adder">'
                f'<input type="text" id="f-{name}" maxlength="{MAX_ITEM_LENGTH}" autocomplete="off"{ref}>'
                f'<button type="button" id="a-{name}" aria-label="Add to {esc(FIELDS[name][2])}">+ Add</button>'
                f"</div>{hint}</div>")
    kind = 'type="text" maxlength="3" autocomplete="off"' if isinstance(value, str) else 'type="number" min="0" step="any"'
    return f'<div class="field half">{label}<input {kind} id="f-{name}"{ref}>{hint}</div>'


def render(state: dict[str, Any], mine: dict[str, Any] | None = None) -> str:
    """The page for `profileedit.current(home)` and, for the "Your data" card, `mydata.current(home)`. The values reach it as JSON and are set as text, never as HTML."""
    values = state["values"]

    def fields(names: tuple[str, ...]) -> str:
        return f'<div class="fields">{"".join(_field(n, values[n]) for n in names)}</div>'

    cards = "".join(f'<section class="card"><h2>{esc(title)}</h2>{fields(names)}</section>' for title, names in _CARDS)
    undo = '<button type="button" id="undo">Undo last save</button>' if state["can_undo"] else ""
    card, script = (datapage.card(mine), datapage.SCRIPT) if mine else ("", "")
    data = dashboard._json_block({"base": state["base"], "values": values, "scores": state["scores"], "look": state["look"], "sources": state["sources"]})
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{dashboard.CSP}">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobInTheBag preferences</title>
<style>{dashboard._CSS}{_CSS}{scoreline.CSS}{lookcard.CSS}{sourcescard.CSS}{datapage.CSS}</style>
</head>
<body>
<main>
<header><div><h1>Preferences</h1>
<div class="muted small">What to look for. Changes apply from the next scout run.</div></div>{undo}</header>
<div id="prefs">
<div class="cards">{cards}</div>
{sourcescard.card(values, _field)}
{scoreline.card(values, len(state["scores"]))}
{lookcard.card(values, state["look"])}
<details class="card"><summary>More</summary>{fields(_MORE)}</details>
<div id="savebar" hidden><div><span id="savemsg" role="status" aria-live="polite"></span>
<button type="button" id="discard">Discard</button><button type="button" class="primary" id="save">Save changes</button></div></div>
</div>
{card}
</main>
<script type="application/json" id="state">{data}</script>
<script>(function(){{var state=JSON.parse(document.getElementById('state').textContent);{scoreline.SCRIPT}}})();
(function(){{{lookcard.SCRIPT}}})();
(function(){{{sourcescard.SCRIPT}}})();
{_SCRIPT}{script}</script>
</body>
</html>
"""
