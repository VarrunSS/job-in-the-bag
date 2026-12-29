"""The "Resume look" card on the Preferences page: colour, font and spacing, with a sample that changes as you pick.

The sample takes its sizes from resume/look.py, as the resumes do. The choices are kept in hidden fields, so that the page
saves them like every other preference."""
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
#paper b.n{display:block;font-size:var(--size-name);line-height:1.2;color:var(--accent);padding-bottom:var(--name)}
#paper .s{font-weight:700;font-size:var(--size-section);color:var(--accent);border-bottom:1px solid var(--accent);margin:var(--section-before) 0 var(--section-after)}
#paper .e{display:flex;flex-wrap:wrap;justify-content:space-between;column-gap:8pt;font-weight:700;padding:0 0 var(--entry-after)}
#paper .e+ul+.e{padding-top:var(--entry-before)}
#paper .e span{font-weight:400;font-size:var(--size-dates);color:var(--muted)}
#paper ul{margin:0;padding:0 0 0 14pt}
#paper li{padding-bottom:var(--bullet)}
"""

SCRIPT = """
var LOOKS=__LOOKS__,paper=document.querySelector('#paper>div'),names=['color','font','spacing'];
function field(n){return document.getElementById('f-'+n);}
function picks(n){return [].slice.call(document.querySelectorAll('input[name="look-'+n+'"]'));}
window.look=function(){
  names.forEach(function(n){picks(n).forEach(function(r){r.checked=r.value===field(n).value;});});
  paper.style.cssText=(LOOKS[field('font').value+' '+field('spacing').value]||'')+'--accent:'+((picks('color').filter(function(r){return r.checked;})[0]||{dataset:{}}).dataset.hex||'#111111');
};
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


def card(values: dict[str, Any]) -> str:
    return f"""<section class="card looks"><h2>Resume look</h2><div class="two">
<div>{"".join(_choice(n, values[n]) for n in NAMES)}
<p class="hint">For new resumes, and for ready ones that you have not exported or changed in Word. Spacing gets tighter by itself when that saves a page. If you use your own Word file as the template, it keeps its own look.</p></div>
<div id="paper" aria-hidden="true"><div><b class="n">Your Name</b>Senior Engineer | C# | Angular | Azure
<div class="s">Core Skills</div><ul><li><b>Backend:</b> C#, .NET, SQL Server</li><li><b>Frontend:</b> Angular, TypeScript</li></ul>
<div class="s">Experience</div><div class="e">Senior Engineer | Examplecorp<span>Mar 2022 to Present</span></div>
<ul><li>Built the pricing service that every shop uses.</li><li>Led a team of six from design to release.</li></ul>
<div class="e">Engineer | Testco<span>Jun 2019 to Feb 2022</span></div><ul><li>Split a booking system into smaller services.</li></ul></div></div>
</div></section>"""
