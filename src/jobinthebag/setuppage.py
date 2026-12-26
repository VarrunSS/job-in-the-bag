"""The first-time setup page of the desktop app: preferences, then the resume, then where jobs come from.

Like the other tabs it writes nothing itself. It hands a file or pasted text to its parent window, which reads the
file, asks Claude to sort the text and has the engine check the answer. The user then confirms it here."""
from __future__ import annotations

from typing import Any

from jobinthebag import editkit
from jobinthebag.dashboard import esc
from jobinthebag.setupedit import MAX_TEXT

_CSS = """
.steps{display:flex;gap:8px 22px;flex-wrap:wrap;list-style:none;margin:20px 0;padding:0;color:var(--muted);font-size:14px}
.steps [aria-current]{color:var(--accent);font-weight:650}
.steps .done{color:var(--ok)}
.step{max-width:760px;margin-top:20px}
.step h2{margin:0 0 6px}
.step h2:focus{outline:0}
.step .half{flex:1 1 45%;min-width:220px}
.step>p{margin:0 0 16px}
.step h3{margin:26px 0 4px;font-size:16px}
.step .acts{flex-wrap:wrap;white-space:normal;margin-top:20px;align-items:center}
.step textarea{font:inherit;width:100%;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);
color:var(--text);resize:vertical}
.step select{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
.drop{border:1.5px dashed var(--muted);border-radius:14px;padding:26px 16px;text-align:center;margin:0 0 18px}
.drop.over{border-color:var(--accent);background:var(--accent-bg)}
.drop p{margin:0 0 10px}
.job{border-top:1px solid var(--line);padding:16px 0}
.bullet{display:flex;gap:10px;align-items:flex-start;margin:10px 0}
.bullet>div{flex:1;min-width:0}
.bullet button{flex:none}
.look{color:var(--warn);font-size:13px;margin:4px 0 0}
.look label{display:inline-flex;gap:6px;align-items:center;font-weight:600}
.skill{display:flex;gap:10px 16px;flex-wrap:wrap;align-items:center;border-top:1px solid var(--line);padding:12px 0}
.skill .name{flex:1 1 200px;min-width:0;overflow-wrap:anywhere}
.skill input[type=number]{font:inherit;width:84px;padding:7px 8px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
.company{display:flex;gap:10px 16px;align-items:center;border-top:1px solid var(--line);padding:12px 0}
.company .name{flex:1;min-width:0;overflow-wrap:anywhere}
.company p{margin:0}
.company select{width:176px}
.used{flex:1 1 100%;display:flex;gap:4px 14px;flex-wrap:wrap;font-size:14px;border:0;margin:0;padding:0}
.used label,.tick{display:flex;gap:6px;align-items:center}
.tick{margin:8px 0}
.tick input{flex:none}
code{overflow-wrap:anywhere}
.kept{max-width:760px;margin-top:20px;background:var(--accent-bg);border-color:var(--accent)}
.kept h2{margin:0 0 4px}
.kept p{margin:0}
.kept .one{display:flex;gap:10px 16px;align-items:center;flex-wrap:wrap;margin-top:14px}
.kept .one>div{flex:1 1 240px;min-width:0;overflow-wrap:anywhere}
"""

_SCRIPT = """
var step=!state.done.preferences?'preferences':!state.done.resume?'resume':state.limits?'limits':!state.done.sources?'sources':'finish';
var NAMES={preferences:'Your preferences',resume:'Your resume',sources:'Job sources'};
var RUN='/jobinthebag:scout',HELP='/jobinthebag:setup';
var phase=state.have.length?'stuck':'add',source='',pictures=0,draft=null,note_='',touched=false,line=null;
editor={changed:function(){return touched;}};   /* the app asks before leaving unsaved work */
function touch(){if(!touched){touched=true;dirty();}}
function p(text,cls){return h('p',{class:cls||'',text:text});}
function acts(kids){line=h('span',{class:'bad',role:'status','aria-live':'polite',id:'savemsg',text:note_});note_='';return h('div',{class:'acts'},kids.concat([line]));}
function refuse(why){line.textContent=why;}
function go(ph){phase=ph;draw();window.scrollTo(0,0);var f=list.querySelector('h2');if(f)f.focus();}
function save(what,value){var c={};c[what]=value;ask(c,function(why){refuse('Not saved: '+why);});}
function text(label,id,value,hint,onchange,area){
  var n=h(area?'textarea':'input',area?{id:id,rows:area}:{type:'text',id:id,autocomplete:'off'});n.value=value;
  n.addEventListener('input',function(){touch();onchange(n.value);});
  return h('div',{class:area?'field':'field half'},[h('label',{for:id,text:label}),n,hint?p(hint,'hint'):null]);
}
/* A mark on something that is not in the resume as written, with a box to confirm it. Typing confirms it too. */
function mark(what,yes,isOk,setOk){
  var box=h('input',{type:'checkbox'});box.checked=isOk();
  box.addEventListener('change',function(){touch();setOk(box.checked);});
  return {node:h('p',{class:'look'},[h('span',{text:what+' '}),h('label',{},[box,h('span',{text:yes})])]),typed:function(){setOk(true);box.checked=true;}};
}
function notFound(){return pictures?'Read from a picture.':'Not in your resume as written.';}
function tick(label,checked,onchange){
  var n=h('input',{type:'checkbox'});n.checked=checked;n.addEventListener('change',function(){touch();onchange(n.checked);});
  return h('label',{class:'tick'},[n,h('span',{text:label})]);
}
function later(){return state.done.preferences?button('Finish later',function(){send({type:'tab',view:'jobs'});}):null;}

/* ---- step 1 */
function preferences(){
  var v=state.values,noop=touch;
  var where=chips('locations','Where you will work',v.locations,'Cities or countries. Leave it empty for anywhere.',null,noop);
  var titles=chips('include_titles','Words in the job titles you want',v.include_titles,'For example senior, lead. These jobs come first.',null,noop);
  var stack=chips('stack_words','Technologies you want to work with',v.stack_words,'For example python, react.',null,noop);
  var pay={salary_floor:String(v.salary_floor),currency:v.currency},remote=v.remote_ok,contracts=v.contracts_ok;
  return [h('h2',{tabindex:'-1',text:'What are you looking for?'}),p('You can change all of this later on the Preferences tab.','muted'),
    h('div',{class:'fields'},[where.node,
      h('div',{class:'field'},[tick('Remote jobs are fine',remote,function(x){remote=x;}),tick('Contract and day-rate jobs are fine',contracts,function(x){contracts=x;})]),
      text('Lowest salary','f-salary',pay.salary_floor,'Per year. 0 means no minimum.',function(x){pay.salary_floor=x;}),
      text('Currency','f-currency',pay.currency,'Three letters, such as GBP.',function(x){pay.currency=x;}),titles.node,stack.node]),
    acts([button('Continue',function(){
      [where,titles,stack].forEach(function(c){c.take();});
      var n=Number(pay.salary_floor.replace(/[, ]/g,'')||'0');
      if(!isFinite(n)){refuse('Not saved: the lowest salary must be a number.');return;}
      save('create',{locations:where.values,remote_ok:remote,contracts_ok:contracts,salary_floor:n,currency:pay.currency,
        include_titles:titles.values,stack_words:stack.values});},'primary')])];
}

/* ---- step 2 */
function take(file){
  if(!file)return;
  if(!/\\.(pdf|docx|txt|md)$/i.test(file.name)){refuse('Choose a PDF, Word (.docx) or text file.');return;}
  if(file.size>10e6){refuse('That file is larger than 10 MB.');return;}
  refuse('');wait('Reading your file...');
  file.arrayBuffer().then(function(b){send({type:'read',name:file.name,data:b});},function(){failed('That file could not be read.');});
}
var waiting=state.have.length?'You already have '+state.have.join(' and ')+', so this step will not replace '+(state.have.length>1?'them':'it')+'.':'';
function wait(text){waiting=text;go('wait');}
function failed(why){note_=why;go(source?'text':'add');}
function read(){
  if(source.trim().length<100&&!pictures){refuse('That is too short to be a resume.');return;}
  if(source.length>MAX_TEXT){refuse('That is longer than a resume. Leave out what does not belong to it.');return;}
  touch();wait('Claude is reading your resume. This can take a minute or two.');send({type:'ask',text:source});
}
function add(){
  var pick=h('input',{type:'file',id:'f-file',accept:'.pdf,.docx,.txt,.md',hidden:''});
  pick.addEventListener('change',function(){take(pick.files[0]);});
  var drop=h('div',{class:'drop'},[p('Drop your resume here: PDF or Word'),button('Choose a file',function(){pick.click();}),pick]);
  drop.addEventListener('dragover',function(e){e.preventDefault();drop.className='drop over';});
  drop.addEventListener('dragleave',function(){drop.className='drop';});
  drop.addEventListener('drop',function(e){e.preventDefault();drop.className='drop';take(e.dataTransfer.files[0]);});
  var area=h('textarea',{id:'f-text',rows:'5'});area.value=source;area.addEventListener('input',function(){source=area.value;pictures=0;touch();});
  return [h('h2',{tabindex:'-1',text:'Add your resume'}),p('Claude sorts it into jobs, bullets and skills. You check the result before anything is saved.','muted'),drop,
    h('div',{class:'field'},[h('label',{for:'f-text',text:'Or paste the text'}),area]),
    p('Your resume text goes to Claude on your own account and counts towards your usage. The app asks before the first time.','hint'),
    acts([button('Read my resume',read,'primary'),back(),later()])];
}
var made=null;   /* the text and pictures the review came from; what is saved is checked against them */
function back(){return draft?button('Back to the review',function(){source=made.text;pictures=made.pictures;go('review');}):null;}
function check(){
  if(pictures&&!source.trim())return [h('h2',{tabindex:'-1',text:'This PDF has no text in it'}),
    p('It looks scanned. Claude can read pictures of its '+(pictures===1?'page':'first '+pictures+' pages')+' instead. Nothing can be checked word for word then, so you will be asked to confirm each bullet.'),
    acts([button('Send the pictures to Claude',read,'primary'),button('Choose another file',function(){pictures=0;go('add');}),later()])];
  var area=h('textarea',{id:'f-text',rows:'18','aria-label':'The text of your resume'});area.value=source;
  area.addEventListener('input',function(){source=area.value;touch();});
  return [h('h2',{tabindex:'-1',text:'Is this your resume?'}),
    p('This is the text in your file. Fix anything out of order, such as two columns that were mixed together.','muted'),area,
    p('This text goes to Claude on your own account and counts towards your usage. The app asks before the first time.','hint'),
    acts([button('Read my resume',read,'primary'),button('Choose another file',function(){source='';go('add');}),back(),later()])];
}
function waitPage(){return [h('h2',{tabindex:'-1',text:waiting}),acts([button('Stop',function(){send({type:'stop'});failed('Stopped.');})])];}
function stuck(){return [h('h2',{tabindex:'-1',text:state.have.length?'Part of this is already there':'The app cannot ask Claude here'}),p(waiting),
  p('You can finish this step in a Claude chat instead. Copy this command, paste it in Claude and answer its questions. Then choose Refresh here.'),
  p(HELP),acts([button('Copy the command',function(){send({type:'copy',text:HELP});},'primary'),state.have.length?null:button('Try again',function(){go('add');}),later()])];}

function grow(area){area.rows=Math.max(2,Math.ceil(area.value.length/85));}
function bullet(job,b,k){
  var area=h('textarea',{'aria-label':'Bullet '+(k+1)+' of '+job.company}),look=null;area.value=b.text;grow(area);
  if(!b.sure)look=mark(pictures?'Read from a picture.':'Not word for word in your resume.','This is right',function(){return !!b.ok;},function(on){b.ok=on;});
  area.addEventListener('input',function(){touch();b.text=area.value;b.ok=true;if(look)look.typed();grow(area);});   /* the user's own words */
  return h('div',{class:'bullet'},[h('div',{},[area,look&&look.node]),
    button('Remove',function(){touch();job.bullets.splice(job.bullets.indexOf(b),1);keepPlace();},'','Remove bullet '+(k+1)+' of '+job.company)]);
}
function keepPlace(){var y=window.scrollY;draw();window.scrollTo(0,y);}
function claim(o,key,label,id,hint,area){
  var look=null;o.ok=o.ok||{};
  if(o.unsure.indexOf(key)>=0){
    var now=key==='end'&&!o.end;
    look=mark(now?'No end date found.':notFound(),now?'I work here now':'This is right',function(){return !!o.ok[key];},function(on){o.ok[key]=on;});
  }
  var node=text(label,id,o[key],hint,function(x){
    o[key]=x;o.ok[key]=true;if(look)look.typed();
    if(key==='start'&&o.unsure.indexOf('end')<0)o.ok.end=true;   /* "Present" was found beside the old start */
  },area);
  if(look)node.appendChild(look.node);
  return node;
}
function open(o){return (o.unsure||[]).filter(function(k){return !o.ok||!o.ok[k];}).length;}
function confirmAll(o){o.ok=o.ok||{};o.unsure.forEach(function(k){o.ok[k]=true;});}
function job(w,i){
  function f(label,key,hint){return claim(w,key,label,'w'+i+'-'+key,hint);}
  var left=w.bullets.filter(function(b){return !b.sure&&!b.ok;}).length+open(w);
  var name=f('Company','company',w.renamed?'The year tells your two jobs here apart. It is printed on your resume.':'');
  name.querySelector('input').addEventListener('change',keepPlace);   /* the skills below show it */
  return h('div',{class:'job'},[h('div',{class:'fields'},[name,f('Job title','position'),f('Start','start','2022-03 or 2022'),f('End','end','Empty if you work there now'),f('Location','location')])]
    .concat(w.bullets.map(function(b,k){return bullet(w,b,k);}),[h('div',{class:'acts'},[
      left>1?button('Everything marked here is right',function(){touch();confirmAll(w);w.bullets.forEach(function(b){b.ok=true;});keepPlace();},'','Everything marked for '+w.company+' is right'):null,
      draft.work.length>1?button('Remove this job',function(){touch();draft.work.splice(i,1);
        draft.skills.forEach(function(s){s.roles=s.roles.filter(function(r){return r!==w.id;});});keepPlace();},'','Remove the job at '+w.company):null])]));
}
var DEPTHS=[['','Choose'],['strong','Strong'],['working','Working knowledge'],['no','Not true']];
function skill(s){
  var pick=h('select',{'aria-label':'How well you know '+s.name},DEPTHS.map(function(d){return h('option',{value:d[0],text:d[1]});}));
  pick.value=s.depth||'';
  var years=h('input',{type:'number',min:'1',max:'60',placeholder:'Years','aria-label':'Years of '+s.name+', optional'});years.value=s.years||'';
  years.addEventListener('input',function(){touch();s.years=years.value===''?null:Number(years.value);});
  var used=h('div',{class:'used',role:'group','aria-label':'Where you used '+s.name},draft.work.concat([{id:'*',company:'Not tied to one job'}]).map(function(w){
    return tick(w.company,s.roles.indexOf(w.id)>=0,function(on){
      s.roles=s.roles.filter(function(r){return r!==w.id;});if(on)s.roles.push(w.id);});}));
  function show(){used.hidden=s.depth==='no';years.hidden=s.depth==='no';}
  pick.addEventListener('change',function(){touch();s.depth=pick.value;show();count();});show();
  return h('div',{class:'skill'},[h('div',{class:'name'},[h('strong',{text:s.name}),s.sure||pictures?null:p('Not in your resume as written.','look')]),pick,years,
    button('Remove',function(){touch();draft.skills.splice(draft.skills.indexOf(s),1);keepPlace();},'','Remove '+s.name),used]);
}
function count(){
  var left=draft.skills.filter(function(s){return !s.depth;}).length,n=document.getElementById('left');
  if(n)n.textContent=!draft.skills.length?'No skills yet':left?left+' of '+draft.skills.length+' still to choose':'All chosen';
}
function part(title,items,show,dates){
  if(!items.length)return [];
  return [h('h3',{text:title})].concat(items.map(function(x,i){
    var look=x.sure?null:mark(notFound(),'This is right',function(){return !!x.ok;},function(on){x.ok=on;});
    function f(label,key,hint){return text(label,title+i+'-'+key,x[key],hint,function(v){x[key]=v;x.ok=true;if(look)look.typed();});}
    return h('div',{class:'bullet'},[h('div',{},[p(show(x))].concat((x.bullets||[]).map(function(b){return p(b,'muted');}),
      [dates?h('div',{class:'fields'},[f('Start','start','You can leave it empty'),f('End','end','Empty means you still study there, if there is a start')]):null,look&&look.node])),
      button('Remove',function(){touch();items.splice(items.indexOf(x),1);keepPlace();},'','Remove '+show(x))]);}));
}
function addSkill(){
  var n=h('input',{type:'text',id:'f-skill',maxlength:'60',autocomplete:'off'});
  function add(){
    var name=n.value.trim();if(!name)return;
    if(!draft.skills.some(function(s){return s.name.toLowerCase()===name.toLowerCase();}))draft.skills.push({name:name,group:'Skills',roles:[],sure:true,depth:'strong'});
    touch();keepPlace();var again=document.getElementById('f-skill');if(again)again.focus();
  }
  n.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();add();}});
  return h('div',{class:'field'},[h('label',{for:'f-skill',text:'Add a skill'}),h('div',{class:'adder'},[n,button('+ Add',add)])]);
}
function review(){
  var d=draft,n=d.work.reduce(function(a,w){return a+w.bullets.length;},0);
  function f(label,key,hint,area){return claim(d,key,label,'d-'+key,hint,area);}
  var rest=h('select',{'aria-label':'Set the skills you have not chosen yet'},[h('option',{value:'',text:'Set the rest to...'})].concat(
    DEPTHS.slice(1,3).map(function(x){return h('option',{value:x[0],text:x[1]});})));
  rest.addEventListener('change',function(){touch();d.skills.forEach(function(s){if(s.sure||pictures)s.depth=s.depth||rest.value;});keepPlace();});
  var kids=[h('h2',{tabindex:'-1',text:'Check what Claude found'}),
    p(d.work.length+(d.work.length===1?' job, ':' jobs, ')+n+(n===1?' bullet, ':' bullets, ')+d.skills.length+(d.skills.length===1?' skill':' skills')+'. Your resumes can use only what you confirm here, and nothing is saved yet.','muted'),
    d.left_out.length?p('Your resume also has '+d.left_out.join(', ')+'. JobInTheBag has no place for that yet, so it is left out.','look'):null,
    h('div',{class:'fields'},[f('Name','name'),f('Headline','headline','What you do, such as Senior Software Engineer'),f('Summary','summary','A sentence or two. Write one if your resume has none.',4),
      f('Email','email'),f('Phone','phone'),f('City','city'),f('Link','link')]),
    open(d)>1?button('Everything marked above is right',function(){touch();confirmAll(d);keepPlace();}):null,
    h('h3',{text:'Jobs and bullets'})].concat(d.work.map(job));
  kids=kids.concat([h('h3',{text:'Skills'}),
    p('Strong skills can go anywhere on a resume. Working knowledge goes on a skills line only. Years are optional: a resume states them only when you give them.','hint'),
    h('div',{class:'acts'},[h('strong',{id:'left'}),d.skills.length?rest:null])],d.skills.map(skill),[addSkill()]);
  if(d.numbers.length)kids=kids.concat([h('h3',{text:'Numbers you can stand behind'}),p('Untick any that you could not explain in an interview.','hint')],
    d.numbers.map(function(x){return tick(x.number+' in: '+short(x.text),!x.off,function(on){x.off=!on;});}));
  kids=kids.concat(part('Projects',d.projects,function(x){return x.name+(x.description?': '+x.description:'');}),
    part('Education',d.education,function(x){return [x.degree,x.subject,x.institution].filter(Boolean).join(', ');},true));
  return kids.concat([acts([button('Save to my profile',function(){
    var send_=Object.assign({},d,{text:source});
    send_.numbers=d.numbers.filter(function(x){return !x.off;}).map(function(x){return x.number;});
    send_.refused=d.numbers.filter(function(x){return x.off;}).map(function(x){return x.number;});
    save('resume',send_);},'primary'),button('Back',function(){go(source?'text':'add');}),later()])]);
}

/* ---- the end of step 2: how many bullets each company can have */
function limits(){
  var most={};
  return [h('h2',{tabindex:'-1',text:'How many bullets for each company?'}),
    p('These numbers keep a resume within 2 pages. Each resume uses the ones that suit the job best, never more than this. You can change it later on the Bullets tab.','muted')]
    .concat(state.limits.companies.map(function(c){
      most[c.name]=c.fits;
      return h('div',{class:'company'},[h('div',{class:'name'},[h('strong',{text:c.name}),p('You have '+c.have+(c.have===1?' bullet':' bullets'),'muted small')]),
        mostMenu('Most bullets of '+c.name+' on a resume',c.fits,c.fits,c.have,function(v){touch();most[c.name]=v;})]);}),
    [acts([button('Continue',function(){save('limits',most);},'primary'),later()])]);
}

/* ---- step 3 */
function sources(){
  var email=true,on=chips('senders','Your job alerts come from',state.senders,'LinkedIn alerts are filled in. Add other alert addresses if you get them.',null,touch);
  var boards=chips('boards','Company job boards',[],'Paste a link to any job at a company you follow. It works for companies that use Greenhouse, Lever or Ashby.',null,touch);
  boards.node.querySelector('input').maxLength=900;
  return [h('h2',{tabindex:'-1',text:'Where should jobs come from?'}),
    tick('Job alert emails',true,function(x){email=x;on.node.hidden=!x;}),
    p('Claude reads the alerts from these addresses when you run the scout. Connect your mail in Claude first, and turn on job alerts on the job site.','hint'),
    h('div',{class:'fields'},[on.node,boards.node]),
    acts([button('Finish setup',function(){on.take();boards.take();save('sources',{email:email,senders:on.values,boards:boards.values});},'primary'),later()])];
}
function finish(){return [h('h2',{tabindex:'-1',text:'You are set up'}),
  p('Now find your first jobs. The scout reads your alerts, checks each job against your preferences and writes resumes for the best ones. It runs in a Claude chat: copy the command and paste it there.'),
  p(RUN),acts([button('Copy Run scout',function(){send({type:'copy',text:RUN});},'primary'),button('Go to Jobs',function(){send({type:'tab',view:'jobs'});})])];}

function offer(){   /* what was cleared can come back, before a new profile is made */
  return h('section',{class:'card kept'},[h('h2',{text:'You have a backup'}),p('Bring it back, or set up a new profile below.','muted')].concat(state.backups.map(function(b){
    return h('div',{class:'one'},[h('div',{},[p(b.when),p(b.what+(b.holds?': '+b.holds:''),'muted small')]),
      button('Restore it',function(){send({type:'data',act:'restore',id:b.id});},'','Restore the backup from '+b.when)]);})));
}
function draw(){
  list.textContent='';
  if(state.backups.length)list.appendChild(offer());
  var order=Object.keys(NAMES),at=order.indexOf(step==='limits'?'resume':step);
  if(at>=0)list.appendChild(h('ol',{class:'steps'},order.map(function(n,i){
    var done=state.done[n],a={text:(done?'\\u2713 ':(i+1)+'. ')+NAMES[n],class:done?'done':''};if(i===at)a['aria-current']='step';return h('li',a);})));
  var make={preferences:preferences,limits:limits,sources:sources,finish:finish,resume:{add:add,text:check,wait:waitPage,stuck:stuck,review:review}[phase]}[step];
  list.appendChild(h('section',{class:'card step'},make()));
  if(step==='resume'&&phase==='review')count();
}
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||step!=='resume'||phase!=='wait')return;
  if(m.type==='text'){source=String(m.text||'');pictures=Number(m.pictures)||0;touch();go('text');}
  else if(m.type==='draft'){draft=m.draft;made={text:source,pictures:pictures};go('review');}
  else if(m.type==='failed'){if(m.stuck){waiting=String(m.error||'');go('stuck');}else failed(String(m.error||'Something went wrong.'));}
});
""".replace("MAX_TEXT", str(MAX_TEXT))


def render(state: dict[str, Any]) -> str:
    """The page for `setupedit.current(home)`."""
    title = "You are ready" if all(v for k, v in state["done"].items() if k != "jobs") else "Set up JobInTheBag"
    return editkit.page("setup", title, "It stays on this computer, in your own profile folder.", state, "", "", _CSS, _SCRIPT)


def first(what: str) -> str:
    """What a tab shows while the files it edits do not exist yet."""
    state = {"base": "", "can_undo": False}
    script = """
function draw(){list.textContent='';list.appendChild(h('section',{class:'card step'},[h('h2',{text:'Add your resume first'}),
  h('p',{text:'This tab fills itself from your resume.'}),button('Add my resume',function(){send({type:'tab',view:'setup'});},'primary')]));}
"""
    return editkit.page(what, "Gaps" if what == "gaps" else "Resume", "", state, "", "", _CSS, script)


_CHECKS = (("preferences", "Your preferences", "Where you will work, your lowest salary and the titles you want."),
           ("resume", "Your resume", "Your jobs, bullets and skills, confirmed by you."),
           ("sources", "Where jobs come from", "Job alert emails, company job boards or both."),
           ("jobs", "Your first jobs", "Run the scout in a Claude chat. Copy the command and paste it there."))


def checklist(done: dict[str, bool]) -> str:
    """What is left to set up, at the top of the Jobs tab. Empty once there are jobs, however the profile was set up."""
    if done["jobs"]:
        return ""
    now = next(k for k, v in done.items() if not v)
    rows = []
    for key, name, about in _CHECKS:
        act = ""
        if key == now:
            act = ('<button type="button" class="primary" data-cmd="/jobinthebag:scout">Copy Run scout</button>' if key == "jobs" else
                   '<button type="button" class="primary" data-tab="setup">Continue</button>')
        mark = "\u2713" if done[key] else "\u25cb"
        state = "Done" if done[key] else "To do"
        rows.append(f'<div class="todo"><span class="ico" aria-label="{state}" role="img">{mark}</span><div class="txt">'
                    f'<div class="what">{esc(name)}</div><div class="muted small">{esc(about)}</div></div>{act}</div>')
    return f'<section class="card" id="setup" style="margin-top:20px"><h2>Finish setting up</h2>{"".join(rows)}</section>'
