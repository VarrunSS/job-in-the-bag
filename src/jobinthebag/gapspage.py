"""The Gaps page of the desktop app: sort every topic with one click, then add details to the yeses, one at a time."""
from __future__ import annotations

from typing import Any

from jobinthebag import editkit
from jobinthebag.bulletedit import MAX_TEXT

_CSS = """
#list{display:grid;grid-template-columns:minmax(0,3fr) minmax(240px,2fr);gap:18px;align-items:start;margin:22px 0}
#list .card{margin:0}
#list .side{display:grid;gap:18px}
@media (max-width:820px){#list{grid-template-columns:minmax(0,1fr)}}
.card h2{overflow-wrap:anywhere}
.asked{margin:0 0 12px;overflow-wrap:anywhere}
.said{margin:0 0 18px;padding-left:18px;overflow-wrap:anywhere}
.said li{margin:0 0 4px}
.card .acts{flex-wrap:wrap;margin:10px 0 0}
.row .acts{margin:0}
.fields[hidden],.field[hidden]{display:none}
.byhand>*{flex:1 1 100%;grid-column:1/-1}
.wrote{grid-column:1/-1;margin:0;display:flex;gap:8px 14px;align-items:center;flex-wrap:wrap}
.how{flex:1 1 100%}
.how p{margin:0 0 10px;min-height:1.5em}
.prog{height:8px;border-radius:4px;background:var(--mute-bg);overflow:hidden}
.prog i{display:block;height:100%;width:0;border-radius:4px;background:var(--accent);transition:width .45s cubic-bezier(.2,.8,.2,1),background .3s}
.prog i.full{background:var(--ok)}
.first{margin:0 0 18px}
.group+.group{margin-top:26px}
.group h2{margin:0}
.group .hint{margin:2px 0 10px}
.group .hint.all{color:var(--ok)}
.whole{grid-column:1/-1;max-width:760px}
.topic{align-items:center}
.one{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.sorted{padding:4px 0;color:var(--muted)}
.row.yes{padding:4px 0}
button.link{border-color:transparent;background:none;color:var(--accent);padding:4px 8px;text-align:left;overflow-wrap:anywhere;white-space:normal}
.row.yes button.link{margin-left:-8px}
.track{display:flex;flex-wrap:wrap;gap:8px 18px;list-style:none;margin:0 0 20px;padding:0;color:var(--muted)}
.track li{display:flex;gap:7px;align-items:center;overflow-wrap:anywhere}
.track .now{color:var(--text);font-weight:650}
.dot{flex:none;box-sizing:border-box;width:20px;height:20px;border-radius:50%;border:2px solid var(--line)}
.now .dot{border-color:var(--accent)}
.ticked{border:0;background:var(--ok);position:relative}
.ticked::after{content:"";position:absolute;left:7px;top:3px;width:4px;height:9px;border:solid var(--card);border-width:0 2.5px 2.5px 0;transform:rotate(45deg)}
.shrink{animation:shrink .32s cubic-bezier(.2,.8,.2,1)}
.drop{animation:drop .32s cubic-bezier(.2,.8,.2,1)}
.slide{animation:slide .3s cubic-bezier(.2,.8,.2,1)}
.pop{animation:pop .35s cubic-bezier(.3,1.5,.5,1)}
.pop::after{animation:tick .3s .15s ease-out both}
@keyframes shrink{from{padding:18px 0;background:var(--accent-bg)}}
@keyframes drop{from{transform:translate(-26px,-6px);opacity:0}}
@keyframes slide{from{transform:translateX(24px);opacity:0}}
@keyframes pop{from{transform:scale(.3)}}
@keyframes tick{from{clip-path:inset(100% 0 0 0)}to{clip-path:inset(-2px)}}
@media (prefers-reduced-motion:reduce){.prog i{transition:none}.shrink,.drop,.slide,.pop,.pop::after{animation:none}}
.name{font-weight:650}
.row p.name{margin:0}
.has{color:var(--muted);font-size:13px}
"""

_SCRIPT = """
function jobs(t){
  var c=t.companies,who=c.length>4?c.slice(0,4).join(', ')+' and '+(c.length-4)+' more':c.join(', ');
  return 'Asked by '+t.jobs+(t.jobs===1?' job':' jobs')+(who?': '+who:'');
}
function plain(s){return s.normalize('NFKC').toLowerCase().replace(/[^a-z0-9#+]+/g,'')||s.trim().toLowerCase();}   /* as the engine compares names */
function inFacts(name){   /* the engine decides; this only fills in the form */
  var want=plain(name);
  return want&&state.skills.filter(function(s){return [s.name].concat(s.aliases).some(function(n){return plain(n)===want;});})[0]||null;
}

function openYes(t){
  var touched=function(){},picked='',had=inFacts(t.name);function changed(){show();touched();}
  var name=h('input',{type:'text',id:'f-name',maxlength:'100',autocomplete:'off'});name.value=had?had.name:t.name;
  var depth=h('select',{id:'f-depth'},[h('option',{value:'strong',text:'Strong: used hands on, fine in a bullet or the summary'}),
    h('option',{value:'working',text:'Working knowledge: a skills line only'})]);
  var hint=h('p',{class:'hint'});
  var rows=state.roles.map(function(r,i){
    var on=h('input',{type:'checkbox',id:'f-r'+i}),note=h('span',{class:'has',text:'in your facts'});
    var row={role:r,on:on,note:note,ticked:false,node:h('label',{for:'f-r'+i},[on,h('span',{text:r}),note])};
    on.onchange=function(){row.ticked=on.checked;changed();};
    return row;});
  /* A detail belongs in the bullet it is about, so that comes first. What is typed for each choice is kept. */
  var where=h('select',{id:'f-where'}),text=h('textarea',{id:'f-text',maxlength:'@TEXT@'}),which=h('select',{id:'f-which'});
  var mode=state.bullets.length?'up':'new',mine=null,typed={};   /* mine is the bullet to update */
  function go(id,label,to){
    var b=h('input',{type:'radio',name:'f-to',id:id});b.onchange=function(){turn(to,mine);};
    return {on:b,to:to,node:h('label',{for:id},[b,h('span',{text:label})])};}
  var ways=[go('f-to-up','Update a bullet you have','up'),go('f-to-new','Add a new bullet','new')];
  function turn(to,b){
    typed[mode==='up'&&mine?mine.id:mode]=text.value;mode=to;mine=b;
    var key=to==='up'&&b?b.id:to;text.value=typed[key]!==undefined?typed[key]:to==='up'&&b?b.text:'';changed();}
  var words=field('Bullet','f-text',[text],'One sentence, true as written. It is checked against your facts when you save.');
  var whichField=field('Which bullet?','f-which',[which],'Optional. Your new detail goes into it, so you do not end up with two of the same.'),whereField=field('For the company','f-where',[where]);
  var help=helper({open:true,role:function(){return where.value;},skill:function(){return name.value.trim();},bullet:'',text:function(){return '';},changed:changed,
    turned:function(){show();},
    use:function(place,said){
      picked=where.value;turn(place==='new'?'new':'up',state.bullets.filter(function(b){return b.id===place;})[0]||null);
      text.value=said;changed();text.focus();}});
  var hand=h('div',{class:'fields hand'},[h('div',{class:'field',role:'group','aria-label':'Where should this go?'},[
    h('label',{text:'Where should this go?'}),h('div',{class:'checks'},ways.map(function(w){return w.node;}))]),whichField,words]);   /* what to choose without help */
  var bullet=h('div',{class:'fields byhand'},[h('p',{class:'hint whole',text:'A bullet is optional. Without one, only the skill is saved.'}),whereField,help.node,hand]);
  var no=h('p',{class:'hint'});
  function strong(){   /* the ticked roles a bullet may show it in */
    if(had&&had.placement.length)return [];
    return rows.filter(function(r){
      return r.on.checked&&(r.mine?(had.depth_by_role[r.role]||had.depth):depth.value)==='strong';}).map(function(r){return r.role;});
  }
  function show(){
    had=inFacts(name.value);
    rows.forEach(function(r){
      r.mine=!!had&&(had.roles.indexOf('*')>=0||had.roles.indexOf(r.role)>=0);
      r.on.disabled=r.mine;r.on.checked=r.mine||r.ticked;r.note.hidden=!r.mine;});
    hint.textContent=had?had.name+' is in your facts already. This is for the roles you add; the others stay as they are.':'';
    var can=strong(),role=picked?(can.indexOf(picked)>=0?picked:''):can.length===1?can[0]:'';
    where.textContent='';   /* never a role the user did not choose: the claim would be about another job */
    (role?[]:['']).concat(can).forEach(function(r){where.appendChild(h('option',{value:r,text:r||'Choose the role'}));});
    where.value=role;
    var some=state.bullets.filter(function(b){return can.indexOf(b.role)>=0||b===mine;});
    which.textContent='';which.appendChild(h('option',{value:'',text:some.length?'No bullet, only the skill':'No bullet for this role yet'}));
    some.forEach(function(b){which.appendChild(h('option',{value:b.id,text:b.role+': '+short(b.text)}));});
    which.value=mine?mine.id:'';
    ways.forEach(function(w){w.on.checked=w.to===mode;});
    hand.hidden=help.isOpen();whereField.hidden=help.isOpen()?can.length<2:mode!=='new';
    whichField.hidden=mode!=='up';words.hidden=mode==='up'&&!mine;
    bullet.hidden=!can.length&&!text.value.trim();   /* what was typed never disappears */
    no.textContent=can.length?'':had&&had.placement.length?'Your facts keep '+had.name+' out of bullets.'
      :rows.some(function(r){return r.on.checked;})?'Working knowledge cannot go in a bullet.':'';
  }
  [name,text].forEach(function(n){n.addEventListener('input',changed);});name.addEventListener('change',help.again);
  depth.onchange=changed;
  which.onchange=function(){turn('up',state.bullets.filter(function(b){return b.id===which.value;})[0]||null);};
  where.onchange=function(){picked=where.value;changed();};show();
  touched=edit({key:t.key,label:'Details for '+t.name,save:'Save answer',cancel:'Back to the list',chips:[],ready:true,text:text,help:help,
    first:rows.filter(function(r){return !r.on.disabled;}).map(function(r){return r.on;})[0]||text,
    nodes:[field('Skill','f-name',[name],'As it should read on a resume.'),
      h('div',{class:'field',role:'group','aria-label':'Where you used it'},[h('label',{text:'Where?'}),
        h('div',{class:'checks'},rows.map(function(r){return r.node;})),
        rows.length?null:h('p',{class:'hint',text:'Your resume tracks have no roles to choose from yet.'})]),
      field('How well?','f-depth',[depth,hint]),bullet,no],
    value:function(){
      var said=text.value.trim();
      return {topic:t.key,answer:'yes',skill:{name:name.value.trim(),depth:depth.value,
        roles:rows.filter(function(r){return r.on.checked;}).map(function(r){return r.role;})},
        bullet:mode==='up'?(mine?{id:mine.id,text:said}:null):said?{role:where.value,text:said}:null};},
    problem:function(){
      if(!name.value.trim()){name.focus();return 'name the skill first.';}
      if(!rows.some(function(r){return r.on.checked;})){if(rows.length)rows[0].on.focus();return 'tick where you used it first.';}
      if(mode==='up'){
        if(!mine)return '';
        text.focus();
        if(!text.value.trim()||text.value.trim()===mine.text)return 'add the detail to the bullet first, or choose no bullet.';
        return strong().indexOf(mine.role)>=0?'':'tick '+mine.role+' and say you know it well there, or choose no bullet.';}
      if(text.value.trim()&&!where.value&&strong().length){where.focus();return 'choose the role the bullet is for.';}
      if(text.value.trim()&&!where.value){text.focus();return 'a bullet needs a role where you know it well. Change the depth, or clear the bullet.';}
      return '';},
    change:function(v){   /* its tick shows only if the facts have it after the reload */
      kept.done=finished().map(function(a){return a.key;}).concat(t.key).join('|');kept.just=t.key;return v;},
    back:toList});
}

/* First every topic is sorted with one click, in the list. Then only the yeses are asked about, one at a time. `kept`
   holds the second step and which topics it has done, so that both outlive the reload after a save. */
var SORTS=root.getAttribute('data-sorts')==='1',said={},sure={},wrong={},last='';   /* said: answers given on this page; sure: those that are saved */
var bar=document.getElementById('prog'),line=document.getElementById('said');
function answer(t){return said[t.key]!==undefined?said[t.key]:t.status==='used'?'used':'';}
function yeses(){return state.topics.filter(function(t){return answer(t)==='used';});}
function finished(){return (kept.done||'').split('|').map(function(k){
  return state.answered.filter(function(a){return a.key===k;})[0];}).filter(Boolean);}
function progress(done,all,from){
  if(from!==undefined){bar.style.width=Math.round(from/all*100)+'%';void bar.clientWidth;}   /* start there, so that it is seen to move */
  bar.style.width=(all?Math.round(done/all*100):0)+'%';bar.className=all&&done===all?'full':'';
  bar.parentNode&&(bar.parentNode.hidden=!all);
}
function sort(t,to,from){
  said[t.key]=to==='open'?'':to;delete wrong[t.key];last=to==='open'?'':t.key;
  if(undo)undo.hidden=true;   /* it is about an older answer; Change takes these back */
  draw();last='';
  var again=[].slice.call(list.querySelectorAll('.ask')).filter(function(b){return b.getAttribute('data-say')===(to==='open'?'used':to);});
  var next=again.filter(function(b){return to==='open'?b.getAttribute('data-topic')===t.key:Number(b.getAttribute('data-at'))>from;})[0]||again[0];
  if(next)next.focus();
  if(!SORTS){var one={};one[t.key]=to;ask({sort:one},function(why){back([t.key],why);});return;}
  send({type:'sort',topic:t.key,answer:to,waiting:state.topics.filter(function(x){return answer(x)==='used'||x.status==='open'&&!answer(x);}).length});
}
function back(keys,why){keys.forEach(function(k){if(sure[k]===undefined)delete said[k];else said[k]=sure[k];wrong[k]=why;});draw();}
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||m.type!=='sorted'||!Array.isArray(m.topics))return;
  if(m.ok)m.topics.forEach(function(k){sure[k]=said[k];});else back(m.topics,String(m.error||'something went wrong.'));
});

var SAID={used:'yes',no:'no, not asked again',skip:'later'},at=0;
function topicRow(t){
  var a=answer(t),n=at++;
  if(a)return h('div',{class:'row topic sorted'+(t.key===last?' shrink':'')},[h('div',{class:'body',text:t.name+': '+SAID[a]}),
    button('Change',function(){sort(t,'open',n);},'link','Change your answer to '+t.name)]);
  function say(text,to,label){
    var b=button(text,function(){sort(t,to,n);},'ask',label);
    b.setAttribute('data-say',to);b.setAttribute('data-at',String(n));b.setAttribute('data-topic',t.key);return b;}
  return h('div',{class:'row topic'},[h('div',{class:'body'},[h('p',{class:'name',text:t.name}),
      t.texts.length?h('div',{class:'muted small one',text:t.texts[0]}):null,wrong[t.key]?h('p',{class:'bad',role:'status',text:'Not saved: '+wrong[t.key]}):null]),
    h('div',{class:'acts'},[say('Yes','used','Yes to '+t.name),say('No','no','No to '+t.name+', and never ask again'),
      t.status==='skipped'?null:say('Later','skip','Ask about '+t.name+' later')])]);
}
function group(title,hint,topics){
  if(!topics.length)return null;
  var over=topics.every(function(t){return !!answer(t);});
  return h('section',{class:'group'},[h('h2',{text:title}),h('p',{class:over?'hint all':'hint',text:over?'All sorted':hint}),rows(topics.map(topicRow))]);
}
function toDetails(t){kept={step:'details',done:''};details(t);}
function details(t){openYes(t);window.scrollTo(0,0);}
function toList(){kept={};editor=null;draw();window.scrollTo(0,0);}
function yesCard(){
  var y=yeses();
  return h('section',{class:'card'},[h('h2',{text:y.length?'Your yeses':'Your yeses go here'}),
    h('p',{class:'hint',text:y.length?'Next, say where you used each one. Until then it is not on your resume.':'You add the details afterwards, only for these.'}),
    y.length?rows(y.map(function(t){return h('div',{class:'row yes'+(t.key===last?' drop':'')},[button(t.name,function(){toDetails(t);},'link','Add details to '+t.name)]);})):null,
    y.length?h('div',{class:'acts'},[button('Add details to '+y.length,function(){toDetails(y[0]);},'primary')]):null]);
}
function drawList(){
  var all=state.topics,many=all.filter(function(t){return t.jobs>1&&t.status!=='skipped';}),one=all.filter(function(t){return t.jobs<2&&t.status!=='skipped';});
  var off=all.filter(function(t){return t.status==='skipped';}),left=many.concat(one).filter(function(t){return !answer(t);}).length;
  var total=state.sorted+all.length,n=total-left,useful=many.length&&many.every(function(t){return !!answer(t);});
  progress(all.length?n:0,all.length?total:0);
  line.textContent=!all.length?'':!left?'All sorted.'+(yeses().length?' Next, add details to your yeses.':''):
    n?n+' sorted, '+left+' to go.'+(useful?' The most useful ones are done.':''):left+' to sort.';
  var last=wrote();if(last)list.appendChild(last);
  at=0;
  list.appendChild(all.length?h('section',{class:'card'},[h('p',{class:'first',text:'Say yes only if you could talk about it in an interview.'}),
      group('Asked by more than one job','Start here. These help the most.',many),group('Asked by one job',many.length?'These can wait.':'',one),
      group('Put off','You chose Later for these.',off)])
    :h('section',{class:'card'},[h('h2',{text:'Nothing new to answer'}),
      h('p',{class:'muted',text:'Topics appear here when a review finds something a job wants and your resume does not show.'})]));
  var u=state.untagged;
  list.appendChild(h('div',{class:'side'},[all.length?yesCard():null,u?h('section',{class:'card'},[h('h2',{text:'Not grouped yet'}),
    h('p',{class:'muted',text:u+(u===1?' gap has':' gaps have')+' no topic. The gap interview in Claude groups '+(u===1?'it, and it appears':'them, and they appear')+' here after that.'}),
    h('div',{class:'acts'},[button('Copy command',function(){send({type:'copy',text:'/jobinthebag:gaps'});},'','Copy the gap interview command')])]):null]));
}
function drawDetails(){
  var done=finished(),left=yeses(),now=editor&&left.filter(function(t){return t.key===editor.key;})[0];
  var just=done.filter(function(a){return a.key===kept.just;})[0],all=done.length+left.length;
  progress(done.length,all,just?done.length-1:undefined);
  line.textContent=(just?just.name+' saved. ':'')+(!left.length?'All done.':left.length===1?'Last one.':left.length+' to go.');
  var track=h('ul',{class:'track'},done.map(function(a){return h('li',{},[h('span',{class:'dot ticked'+(a===just?' pop':'')}),h('span',{text:a.name}),h('span',{class:'sr',text:', saved'})]);})
    .concat(left.map(function(t){return h('li',t===now?{class:'now','aria-current':'step'}:{},[h('span',{class:'dot'}),h('span',{text:t.name})]);})));
  if(now){list.appendChild(h('section',{class:'card whole slide'},[track,h('h2',{text:now.name}),h('p',{class:'asked muted',text:jobs(now)}),
    h('ul',{class:'said'},now.texts.map(function(x){return h('li',{text:x});})),editor.node]));return;}
  var more=state.topics.filter(function(t){return t.status==='open'&&!answer(t);}).length,last=wrote();
  if(last)list.appendChild(last);
  list.appendChild(h('section',{class:'card whole slide'},[h('h2',{text:done.length+(done.length===1?' gap closed':' gaps closed')}),
    h('p',{class:'muted',text:'Your next resumes can use '+(done.length===1?'it':'them')+' when a job asks.'}),track,
    h('div',{class:'acts'},[button(more?'Sort the other '+more:'Back to the list',toList,'primary')])]));
}
function wrote(){   /* the bullet the last answer added or changed */
  if(!state.saw)return null;
  return h('p',{class:'wrote'},[h('span',{text:'Your last answer is in a bullet at '+state.saw_role+'. '}),
    button('See it in Bullets',function(){send({type:'tab',view:'bullets',at:state.saw});})]);}
function draw(){
  clear();
  if(kept.step==='details')drawDetails();else drawList();
  fit();
}
if(kept.step==='details'&&!yeses().length&&!finished().length)kept={};   /* nothing of it is left */
if(kept.step==='details')arrive=function(){
  var y=yeses();if(y.length)details(y[0]);else window.scrollTo(0,0);
  delete kept.just;if(!y.length)kept={};remember(kept);};   /* a refresh does not play it again, and the end is shown once */
""".replace("@TEXT@", str(MAX_TEXT))


def render(state: dict[str, Any]) -> str:
    """The page for `gapsedit.current(home, now)`."""
    bar = '<div class="how"><p id="said" class="muted" role="status"></p><div class="prog" aria-hidden="true"><i id="prog"></i></div></div>'
    return editkit.page("gaps", "Gaps", "Jobs asked for these and your resume did not show them.", state, "", bar, _CSS, _SCRIPT)
