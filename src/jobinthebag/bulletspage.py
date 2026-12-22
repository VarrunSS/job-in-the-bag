"""The Bullets page of the desktop app: the bullet bank by role, with search, and one bullet edited at a time.

Like the other tabs, the page changes nothing itself. It sends one change to its parent window, which runs
`jobinthebag bullets set`, and shows the reason when that is refused."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard
from jobinthebag.bulletedit import MAX_TEXT
from jobinthebag.fileedit import MAX_ITEM_LENGTH
from jobinthebag.prefspage import _CSS as _FORM_CSS

_CSS = """
.top{display:flex;gap:8px;flex-wrap:wrap}
.bar{margin:22px 0 14px}
.bar input[type=search]{margin:0;flex:1 1 220px}
.bullet{padding:14px 0;border-top:1px solid var(--line);display:flex;gap:16px;align-items:flex-start}
h2+.bullet{border-top:0;padding-top:0}
.bullet:last-child{padding-bottom:0}
.bullet .body{flex:1;min-width:0}
.bullet p{margin:0 0 6px;overflow-wrap:anywhere}
.meta{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.meta .tag{white-space:normal;overflow-wrap:anywhere}
.bullet .acts{flex:none}
.sure{flex:0 1 300px}
.sure .acts{margin:8px 0 0}
.editor .acts,.sure .acts{flex-wrap:wrap;white-space:normal}
.editor .acts .bad{flex:1 1 240px;min-width:0;overflow-wrap:anywhere}
.bad{color:var(--bad);font-weight:600}
button.danger{color:#fff;background:#b42318;border-color:transparent}
button.danger:hover{color:#fff;filter:brightness(1.1)}
.editor{padding:16px 0}
.card.editor{padding:20px 22px}
.editor textarea,.editor select{font:inherit;width:100%;padding:8px 12px;border:1px solid var(--line);border-radius:10px;
background:var(--bg);color:var(--text)}
.editor textarea{min-height:92px;resize:vertical}
textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.editor .fields{margin:0 0 14px}
.checks{display:flex;gap:16px;flex-wrap:wrap}
.field .checks label{display:flex;gap:6px;align-items:center;margin:0;font-weight:400}
"""

_SCRIPT = """
(function(){
var state=JSON.parse(document.getElementById('state').textContent),root=document.documentElement;
var list=document.getElementById('list'),search=document.getElementById('search'),pick=document.getElementById('role');
var undo=document.getElementById('undo'),add=document.getElementById('add');
var editor=null,asking=null,saving=null;   /* one bullet is edited, or asked about, at a time */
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
function role(name){return state.roles.filter(function(r){return r.name===name;})[0];}
function short(t){return t.length>60?t.slice(0,60)+'...':t;}
function companies(b){
  var u=b.used_by;return u.length>3?u.slice(0,3).join(', ')+' and '+(u.length-3)+' more':u.join(', ');}
function dirty(){send({type:'dirty',value:!!editor&&editor.changed()});}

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
  return {values:values,take:take,draw:draw,typed:function(){return input.value.trim();},node:h('div',{class:'field'},[
    h('label',{for:id,text:label}),box,
    h('div',{class:'adder'},[input,button('+ Add',function(){take();input.focus();},'','Add to '+label),data]),
    hint?h('p',{class:'hint',text:hint}):null])};
}

function open(b){   /* b is the bullet to change, or null for a new one */
  asking=null;
  var known=state.roles.filter(function(r){return r.tracks.length;});
  var first=b?b.role:(known.some(function(r){return r.name===pick.value;})?pick.value:known[0].name);
  var text=h('textarea',{id:'f-text',maxlength:'@TEXT@'});text.value=b?b.text:'';
  var where=h('select',{id:'f-role'},known.map(function(r){return h('option',{value:r.name,text:r.name});}));
  if(!b)where.value=first;
  function at(){return b?b.role:where.value;}
  var checks=h('div',{class:'checks'}),boxes=[];
  function tracks(){
    var on=role(at()).tracks.slice();
    (b?b.tracks:[]).forEach(function(t){if(on.indexOf(t)<0)on.push(t);});
    checks.textContent='';boxes=on.map(function(t){
      var c=h('input',{type:'checkbox',value:t});c.checked=b&&b.tracks.length?b.tracks.indexOf(t)>=0:true;c.onchange=changed;
      checks.appendChild(h('label',{},[c,h('span',{text:t})]));return c;});
  }
  tracks();
  var msg=h('span',{id:'savemsg',role:'status','aria-live':'polite',class:'bad'});
  var skills=chips('skills','Skills it shows',b?b.skills:[],'Pick from the skills your facts confirm for this role.',
    function(){return role(at()).skills;},changed);
  var tags=chips('tags','Tags',b?b.tags:[],'Your own words, to help pick bullets.',null,changed);
  var save=button('Save bullet',submit,'primary'),start;
  function value(){
    var v={text:text.value.trim(),skills:skills.values.slice(),tags:tags.values.slice(),
      tracks:boxes.filter(function(c){return c.checked;}).map(function(c){return c.value;})};
    if(b)v.id=b.id;else v.role=where.value;
    return v;
  }
  function isChanged(){return JSON.stringify(value())!==start||!!skills.typed()||!!tags.typed();}
  function changed(){if(start===undefined)return;save.disabled=!isChanged();dirty();}
  function submit(){
    skills.take();tags.take();
    if(!isChanged())return;
    if(!text.value.trim()){msg.textContent='Not saved: write the bullet first.';text.focus();return;}
    msg.textContent='';
    ask(b?{edit:value()}:{add:value()},function(why){msg.textContent='Not saved: '+why;save.focus();});
  }
  text.addEventListener('input',changed);
  where.addEventListener('change',function(){tracks();skills.draw();changed();});
  var node=h('div',{class:'editor',role:'group','aria-label':b?'Edit bullet':'New bullet'},[
    h('div',{class:'fields'},[
      b?null:h('div',{class:'field'},[h('label',{for:'f-role',text:'Role'}),where]),
      h('div',{class:'field'},[h('label',{for:'f-text',text:'Bullet'}),text,
        h('p',{class:'hint',text:'One sentence, true as written. It is checked against your facts when you save.'})]),
      skills.node,tags.node,
      h('div',{class:'field',role:'group','aria-label':'Resume tracks'},[
        h('label',{text:'Resume tracks'}),checks])]),
    b&&b.used_by.length?h('p',{class:'hint',text:'A resume waiting for you uses this bullet: '+companies(b)
      +'. Check it again before you send it.'}):null,
    h('div',{class:'acts'},[save,button('Cancel',close),msg])]);
  node.addEventListener('mousedown',function(e){   /* leaving a field adds a chip, which would move the button from under the click */
    if(e.target.closest('.acts,.checks'))e.preventDefault();});
  start=JSON.stringify(value());save.disabled=true;
  editor={id:b?b.id:null,node:node,changed:isChanged};
  draw();text.focus();node.scrollIntoView({block:'nearest'});
}
function close(){
  var id=editor&&editor.id;editor=null;draw();dirty();
  if(id===null)add.focus();else focusOn('data-edit',id);
}
function ask(changes,refused){
  if(saving)return;
  saving=refused;document.body.inert=true;stay();
  send({type:'save',what:'bullets',data:{base:state.base,changes:changes}});
}

function row(b){
  if(editor&&editor.id===b.id)return editor.node;
  var many=state.roles.some(function(r){return r.tracks.length>1;});
  var body=h('div',{class:'body'},[h('p',{text:b.text}),h('div',{class:'meta'},
    b.skills.map(function(s){return h('span',{class:'tag accent',text:s});})
    .concat(b.tags.map(function(s){return h('span',{class:'tag',text:s});}))
    .concat([many?h('span',{class:'muted small',text:'Tracks: '+b.tracks.join(', ')}):null,
      b.used_by.length?h('span',{class:'tag warn',text:'In a waiting resume: '+companies(b)}):null]))]);
  if(asking===b.id){
    var msg=h('p',{class:'bad',role:'status'});
    var yes=button('Delete',function(){
      ask({delete:b.id},function(why){msg.textContent='Not deleted: '+why;yes.focus();});},'danger');
    yes.id='sure';
    return h('div',{class:'bullet'},[body,h('div',{class:'sure',role:'group','aria-label':'Delete this bullet?'},[
      h('strong',{text:'Delete this bullet?'}),
      b.used_by.length?h('p',{class:'hint',text:'The resume waiting for '+companies(b)
        +' uses it, and cannot be exported until you tailor it again.'}):null,
      h('div',{class:'acts'},[yes,button('Keep',function(){asking=null;draw();focusOn('data-delete',b.id);})]),msg])]);
  }
  var edit=button('Edit',function(){open(b);},'','Edit: '+short(b.text));edit.setAttribute('data-edit',b.id);
  var del=button('Delete',function(){asking=b.id;draw();document.getElementById('sure').focus();},'','Delete: '+short(b.text));
  del.setAttribute('data-delete',b.id);
  edit.disabled=del.disabled=!!editor;
  return h('div',{class:'bullet'},[body,h('div',{class:'acts'},[edit,del])]);
}
function focusOn(attr,id){var n=document.querySelector('['+attr+'="'+CSS.escape(id)+'"]');if(n)n.focus();}
function draw(){
  var words=search.value.toLowerCase().split(/\\s+/).filter(Boolean),shown=0;
  list.textContent='';
  if(editor&&editor.id===null){
    list.appendChild(h('section',{class:'card'},[h('h2',{text:'New bullet'}),editor.node]));}
  state.roles.forEach(function(r){
    var all=state.bullets.filter(function(b){return b.role===r.name;});
    var some=all.filter(function(b){
      if(editor&&editor.id===b.id)return true;   /* what is being typed never disappears */
      if(pick.value&&pick.value!==r.name)return false;
      var hay=[b.text,b.role].concat(b.skills,b.tags).join(' ').toLowerCase();
      return words.every(function(w){return hay.indexOf(w)>=0;});});
    if(!some.length)return;
    shown+=some.length;
    var count=some.length===all.length?String(all.length):some.length+' of '+all.length;
    list.appendChild(h('section',{class:'card'},[
      h('h2',{},[h('span',{text:r.name+' '}),h('span',{class:'muted',text:count})])].concat(some.map(row))));
  });
  if(!shown)list.appendChild(h('p',{class:'muted',text:'No bullets match.'}));
  add.disabled=!!editor||!state.roles.some(function(r){return r.tracks.length;});
}
function place(){
  var parts=[];
  if(pick.value)parts.push('r='+encodeURIComponent(pick.value));
  if(search.value.trim())parts.push('q='+encodeURIComponent(search.value.trim()));
  send({type:'state',hash:parts.join('&').replace(/[!'()*~]/g,function(c){return '%'+c.charCodeAt(0).toString(16);})});
}
function stay(){send({type:'scroll',y:Math.round(window.scrollY)});}
function filter(){asking=null;draw();place();}

pick.appendChild(h('option',{value:'',text:'All roles'}));
state.roles.forEach(function(r){pick.appendChild(h('option',{value:r.name,text:r.name}));});
(root.getAttribute('data-hash')||'').split('&').forEach(function(kv){
  var i=kv.indexOf('='),v;try{v=decodeURIComponent(kv.slice(i+1));}catch(e){return;}
  if(kv.slice(0,i)==='q')search.value=v.slice(0,100);
  if(kv.slice(0,i)==='r'&&role(v))pick.value=v;
});
search.addEventListener('input',filter);pick.addEventListener('change',filter);
add.onclick=function(){open(null);};
if(undo)undo.onclick=function(){send({type:'undo',what:'bullets',label:state.last_save});};
window.addEventListener('message',function(e){
  if(e.source!==parent||!e.data||e.data.jitb!==1||e.data.type!=='saved'||!saving)return;
  var refused=saving;saving=null;document.body.inert=false;
  if(e.data.ok===false)refused(String(e.data.error||'something went wrong.'));
});
draw();
var y=parseInt(root.getAttribute('data-scroll')||'0',10);if(y>0)window.scrollTo(0,y);   /* back where the user was */
var t;window.addEventListener('scroll',function(){clearTimeout(t);t=setTimeout(stay,150);});
})();
""".replace("@ITEM@", str(MAX_ITEM_LENGTH)).replace("@TEXT@", str(MAX_TEXT))


def render(state: dict[str, Any]) -> str:
    """The page for `bulletedit.current(home)`. The bullets reach it as JSON and are set as text, never as HTML."""
    undo = '<button type="button" id="undo">Undo last save</button>' if state["can_undo"] else ""
    data = dashboard._json_block({k: v for k, v in state.items() if k != "can_undo"})
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{dashboard.CSP}">
<meta name="color-scheme" content="light dark">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobInTheBag bullets</title>
<style>{dashboard._CSS}{_FORM_CSS}{_CSS}</style>
</head>
<body>
<main>
<header><div><h1>Bullets</h1>
<div class="muted small">{dashboard._plural(len(state["bullets"]), "approved bullet", "approved bullets")}. Your resumes are built only from these.</div></div>
<div class="top">{undo}<button type="button" class="primary" id="add">+ Add bullet</button></div></header>
<div class="bar"><input type="search" id="search" maxlength="100" placeholder="Search text, skills and tags" aria-label="Search bullets">
<select id="role" aria-label="Role"></select></div>
<div id="list"></div>
</main>
<script type="application/json" id="state">{data}</script>
<script>{_SCRIPT}</script>
</body>
</html>
"""
