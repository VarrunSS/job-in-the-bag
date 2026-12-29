"""The "Runs" card of the Preferences page: what happens at each score, on one line with a handle for each step, and
how much one run does.

Every handle is a range input over the whole line, so it works with the keyboard and the page's own script saves it.
The script here only keeps the handles in order, draws them, and counts the last scored jobs."""
from __future__ import annotations

from typing import Any

from jobinthebag.dashboard import esc
from jobinthebag.profileedit import FIELDS

NAMES = ("shortlist", "tailor", "auto_score", "auto_export", "fetch_per_run", "tailor_per_run")
_FROM = 40                          # the line starts here, or at 0 when a saved score is lower
_MOST = {"fetch_per_run": 50, "tailor_per_run": 10}
_HINTS = {"fetch_per_run": "The rest wait for the next run.", "tailor_per_run": "The best scores go first. More resumes per run means higher cost."}

CSS = """
.runs{--c0:var(--line);--c1:var(--warn);--c2:var(--ok);--c3:var(--accent);margin:18px 0}
.runs h3{margin:0;font-size:15px;font-weight:600}
.runs .head{display:flex;align-items:center;justify-content:space-between;gap:10px 20px;flex-wrap:wrap;margin:0 0 14px}
.runs .switch{display:flex;align-items:center;gap:10px;font-size:14px;font-weight:600}
.pins{position:relative;height:38px}
.pins[hidden]{display:none}
.pins input{position:absolute;inset:0;width:100%;height:38px;margin:0;appearance:none;background:none;outline:0;pointer-events:none}
.pins input::-webkit-slider-runnable-track{height:38px;background:none}
.pins input::-moz-range-track{height:38px;background:none}
.pins input::-webkit-slider-thumb{appearance:none;pointer-events:auto;width:38px;height:38px;border-radius:50%;background:transparent;cursor:grab}
.pins input::-moz-range-thumb{pointer-events:auto;width:38px;height:38px;border:0;border-radius:50%;background:transparent;cursor:grab}
.pin{position:absolute;top:1px;width:36px;height:36px;margin-left:-18px;border-radius:50%;display:flex;align-items:center;
justify-content:center;background:var(--c);color:var(--on-badge);font-size:15px;font-weight:700;pointer-events:none}
.pins input:hover+.pin{box-shadow:0 0 0 4px color-mix(in srgb,var(--c) 25%,transparent)}
.pins input:focus-visible+.pin{outline:2px solid var(--text);outline-offset:2px}
#line{position:relative;height:28px;margin:4px 19px;border-radius:8px;overflow:hidden;background:var(--c0)}
#line i{position:absolute;top:0;bottom:0}
#line .band{background:color-mix(in srgb,var(--c) 38%,var(--card))}
#line .mark{top:7px;bottom:7px;width:3px;margin-left:-1.5px;border-radius:2px;background:var(--text)}
.outs{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:12px 0 0;font-size:14px}
.outs div{border-top:4px solid var(--c);padding:8px 0 0}
.outs div[hidden]{display:none}
.outs b{display:block;font-size:22px;line-height:1.2}
.outs b[hidden]{display:none}
.outs span{display:block;color:var(--muted);font-size:13px}
.runs .much{border-top:1px solid var(--line);margin:20px 0 0;padding:18px 0 0}
.limits{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:18px 36px;margin:12px 0 0}
.limits .top{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
.limits label{font-weight:600;font-size:14px}
.limits output{font-size:22px;font-weight:700}
.limits input{width:100%;margin:6px 0 0;accent-color:var(--accent);cursor:pointer}
"""

# Runs inside a function that has `state`. `window.scoreline` draws; the page calls it after every change.
SCRIPT = """
var NAMES=['shortlist','tailor','auto_score'],GAP=4,line=document.getElementById('line'),scores=state.scores||[];
function el(id){return document.getElementById(id);}
var lo=Number(el('f-shortlist').min);
function part(v){return Math.min(1,Math.max(0,(v-lo)/(100-lo)));}
function inOrder(v,who){
  if(who==='shortlist'){v[0]=Math.min(v[0],100-GAP);v[1]=Math.max(v[1],v[0]+GAP);v[2]=Math.max(v[2],v[1]);}
  if(who==='tailor'){v[1]=Math.max(v[1],lo+GAP);v[0]=Math.min(v[0],v[1]-GAP);v[2]=Math.max(v[2],v[1]);}
  if(who==='auto_score'){v[2]=Math.max(v[2],lo+GAP);v[1]=Math.min(v[1],v[2]);v[0]=Math.min(v[0],v[1]-GAP);}
  return v;
}
function values(){return NAMES.map(function(n){return Number(el('f-'+n).value);});}
NAMES.forEach(function(name){
  el('f-'+name).addEventListener('input',function(){
    var was=values(),now=inOrder(was.slice(),name);
    NAMES.forEach(function(n,i){if(now[i]!==was[i])el('f-'+n).value=String(now[i]);});
    NAMES.forEach(function(n,i){if(now[i]!==was[i]&&n!==name)el('f-'+n).dispatchEvent(new Event('input',{bubbles:true}));});
    draw();
  });
});
scores.forEach(function(s){
  var mark=document.createElement('i');mark.className='mark';
  mark.style.left=s<lo?'-9px':part(s)*100+'%';line.appendChild(mark);
});
function band(n,from,to){var b=el('b'+n);b.style.left=part(from)*100+'%';b.style.width=Math.max(0,part(to)-part(from))*100+'%';}
function draw(){
  var v=values(),on=el('f-auto_export').checked,from=[0,v[0],v[1]],count=[0,0,0,0];
  v[2]=Math.max(v[2],v[1]);el('f-auto_score').value=String(v[2]);   /* the engine never exports below the resume score */
  NAMES.forEach(function(n,i){var p=el('p-'+n);p.textContent=String(v[i]);p.style.left='calc(19px + '+part(v[i])+' * (100% - 38px))';});
  band(1,v[0],v[1]);band(2,v[1],on?v[2]:100);band(3,on?v[2]:100,100);
  el('exportrow').hidden=el('o3').hidden=!on;
  scores.forEach(function(s){count[on&&s>=v[2]?3:s>=v[1]?2:s>=v[0]?1:0]++;});
  count.forEach(function(c,i){var n=el('n'+i);n.hidden=!scores.length;n.textContent=scores.length?String(c):'';});
  el('r0').textContent='Below '+v[0];
  el('r1').textContent=v[1]>v[0]?v[0]+' to '+(v[1]-1):'None';
  el('r2').textContent=!on?v[1]+' or more. You export these.':v[2]>v[1]?v[1]+' to '+(v[2]-1)+'. You export these.':'None';
  el('r3').textContent=v[2]+' or more';
  ['fetch_per_run','tailor_per_run'].forEach(function(n){el('v-'+n).textContent=el('f-'+n).value;});
}
window.scoreline=draw;
"""


def _pin(name: str, colour: int, low: int) -> str:
    return (f'<label class="sr" for="f-{name}">{esc(FIELDS[name][2])}</label><input type="range" id="f-{name}" min="{low}" max="100" step="1">'
            f'<span class="pin" id="p-{name}" style="--c:var(--c{colour})" aria-hidden="true"></span>')


def _limit(name: str, value: int) -> str:
    return (f'<div><div class="top"><label for="f-{name}">{esc(FIELDS[name][2])}</label><output id="v-{name}" for="f-{name}"></output></div>'
            f'<input type="range" id="f-{name}" min="1" max="{max(_MOST[name], int(value))}" step="1" aria-describedby="h-{name}">'
            f'<p class="hint" id="h-{name}">{_HINTS[name]}</p></div>')


def card(values: dict[str, Any], scored: int) -> str:
    low = 0 if min(values[n] for n in ("shortlist", "tailor")) < _FROM else _FROM
    outs = "".join(f'<div id="o{i}" style="--c:var(--c{i})"><b id="n{i}"></b>{name}<span id="r{i}"></span></div>'
                   for i, name in enumerate(("Skipped", "Shortlisted", "Resume written", "Written and exported")))
    counts = f"The numbers and marks are your last {scored} scored jobs. " if scored > 1 else ""
    return f"""<section class="card runs"><h2>Runs</h2>
<div class="head"><h3>What happens at each score</h3>
<div class="switch"><label for="f-auto_export">{esc(FIELDS["auto_export"][2])}</label><input type="checkbox" role="switch" id="f-auto_export" aria-describedby="h-runs"></div></div>
<div class="pins">{_pin("shortlist", 1, low)}{_pin("tailor", 2, low)}</div>
<div id="line" aria-hidden="true">{"".join(f'<i class="band" id="b{i}" style="--c:var(--c{i})"></i>' for i in (1, 2, 3))}</div>
<div class="pins" id="exportrow">{_pin("auto_score", 3, low)}</div>
<div class="outs">{outs}</div>
<p class="hint" id="h-runs">{counts}Only new resumes that pass their review are exported automatically.</p>
<div class="much"><h3>How much one run does</h3>
<div class="limits">{_limit("fetch_per_run", values["fetch_per_run"])}{_limit("tailor_per_run", values["tailor_per_run"])}</div></div>
</section>"""
