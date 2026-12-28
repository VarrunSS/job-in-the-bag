"""The Gaps page of the desktop app: one topic to answer at a time, with the rest beside it."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard, editkit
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
.name{font-weight:650}
.row p.name{margin:0}
.has{color:var(--muted);font-size:13px}
"""

_SCRIPT = """
var asks=['open','skipped'].map(function(s){return state.topics.filter(function(t){return t.status===s;});});
var fresh=asks[0],skipped=asks[1],now=fresh[0]||null;   /* now is the topic being asked about */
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
  touched=edit({key:t.key,label:'Yes to '+t.name,save:'Save answer',chips:[],ready:true,text:text,help:help,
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
    change:function(v){return v;},
    back:function(){focusOn('data-say','yes');}});
}

function topicCard(t){
  var msg=h('p',{class:'bad',role:'status'});
  function say(text,answer,cls,act,label){
    var b=button(text,act||function(){ask({topic:t.key,answer:answer},function(why){msg.textContent='Not saved: '+why;b.focus();});},cls,label);
    b.setAttribute('data-say',answer);return b;}
  return h('section',{class:'card'},[h('h2',{text:t.name}),h('p',{class:'asked muted',text:jobs(t)}),
    h('ul',{class:'said'},t.texts.map(function(x){return h('li',{text:x});}))].concat(editor?[editor.node]:[
    h('strong',{text:'Have you used it?'}),
    h('div',{class:'acts'},[say('Yes','yes','primary',function(){openYes(t);},'Yes, I have used '+t.name),
      say('No','no','',null,'No, never ask about '+t.name+' again'),say('Skip','skip','',null,'Skip '+t.name+' for now')]),
    h('p',{class:'hint',text:'A no is not asked again. Skip brings it back later.'}),msg]));
}
function rest(title,topics){
  topics=topics.filter(function(t){return t!==now;});
  if(!topics.length)return null;
  return h('section',{class:'card'},[h('h2',{},[h('span',{text:title+' '}),h('span',{class:'muted',text:String(topics.length)})]),
    rows(topics.map(function(t){
      var go=button('Answer',function(){
        now=t;draw();var b=document.querySelector('[data-say]');b.focus();b.closest('.card').scrollIntoView({block:'nearest'});},'','Answer '+t.name);
      go.disabled=!!editor;
      return h('div',{class:'row'},[h('div',{class:'body'},[h('p',{class:'name',text:t.name}),
        h('div',{class:'muted small',text:t.jobs+(t.jobs===1?' job':' jobs')})]),h('div',{class:'acts'},[go])]);}))]);
}
function wrote(){   /* the bullet the last answer added or changed */
  if(!state.saw)return null;
  return h('p',{class:'wrote'},[h('span',{text:'Your last answer is in a bullet at '+state.saw_role+'. '}),
    button('See it in Bullets',function(){send({type:'tab',view:'bullets',at:state.saw});})]);}
function draw(){
  clear();
  var last=wrote();if(last)list.appendChild(last);
  list.appendChild(now?topicCard(now):h('section',{class:'card'},[h('h2',{text:'Nothing new to answer'}),
    h('p',{class:'muted',text:'Topics appear here when a review finds something a job wants and your resume does not show.'})]));
  var n=state.untagged,side=[rest('Up next',fresh),rest('Skipped',skipped),n?h('section',{class:'card'},[h('h2',{text:'Not grouped yet'}),
    h('p',{class:'muted',text:n+(n===1?' gap has':' gaps have')+' no topic. The gap interview in Claude groups '+(n===1?'it, and it appears':'them, and they appear')+' here after that.'}),
    h('div',{class:'acts'},[button('Copy command',function(){send({type:'copy',text:'/jobinthebag:gaps'});},'','Copy the gap interview command')])]):null]
    .filter(Boolean);
  if(side.length)list.appendChild(h('div',{class:'side'},side));
  fit();
}
""".replace("@TEXT@", str(MAX_TEXT))


def render(state: dict[str, Any]) -> str:
    """The page for `gapsedit.current(home, now)`."""
    count = dashboard._plural(len(state["topics"]), "topic", "topics") if state["topics"] else "No topics"
    return editkit.page("gaps", "Gaps", f"{count} to answer. Jobs asked for these and your resume did not show them.",
                        state, "", "", _CSS, _SCRIPT)
