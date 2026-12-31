"""The "Job sources" card on the Preferences page: alert emails, Reed and company job boards.

Switches and searches are saved with the page. A company is looked up before it is added, and the Reed key is saved by a
button of its own: it goes to the engine once and is not kept on the page."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from jobinthebag.dashboard import esc
from jobinthebag.profileedit import FIELDS

CSS = """
.srcs{margin:0 0 18px}
.srcs>section{border-top:1px solid var(--line);padding:16px 0}
.srcs>section:last-of-type{padding-bottom:0}
.srcs h2{margin:0 0 14px}
.srcs .switch label{font-size:16px}
.srcs .more1 .switch label{font-size:14px}
.srcs .more1{display:grid;gap:16px;margin:14px 0 0}
.srcs .last1,.srcs .msg1{margin:4px 0 0;font-size:14px;color:var(--muted);overflow-wrap:anywhere}
.srcs .msg1{font-weight:600;color:var(--text)}
.srcs .last1:empty,.srcs .msg1:empty{display:none}
.srcs .bad{color:var(--bad)}
.srcs .name1{display:block;font-weight:600;font-size:14px;margin:0 0 6px}
.srcs .adder input{flex:1 1 200px;min-width:0;font:inherit;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
.srcs .adder{flex-wrap:wrap}
.srcs .key1{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.srcs .key1 span{flex:1 1 160px;font-size:14px}
.srcs ul{margin:8px 0 0;padding:0 0 0 18px;font-size:14px}
.srcs ul:empty{display:none}
.srcs [hidden]{display:none!important}
"""

SCRIPT = """
var info=JSON.parse(document.getElementById('state').textContent).sources,asked=0,timer=0,then=null,changing=false;
function at(id){return document.getElementById('src-'+id);}
function field(n){return document.getElementById('f-'+n);}
function say(id,text,bad){at(id).textContent=text;at(id).className='msg1'+(bad?' bad':'');}
function boards(){return field('boards').value.split(',').filter(Boolean);}
function put(list){field('boards').value=list.join(',');field('boards').dispatchEvent(new Event('input'));}
function many(n,one){return Number(n).toLocaleString('en-GB')+' '+one+(n===1?'':'s');}
function hold(on){['add','savekey','dropkey','try'].forEach(function(b){at(b).disabled=on;});}
function ask(where,wait,data,done){      /* one question at a time */
  if(then)return;
  var id=++asked;say(where,wait);hold(true);
  function over(){clearTimeout(timer);then=null;hold(false);}
  then=function(m){over();if(m.type==='failed')say(where,String(m.error||'Something went wrong.'),1);else{say(where,'');done(m.got);}};
  timer=setTimeout(function(){if(id===asked&&then){asked++;over();say(where,'The app did not answer. Update JobInTheBag and open the app again, then try once more.',1);}},120000);
  parent.postMessage({jitb:1,type:'source',id:id,data:data},'*');
}
window.addEventListener('message',function(e){
  var m=e.data;
  if(e.source===parent&&m&&m.jitb===1&&m.id===asked&&then&&(m.type==='source'||m.type==='failed'))then(m);
});
function last(id,on,what){var l=on&&what||{text:''};at(id).textContent=l.text;at(id).className='last1'+(l.bad?' bad':'');}
window.places=function(){
  var mail=field('email_on').checked,reed=field('reed_on').checked,list=boards(),box=document.getElementById('c-boards');
  last('maillast',mail,info.last.mail);last('boardslast',list.length,info.last.boards);
  last('reedlast',reed,info.key?info.last.reed:{text:'Add your key to use Reed.',bad:false});
  at('reedmore').hidden=!reed;at('havekey').hidden=!info.key;at('keyform').hidden=info.key&&!changing;
  at('none').textContent=mail||reed||list.length?'':'No source is on, so a run finds no new jobs.';
  box.textContent='';
  list.forEach(function(id,i){
    var n=info.names[id]||[id.split(':')[1],id.split(':')[0]],s=document.createElement('span'),b=document.createElement('button');
    s.className='pill';s.textContent=n[0]+' ('+n[1]+')';b.type='button';b.textContent='\\u00d7';b.setAttribute('aria-label','Remove '+n[0]);
    b.onclick=function(){var l=boards();l.splice(i,1);put(l);window.places();at('link').focus();};
    s.appendChild(b);box.appendChild(s);
  });
};
function add(){
  var link=at('link').value.trim();
  if(!link||then)return;
  ask('boardmsg','Looking at that board...',{board:link},function(got){
    var list=boards(),there=list.some(function(b){return b.toLowerCase()===got.id.toLowerCase();}),name=got.name+' ('+got.kind+')';
    at('link').value='';
    if(there){say('boardmsg',name+' is in the list already.');return;}
    info.names[got.id]=[got.name,got.kind];put(list.concat(got.id));window.places();
    say('boardmsg',got.jobs?'Added '+name+', with '+many(got.jobs,'open job')+' now. Save to keep it.':'Added '+name+', but it shows no open jobs. Check that this is the right company.');
  });
}
function saveKey(){
  var key=at('key').value.trim();
  if(!key){say('keymsg','Paste your key first.',1);return;}
  if(then)return;
  at('key').value='';
  ask('keymsg','Checking the key with Reed...',{key:key},function(got){
    info.key=got.key;changing=false;window.places();
    say('keymsg',got.checked?'Reed accepted the key. It is saved.':'The key is saved, but Reed could not be reached to check it.');
  });
}
function enter(id,act){at(id).addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();act();}});}
enter('link',add);enter('key',saveKey);
at('link').addEventListener('change',add);
at('add').onclick=add;at('savekey').onclick=saveKey;
at('changekey').onclick=function(){changing=true;window.places();at('key').focus();};
at('dropkey').onclick=function(){ask('keymsg','Removing the key...',{key:''},function(got){info.key=got.key;changing=false;window.places();say('keymsg','The key is removed from this computer.');});};
at('try').onclick=function(){
  var list=[].slice.call(document.querySelectorAll('#c-reed_searches .pill')).map(function(p){return p.firstChild.textContent;}),box=at('found');
  box.textContent='';
  if(!list.length){say('trymsg','Add a search first.',1);return;}
  ask('trymsg','Asking Reed...',{'try':{searches:list,agencies:field('reed_agencies').checked}},function(got){
    got.found.forEach(function(f){var li=document.createElement('li');li.textContent=f.search+': '+many(f.jobs,'job');box.appendChild(li);});
  });
};
"""


def card(values: dict[str, Any], field: Callable[[str, Any], str]) -> str:
    """`field` draws one of the page's own fields."""
    return f"""<section class="card srcs"><h2>Job sources</h2>
<section aria-label="Job alert emails">{field("email_on", values["email_on"])}<p class="last1" id="src-maillast"></p></section>
<section aria-label="Reed">{field("reed_on", values["reed_on"])}<p class="last1" id="src-reedlast"></p>
<div class="more1" id="src-reedmore">
<div><label class="name1" for="src-key">Reed key</label>
<div class="key1" id="src-havekey"><span>Saved on this computer.</span><button type="button" id="src-changekey">Change key</button><button type="button" id="src-dropkey">Remove key</button></div>
<div id="src-keyform"><div class="adder"><input type="password" id="src-key" maxlength="200" autocomplete="off" spellcheck="false" placeholder="Paste your key"><button type="button" id="src-savekey">Save key</button></div>
<p class="hint">Free from reed.co.uk/developers. It stays on this computer and is sent only to Reed.</p></div>
<p class="msg1" id="src-keymsg" role="status" aria-live="polite"></p></div>
{field("reed_searches", values["reed_searches"])}
{field("reed_agencies", values["reed_agencies"])}
<div><button type="button" id="src-try">Test searches</button><p class="msg1" id="src-trymsg" role="status" aria-live="polite"></p><ul id="src-found"></ul></div>
</div></section>
<section aria-label="Company job boards"><label class="name1" for="f-boards">{esc(FIELDS["boards"][2])}</label><input type="hidden" id="f-boards">
<div class="chips" id="c-boards"></div>
<div class="adder"><input type="text" id="src-link" maxlength="900" autocomplete="off" aria-label="Link to a job at the company" placeholder="Paste a link to any job at a company you follow"><button type="button" id="src-add">+ Add</button></div>
<p class="msg1" id="src-boardmsg" role="status" aria-live="polite"></p><p class="last1" id="src-boardslast"></p>
<p class="hint">For companies that use Greenhouse, Lever, Ashby, Workable, SmartRecruiters or Recruitee.</p></section>
<p class="msg1 bad" id="src-none" role="status"></p></section>"""
