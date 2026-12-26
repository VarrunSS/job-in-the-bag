"""What the Bullets, Facts and Gaps pages of the desktop app share: the page around the list, and the script that opens
one editor or one delete question at a time, sends a change to the parent window and shows why it was refused.

A page's own script goes after `_SCRIPT`, in the same function. It defines draw(), which rebuilds the list."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard
from jobinthebag.dashboard import esc
from jobinthebag.fileedit import MAX_ITEM_LENGTH
from jobinthebag.prefspage import _CSS as _FORM_CSS

_CSS = """
.top{display:flex;gap:8px;flex-wrap:wrap}
.sections{display:inline-flex;gap:2px;margin:18px 0 0;padding:3px;border-radius:12px;background:var(--mute-bg)}
.sections button{border:0;background:none;color:var(--muted);padding:6px 16px;border-radius:9px}
.sections button[aria-current]{background:var(--card);color:var(--text);cursor:default}
.sections .n{font-weight:400;color:var(--muted)}
.bar{margin:18px 0 14px}
.bar input[type=search]{margin:0;flex:1 1 220px}
.row{padding:14px 0;border-top:1px solid var(--line);display:flex;gap:16px;align-items:flex-start}
.rows>.row:first-child{border-top:0;padding-top:0}
.rows.long{overflow-y:auto;scrollbar-gutter:stable;padding:4px 10px 4px 4px;margin:-4px}   /* the padding keeps focus rings from being cut off */
.row:last-child{padding-bottom:0}
.row .body{flex:1;min-width:0}
.row p{margin:0 0 6px;overflow-wrap:anywhere}
.meta{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.meta .tag{white-space:normal;overflow-wrap:anywhere}
.row .acts{flex:none}
.sure{flex:0 1 300px}
.sure .acts{margin:8px 0 0}
.editor .acts,.sure .acts{flex-wrap:wrap;white-space:normal}
.editor .acts .bad{flex:1 1 240px;min-width:0;overflow-wrap:anywhere}
.bad{color:var(--bad);font-weight:600}
button.danger{color:#fff;background:#b42318;border-color:transparent}
button.danger:hover{color:#fff;filter:brightness(1.1)}
.editor{padding:16px 0}
.editor textarea,.editor select{font:inherit;width:100%;padding:8px 12px;border:1px solid var(--line);border-radius:10px;
background:var(--bg);color:var(--text)}
.editor textarea{min-height:92px;resize:vertical}
textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.editor .fields{margin:0 0 14px}
.checks{display:flex;gap:16px;flex-wrap:wrap}
.field .checks label{display:flex;gap:6px;align-items:center;margin:0;font-weight:400}
@media (max-width:600px){.row{flex-wrap:wrap;gap:8px 16px}.row .body,.sure{flex:1 1 100%}}
"""

_SCRIPT = """
var state=JSON.parse(document.getElementById('state').textContent),root=document.documentElement;
var list=document.getElementById('list'),undo=document.getElementById('undo');
var editor=null,asking=null,saving=null;   /* one thing is edited, or asked about, at a time */
function send(m){m.jitb=1;try{parent.postMessage(m,'*');}catch(e){}}
function h(tag,attrs,kids){   /* text always goes in as text, never as HTML */
  var n=document.createElement(tag);
  Object.keys(attrs||{}).forEach(function(k){
    if(k==='onclick')n.onclick=attrs[k];else if(k==='text')n.textContent=attrs[k];else n.setAttribute(k,attrs[k]);});
  (kids||[]).forEach(function(c){if(c)n.appendChild(c);});
  return n;
}
function button(text,act,cls,label){
  var b=h('button',{type:'button',text:text,onclick:act});
  if(cls)b.className=cls;if(label)b.setAttribute('aria-label',label);return b;
}
function short(t){return t.length>60?t.slice(0,60)+'...':t;}
function tag(text,cls){return h('span',{class:'tag'+(cls?' '+cls:''),text:text});}
function dirty(){send({type:'dirty',value:!!editor&&editor.changed()});}
function focusOn(attr,id){var n=document.querySelector('['+attr+'="'+CSS.escape(id)+'"]');n=n||document.getElementById('search');if(n)n.focus();}

/* A list longer than SHOWN rows scrolls in a box of its own, so that the sections below it stay in reach. */
var SHOWN=10,places=(remembered().at||'').split('.').map(Number);   /* how far down each box is, in page order */
function rows(kids){return h('div',{class:'rows'},kids);}
function boxes(){return [].slice.call(list.querySelectorAll('.rows'));}
function note(){var b=boxes();if(b.length)places=b.map(function(x){return Math.round(x.scrollTop);});}
function clear(){note();list.textContent='';}   /* the first thing draw() does; fit() is the last */
function fit(){
  boxes().forEach(function(b,i){
    var all=b.children,long=all.length>SHOWN,high=long&&all[SHOWN].getBoundingClientRect().top-all[0].getBoundingClientRect().top;
    b.style.maxHeight='';b.setAttribute('class',long?'rows long':'rows');
    if(high)b.style.maxHeight=Math.round(high)+28+'px';   /* and a glimpse of the next row */
    b.scrollTop=places[i]||0;});
}
function toTop(){boxes().forEach(function(b){b.scrollTop=0;});}   /* before draw(), when the search changes */
/* Measure again when the width changes, and when a page the app made ready out of sight is first laid out: until then all
   measures 0. */
var wide=0;
new ResizeObserver(function(){
  var w=list.clientWidth;if(!w||w===wide)return;
  if(wide)note();
  wide=w;fit();
}).observe(list);
/* How many bullets of a company a resume may have. `fits` is the number that keeps it within 2 pages. */
function mostMenu(label,now,fits,have,onchange){
  var n=h('select',{'aria-label':label},[h('option',{value:'',text:'No limit'})]),top=Math.max(8,now||0,fits||0,Math.min(have,20));
  for(var i=1;i<=top;i++)n.appendChild(h('option',{value:String(i),text:i+(i===fits?' (recommended)':'')}));
  n.value=now?String(now):'';
  n.addEventListener('change',function(){onchange(n.value?Number(n.value):null);});
  return n;
}
function field(label,id,kids,hint){
  return h('div',{class:'field'},[h('label',{for:id,text:label})].concat(kids,[hint?h('p',{class:'hint',text:hint}):null]));}

function chips(name,label,start,hint,options,onchange){
  var values=start.slice(),box=h('div',{class:'chips'}),id='f-'+name;
  var input=h('input',{type:'text',id:id,maxlength:'@ITEM@',autocomplete:'off'});
  var data=options?h('datalist',{id:'d-'+name}):null;
  if(data)input.setAttribute('list','d-'+name);
  function has(w){return values.some(function(v){return v.toLowerCase()===w.toLowerCase();});}
  function draw(){
    box.textContent='';
    values.forEach(function(w,i){
      box.appendChild(h('span',{class:'pill',text:w},[
        button('\\u00d7',function(){values.splice(i,1);draw();onchange();input.focus();},'','Remove '+w)]));});
    if(data){data.textContent='';options().forEach(function(o){if(!has(o))data.appendChild(h('option',{value:o}));});}
  }
  function take(){var w=input.value.trim();input.value='';if(w&&!has(w)){values.push(w);draw();}onchange();}
  input.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();take();}});
  input.addEventListener('input',onchange);
  input.addEventListener('change',take);
  draw();
  return {values:values,take:take,draw:draw,typed:function(){return input.value.trim();},
    node:field(label,id,[box,h('div',{class:'adder'},[input,
      button('+ Add',function(){take();input.focus();},'','Add to '+label),data])],hint)};
}

/* o: key (what is edited, for draw), label, save (button text), nodes, chips, value(), problem(), change(value),
   back() (where the focus goes on Cancel), first (the field to start in), ready (it can be saved as it opens). Returns the function to call on any edit. */
function edit(o){
  asking=null;
  var msg=h('span',{id:'savemsg',role:'status','aria-live':'polite',class:'bad'}),start;
  var save=button(o.save,submit,'primary');
  function isChanged(){return JSON.stringify(o.value())!==start||o.chips.some(function(c){return !!c.typed();});}
  function submit(){
    o.chips.forEach(function(c){c.take();});
    if(!isChanged()&&!o.ready)return;
    var why=o.problem();
    if(why){msg.textContent='Not saved: '+why;return;}
    msg.textContent='';
    ask(o.change(o.value()),function(why){msg.textContent='Not saved: '+why;save.focus();});
  }
  var node=h('div',{class:'editor',role:'group','aria-label':o.label},[
    h('div',{class:'fields'},o.nodes),
    h('div',{class:'acts'},[save,button('Cancel',function(){editor=null;draw();dirty();o.back();}),msg])]);
  node.addEventListener('mousedown',function(e){   /* leaving a field adds a chip, which would move the button from under the click */
    if(e.target.closest('.acts,.checks'))e.preventDefault();});
  start=JSON.stringify(o.value());save.disabled=!o.ready;
  editor={key:o.key,node:node,changed:isChanged};
  draw();o.first.focus();node.scrollIntoView({block:'nearest'});
  return function(){save.disabled=!isChanged()&&!o.ready;dirty();};
}
function sure(question,hint,changes,back){   /* the question in place of a row's buttons */
  var msg=h('p',{class:'bad',role:'status'});
  var yes=button('Delete',function(){
    ask(changes,function(why){msg.textContent='Not deleted: '+why;yes.focus();});},'danger');
  yes.id='sure';
  return h('div',{class:'sure',role:'group','aria-label':question},[h('strong',{text:question}),
    hint?h('p',{class:'hint',text:hint}):null,
    h('div',{class:'acts'},[yes,button('Keep',function(){asking=null;draw();back();})]),msg]);
}
function asks(key){asking=key;draw();var b=document.getElementById('sure');if(b)b.focus();}
function ask(changes,refused){
  if(saving)return;
  saving=refused;document.body.inert=true;stay();
  send({type:'save',what:WHAT,data:{base:state.base,changes:changes}});
}
window.addEventListener('message',function(e){
  if(e.source!==parent||!e.data||e.data.jitb!==1||e.data.type!=='saved'||!saving)return;
  var refused=saving;saving=null;document.body.inert=false;
  if(e.data.ok===false)refused(String(e.data.error||'something went wrong.'));
});
var other=document.getElementById('other');   /* the other half of the Resume tab */
if(other)other.onclick=function(){send({type:'tab',view:other.getAttribute('data-view')});};
if(undo)undo.onclick=function(){send({type:'undo',what:WHAT,label:state.last_save});};

/* The app keeps each tab's place: a few filters, and how far down the page and its lists were. */
var kept=remembered();delete kept.at;
function stay(){send({type:'scroll',y:Math.round(window.scrollY)});note();remember(kept);}
function remember(filters){
  kept=filters;filters=Object.assign({},filters,{at:places.some(Boolean)?places.join('.'):''});
  send({type:'state',hash:Object.keys(filters).filter(function(k){return filters[k];})
    .map(function(k){return k+'='+encodeURIComponent(filters[k]);}).join('&')
    .replace(/[!'()*~]/g,function(c){return '%'+c.charCodeAt(0).toString(16);})});
}
function remembered(){
  var out={};
  (root.getAttribute('data-hash')||'').split('&').forEach(function(kv){
    var i=kv.indexOf('=');if(i>0)try{out[kv.slice(0,i)]=decodeURIComponent(kv.slice(i+1));}catch(e){}});
  return out;
}
function begin(){
  draw();
  var y=parseInt(root.getAttribute('data-scroll')||'0',10);if(y>0)window.scrollTo(0,y);
  var t;window.addEventListener('scroll',function(){clearTimeout(t);t=setTimeout(stay,150);},true);   /* true: the lists' own scrolling too */
}
function words(input){return input.value.toLowerCase().split(/\\s+/).filter(Boolean);}
function matches(terms,parts){var hay=parts.join(' ').toLowerCase();return terms.every(function(w){return hay.indexOf(w)>=0;});}
""".replace("@ITEM@", str(MAX_ITEM_LENGTH))


def _sections(what: str, counts: dict[str, int]) -> str:
    """Bullets and facts are the two halves of the Resume tab. The switch goes through the parent window, which asks
    first when there are unsaved edits."""
    out = []
    for name in ("bullets", "facts"):
        label = name.capitalize() + (f' <span class="n">{counts[name]}</span>' if name in counts else "")
        out.append(f'<button type="button" {"aria-current=page" if name == what else "id=other"} data-view="{name}">{label}</button>')
    return f'<nav class="sections" aria-label="Resume">{"".join(out)}</nav>'


def page(what: str, title: str, about: str, state: dict[str, Any], buttons: str, bar: str, css: str, script: str,
         counts: dict[str, int] | None = None) -> str:
    """The whole page. `state` reaches it as JSON and is set as text, never as HTML. `counts` is how many bullets and
    facts there are, for the switch between the two."""
    undo = '<button type="button" id="undo">Undo last save</button>' if state["can_undo"] else ""
    data = dashboard._json_block({k: v for k, v in state.items() if k != "can_undo"})
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{dashboard.CSP}">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobInTheBag {what}</title>
<style>{dashboard._CSS}{_FORM_CSS}{_CSS}{css}</style>
</head>
<body>
<main>
<header><div><h1>{esc(title)}</h1>
<div class="muted small">{esc(about)}</div></div>
<div class="top">{undo}{buttons}</div></header>
{_sections(what, counts or {}) if what in ("bullets", "facts") else ""}
{bar and f'<div class="bar">{bar}</div>'}
<div id="list"></div>
</main>
<script type="application/json" id="state">{data}</script>
<script>
(function(){{
var WHAT='{what}';{_SCRIPT}{script}begin();
}})();
</script>
</body>
</html>
"""
