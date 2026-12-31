"""The first-time setup page of the desktop app: preferences, then the resume, then where jobs come from.

Like the other tabs it writes nothing itself. It hands a file or pasted text to its parent window, which reads the
file, asks Claude to sort the text and has the engine check the answer. The user then confirms it here."""
from __future__ import annotations

import json
from typing import Any

from jobinthebag import editkit, runpage
from jobinthebag.dashboard import esc
from jobinthebag.resume.tracer import number_words
from jobinthebag.setupedit import KEPT, MAX_TEXT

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
.parts{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:6px;list-style:none;max-width:760px;margin:20px 0 0;padding:0;font-size:13px;color:var(--muted)}
.parts li{border-top:6px solid var(--line);padding-top:6px;overflow-wrap:anywhere}
.parts .done{border-color:var(--ok);color:var(--ok)}
.parts .now{border-color:var(--accent);color:var(--accent);font-weight:650}
@media (max-width:480px){.parts{gap:4px;font-size:11.5px}}
.won{max-width:760px;margin:16px 0 0;padding:9px 14px;border-radius:10px;background:var(--ok-bg);color:var(--ok);font-weight:550}
.entry{display:flex;gap:10px 12px;align-items:flex-start;border-top:1px solid var(--line);padding:14px 0}
.entry .body{flex:1 1 260px;min-width:0;overflow-wrap:anywhere}
.entry p{margin:0}
.entry>button{flex:none}
.entry .body>label{display:block;font-weight:600;margin-bottom:6px}
.step .entry .acts{margin-top:10px}
.step>.field{margin-top:14px}
.look{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin-top:8px;padding:6px 6px 6px 12px;border-radius:10px;background:var(--warn-bg);color:var(--warn);font-size:13.5px}
.look[hidden]{display:none}
.opts{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 14px}
.entry .opts{margin:10px 0 0}
.opt{border-radius:999px}
mark{background:var(--accent-bg);color:var(--accent);font-weight:600;border-radius:4px;padding:0 3px}
:root:root .step button.opt[aria-pressed=true]{background:var(--accent-bg);border-color:var(--accent);color:var(--accent)}
.grp{display:flex;gap:4px 14px;align-items:baseline;flex-wrap:wrap}
.grp h3{margin-top:14px}
.jobtop{margin-bottom:14px;display:flex;gap:12px;align-items:flex-start;justify-content:space-between}
.jobtop p{margin:0}
.jobtop button{flex:none}
.plain{border:0;background:none;padding:2px 4px;color:var(--accent)}
.two{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.two input{font:inherit;width:90px;padding:7px 8px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
.stages{list-style:none;margin:0;padding:0}
.stages li{display:flex;gap:12px;padding:8px 0;color:var(--muted)}
.stages li p{margin:0}
.stages .now{color:var(--text);font-weight:550}
.stages .now .small{font-weight:400}
.ico2{flex:none;width:20px;height:20px;border:2px solid var(--line);border-radius:50%;line-height:16px;text-align:center;font-size:12px}
.stages .done .ico2{border-color:var(--ok);color:var(--ok)}
.stages .now .ico2{border-top-color:var(--accent);animation:spin 1s linear infinite}
.load{height:6px;border-radius:3px;background:var(--line);overflow:hidden;margin:16px 0}
.load div{width:35%;height:100%;border-radius:3px;background:var(--accent);animation:slide 1.6s ease-in-out infinite alternate}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes slide{to{transform:translateX(186%)}}
@media (prefers-reduced-motion:reduce){.stages .now .ico2,.load div{animation:none}}
.limit{display:flex;gap:10px 16px;align-items:center;border-top:1px solid var(--line);padding:12px 0}
.limit .name{flex:1;min-width:0;overflow-wrap:anywhere}
.limit p{margin:0}
.limit select{width:176px}
.tick{display:flex;gap:6px;align-items:center}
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
var before=state.have.length?null:state.kept;   /* a review that was not finished */
var phase=state.have.length?'stuck':before?'review':'add',source=before?before.text:'',pictures=before?before.pictures:0,draft=before?before.draft:null;
var note_='',touched=false,line=null,at=before?(before.at==='places'?'every':before.at):'about',won=before?'Welcome back. You can carry on where you stopped.':'';
var opened={};   /* what is open for editing on this step */
editor={changed:function(){return touched;}};   /* the app asks before leaving unsaved work */
function touch(){if(!touched){touched=true;dirty();}}
function p(text,cls){return h('p',{class:cls||'',text:text});}
function acts(kids){line=h('span',{class:'bad',role:'status','aria-live':'polite',id:'savemsg',text:note_});note_='';return h('div',{class:'acts'},kids.concat([line]));}
function refuse(why){line.textContent=why;}
function title(t){return h('h2',{tabindex:'-1',id:'now',text:t});}
function go(ph){phase=ph;clearInterval(clock);draw();window.scrollTo(0,0);var f=document.getElementById('now');if(f)f.focus();}
function save(what,value){var c={};c[what]=value;ask(c,function(why){refuse('Not saved: '+why);});}
function text(label,id,value,hint,onchange,area){
  var n=h(area?'textarea':'input',area?{id:id,rows:area}:{type:'text',id:id,autocomplete:'off'});n.value=value;
  n.addEventListener('input',function(){touch();onchange(n.value);});
  return h('div',{class:area?'field':'field half'},[h('label',{for:id,text:label}),n,hint?p(hint,'hint'):null]);
}
function tick(label,checked,onchange){
  var n=h('input',{type:'checkbox'});n.checked=checked;n.addEventListener('change',function(){touch();onchange(n.checked);});
  return h('label',{class:'tick'},[n,h('span',{text:label})]);
}
function later(){return state.done.preferences?button('Finish later',function(){if(step==='resume'&&phase==='review')keepIt();send({type:'tab',view:'jobs'});}):null;}

/* ---- step 1 */
function preferences(){
  var v=state.values,noop=touch;
  var where=chips('locations','Where you will work',v.locations,'Cities or countries. Leave it empty for anywhere.',null,noop);
  var titles=chips('include_titles','Words in the job titles you want',v.include_titles,'For example senior, lead. These jobs come first.',null,noop);
  var stack=chips('stack_words','Technologies you want to work with',v.stack_words,'For example python, react.',null,noop);
  var pay={salary_floor:String(v.salary_floor),currency:v.currency},remote=v.remote_ok,contracts=v.contracts_ok;
  return [title('What are you looking for?'),p('You can change all of this later on the Preferences tab.','muted'),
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
  refuse('');from=file.name;wait();
  file.arrayBuffer().then(function(b){send({type:'read',name:file.name,data:b});},function(){failed('That file could not be read.');});
}
var waiting=state.have.length?'You already have '+state.have.join(' and ')+', so this step will not replace '+(state.have.length>1?'them':'it')+'.':'';
var from='',reads=false,began=0,clock=0;   /* what the wait is for: the file, or Claude */
function wait(){reads=false;began=Date.now();go('wait');}
function failed(why){note_=why;go(source?'text':'add');}
function read(){
  if(source.trim().length<100&&!pictures){refuse('That is too short to be a resume.');return;}
  if(source.length>MAX_TEXT){refuse('That is longer than a resume. Leave out what does not belong to it.');return;}
  touch();reads=true;began=Date.now();go('wait');send({type:'ask',text:source});
}
function add(){
  var pick=h('input',{type:'file',id:'f-file',accept:'.pdf,.docx,.txt,.md',hidden:''});
  pick.addEventListener('change',function(){take(pick.files[0]);});
  var drop=h('div',{class:'drop'},[p('Drop your resume here: PDF or Word'),button('Choose a file',function(){pick.click();}),pick]);
  drop.addEventListener('dragover',function(e){e.preventDefault();drop.className='drop over';});
  drop.addEventListener('dragleave',function(){drop.className='drop';});
  drop.addEventListener('drop',function(e){e.preventDefault();drop.className='drop';take(e.dataTransfer.files[0]);});
  var area=h('textarea',{id:'f-text',rows:'5'});area.value=source;area.addEventListener('input',function(){source=area.value;pictures=0;from='';touch();});
  return [title('Add your resume'),p('Claude sorts it into jobs, bullets and skills. You check the result before anything is saved.','muted'),drop,
    h('div',{class:'field'},[h('label',{for:'f-text',text:'Or paste the text'}),area]),
    p('Your resume text goes to Claude on your own account and counts towards your usage. The app asks before the first time.','hint'),
    acts([button('Read my resume',read,'primary'),back(),later()])];
}
var made=before?{text:source,pictures:pictures}:null;   /* the text and pictures the review came from; what is saved is checked against them */
function back(){return draft?button('Back to the review',function(){source=made.text;pictures=made.pictures;opened={};go('review');}):null;}
function check(){
  if(pictures&&!source.trim())return [title('This PDF has no text in it'),
    p('It looks scanned. Claude can read pictures of its '+(pictures===1?'page':'first '+pictures+' pages')+' instead. Nothing can be checked word for word then, so you will be asked to confirm each bullet.'),
    acts([button('Send the pictures to Claude',read,'primary'),button('Choose another file',function(){pictures=0;go('add');}),later()])];
  var area=h('textarea',{id:'f-text',rows:'18','aria-label':'The text of your resume'});area.value=source;
  area.addEventListener('input',function(){source=area.value;touch();});
  return [title('Is this your resume?'),
    p('This is the text in your file. Fix anything out of order, such as two columns that were mixed together.','muted'),area,
    p('This text goes to Claude on your own account and counts towards your usage. The app asks before the first time.','hint'),
    acts([button('Read my resume',read,'primary'),button('Choose another file',function(){source='';go('add');}),back(),later()])];
}
function stage(state_,text_,more){
  return h('li',{class:state_},[h('span',{class:'ico2','aria-hidden':'true',text:state_==='done'?'\\u2713':''}),h('div',{},[p(text_),more||null])]);
}
function waitPage(){   /* Claude does not say how far it is, so the page shows what is going on and for how long, never a percentage */
  var secs=h('p',{class:'muted small','aria-hidden':'true'});
  function show(){var n=Math.round((Date.now()-began)/1000);secs.textContent=n<60?n+' seconds so far':Math.floor(n/60)+' min '+n%60+' s so far';}
  show();clock=setInterval(show,1000);
  var opened_=from?'Opened '+from:'Your text is ready';
  return [title('Reading your resume'),p(reads?'This can take a minute or two. Stay on this tab while it runs.':'This takes a moment.','muted'),h('div',{class:'load','aria-hidden':'true'},[h('div')]),
    h('ol',{class:'stages'},reads?[stage('done',opened_),stage('now','Claude is sorting your jobs, bullets and skills',secs),stage('','Check every line against your resume')]
      :[stage('now','Opening '+from,secs),stage('','You check the text'),stage('','Claude sorts it into jobs, bullets and skills')]),
    acts([button('Stop',function(){send({type:'stop'});failed('Stopped.');})])];
}
function stuck(){return [h('h2',{tabindex:'-1',text:state.have.length?'Part of this is already there':'The app cannot ask Claude here'}),p(waiting),
  p('You can finish this step in a Claude chat instead. Copy this command, paste it in Claude and answer its questions. Then choose Refresh here.'),
  p(HELP),acts([button('Copy the command',function(){send({type:'copy',text:HELP});},'primary'),state.have.length?null:button('Try again',function(){go('add');}),later()])];}

/* ---- the review: one short step at a time. Every answer goes into `draft`, which is kept after each step */
function on(id,yes){if(yes===undefined)return !!opened[id];opened[id]=yes;}
function keepPlace(id){   /* draw again without moving the page; the focus goes to `id` */
  var y=window.scrollY;draw();window.scrollTo(0,y);var n=id&&document.getElementById(id);if(n)n.focus({preventScroll:true});
}
function keepIt(){send({type:'keep',page:{v:KEPT,text:made.text,pictures:made.pictures,at:at,draft:draft}});touched=false;dirty();}
function months(d){var m=/^(\\d{4})-(\\d\\d)/.exec(d);return m?['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][m[2]-1]+' '+m[1]:d;}
function count(n,one){return n+' '+one+(n===1?'':'s');}
function trimmed(a){return a.map(function(t){return t.trim();}).filter(Boolean);}
function lineList(v){return trimmed(v.split('\\n'));}

/* A mark on something that is not in the resume as written, with a button to confirm it. Typing confirms it too. */
function mark(what,yes,isOk,setOk,id){
  if(isOk())return {node:null,typed:function(){}};
  var n=h('div',{class:'look'},[h('span',{text:what}),button(yes,function(){touch();setOk();keepPlace(id);})]);
  return {node:n,typed:function(){setOk();n.hidden=true;}};
}
function notFound(){return pictures?'Read from a picture. Is it right?':'Not word for word in your resume. Is it right?';}
function open(o){return (o.unsure||[]).filter(function(k){return !o.ok||!o.ok[k];}).length;}
function confirmAll(o){o.ok=o.ok||{};o.unsure.forEach(function(k){o.ok[k]=true;});}
function claimMark(o,key,id){
  o.ok=o.ok||{};
  if(o.unsure.indexOf(key)<0)return mark('','',function(){return true;});
  var now=key==='end'&&!o.end;
  return mark(now?'No end date found.':notFound(),now?'I work here now':'Yes, right',function(){return !!o.ok[key];},function(){o.ok[key]=true;},id);
}
function claim(o,key,label,id,hint,area){   /* a field that is open for typing */
  var look=claimMark(o,key,id),node=text(label,id,o[key],hint,function(x){
    o[key]=x;o.ok[key]=true;look.typed();
    if(key==='start'&&o.unsure.indexOf('end')<0)o.ok.end=true;   /* "Present" was found beside the old start */
  },area);
  if(look.node)node.appendChild(look.node);
  return node;
}
function item(kids,buttons){return h('div',{class:'entry'},[h('div',{class:'body'},kids)].concat(buttons));}
function editButton(id,what,first,label){
  var b=button(label||'Edit',function(){on(id,true);keepPlace(first);},'',(label||'Edit')+' '+what);b.id='e-'+id;return b;
}
function fact(o,key,label,id,hint,area,must){   /* a line to read, with Edit; what is missing and needed is open at once */
  if(on(id)||must&&!o[key]){on(id,true);return claim(o,key,label,id,hint,area);}
  return item([p(label,'muted small'),p(o[key]||'Not added',o[key]?'':'muted'),claimMark(o,key,'e-'+id).node],[editButton(id,label.toLowerCase(),id,o[key]?'':'Add')]);
}

function about(){
  function f(label,key,hint,area,must){return fact(draft,key,label,'d-'+key,hint,area,must);}
  return [title('About you'),p('Found in your resume. Change anything that is not right.','muted'),
    f('Name','name','',0,true),f('Headline','headline','What you do, such as Senior Software Engineer',0,true),
    f('Summary','summary','A sentence or two. Write one if your resume has none.',4,true),
    f('Email','email'),f('Phone','phone'),f('City','city'),f('Link','link')];
}
function aboutWhy(){
  var miss=[['name','your name'],['headline','a headline'],['summary','a summary']].filter(function(x){return !draft[x[0]].trim();});
  return miss.length?'Add '+miss[0][1]+' first.':open(ABOUT())?MARKED:'';
}
function ABOUT(){return {unsure:draft.unsure.filter(function(k){return k!=='authorization';}),ok:draft.ok};}
var MARKED='Answer the marked questions first, or change the text.';

function grow(area){area.rows=Math.max(2,Math.ceil(area.value.length/75));}
function bullet(w,i,b){
  var k=w.bullets.indexOf(b),id='b'+i+'-'+k,what='bullet '+(k+1)+' of '+w.company;
  var look=mark(notFound(),'Yes, right',function(){return b.sure||!!b.ok;},function(){b.ok=true;},'e-'+id);
  if(!on(id))return item([p(b.text),look.node],[editButton(id,what,id)]);
  var area=h('textarea',{id:id,'aria-label':'The text of '+what});area.value=b.text;grow(area);
  area.addEventListener('input',function(){touch();b.text=area.value;b.ok=true;look.typed();grow(area);});   /* the user's own words */
  function remove(){on(id,false);w.bullets.splice(k,1);keepPlace('add-b');}
  return h('div',{class:'entry'},[h('div',{class:'body'},[area,look.node,h('div',{class:'acts'},[
    button('Done',function(){if(!b.text.trim()){remove();return;}on(id,false);keepPlace('e-'+id);}),button('Remove',function(){touch();remove();},'','Remove '+what)])])]);
}
function jobPage(i){
  var w=draft.work[i],id='w'+i;
  function f(label,key,hint){return claim(w,key,label,id+'-'+key,hint);}
  var when=[months(w.start),w.end?months(w.end):'now'].filter(Boolean).join(' to ');
  var shut=!(on(id)||jobWhy(w)),kids=[h('div',{class:'jobtop'},[h('div',{},[title(w.company||'A job'),p('Job '+(i+1)+' of '+draft.work.length+'. '+[w.position,when,w.location].filter(Boolean).join(', '),'muted')]),shut?editButton(id,'the job at '+w.company,id+'-company','Edit job'):null])];
  if(!shut){
    on(id,true);
    var name=f('Company','company',w.renamed?'The year tells your two jobs here apart. It is printed on your resume.':'');
    kids.push(h('div',{class:'fields'},[name,f('Job title','position'),f('Start','start','2022-03 or 2022'),f('End','end','Empty if you work there now'),f('Location','location')]),
      h('div',{class:'acts'},[button('Done',function(){var why=jobWhy(w);if(why)refuse(why);else{on(id,false);keepPlace('e-'+id);}}),
        draft.work.length>1?button('Remove this job',function(){
          touch();draft.work.splice(i,1);draft.skills.forEach(function(s){s.roles=s.roles.filter(function(r){return r!==w.id;});});
          opened={};at='job:'+Math.min(i,draft.work.length-1);keepPlace('now');},'','Remove the job at '+w.company):null]));
  }
  var add=button('+ Add a bullet',function(){touch();w.bullets.push({text:'',sure:false,ok:true,skills:[]});var n='b'+i+'-'+(w.bullets.length-1);on(n,true);keepPlace(n);});add.id='add-b';
  var left=w.bullets.filter(function(b){return !b.sure&&!b.ok;}).length+open(w);
  return kids.concat([h('h3',{text:'What you did there'})],w.bullets.map(function(b){return bullet(w,i,b);}),[h('div',{class:'acts'},[add,
    left>1?button('Everything marked here is right',function(){touch();confirmAll(w);w.bullets.forEach(function(b){b.ok=true;});keepPlace('next');},'','Everything marked for '+w.company+' is right'):null])]);
}
var DATE=/^\\d{4}(-\\d\\d)?$/;
function jobWhy(w){   /* what is missing in the lines above the bullets */
  if(!w.company.trim())return 'Add the name of the company.';
  if(!w.position.trim())return 'Add your job title.';
  if(!w.start.trim())return 'Add when you started.';
  if(!DATE.test(w.start.trim())||w.end.trim()&&!DATE.test(w.end.trim()))return 'Write the dates as 2022-03 or 2022.';
  if(draft.work.some(function(x){return x!==w&&x.company.trim().toLowerCase()===w.company.trim().toLowerCase();}))return 'Two jobs have the same company name. Make them different, for example by adding the year.';
  return open(w)?MARKED:'';
}
function bulletCount(){return draft.work.reduce(function(a,w){return a+w.bullets.length;},0);}
function jobDone(i){
  var w=draft.work[i];w.bullets=w.bullets.filter(function(b){return b.text.trim();});
  var why=jobWhy(w)||(w.bullets.some(function(b){return !b.sure&&!b.ok;})?MARKED:'');
  return why||(i===draft.work.length-1&&!bulletCount()?'Add at least one bullet to one of your jobs.':'');
}

/* A skill that is not in the resume as written counts only once the user picks it. */
function counted(s){return !s.out&&s.depth!=='no'&&(s.sure||!!pictures||!!s.depth);}
function chosen(){return draft.skills.filter(counted);}
function opt(label,isOn,flip,name){   /* a button that stays pressed */
  var b=button(label,function(){touch();flip();b.setAttribute('aria-pressed',String(isOn()));},'opt',name);
  b.setAttribute('aria-pressed',String(isOn()));return b;
}
function sum(){
  var n=document.getElementById('sum');if(!n)return;
  var all=chosen(),well=all.filter(function(s){return s.depth==='strong';}).map(function(s){return s.name;}),known=all.map(function(s){return s.name;}),off=0,names=[];
  draft.work.forEach(function(w){w.bullets.forEach(function(b){
    var not=(b.skills||[]).filter(function(x){return known.indexOf(x)>=0&&well.indexOf(x)<0;});if(not.length)off++;
    not.forEach(function(x){if(names.indexOf(x)<0)names.push(x);});});});
  n.textContent=well.length+' known well, '+(all.length-well.length)+' working knowledge.'+(off?' '+count(off,'bullet')+(off===1?' names':' name')+' a skill you have not picked, so '+(off===1?'it':'they')+' will not be used: '+names.join(', ')+'.':'');
}
function skillsPage(){
  if(on('skills'))return skillList();
  var groups={},odd=[];
  draft.skills.forEach(function(s){if(s.depth==='no')return;if(s.sure||pictures)(groups[s.group]=groups[s.group]||[]).push(s);else odd.push(s);});
  function chip(yes,no){return function(s){return opt(s.name,function(){return s.depth===yes||!no&&!!s.depth;},function(){s.depth=s.depth===yes||!no&&s.depth?no:yes;sum();});};}
  var kids=[title('Which skills do you know well?'),
    p('Tap the ones you could talk about in depth. The others stay as working knowledge: they go on the skills line, never in a bullet.','muted')];
  Object.keys(groups).forEach(function(g){
    var mine=groups[g],id='all-'+g,all=mine.length>3?button('All of these',function(){touch();mine.forEach(function(s){s.depth='strong';});keepPlace(id);},'plain','All of '+g):null;
    if(all)all.id=id;
    kids.push(h('div',{class:'grp'},[h('h3',{text:g}),all]),h('div',{class:'opts',role:'group','aria-label':g},mine.map(chip('strong','working'))));});
  if(odd.length)kids.push(h('h3',{text:'Not in your resume as written'}),p('Tap the ones that are true. The rest are left out.','muted small'),
    h('div',{class:'opts',role:'group','aria-label':'Not in your resume as written'},odd.map(chip('working',''))));
  return kids.concat([h('p',{id:'sum',class:'muted small','aria-live':'polite'}),addSkill()]);
}
var DEPTHS=[['strong','I know it well'],['working','Working knowledge'],['no','Not true']];
var EVERY='*',OUTSIDE='-',PLACE={'*':'every job','-':'not at a job'};   /* as the engine takes them */
function usedAt(s,before,after){   /* a button for each job. Every job, Not at a job and Leave out each stand alone */
  var all=[];
  function isOn(id){return id==='out'?!!s.out:s.roles.indexOf(id)>=0;}
  function place(id,label,name){
    var b=opt(label,function(){return isOn(id);},function(){
      var was=isOn(id);delete s.out;
      if(id==='out'||PLACE[id]){s.roles=was||id==='out'?[]:[id];if(id==='out'&&!was)s.out=true;}
      else{s.roles=s.roles.filter(function(r){return r!==id&&!PLACE[r];});if(!was)s.roles.push(id);}
      all.forEach(function(x){x[0].setAttribute('aria-pressed',String(isOn(x[1])));});
    },name||s.name+': '+label);
    all.push([b,id]);return b;
  }
  return h('div',{class:'opts',role:'group','aria-label':'Where you used '+s.name},(before?[place(EVERY,'Every job')]:[]).concat(draft.work.map(function(w){return place(w.id,w.company);}),
    [place(OUTSIDE,'Not at a job')],after?[place('out','Leave out','Leave out '+s.name)]:[]));
}
function skillList(){
  return [title('Edit your skills'),p('Years are optional. A resume states them only when you give them.','muted'),rows(draft.skills.map(function(s,i){
    var id='s'+i,where=s.roles.map(function(r){var w=draft.work.filter(function(x){return x.id===r;})[0];return w?w.company:PLACE[r];});
    if(!on(id))return item([h('strong',{text:s.name}),p([s.depth==='strong'?'Known well':s.depth==='no'?'Not true':counted(s)?'Working knowledge':'Left out',
      s.years?count(s.years,'year'):'',where.join(', ')].filter(Boolean).join('. '),'muted small')],[editButton(id,s.name,id)]);
    var pick=h('select',{id:id,'aria-label':'How well you know '+s.name},DEPTHS.map(function(d){return h('option',{value:d[0],text:d[1]});}));
    pick.value=s.depth||'working';pick.addEventListener('change',function(){touch();s.depth=pick.value;});
    var years=h('input',{type:'number',min:'1',max:'60',placeholder:'Years','aria-label':'Years of '+s.name+', optional'});years.value=s.years||'';
    years.addEventListener('input',function(){touch();s.years=years.value===''?null:Number(years.value);});
    return h('div',{class:'entry'},[h('div',{class:'body'},[h('strong',{text:s.name}),h('div',{class:'two'},[pick,years]),usedAt(s,draft.work.length>1||s.roles.indexOf(EVERY)>=0),h('div',{class:'acts'},[
      button('Done',function(){s.depth=pick.value;delete s.out;on(id,false);keepPlace('e-'+id);}),
      button('Remove',function(){touch();on(id,false);draft.skills.splice(i,1);keepPlace('now');},'','Remove '+s.name)])])]);}))];
}
function addSkill(){
  var n=h('input',{type:'text',id:'f-skill',maxlength:'60',autocomplete:'off'});
  function add(){
    var name=n.value.trim();if(!name)return;
    if(!draft.skills.some(function(s){return s.name.toLowerCase()===name.toLowerCase();}))draft.skills.push({name:name,group:'Added by you',roles:[],sure:true,depth:'strong'});
    touch();keepPlace('f-skill');
  }
  n.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();add();}});
  return h('div',{class:'field'},[h('label',{for:'f-skill',text:'Add a skill'}),h('div',{class:'adder'},[n,button('+ Add',add)])]);
}
function skillsWhy(){
  if(on('skills')){
    if(draft.skills.some(function(s){return s.years!=null&&!(s.years>=1&&s.years<=60&&s.years%1===0);}))return 'Years must be a whole number from 1 to 60.';
  }
  if(!chosen().length)return 'Add at least one skill.';
  chosen().forEach(function(s){s.depth=s.depth||'working';});return '';
}
function unplaced(){return draft.skills.filter(function(s){return s.asked&&s.out||counted(s)&&(!s.roles.length||s.asked);});}   /* asked: it stays on the page once it is answered */
function everywhere(){return draft.work.length>1?EVERY:draft.work[0].id;}
function inSome(){return unplaced().filter(function(s){return s.roles.indexOf(everywhere())<0;});}
function everyPage(){   /* one tap for what was used in every job, so that only the others need a list of jobs */
  var mine=unplaced(),id=everywhere(),n=draft.work.length;mine.forEach(function(s){s.asked=true;});
  function set(yes,from){return function(){touch();mine.forEach(function(s){if(yes?!s.roles.length&&!s.out:s.roles.indexOf(id)>=0)s.roles=yes?[id]:[];});keepPlace(from);};}
  var all=button('All of these',set(true,'every-all'),'plain'),none=button('Clear',set(false,'every-none'),'plain');all.id='every-all';none.id='every-none';
  return [title(n>1?'Which of these did you use in every job?':'Did you use these at '+draft.work[0].company+'?'),
    p('Your resume lists them without saying where. '+(n>1?'Tap the ones that are true for all '+n+' jobs. You are asked about the others next.':'Tap the ones you used there.'),'muted'),
    mine.length>1?h('div',{class:'grp'},[all,none]):null,
    h('div',{class:'opts',role:'group','aria-label':n>1?'Used in every job':'Used at '+draft.work[0].company},mine.map(function(s){
      return opt(s.name,function(){return s.roles.indexOf(id)>=0;},function(){s.roles=s.roles.indexOf(id)>=0?[]:[id];delete s.out;});}))];
}
function places_(){
  var mine=inSome();
  return [title('Where did you use '+(mine.length===1?mine[0].name:'the other '+mine.length)+'?'),
    p('A resume names a skill only under the jobs you pick. One you learned outside a job goes on the skills line only.','muted')]
    .concat(mine.map(function(s){return h('div',{class:'entry'},[h('div',{class:'body'},[h('strong',{text:s.name}),usedAt(s,false,true)])]);}));
}
function placesWhy(){
  var left=inSome().filter(function(s){return !s.roles.length&&!s.out;}).map(function(s){return s.name;}),n=left.length;
  if(n)return 'Choose a job for '+left.slice(0,3).join(', ')+(n>3?' and '+(n-3)+' more':'')+', or leave '+(n===1?'it':'them')+' out.';
  return chosen().length?'':'Keep at least one skill.';
}

/* The sentences that hold a number, as they are now. `draft.reworded` remembers the new words by the old ones. */
function holders(){
  var out=[];
  function add(o,key,after){out.push({get:function(){return o[key];},set:function(v){o[key]=v;after();}});}
  ['headline','summary'].forEach(function(k){add(draft,k,function(){draft.ok=draft.ok||{};draft.ok[k]=true;});});
  draft.work.forEach(function(w){w.bullets.forEach(function(b){add(b,'text',function(){b.ok=true;});});});
  draft.projects.forEach(function(x){if(x.off)return;function yes(){x.ok=true;}add(x,'name',yes);add(x,'description',yes);x.bullets.forEach(function(_,i){add(x.bullets,i,yes);});});
  return out;
}
function nowSays(t){var r=draft.reworded||{};return Object.prototype.hasOwnProperty.call(r,t)?r[t]:t;}
var WORDS=NUMBER_WORDS;   /* the engine reads "five" as 5, so the page has to find it too */
function spots(number,t){   /* every place the number stands as a whole number, in digits or in words */
  var forms=[number.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&').replace(/(\\d)(?=\\d)/g,'$1,?').replace(/%$/,'\\\\s?%')];
  Object.keys(WORDS).forEach(function(w){if(WORDS[w]===number)forms.push(w+'(?![a-z])');});
  var rx=new RegExp('(^|[^\\\\w.,])('+forms.join('|')+')(?!\\\\d|[.,]\\\\d)','gi'),all=[],m;
  while((m=rx.exec(t)))all.push({at:m.index+m[1].length,as:m[2]});
  /* The 8 of ".NET 8" is a version, unless there is no other. */
  var own=all.filter(function(x){var before=t.slice(0,x.at).toLowerCase();return !draft.skills.some(function(s){var n=s.name.toLowerCase()+' ';return before.slice(-n.length)===n;});});
  return own.length?own:all;
}
function numberLabel(number,t){   /* "7 engineers", "team of 9", "last five": enough to know which one it is */
  var x=spots(number,t)[0];if(!x)return number;
  var after=t.slice(x.at+x.as.length),more='',m;
  for(var i=0;i<3&&(m=/^([ -])([a-z][\\w'\\u2019-]*)/i.exec(after));i++){
    if(/^(a|an|and|are|as|at|by|for|from|has|have|in|into|is|of|on|or|per|than|that|the|to|was|were|who|with|while|using|across|through|over|within)$/i.test(m[2])||/ing$/i.test(m[2])&&!/^(engineering|training|testing|banking|marketing)$/i.test(m[2]))break;
    more+=m[0];after=after.slice(m[0].length);
    if(/[^s]s['\\u2019]?$/i.test(m[2])||/^(people|staff)$/i.test(m[2]))break;
  }
  if(more)return x.as+more.replace(/['\\u2019]s?$/,'');
  m=/(?:[a-z]+ (?:of|to)|last|past|first|top|next) $/i.exec(t.slice(0,x.at));return (m?m[0]:'')+x.as;
}
function marked(t,numbers){   /* the sentence, with its numbers marked */
  var all=[],from=0,kids=[];
  function plain(to){if(to>from)kids.push(h('span',{text:t.slice(from,to)}));}
  numbers.forEach(function(x){all=all.concat(spots(x.number,t));});
  all.sort(function(a,b){return a.at-b.at;}).forEach(function(x){if(x.at<from)return;plain(x.at);kids.push(h('mark',{text:x.as}));from=x.at+x.as.length;});
  plain(t.length);return h('p',{},kids);
}
function sentences(){
  var by={},out=[],there=holders().map(function(x){return x.get();});
  draft.numbers.forEach(function(x){
    if(!by[x.text]){by[x.text]={text:x.text,numbers:[]};if(there.indexOf(nowSays(x.text))>=0)out.push(by[x.text]);}
    by[x.text].numbers.push(x);});
  function first(x){var s=spots(x.number,x.text)[0];return s?s.at:1e9;}
  out.forEach(function(s){s.numbers.sort(function(a,b){return first(a)-first(b);});});   /* as they are read */
  return out;
}
function stillThere(x){var t=nowSays(x.text);return x.off&&(t===x.text||!!spots(x.number,t).length);}
function numbersPage(){
  return [title('Can you explain these numbers?'),p('Interviewers ask about them. Tap a number that you could not explain, then reword its sentence.','muted')]
    .concat(sentences().map(function(s,i){
      var id='n'+i,t=nowSays(s.text),off=s.numbers.filter(function(x){return x.off;}),area=null;
      if(off.length){
        area=h('textarea',{id:id});area.value=t;grow(area);
        area.addEventListener('input',function(){
          touch();var old=nowSays(s.text);holders().forEach(function(x){if(x.get()===old)x.set(area.value);});
          draft.reworded=draft.reworded||{};draft.reworded[s.text]=area.value;grow(area);});
      }
      return h('div',{class:'entry'},[h('div',{class:'body'},[area?h('label',{for:id,text:'Say it without '+off.map(function(x){return (spots(x.number,s.text)[0]||{as:x.number}).as;}).join(' and ')}):marked(t,s.numbers),area,
        h('div',{class:'opts'},s.numbers.map(function(x,k){
          var b=opt(numberLabel(x.number,s.text),function(){return !x.off;},function(){
            var no=!x.off;draft.numbers.forEach(function(y){if(y.number===x.number)y.off=no;});keepPlace(no?id:'o'+i+'-'+k);},'I can explain '+numberLabel(x.number,s.text));
          b.id='o'+i+'-'+k;return b;}))])]);}));
}

function onResume(o,key,what){   /* printed, or left out */
  var b=button('',function(){touch();o[key]=!o[key];show();},'opt','Print '+what+' on your resumes');
  function show(){b.textContent=o[key]?'Left out':'On resume';b.setAttribute('aria-pressed',String(!o[key]));}
  show();return b;
}
function entry(kind,x,i,name,lines,fields){
  var id=kind+i,look=mark(notFound(),'Yes, right',function(){return x.sure||!!x.ok||!!x.off;},function(){x.ok=true;},'e-'+id);
  if(!on(id))return item([h('strong',{text:name})].concat(lines.filter(Boolean).map(function(t){return p(t,'muted');}),[look.node]),
    [editButton(id,name,id+'-0'),onResume(x,'off',name)]);
  return h('div',{class:'entry'},[h('div',{class:'body'},[h('div',{class:'fields'},fields(function(label,key,hint,area,list){
    var k=fields.n=(fields.n||0)+1;
    return text(label,id+'-'+(k-1),list?x[key].join('\\n'):x[key],hint,function(v){x[key]=list?lineList(v):v;x.ok=true;look.typed();},area);})),look.node,
    h('div',{class:'acts'},[button('Done',function(){on(id,false);keepPlace('e-'+id);}),
      button('Remove',function(){touch();on(id,false);draft[kind].splice(i,1);keepPlace('add-'+kind);},'','Remove '+(name||'this'))])])]);
}
function adder(kind,label,make){
  var b=button(label,function(){touch();draft[kind].push(make());var id=kind+(draft[kind].length-1);on(id,true);keepPlace(id+'-0');});b.id='add-'+kind;return h('div',{class:'acts'},[b]);
}
function rest(){
  var d=draft;d.leave=d.leave||{};
  var right=on('d-authorization')||!d.authorization?null:onResume(d.leave,'authorization','work authorization');
  var auth=fact(d,'authorization','Work authorization','d-authorization','For example: Eligible to work in the UK, no sponsorship needed.');if(right)auth.appendChild(right);
  return [title('The rest of your resume'),p('Printed on every resume as you wrote it. Turn off what you do not want.','muted'),auth,
    h('h3',{text:'Personal projects'}),d.projects.length?null:p('None in your resume. Add one if it shows a skill your jobs do not.','muted small')]
    .concat(d.projects.map(function(x,i){return entry('projects',x,i,x.name||'New project',[x.description].concat(x.bullets),function(f){return [f('Name','name'),
      f('What it is','description','One sentence.',2),f('What you did','bullets','One bullet on each line. You can leave it empty.',3,true)];});}),
      [adder('projects','+ Add a project',function(){return {name:'',description:'',bullets:[],ok:true};})],
      d.education.length?[h('h3',{text:'Education'})]:[],
      d.education.map(function(x,i){return entry('education',x,i,x.institution,[[x.degree,x.subject].filter(Boolean).join(' '),[months(x.start),months(x.end)].filter(Boolean).join(' to ')],function(f){
        return [f('School','institution'),f('Degree','degree'),f('Subject','subject'),f('Start','start','You can leave it empty'),f('End','end','Empty means you still study there, if there is a start')];});}),
      [h('h3',{text:'Other sections'})],
      d.sections.map(function(x,i){return entry('sections',x,i,x.name||'New section',x.lines,function(f){return [f('Heading','name'),f('Lines','lines','One on each line.',4,true)];});}),
      [adder('sections','+ Add a section',function(){return {name:'',lines:[],ok:true};})]);
}
function restWhy(){
  var d=draft;
  d.projects=d.projects.filter(function(x){return x.name.trim()||x.description.trim()||x.bullets.length;});
  d.sections=d.sections.filter(function(x){return x.name.trim()||x.lines.length;});
  function used(a){return a.filter(function(x){return !x.off;});}
  if(used(d.projects).some(function(x){return !x.name.trim();}))return 'Give your project a name.';
  if(used(d.sections).some(function(x){return !x.name.trim()||!x.lines.length;}))return 'Each section needs a heading and at least one line.';
  if(used(d.education).some(function(x){return x.start&&!DATE.test(x.start)||x.end&&!DATE.test(x.end);}))return 'Write the dates of your education as 2022-03 or 2022.';
  if(used(d.projects.concat(d.education,d.sections)).some(function(x){return !x.sure&&!x.ok;})||
    d.authorization&&!(d.leave||{}).authorization&&d.unsure.indexOf('authorization')>=0&&!(d.ok||{}).authorization)return MARKED;
  return '';
}
function result(){   /* the draft as the engine takes it */
  var d=draft,out=Object.assign({},d,{text:made.text}),off=d.numbers.filter(function(x){return x.off;}).map(function(x){return x.number;});
  function used(a){return a.filter(function(x){return !x.off;});}
  function once(a){return a.filter(function(x,i){return a.indexOf(x)===i;});}
  out.skills=d.skills.filter(function(s){return s.depth==='no'||counted(s);}).map(function(s){return Object.assign({},s,{depth:s.depth||'working'});});
  out.numbers=once(d.numbers.filter(function(x){return !x.off;}).map(function(x){return x.number;}));out.refused=once(off);
  out.projects=used(d.projects);out.education=used(d.education);out.sections=used(d.sections);
  if((d.leave||{}).authorization)out.authorization='';
  return out;
}

/* ---- the order of the steps */
function steps(){
  return ['about'].concat(draft.work.map(function(_,i){return 'job:'+i;}),['skills'],unplaced().length?['every']:[],inSome().length?['places']:[],sentences().length?['numbers']:[],['rest']);
}
function jobAt(){return at.indexOf('job:')?-1:Number(at.slice(4));}
function onward(){
  var i=jobAt();
  if(at==='skills'&&on('skills')){var bad=skillsWhy();if(bad){refuse(bad);return;}opened={};keepPlace('now');return;}
  var why=i>=0?jobDone(i):{about:aboutWhy,skills:skillsWhy,every:function(){return '';},places:placesWhy,
    numbers:function(){return draft.numbers.some(function(x){return stillThere(x)&&sentences().some(function(s){return s.text===x.text;});})?'Reword each sentence with a number you took out, or empty it to remove it.':'';},rest:restWhy}[at]();
  if(why){refuse(why);return;}
  if(at==='rest'){save('resume',result());return;}
  var left=draft.work.length-1-i;
  won=i>=0?(left?draft.work[i].company+' is done. '+count(left,'job')+' to go.':(i?'All '+draft.work.length+' jobs are done. ':'Your job is done. ')+count(bulletCount(),'bullet')+(bulletCount()===1?' is':' are')+' ready for your resumes.')
    :{about:'About you is done.',skills:'Skills are done. Over halfway.',every:'Skills are done. Over halfway.',places:'Skills are done. Over halfway.',numbers:'Numbers are done. Almost there.'}[at];
  move(1);
}
function move(by){
  var all=steps(),to=all[all.indexOf(at)+by];
  if(by>0&&at==='skills')draft.skills.forEach(function(s){delete s.asked;delete s.out;});
  if(by>0&&at==='skills')to=steps()[steps().indexOf('skills')+1];
  if(by<0)won='';
  if(by>0&&(to==='every'||to==='places'))won=to==='every'?'Good. Now where you used them.':'Good. Only '+count(inSome().length,'skill')+' left.';
  at=to||'about';opened={};go('review');keepIt();
}
function review(){
  if(steps().indexOf(at)<0)at='about';
  var i=jobAt(),kids=i>=0?jobPage(i):{about:about,skills:skillsPage,every:everyPage,places:places_,numbers:numbersPage,rest:rest}[at]();
  var next=button(at==='rest'?'Save my resume':at==='skills'&&on('skills')?'Back to all skills':at==='about'?'Looks right':i>=0&&i<draft.work.length-1?'Next job: '+draft.work[i+1].company:'Continue',onward,'primary');next.id='next';
  return kids.concat([acts([next,at==='skills'&&on('skills')?null:button('Back',function(){if(at==='about')go(source?'text':'add');else move(-1);}),
    at==='skills'&&!on('skills')?button('Edit skills',function(){skillsWhy();opened={skills:true};keepPlace('now');}):null,later()]),p('Saved after each step.','hint')]);
}
var PARTS=['About you','Jobs','Skills','Numbers','The rest','Length'];
function parts(){
  var n=step==='limits'?5:jobAt()>=0?1:{about:0,skills:2,every:2,places:2,numbers:3,rest:4}[at];
  return h('ol',{class:'parts','aria-label':'Your resume, part '+(n+1)+' of 6'},PARTS.map(function(t,i){
    var a={class:i<n?'done':i===n?'now':'',text:(i<n?'\\u2713 ':'')+t};if(i===n)a['aria-current']='step';return h('li',a);}));
}

/* ---- the end of step 2: how many bullets each company can have */
function limits(){
  var most={};
  return [title('How many bullets for each company?'),
    p('These numbers keep a resume within 2 pages, with your projects and other sections counted. Each resume uses the ones that suit the job best, never more than this. You can change it later on the Bullets tab.','muted')]
    .concat(state.limits.companies.map(function(c){
      most[c.name]=c.fits;
      return h('div',{class:'limit'},[h('div',{class:'name'},[h('strong',{text:c.name}),p('You have '+c.have+(c.have===1?' bullet':' bullets'),'muted small')]),
        mostMenu('Most bullets of '+c.name+' on a resume',c.fits,c.fits,c.have,function(v){touch();most[c.name]=v;})]);}),
    [acts([button('Continue',function(){save('limits',most);},'primary'),later()])]);
}

/* ---- step 3 */
var greeted=!state.counts;
function isIn(){
  var c=state.counts;
  return [title('Your resume is in'),p(count(c.jobs,'job')+', '+count(c.bullets,'bullet')+' and '+count(c.skills,'skill')+', all confirmed by you.'),
    h('p',{class:'won',text:'\\u2713 Resume complete. Only your job sources are left, then you can find your first jobs.'}),
    acts([button('Choose job sources',function(){greeted=true;go(phase);},'primary'),later()])];
}
function sources(){
  if(!greeted)return isIn();
  var email=true,on=chips('senders','Your job alerts come from',state.senders,'LinkedIn alerts are filled in. Add other alert addresses if you get them.',null,touch);
  var boards=chips('boards','Company job boards',[],'Paste a link to any job at a company you follow. It works for companies that use Greenhouse, Lever, Ashby, Workable, SmartRecruiters or Recruitee. You can add Reed later, in Preferences.',null,touch);
  boards.node.querySelector('input').maxLength=900;
  return [title('Where should jobs come from?'),
    tick('Job alert emails',true,function(x){email=x;on.node.hidden=!x;}),
    p('Claude reads the alerts from these addresses when you run the scout. Connect your mail in Claude first, and turn on job alerts on the job site.','hint'),
    h('div',{class:'fields'},[on.node,boards.node]),
    acts([button('Finish setup',function(){on.take();boards.take();save('sources',{email:email,senders:on.values,boards:boards.values});},'primary'),later()])];
}
function finish(){return [title('You are set up'),
  p('Now find your first jobs. The scout reads your alerts, checks each job against your preferences and writes resumes for the best ones.')]
    .concat(document.documentElement.getAttribute('data-scout')?[h('section',{id:'scout'}),acts([toJobs()])]:   /* the app puts its card there */
      [p('It runs in a Claude chat: copy the command and paste it there.'),p(RUN),acts([button('Copy Run scout',function(){send({type:'copy',text:RUN});},'primary'),toJobs()])]);}
function toJobs(){return button('Go to Jobs',function(){send({type:'tab',view:'jobs'});});}

function offer(){   /* what was cleared can come back, before a new profile is made */
  return h('section',{class:'card kept'},[h('h2',{text:'You have a backup'}),p('Bring it back, or set up a new profile below.','muted')].concat(state.backups.map(function(b){
    return h('div',{class:'one'},[h('div',{},[p(b.when),p(b.what+(b.holds?': '+b.holds:''),'muted small')]),
      button('Restore it',function(){send({type:'data',act:'restore',id:b.id});},'','Restore the backup from '+b.when)]);})));
}
function draw(){
  clear();clearInterval(clock);
  if(state.backups.length)list.appendChild(offer());
  var order=Object.keys(NAMES),at=order.indexOf(step==='limits'?'resume':step);
  if(at>=0)list.appendChild(h('ol',{class:'steps'},order.map(function(n,i){
    var done=state.done[n],a={text:(done?'\\u2713 ':(i+1)+'. ')+NAMES[n],class:done?'done':''};if(i===at)a['aria-current']='step';return h('li',a);})));
  var make={preferences:preferences,limits:limits,sources:sources,finish:finish,resume:{add:add,text:check,wait:waitPage,stuck:stuck,review:review}[phase]}[step];
  var reviewing=step==='resume'&&phase==='review',card=h('section',{class:'card step'},make()),good=step==='limits'?'Your resume is saved. One step left.':reviewing?won:'';
  if(reviewing||step==='limits')list.appendChild(parts());
  if(good)list.appendChild(h('p',{class:'won',id:'won',text:(good===won&&before&&!touched&&/^Welcome/.test(won)?'':'\\u2713 ')+good}));
  list.appendChild(card);
  if(step==='finish')send({type:'scout',act:'show'});
  var top=document.getElementById('now');if(top&&good)top.setAttribute('aria-describedby','won');
  if(reviewing)sum();
  fit();
}
window.addEventListener('message',function(e){
  var m=e.data;if(e.source!==parent||!m||m.jitb!==1||step!=='resume'||phase!=='wait')return;
  if(m.type==='text'){source=String(m.text||'');pictures=Number(m.pictures)||0;touch();go('text');}
  else if(m.type==='draft'){draft=m.draft;made={text:source,pictures:pictures};at='about';won='';opened={};go('review');keepIt();}
  else if(m.type==='failed'){if(m.stuck){waiting=String(m.error||'');go('stuck');}else failed(String(m.error||'Something went wrong.'));}
});
""".replace("MAX_TEXT", str(MAX_TEXT)).replace("v:KEPT", f"v:{KEPT}").replace("=NUMBER_WORDS;", f"={json.dumps(number_words())};")


def render(state: dict[str, Any]) -> str:
    """The page for `setupedit.current(home)`."""
    title = "You are ready" if all(v for k, v in state["done"].items() if k != "jobs") else "Set up JobInTheBag"
    page = editkit.page("setup", title, "It stays on this computer, in your own profile folder.", state, "", "", _CSS + runpage.CSS, _SCRIPT)
    return page.replace("</body>", f"{runpage.SAID}<script>{runpage.SCRIPT}</script>\n</body>")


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
           ("jobs", "Your first jobs", "Run the scout. It finds jobs that suit you and writes resumes for the best ones."))


def checklist(done: dict[str, bool]) -> str:
    """What is left to set up, at the top of the Jobs tab. Empty once there are jobs, however the profile was set up."""
    if done["jobs"]:
        return ""
    now = next(k for k, v in done.items() if not v)
    rows = []
    for key, name, about in _CHECKS:
        act = ""
        if key == now:
            act = ('<button type="button" class="primary noscout" data-cmd="/jobinthebag:scout">Copy Run scout</button>' if key == "jobs" else
                   '<button type="button" class="primary" data-tab="setup">Continue</button>')
        mark = "\u2713" if done[key] else "\u25cb"
        state = "Done" if done[key] else "To do"
        rows.append(f'<div class="todo"><span class="ico" aria-label="{state}" role="img">{mark}</span><div class="txt">'
                    f'<div class="what">{esc(name)}</div><div class="muted small">{esc(about)}</div></div>{act}</div>')
    return f'<section class="card" id="setup" style="margin-top:20px"><h2>Finish setting up</h2>{"".join(rows)}</section>'
