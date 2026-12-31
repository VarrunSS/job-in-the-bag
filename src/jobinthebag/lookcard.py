"""The "Resume look" card on the Preferences page: colour, font and spacing, or the look of a Word file, with a sample that
changes as you pick.

The sample takes its sizes from resume/look.py, as the resumes do. The choices are kept in hidden fields, so that the page
saves them like every other preference. The app has the engine read a Word file, and the card gets back only its look."""
from __future__ import annotations

import json
from typing import Any

from jobinthebag.dashboard import esc
from jobinthebag.profileedit import FIELDS
from jobinthebag.resume.look import COLORS, FONTS, SPACINGS, Look

NAMES = ("color", "font", "spacing")
_CHOICES = {"color": tuple(COLORS), "font": FONTS, "spacing": SPACINGS}

CSS = """
.looks{margin:0 0 18px}
.looks .two{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:22px;align-items:start}
.looks .pick1{margin:0 0 18px}
.looks .name1{display:block;font-weight:600;font-size:14px;margin:0 0 8px}
.looks .opts{display:flex;flex-wrap:wrap;gap:8px}
.looks .opts label{position:relative;display:inline-flex;align-items:center;gap:8px;min-height:38px;padding:0 14px;border:1px solid var(--line);
border-radius:10px;background:var(--bg);font-size:14px;cursor:pointer}
.looks .opts input{position:absolute;inset:0;margin:0;opacity:0;cursor:pointer}
.looks .opts label:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent);font-weight:600}
.looks .opts label:has(input:focus-visible){outline:2px solid var(--accent);outline-offset:2px}
.looks .dot1{width:16px;height:16px;border-radius:50%;border:1px solid var(--line)}
#paper{background:#fff;border:1px solid var(--line);border-radius:6px}
#paper>div{padding:20px 22px;font-family:var(--font);font-size:var(--size-base);line-height:var(--line);color:var(--text)}
#paper .top1{text-align:var(--name-align);font-size:var(--size-label)}
#paper b.n{display:block;font-family:var(--heading-font);font-size:var(--size-name);font-weight:var(--name-weight);text-transform:var(--name-caps);line-height:1.2;color:var(--name-color);padding-bottom:var(--name)}
#paper .s{font-family:var(--heading-font);font-weight:var(--section-weight);font-size:var(--size-section);text-transform:var(--section-caps);text-align:var(--section-align);
color:var(--accent);border-top:var(--rule-above);border-bottom:var(--rule-below);margin:var(--section-before) 0 var(--section-after)}
#paper .e{display:flex;flex-wrap:wrap;justify-content:space-between;column-gap:8pt;font-weight:var(--entry-weight);color:var(--entry-color);padding:0 0 var(--entry-after)}
#paper .e+ul+.e{padding-top:var(--entry-before)}
#paper .e span{font-weight:400;font-size:var(--size-dates);color:var(--muted)}
#paper .below .e span{flex:1 1 100%}
#paper ul{margin:0;padding:0 0 0 14pt;list-style-type:var(--marker)}
#paper li{padding-bottom:var(--bullet)}
.looks [hidden]{display:none!important}
.looks .drop1{border:1.5px dashed var(--muted);border-radius:12px;padding:22px 16px;text-align:center}
.looks .drop1.over{border-color:var(--accent);background:var(--accent-bg)}
.looks .drop1 p{margin:0 0 12px}
.looks .file1{display:flex;flex-wrap:wrap;align-items:center;gap:8px;border:1px solid var(--line);border-radius:10px;padding:8px 8px 8px 14px}
.looks .file1 b{flex:1 1 140px;min-width:0;overflow-wrap:anywhere;font-weight:600}
.looks dl{display:grid;grid-template-columns:84px minmax(0,1fr);gap:7px 12px;font-size:14px;margin:16px 0}
.looks dt{color:var(--muted)}
.looks dd{margin:0;overflow-wrap:anywhere}
.looks dd i{display:inline-block;width:13px;height:13px;border-radius:50%;border:1px solid var(--line);margin-right:7px;vertical-align:-2px}
.looks ul.says{margin:0 0 14px;padding:10px 14px 10px 30px;border-radius:10px;background:var(--accent-bg);font-size:13.5px;line-height:1.5}
.looks ul.says li+li{margin-top:5px}
#lookmsg{margin:10px 0 0;font-size:14px;font-weight:600}
#lookmsg:empty{display:none}
#lookmsg.bad{color:var(--bad)}
"""

SCRIPT = """
var LOOKS=__LOOKS__,own=JSON.parse(document.getElementById('state').textContent).look,seen={},panel='',last='',asked=0,timer=0;
if(own.file)seen[own.file.own]=own.file;
function at(id){return document.getElementById(id);}
var paper=document.querySelector('#paper>div'),names=['color','font','spacing'];
function field(n){return document.getElementById('f-'+n);}
function picks(n){return [].slice.call(document.querySelectorAll('input[name="look-'+n+'"]'));}
window.look=function(){
  names.forEach(function(n){picks(n).forEach(function(r){r.checked=r.value===field(n).value;});});
  var kind=field('look').value,file=seen[field('own').value];
  if(kind!==last){last=panel=kind;}
  picks('look').forEach(function(r){r.checked=r.value===panel;});
  ['builtin','file','word'].forEach(function(k){at('p-'+k).hidden=k!==panel;});
  at('nofile').hidden=!!file;at('afile').hidden=!file;
  if(file)describe(file);
  at('paper').hidden=panel==='word';
  var hex=(picks('color').filter(function(r){return r.checked;})[0]||{dataset:{}}).dataset.hex||'#111111',mine=panel==='file'&&file;
  paper.className=mine&&!file.beside?'below':'';
  paper.style.cssText=mine?file.css:(LOOKS[field('font').value+' '+field('spacing').value]||'')+'--accent:'+hex+';--name-color:'+hex+';--rule-below:0.75pt solid '+hex;
};
function put(name,value){field(name).value=value;field(name).dispatchEvent(new Event('input'));}
function node(tag,text){var n=document.createElement(tag);n.textContent=text||'';return n;}
function describe(file){
  at('filename').textContent=file.file;
  var list=at('found1'),says=at('says1');list.textContent='';says.textContent='';
  file.rows.forEach(function(r){
    var d=node('dd');
    if(r.color){var dot=node('i');dot.style.background='#'+r.color;d.appendChild(dot);}
    d.appendChild(node('span',r.text));list.appendChild(node('dt',r.label));list.appendChild(d);
  });
  file.says.forEach(function(t){says.appendChild(node('li',t));});
  says.hidden=!file.says.length;
}
function tell(text,bad){at('lookmsg').textContent=text;at('lookmsg').className=bad?'bad':'';}
function over(){clearTimeout(timer);asked++;}      /* an answer to what was asked before no longer counts */
function take(file){
  if(!file)return;
  if(/\\.pdf$/i.test(file.name)){tell('A PDF does not say enough about its look. Choose the Word file it was made from.',1);return;}
  if(/\\.doc$/i.test(file.name)){tell('That is an old Word format. In Word, save it as a .docx, then choose that.',1);return;}
  if(!/\\.(docx|dotx|docm)$/i.test(file.name)){tell('Choose a Word file (.docx).',1);return;}
  if(file.size>10e6){tell('That file is larger than 10 MB.',1);return;}
  over();var id=asked;tell('Reading the look of '+file.name+'...');
  file.arrayBuffer().then(function(b){
    if(id!==asked)return;
    parent.postMessage({jitb:1,type:'look',id:id,name:file.name,data:b},'*');
    timer=setTimeout(function(){if(id===asked){over();tell('The app did not answer. Update JobInTheBag and open the app again, then try once more.',1);}},60000);
  },function(){if(id===asked)tell('That file could not be read.',1);});
}
window.addEventListener('message',function(e){
  var m=e.data;
  if(e.source!==parent||!m||m.jitb!==1||m.id!==asked||!(m.type==='look'||m.type==='failed'))return;
  over();
  if(m.type==='failed'){tell(String(m.error||'Something went wrong.'),1);return;}
  tell('');seen[m.look.own]=m.look;field('own').value=m.look.own;put('look','file');put('own',m.look.own);
});
picks('look').forEach(function(r){r.addEventListener('change',function(){
  tell('');panel=r.value;
  if(panel==='file'&&!field('own').value)window.look();       /* there is nothing to save yet */
  else{last=panel;put('look',panel);}
});});
['pick1','pick2'].forEach(function(id){at(id).onclick=function(){at('lookfile').click();};});
at('lookfile').addEventListener('change',function(){take(at('lookfile').files[0]);at('lookfile').value='';});
at('unpick').onclick=function(){over();tell('');put('own','');if(field('look').value==='file'){last='builtin';put('look','builtin');}panel='file';window.look();at('pick1').focus();};
var zone=at('p-file');
zone.addEventListener('dragover',function(e){e.preventDefault();at('nofile').className='drop1 over';});
zone.addEventListener('dragleave',function(){at('nofile').className='drop1';});
zone.addEventListener('drop',function(e){e.preventDefault();at('nofile').className='drop1';take(e.dataTransfer.files[0]);});
names.forEach(function(n){picks(n).forEach(function(r){r.addEventListener('change',function(){
  field(n).value=r.value;field(n).dispatchEvent(new Event('input'));});});});
""".replace("__LOOKS__", json.dumps({f"{f} {s}": Look("black", f, s).css() for f in FONTS for s in SPACINGS}).replace("<", "\\u003c"))


def _choice(name: str, value: str) -> str:
    def option(v: str) -> str:
        dot = f'<span class="dot1" style="background:#{COLORS[v]}"></span>' if name == "color" else ""
        hexa = f' data-hex="#{COLORS[v]}"' if name == "color" else ""
        return f'<label><input type="radio" name="look-{name}" value="{v}"{hexa}{" checked" if v == value else ""}>{dot}{v.capitalize()}</label>'
    return (f'<div class="pick1"><label class="name1" id="l-{name}" for="f-{name}">{esc(FIELDS[name][2])}</label><input type="hidden" id="f-{name}">'
            f'<div class="opts" role="radiogroup" aria-labelledby="l-{name}">{"".join(option(v) for v in _CHOICES[name])}</div></div>')


def _kinds(value: str, word: bool) -> str:
    kinds = {"builtin": "Built-in look", "file": "From a Word file", **({"word": "My imported layout"} if word else {})}
    options = "".join(f'<label><input type="radio" name="look-look" value="{k}"{" checked" if k == value else ""}>{text}</label>' for k, text in kinds.items())
    return (f'<div class="pick1"><label class="sr" id="l-look" for="f-look">{esc(FIELDS["look"][2])}</label><input type="hidden" id="f-look">'
            f'<label class="sr" for="f-own">{esc(FIELDS["own"][2])}</label><input type="hidden" id="f-own">'
            f'<div class="opts" role="radiogroup" aria-labelledby="l-look">{options}</div></div>')


def card(values: dict[str, Any], look: dict[str, Any]) -> str:
    """`look` is that of `profileedit.current`."""
    edits = "" if look["edits"] else ('<p class="hint">On this computer, changes you make in the Word file of a resume cannot get into its PDF. '
                                      'That needs LibreOffice, or Word on Windows. LibreOffice is free.</p>')
    return f"""<section class="card looks"><h2>Resume look</h2>
{_kinds(values["look"], look["word"])}
<div class="two"><div>
<div id="p-builtin">{"".join(_choice(n, values[n]) for n in NAMES)}</div>
<div id="p-file" hidden>
<div class="drop1" id="nofile"><p>Drop a Word resume or template you like here. New resumes take its look, with your own words.</p>
<button type="button" id="pick1">Choose a Word file</button>
<p class="hint" style="margin:12px 0 0">No Word? In Google Docs, use File &gt; Download &gt; Microsoft Word. In Pages, use File &gt; Export To &gt; Word.</p></div>
<div id="afile" hidden><div class="file1"><b id="filename"></b><button type="button" id="pick2">Replace</button><button type="button" id="unpick">Remove</button></div>
<dl id="found1"></dl><ul class="says" id="says1" hidden></ul>
<p class="hint">Only the look is kept. The file and its words are not.</p></div>
<input type="file" id="lookfile" accept=".docx,.dotx,.docm" aria-label="Word file" hidden>
<p id="lookmsg" role="status" aria-live="polite"></p></div>
<div id="p-word" hidden><p>New resumes are filled into the Word layout you imported, so its fonts and layout stay as they are.</p></div>
<p class="hint">For new resumes, and for ready ones that you have not exported or changed in Word. Spacing gets tighter by itself when that saves a page.</p>{edits}</div>
<div id="paper" aria-hidden="true"><div><div class="top1"><b class="n">Your Name</b>Senior Engineer | C# | Angular | Azure</div>
<div class="s">Core Skills</div><ul><li><b>Backend:</b> C#, .NET, SQL Server</li><li><b>Frontend:</b> Angular, TypeScript</li></ul>
<div class="s">Experience</div><div class="e">Senior Engineer | Examplecorp<span>Mar 2022 to Present</span></div>
<ul><li>Built the pricing service that every shop uses.</li><li>Led a team of six from design to release.</li></ul>
<div class="e">Engineer | Testco<span>Jun 2019 to Feb 2022</span></div><ul><li>Split a booking system into smaller services.</li></ul></div></div>
</div></section>"""
