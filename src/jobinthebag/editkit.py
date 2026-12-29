"""What the My resume, Bullets, Facts and Gaps pages of the desktop app share: the page around the list, and the script that opens
one editor or one delete question at a time, sends a change to the parent window and shows why it was refused.

A page's own script goes after `_SCRIPT`, in the same function. It defines draw(), which rebuilds the list."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard
from jobinthebag.dashboard import esc
from jobinthebag.fileedit import MAX_ITEM_LENGTH
from jobinthebag.prefspage import _CSS as _FORM_CSS

RESUME_VIEWS = ("resume", "bullets", "facts")

_CSS = """
.top{display:flex;gap:8px;flex-wrap:wrap}
.sections{display:inline-flex;gap:2px;margin:18px 0 0;padding:3px;border-radius:12px;background:var(--mute-bg)}
.sections button{border:0;background:none;color:var(--muted);padding:6px 16px;border-radius:9px}
/* an app from before this view does not know it */
:root:not([data-resume]) .sections button[data-view=resume]:not([aria-current]){display:none}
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
[hidden]{display:none!important}
.asker,.helper{margin:0 0 14px;padding:14px 16px;border-radius:12px;background:var(--accent-bg)}
.asker:focus{outline:none}
.asker .acts+.hint{margin-top:10px}
.asker .field,.helper .field{margin:12px 0 0}
.asker input[type=text]{max-width:320px}
.asker p,.helper p{margin:0;overflow-wrap:anywhere}
.asker .big,.helper .big{font-size:16px;font-weight:650}
.asker .checks{margin:6px 0 10px}
.asker .acts,.helper .acts{margin:14px 0 0}
.helper textarea{min-height:54px}
.helper .bad:empty{display:none}
.helper .bad{margin-top:10px}
.said-now{margin:4px 0 0;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);overflow-wrap:anywhere}
.said-now+.said-now{margin-top:10px}
.said-now .acts{margin:10px 0 0;align-items:center}
.helper .aside{margin:14px 0 0;color:var(--muted);font-size:13.5px}
.helper ins{text-decoration:none;color:var(--ok);background:var(--ok-bg);border-radius:4px;padding:1px 3px}
.helper del{color:var(--muted)}
.elsewhere{margin:14px 0 0;padding:12px 0 0;border-top:1px solid var(--line)}
.elsewhere .list{max-height:210px;overflow-y:auto;margin:6px 0 0}
.helper .elsewhere label{display:flex;gap:8px;align-items:flex-start;margin:0;padding:6px 4px;font-weight:400;overflow-wrap:anywhere}
.elsewhere input{flex:none;margin-top:4px}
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

/* The words of `now` beside those of `was`: what is new is marked, and what is gone is crossed out. With less than two
   thirds of the old words left in their order it is another sentence, and marks would only make it hard to read. */
function changes(was,now){
  var a=was.split(/\\s+/).filter(Boolean),b=now.split(/\\s+/).filter(Boolean),t=[],out=[],i,j;
  for(i=a.length;i>=0;i--){t[i]=[];for(j=b.length;j>=0;j--)t[i][j]=i===a.length||j===b.length?0:a[i]===b[j]?t[i+1][j+1]+1:Math.max(t[i+1][j],t[i][j+1]);}
  if(t[0][0]*3<a.length*2)return h('p',{text:now});
  function put(tag,w){var last=out[out.length-1];if(last&&last[0]===tag)last[1].push(w);else out.push([tag,[w]]);}
  i=j=0;
  while(i<a.length||j<b.length){
    if(i<a.length&&j<b.length&&a[i]===b[j]){put('span',a[i]);i++;j++;}
    else if(i<a.length&&(j===b.length||t[i+1][j]>=t[i][j+1]))put('del',a[i++]);
    else put('ins',b[j++]);}
  return h('p',{},[].concat.apply([],out.map(function(x){return [h(x[0],{text:x[1].join(' ')}),h('span',{text:' '})];})));
}

/* The questions about skills a bullet names that the facts do not confirm, one at a time. yes(learn) saves them all. A question
   about the headline or summary has no role, and `roles` instead: at least one of them is ticked. `what` is what names the
   skill, when it is a line of skills and not a bullet or text. */
function asker(asks,yes,no,what){
  var box=h('div',{class:'asker',role:'group',tabindex:'-1','aria-label':'A skill to confirm'}),got=[];
  function next(){
    var a=asks[got.length],last=got.length===asks.length-1,isNew=a.kind==='new',end=last?' and save':'',top=!a.role,it=what||(top?'text':'bullet');
    var name=h('input',{type:'text',id:'a-name',maxlength:'@ITEM@',autocomplete:'off'});name.value=a.name;
    var big=h('p',{class:'big'}),why=h('p',{class:'bad',role:'status'}),others=[],known=a.at.filter(function(r){return r!=='*';});
    function took(answer){got.push(answer);if(got.length<asks.length)next();else yes(got);}
    var go=button('',function(){
      if(!name.value.trim()){why.textContent='Name the skill first.';name.focus();return;}
      if(top&&!others.some(function(o){return o.on.checked;})){why.textContent='Tick where you used it first.';return;}
      took({word:a.word,name:name.value.trim(),roles:others.filter(function(o){return o.on.checked;}).map(function(o){return o.role;})});},'primary');
    function say(){
      var n=name.value.trim();
      big.textContent=top?(isNew?'Have you used '+(n||'it')+'?':'Do you know '+a.name+' well?'):isNew?'Have you used '+(n||'it')+' at '+a.role+'?':a.kind==='role'?'Did you use '+a.name+' at '+a.role+' too?':'Do you know '+a.name+' well from '+a.role+'?';
      go.textContent=isNew?'Yes, add '+(n||'it')+end:a.kind==='role'?'Yes, add '+a.role+end:'Yes, make it strong'+end;}
    name.addEventListener('input',function(){why.textContent='';say();});say();
    if(isNew||top)others=(a.roles||state.roles.map(function(r){return r.name||r;})).filter(function(r){return r!==a.role;}).map(function(r,i){
      var on=h('input',{type:'checkbox',id:'a-r'+i});on.checked=top&&a.at.indexOf(r)>=0;return {role:r,on:on};});
    box.textContent='';
    [asks.length>1?h('p',{class:'hint',text:'Skill '+(got.length+1)+' of '+asks.length}):null,big,
      h('p',{class:'hint',text:isNew?'It is not in your skills yet, and '+(top?'your resume':'a '+it)+' can only name skills that are.'
        :top?'Your skills say working knowledge, and this needs a skill you know well.':a.kind==='role'?(known.length?'Your skills list it at '+known.join(', ')+' only.':'Your skills list it outside your jobs only.')
        :'Your skills say working knowledge there, and a bullet needs a skill you know well.'}),
      isNew?field('How it should read','a-name',[name]):null,
      others.length?h('div',{class:'field',role:'group','aria-label':top?'Companies':'Other companies'},[h('label',{text:top?'Where did you use it?':'Used it anywhere else?'}),
        h('div',{class:'checks'},others.map(function(o){return h('label',{},[o.on,h('span',{text:o.role})]);}))]):null,
      h('p',{class:'hint',text:'Say yes only if you could talk about it in an interview. It is saved as a strong skill.'}),why,
      h('div',{class:'acts'},[go,a.can_skip?button(a.word+' is not a skill',function(){took({word:a.word,skill:false});}):null,
        button(what?'No, leave it out':'No, change the '+it,function(){no(a.word);})]),
      a.can_skip?h('p',{class:'hint',text:'If it is not a skill, the '+it+' keeps it as you wrote it, and '+a.word+' is not asked about again.'}):null].forEach(function(n){if(n)box.appendChild(n);});
    if(got.length)shown();
  }
  function shown(){box.focus({preventScroll:true});box.scrollIntoView({block:'nearest'});}   /* not on the yes: Enter must not add a skill */
  box.shown=shown;
  next();
  return box;
}

/* Help from Claude: rough notes in, a place and two drafts out. The app window asks Claude; without it there is no button.
   o: role() and skill() for the notes, bullet (the id being edited, or ''), text() typed so far, use(place,text), changed(), and
   open (start with the notes) and turned() (after it opens or closes), if any. */
var CLAUDE=root.getAttribute('data-claude')==='1',helping=null,helpId=0;
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||!helping||m.id!==helpId)return;
  var done=helping;if(m.type==='drafts'&&m.drafts){helping=null;done(m.drafts,'');}
  else if(m.type==='failed'){helping=null;done(null,String(m.error||'Something went wrong.'));}
});
function stopHelp(){if(helping){helping=null;send({type:'stop'});}}
function helper(o){
  var box=h('div',{}),open=CLAUDE&&!!o.open,used=false,asked=null,why=h('p',{class:'bad',role:'status'});
  function note(id,most){var n=h('textarea',{id:id,maxlength:String(most)});n.addEventListener('input',function(){used=false;why.textContent='';o.changed();});return n;}
  var did=note('n-did',1500),better=note('n-better',1500),number=note('n-number',300);
  function noted(){return [did,better,number].some(function(n){return !!n.value.trim();});}
  function turn(to){open=to;why.textContent='';notes();if(o.turned)o.turned();o.changed();}
  function show(kids){
    box.textContent='';
    if(open)box.appendChild(h('div',{class:'helper',role:'group','aria-label':'Help with writing'},kids));
    else if(CLAUDE)box.appendChild(h('div',{class:'acts field'},[button('Help me write it',function(){used=false;turn(true);did.focus();})]));}
  function notes(){
    var skill=o.skill();
    show([h('p',{class:'big',text:skill?'Tell us about '+skill:'Tell us what you did'}),h('p',{class:'hint',text:"Short notes are fine. Skip anything you don't remember."}),
      field(skill?'What did you use it for?':'What did you do?','n-did',[did]),field('What got better?','n-better',[better]),
      field('Any number you can stand by?','n-number',[number],'Optional.'),why,
      h('div',{class:'acts'},[button('Write it for me',function(){write('');},'primary'),button('Write it myself',function(){used=true;turn(false);})]),
      h('p',{class:'aside',text:'Your notes and your bullets at this company go to Claude on your own account.'})]);}
  function write(place){
    if(!did.value.trim()&&!better.value.trim()){why.textContent='Write a few words about what you did first.';did.focus();return;}
    if(!o.role()){why.textContent='Choose the company first.';return;}
    why.textContent='';asked={role:o.role(),skill:o.skill(),did:did.value,better:better.value,number:number.value,bullet:o.bullet,place:place,text:o.text()};
    helping=function(d,error){if(d)drafts(d);else{notes();why.textContent=error;}};
    show([h('p',{class:'big',role:'status',text:place?'Writing it for that place...':'Finding the right place and writing it...'}),
      h('p',{class:'hint',text:'This can take up to a minute.'}),h('div',{class:'acts'},[button('Stop',function(){stopHelp();notes();})])]);
    send({type:'help',id:++helpId,about:asked});}
  function use(place,text){used=true;open=false;notes();if(o.turned)o.turned();o.use(place,text);}
  function elsewhere(place){   /* the other bullets of the company, one for each achievement, and a new one */
    var byId={};state.bullets.forEach(function(b){byId[b.id]=b;});
    var to=(o.bullet?[]:state.groups.filter(function(g){return byId[g[0]].role===asked.role&&g.indexOf(place)<0;}).map(function(g){return [g[0],byId[g[0]].text];}));
    if(o.bullet&&place!==o.bullet)to.push([o.bullet,'The bullet you are editing']);
    if(place!=='new')to.push(['new','Make it a new bullet']);
    return to.length?h('div',{class:'elsewhere',role:'group','aria-label':'Other places'},[h('p',{text:'Or put it somewhere else'}),h('div',{class:'list'},to.map(function(x){
      var on=h('input',{type:'radio',name:'h-to'});on.onchange=function(){write(x[0]);};
      return h('label',{},[on,h('span',{text:x[1]})]);}))]):null;}
  function drafts(d){
    var fresh=d.place==='new',back=[button('Try again',function(){write(asked.place);}),button('Change my notes',function(){notes();did.focus();}),
      button('Write it myself',function(){used=true;turn(false);})];
    if(d.already)used=true;
    show([h('p',{class:'big',role:'status',text:d.already?'Your bullet already says this':fresh?'Best place: a new bullet':'Best place: add it to this bullet'}),
      d.why?h('p',{class:'hint',text:d.why}):null,
      d.was?h('p',{class:'aside',text:'Now'}):null,d.was?h('div',{class:'said-now'},[h('p',{text:d.was})]):null,
      d.options.length?h('p',{class:'aside',text:'Choose the one that is true and sounds like you. You can still edit it.'}):null]
      .concat(d.options.map(function(x,i){return h('div',{class:'said-now'},[d.was?changes(d.was,x.text):h('p',{text:x.text}),
        h('div',{class:'acts'},[button(fresh&&o.bullet?'Use as a new bullet':'Use this',function(){use(d.place,x.text);},i?'':'primary'),x.note?h('span',{class:'hint',text:x.note}):null])]);}),
        [h('div',{class:'acts'},back),elsewhere(d.place)]));
    box.scrollIntoView({block:'nearest'});
    o.changed();}
  notes();
  return {node:box,isOpen:function(){return open;},unused:function(){return open&&!used&&noted();},again:function(){if(!helping&&open&&!asked)notes();}};
}

/* o: cancel (another word for it), if any, key (what is edited, for draw), label, save (button text), nodes, chips, value(), problem(), change(value),
   back() (where the focus goes on Cancel), text (the box with the bullet) and help (from helper()), if any, first (the field to start in), ready (it can be saved as it opens),
   what (names the skills asked about, see asker) and no(word) (the answer was no). Returns the function to call on any edit. */
function edit(o){
  asking=null;
  var msg=h('span',{id:'savemsg',role:'status','aria-live':'polite',class:'bad'}),start;
  var save=button(o.save,submit,'primary');
  function isChanged(){return JSON.stringify(o.value())!==start||(!!o.help&&o.help.unused())||o.chips.some(function(c){return !!c.typed();});}
  function submit(){
    o.chips.forEach(function(c){c.take();});
    if(!isChanged()&&!o.ready)return;
    var why=o.help&&o.help.unused()?'you have notes that are not in a bullet yet. Choose Write it for me, or Write it myself to leave them out.':o.problem();
    if(why){msg.textContent='Not saved: '+why;return;}
    go(null);
  }
  var questions=h('div',{}),acts;
  function drop(){questions.textContent='';acts.hidden=false;}
  function go(learn){
    var c=o.change(o.value());if(learn)c.learn=learn;
    msg.textContent='';
    ask(c,function(why,asks){
      drop();
      if(!asks){msg.textContent='Not saved: '+why;save.focus();return;}
      acts.hidden=true;var q=questions.appendChild(asker(asks,go,function(word){
        drop();if(o.no){o.no(word);return;}
        var t=o.text,i=t?t.value.toLowerCase().indexOf(word.toLowerCase()):-1;
        if(t)t.focus();if(i>=0&&t.setSelectionRange)t.setSelectionRange(i,i+word.length);},o.what));q.shown();});
  }
  acts=h('div',{class:'acts'},[save,button(o.cancel||'Cancel',function(){stopHelp();editor=null;draw();dirty();o.back();}),msg]);
  var node=h('div',{class:'editor',role:'group','aria-label':o.label},[
    h('div',{class:'fields'},o.nodes),questions,acts]);
  node.addEventListener('mousedown',function(e){   /* leaving a field adds a chip, which would move the button from under the click */
    if(e.target.closest('.acts,.checks'))e.preventDefault();});
  start=JSON.stringify(o.value());save.disabled=!o.ready;
  editor={key:o.key,node:node,changed:isChanged};
  draw();o.first.focus();node.scrollIntoView({block:'nearest'});
  return function(){drop();save.disabled=!isChanged()&&!o.ready;dirty();};
}
function sure(question,hint,changes,back,verb){   /* the question in place of a row's buttons */
  var msg=h('p',{class:'bad',role:'status'});
  var yes=button(verb||'Delete',function(){
    ask(changes,function(why){msg.textContent='Not '+(verb||'Delete').toLowerCase()+'d: '+why;yes.focus();});},'danger');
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
  if(e.data.ok===false)refused(String(e.data.error||'something went wrong.'),Array.isArray(e.data.ask)&&e.data.ask.length?e.data.ask:null);
});
[].forEach.call(document.querySelectorAll('.sections button:not([aria-current])'),function(b){   /* the other views of the Resume tab */
  b.onclick=function(){send({type:'tab',view:b.getAttribute('data-view')});};});
window.addEventListener('message',function(e){   /* a page made ready out of sight was not heard until now */
  if(e.source===parent&&e.data&&e.data.jitb===1&&e.data.type==='shown')dirty();
});
if(undo)undo.onclick=function(){send({type:'undo',what:WHAT,label:state.last_save});};

/* The app keeps each tab's place: a few filters, and how far down the page and its lists were. */
var kept=remembered(),arrive=null;delete kept.at;   /* arrive() goes to what a link asked for */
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
  if(arrive)arrive();
  var t;window.addEventListener('scroll',function(){clearTimeout(t);t=setTimeout(stay,150);},true);   /* true: the lists' own scrolling too */
}
function words(input){return input.value.toLowerCase().split(/\\s+/).filter(Boolean);}
function matches(terms,parts){var hay=parts.join(' ').toLowerCase();return terms.every(function(w){return hay.indexOf(w)>=0;});}
""".replace("@ITEM@", str(MAX_ITEM_LENGTH))


def _sections(what: str, counts: dict[str, int]) -> str:
    """The main resume, bullets and facts are the three views of the Resume tab. The switch goes through the parent window,
    which asks first when there are unsaved edits."""
    out = []
    for name in RESUME_VIEWS:
        label = ("My resume" if name == "resume" else name.capitalize()) + (f' <span class="n">{counts[name]}</span>' if name in counts else "")
        out.append(f'<button type="button"{" aria-current=page" if name == what else ""} data-view="{name}">{label}</button>')
    return f'<nav class="sections" aria-label="Resume">{"".join(out)}</nav>'


def page(what: str, title: str, about: str, state: dict[str, Any], buttons: str, bar: str, css: str, script: str,
         counts: dict[str, int] | None = None) -> str:
    """The whole page. `state` reaches it as JSON and is set as text, never as HTML. `counts` is how many bullets and
    facts there are, for the switch between the views."""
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
{_sections(what, counts or {}) if what in RESUME_VIEWS else ""}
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
