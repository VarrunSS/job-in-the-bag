"""The My resume page of the desktop app: the main resume as a sheet, with one part edited at a time where it stands."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard, editkit
from jobinthebag.resume.base import WORD_PARTS
from jobinthebag.resume.model import ALWAYS_SHOWN
from jobinthebag.resume.render import MONTHS

# The sheet is white in light and dark, as a printed resume is, so what is on it takes the light colours.
_CSS = """
.sheet{""" + dashboard._LIGHT + """;max-width:860px;margin:18px auto 0;padding:44px 48px;border-radius:6px;background:#fff;color:var(--text);
box-shadow:0 1px 3px rgba(0,0,0,.18),0 10px 34px rgba(0,0,0,.14);font-size:15px;line-height:1.5}
.sheet h2{margin:26px 0 8px;padding:0 0 4px;border-bottom:1.5px solid var(--text);font-size:17px}
.sheet h3{margin:0;font-size:15px}
.sheet p{margin:0;overflow-wrap:anywhere}
.sheet .who{font-size:27px;font-weight:700;line-height:1.2}
.sheet .role{font-size:16px;font-weight:600}
.sheet .stack{color:var(--muted)}
.sheet .part[data-part^="stack:"],.nostack{margin-bottom:12px}
.sheet ul{margin:0;padding-left:20px}
.sheet li{margin:0 0 5px;overflow-wrap:anywhere}
.part{position:relative;display:flex;gap:16px;align-items:flex-start;margin:0 -12px;padding:5px 12px;border-radius:8px}
.part .body{flex:1;min-width:0}
.part .acts{position:absolute;top:4px;right:8px;opacity:0}   /* over the text, so that the sheet has no gaps */
.part:hover,.part:focus-within{background:var(--hover);box-shadow:0 0 0 1px var(--line)}
.part:hover .acts,.part:focus-within .acts{opacity:1}
@media (hover:none){.part .acts{position:static;flex:none;opacity:1}}
.part.aside{align-items:center;color:var(--muted);background:var(--mute-bg);margin-top:18px}
.part.aside .acts{position:static;opacity:1}
.sheet .editor{margin:8px -12px;padding:16px;border:1px solid var(--accent);border-radius:12px}
.sheet .adds{display:flex;flex-wrap:wrap;gap:8px;margin:28px 0 0;padding:16px 0 0;border-top:1px solid var(--line)}
.kind{flex:1 1 100%;margin:0;color:var(--muted);font-size:13.5px}
.note{max-width:860px;margin:14px auto 0;padding:12px 18px;border-radius:12px;background:var(--accent-bg)}
.warned{margin:10px 0;padding:10px 14px;border-radius:10px;background:var(--warn-bg);color:var(--warn)}
.arranger ul{margin:6px 0 10px;padding-left:20px}
.arranger{max-width:860px;margin:18px auto 0}
.lines{flex:1 1 100%;margin:0;padding:0;list-style:none}
.line{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;padding:9px 0;border-top:1px solid var(--line);cursor:grab}
.line:first-child{border-top:0}
.line>p{flex:1 1 300px;margin:0;min-width:0;overflow-wrap:anywhere}
.line .acts{flex-wrap:wrap}
.line.off>p{color:var(--muted)}
.pool{flex:1 1 100%;padding:14px 16px;border-radius:12px;background:var(--accent-bg)}
.pool input{font:inherit;width:100%;margin:0 0 6px;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
.pool .line{cursor:default}
.pool .found{max-height:340px;overflow-y:auto}
@media (max-width:600px){.sheet{padding:24px 18px}.part{flex-wrap:wrap;gap:4px 16px}.part .body{flex:1 1 100%}.line>p{flex:1 1 100%}}
"""

_SCRIPT = """
var MONTHS=@MONTHS@,FIXED=@FIXED@,layout={},failed='',arrangeBtn=document.getElementById('arrange');
function head(key){return state.labels[key]||key.slice(8);}   /* section:<name> */
function when(d){var p=d.split('-');return p.length>1&&MONTHS[p[1]-1]?MONTHS[p[1]-1]+' '+p[0]:p[0];}
function dates(x){return x.start?when(x.start)+' to '+(x.end?when(x.end):'Present'):x.end?when(x.end):'';}
function listed(words){return words.length>1?words.slice(0,-1).join(', ')+' and '+words[words.length-1]:words[0]||'';}
function reset(){layout={order:state.order.slice(),hidden:state.hidden.slice()};}
function by(id){var n=document.getElementById(id);if(n)n.focus();}
function linesOf(n){return n.value.split('\\n').map(function(t){return t.trim();}).filter(Boolean);}
function input(id,value,most){var n=h('input',{type:'text',id:id,maxlength:String(most||200),autocomplete:'off'});n.value=value||'';return n;}
function area(id,value){var n=h('textarea',{id:id});n.value=value||'';return n;}
function half(node){node.setAttribute('class','field half');return node;}

/* ---- moving things in a list, with the buttons or by dragging */
var dragged=null;
function move(items,from,to){items.splice(to,0,items.splice(from,1)[0]);}
function mover(node,items,i,moved){
  node.setAttribute('draggable','true');
  node.addEventListener('dragstart',function(e){dragged={items:items,from:i};e.dataTransfer.setData('text/plain','');});
  node.addEventListener('dragover',function(e){if(dragged&&dragged.items===items)e.preventDefault();});
  node.addEventListener('drop',function(e){
    if(!dragged||dragged.items!==items)return;
    e.preventDefault();var from=dragged.from;dragged=null;if(from!==i){move(items,from,i);moved(i);}});
  return node;
}
function follow(start,way,end){   /* at the top or the bottom one arrow is off, so the focus goes to the other */
  var other=way==='down'?'up':'down',n=document.getElementById(start+(way||'up')+end);
  by(start+(n&&n.disabled?other:way||'up')+end);
}
function arrows(name,items,i,ids,moved){   /* ids: the start of each button's id; the focus follows what was moved */
  var up=button('\\u2191',function(){move(items,i,i-1);moved(i-1,'up');},'','Move up: '+name),down=button('\\u2193',function(){move(items,i,i+1);moved(i+1,'down');},'','Move down: '+name);
  up.id=ids('up');down.id=ids('down');up.disabled=i===0;down.disabled=i===items.length-1;
  return [up,down];
}

/* ---- one part of the sheet, and its form */
var COPIED='Goes on every new resume as it is.',START='A starting point: it is reworded for each job.';
function part(key,name,kids,open,gone){   /* gone: {ask, hint, change}, when it can be removed */
  if(editor&&editor.key===key)return editor.node;
  var body=h('div',{class:'body'},kids);
  if(asking===key)return h('div',{class:'part'},[body,sure(gone.ask,gone.hint,gone.change,function(){focusOn('data-remove',key);},'Remove')]);
  var edit=button(key.indexOf('bullets:')===0?'Change bullets':'Edit',open,'','Edit: '+name),acts=[edit];edit.setAttribute('data-edit',key);
  if(gone){var x=button('Remove',function(){asks(key);},'','Remove: '+name);x.setAttribute('data-remove',key);acts.push(x);}
  acts.forEach(function(b){b.disabled=!!editor;});
  return h('div',{class:'part','data-part':key},[body,h('div',{class:'acts'},acts)]);
}
/* o: key, name, kind, watch (the fields), nodes, chips, value, change, need: [field, why] pairs that cannot be empty, save, back,
   what and no (see edit) */
function form(o){
  var touched=function(){};
  o.watch.forEach(function(n){['input','change'].forEach(function(k){n.addEventListener(k,function(){touched();});});});
  touched=edit({key:o.key,label:'Edit: '+o.name,save:o.save||'Save',chips:o.chips||[],text:o.text,what:o.what,no:o.no,first:o.first||o.watch[0],
    nodes:[h('p',{class:'kind',text:o.kind})].concat(o.nodes),value:o.value,change:o.change,
    problem:function(){
      var no=(o.need||[]).filter(function(x){return !x[0].value.trim();})[0];
      if(!no)return '';no[0].focus();return no[1];},
    back:o.back||function(){focusOn('data-edit',o.key);}});
  return function(){touched();};
}
function toAdd(id){return function(){by(id);};}

function openContact(){
  var c=state.contact,f={name:input('f-name',c.name),email:input('f-email',c.email),phone:input('f-phone',c.phone),place:input('f-place',c.place),
    links:area('f-links',c.links.join('\\n')),authorization:input('f-authorization',c.authorization)};
  form({key:'contact',name:'contact details',kind:COPIED,watch:Object.keys(f).map(function(k){return f[k];}),need:[[f.name,'write your name first.']],
    nodes:[half(field('Name','f-name',[f.name])),half(field('Email','f-email',[f.email])),half(field('Phone','f-phone',[f.phone])),half(field('Place','f-place',[f.place])),
      field('Links','f-links',[f.links],'One on each line.'),field('Right to work','f-authorization',[f.authorization],'Leave it empty to leave it out.')],
    value:function(){return {name:f.name.value.trim(),email:f.email.value.trim(),phone:f.phone.value.trim(),place:f.place.value.trim(),links:linesOf(f.links),authorization:f.authorization.value.trim()};},
    change:function(v){return {contact:v};}});
}
function openTop(key){
  var name=key==='headline'?'Headline':'Summary',n=key==='headline'?input('f-headline',state.headline):area('f-summary',state.summary);
  form({key:key,name:name,kind:START,watch:[n],text:n,need:[[n,'write the '+key+' first.']],nodes:[field(name,'f-'+key,[n])],
    value:function(){return n.value.trim();},change:function(v){var c={};c[key]=v;return c;}});
}
function known(at){   /* the skills the facts allow on a tech stack line of a company, or on a skills line */
  return state.known.filter(function(s){return at?s.roles.indexOf(at)>=0||s.roles.indexOf('*')>=0:s.skills;}).map(function(s){return s.name;});}

/* Skills, projects and education are lists: a change to one entry sends them all, each with the place it had. */
var LISTS={
  skills:{one:'skills group',kind:'A starting point: the ones that fit are chosen for each job.',fields:function(x,changed){
    var name=input('f-name',x.name,60),words=chips('keywords','Skills',x.keywords||[],'Only skills that are in Facts.',function(){return known('');},changed);
    return {watch:[name],chips:[words],need:[[name,'name the group first.']],nodes:[field('Group','f-name',[name]),words.node],
      value:function(){return {name:name.value.trim(),keywords:words.values.slice()};}};}},
  projects:{one:'project',kind:COPIED,fields:function(x){
    var name=input('f-name',x.name),about=input('f-description',x.description,600),lines=area('f-lines',(x.lines||[]).join('\\n'));
    return {watch:[name,about,lines],need:[[name,'name the project first.']],nodes:[field('Project','f-name',[name]),field('In one line','f-description',[about]),
      field('What you did','f-lines',[lines],'One point on each line.')],
      value:function(){return {name:name.value.trim(),description:about.value.trim(),lines:linesOf(lines)};}};}},
  education:{one:'entry',kind:COPIED,fields:function(x){
    var f={institution:input('f-institution',x.institution),subject:input('f-subject',x.subject),degree:input('f-degree',x.degree),start:input('f-start',x.start,7),end:input('f-end',x.end,7)};
    return {watch:Object.keys(f).map(function(k){return f[k];}),need:[[f.institution,'write the school or university first.']],
      nodes:[field('School or university','f-institution',[f.institution]),half(field('Degree','f-degree',[f.degree])),half(field('Subject','f-subject',[f.subject])),
        half(field('Start','f-start',[f.start],'2022-03 or 2022')),half(field('End','f-end',[f.end]))],
      value:function(){var v={};Object.keys(f).forEach(function(k){v[k]=f[k].value.trim();});return v;}};}}};
function whole(key){return state[key].map(function(x,i){return Object.assign({was:i},x);});}
function openEntry(key,i){   /* i: which one, or null for a new one */
  var L=LISTS[key],isNew=i===null,all=state[key],touched=function(){},f=L.fields(isNew?{}:all[i],function(){touched();}),last=all.length-(isNew?0:1);
  var at=h('select',{id:'f-at'},Array.from({length:last+1},function(_,n){return h('option',{value:String(n),text:(n+1)+' of '+(last+1)});}));
  at.value=String(isNew?last:i);
  touched=form({key:isNew?'+'+key:key+':'+i,name:isNew?'new '+L.one:all[i].name||all[i].institution,kind:L.kind,watch:f.watch.concat([at]),chips:f.chips,need:f.need,
    nodes:f.nodes.concat(last?[half(field('Place in the list','f-at',[at]))]:[]),
    value:function(){return {at:Number(at.value),entry:f.value()};},
    change:function(v){var c={},list=whole(key);if(!isNew)list.splice(i,1);list.splice(v.at,0,Object.assign({was:i},v.entry));c[key]=list;return c;},
    back:isNew?toAdd('add-'+key):null});
}
function entryGone(key,i,name){
  if(key==='skills'&&state.skills.length===1)return null;
  var c={};c[key]=whole(key);c[key].splice(i,1);return {ask:'Remove '+name+'?',hint:'',change:c};}

function openSection(i){
  var x=i===null?{name:'',lines:[]}:state.sections[i],name=input('f-name',x.name,60),lines=area('f-lines',x.lines.join('\\n'));
  form({key:i===null?'+section':'section:'+i,name:x.name||'new section',kind:COPIED,watch:[name,lines],need:[[name,'name the section first.'],[lines,'write at least one line.']],
    nodes:[field('Heading','f-name',[name]),field('Lines','f-lines',[lines],'One on each line.')],
    value:function(){return {was:i,name:name.value.trim(),lines:linesOf(lines)};},change:function(v){return {section:v};},back:i===null?toAdd('add-section'):null});
}
function openStack(j){
  var touched=function(){},stack=chips('stack','Tech stack line of '+j.company,j.stack,'A skill that Facts does not have for this company is asked about.',function(){return known(j.company);},function(){touched();});
  function there(){by('f-stack');}
  touched=form({key:'stack:'+j.company,name:'tech stack line of '+j.company,kind:'A starting point: the ones that fit are chosen for each job.',watch:[],chips:[stack],first:{focus:there},
    nodes:[stack.node],value:function(){return {company:j.company,list:stack.values.slice()};},change:function(v){return {stack:v};},
    what:'tech stack line',no:function(word){var i=stack.values.indexOf(word);if(i>=0)stack.values.splice(i,1);stack.draw();touched();there();}});
}
function openJob(j){   /* j is null for a new one */
  var x=j||{context:[]},f={company:input('f-company'),position:input('f-position',x.position),location:input('f-location',x.location),
    start:input('f-start',x.start,7),end:input('f-end',x.end,7),context:area('f-context',x.context.join('\\n'))};
  function at(){return j?j.company:f.company.value.trim();}
  form({key:j?'job:'+j.company:'+job',name:j?j.company:'new job',kind:COPIED,
    watch:(j?[]:[f.company]).concat([f.position,f.location,f.start,f.end,f.context]),
    need:(j?[]:[[f.company,'name the company first.']]).concat([[f.position,'write the job title first.'],[f.start,'write when it started first.']]),
    nodes:[j?h('div',{class:'field'},[h('h3',{text:j.company}),h('p',{class:'hint',text:'The company cannot be renamed, because your bullets and skills go by its name.'})]):field('Company','f-company',[f.company],'It cannot be renamed later.'),
      half(field('Job title','f-position',[f.position])),half(field('Place','f-location',[f.location])),
      half(field('Start','f-start',[f.start],'2022-03 or 2022')),half(field('End','f-end',[f.end],'Empty for a job you still have.')),
      field('Lines under the heading','f-context',[f.context],'Such as the client or the team. One on each line.')],
    value:function(){return {company:at(),position:f.position.value.trim(),location:f.location.value.trim(),start:f.start.value.trim(),end:f.end.value.trim(),
      context:linesOf(f.context)};},
    change:function(v){return j?{job:v}:{add_job:v};},back:j?null:toAdd('add-job')});
}

/* ---- the bullets of a job: chosen here, written in Bullets */
function ofJob(name){return state.bank.filter(function(b){return b.role===name;});}
function toBullets(company,text){send({type:'tab',view:'bullets',fresh:{role:company,text:text}});}
function openBullets(j){
  var items=j.bullets.slice(),place=null,open={},touched=function(){},box=h('div',{class:'lines'}),name=j.company;   /* place: the row to switch, or the number of rows to add one */
  function moved(i,way){show();touched();follow('b-',way,'-'+i);}
  function pool(){
    var search=h('input',{type:'search',id:'p-search',maxlength:'100',placeholder:'Search your other bullets of '+name,'aria-label':'Search your other bullets of '+name}),found=h('div',{class:'found'});
    function used(b){return items.some(function(x){return x.id===b.id;});}
    function take(b){var i=place;items.splice(i,1,b);place=null;moved(i,'switch');}
    function row(b,like){return h('div',{class:'line'},[h('p',{},[h('span',{text:b.text+' '}),like?tag('Like one already on your resume','warn'):null]),
      button('Use this',function(){take(b);},'','Use this: '+short(b.text))]);}
    function fill(){
      var groups={},keys=[];
      ofJob(name).forEach(function(b){var g=groups[b.group];if(!g){g=groups[b.group]={all:[],like:false};keys.push(b.group);}
        if(used(b))g.like=g.like||!items[place]||items[place].id!==b.id;else g.all.push(b);});
      found.textContent='';
      keys.forEach(function(k){
        var g=groups[k],hits=g.all.filter(function(b){return matches(words(search),[b.text]);});
        if(!hits.length)return;
        if(hits.length===1){found.appendChild(row(hits[0],g.like));return;}
        var see=button(open[k]?'Hide wordings':'Show wordings',function(){open[k]=!open[k];fill();by('p-'+k);},'',(open[k]?'Hide':'Show')+' wordings: '+short(hits[0].text));
        see.id='p-'+k;see.setAttribute('aria-expanded',String(!!open[k]));
        found.appendChild(h('div',{class:'line'},[h('p',{},[h('span',{text:hits[0].text+' '}),tag(hits.length+' wordings','warn'),g.like?tag('Like one already on your resume','warn'):null]),see]));
        if(open[k])hits.forEach(function(b){found.appendChild(row(b,false));});});
      if(!found.children.length)found.appendChild(h('p',{class:'hint',text:search.value?'No bullets match.':'Every bullet of '+name+' is on your resume.'}));
    }
    search.addEventListener('input',fill);fill();
    return h('div',{class:'pool',role:'group','aria-label':place<items.length?'Switch this bullet for':'Add a bullet'},[search,found,
      h('div',{class:'acts'},[button('Never mind',function(){var i=place;place=null;show();by(i<items.length?'b-switch-'+i:'b-add');}),button('New bullet',function(){toBullets(name,'');})])]);
  }
  function show(){
    box.textContent='';
    items.forEach(function(b,i){
      var swap=button('Switch',function(){place=i;show();by('p-search');},'','Switch: '+short(b.text));swap.id='b-switch-'+i;
      var off=button('Take off',function(){items.splice(i,1);place=null;show();touched();by(items.length?'b-switch-'+Math.min(i,items.length-1):'b-add');},'','Take off: '+short(b.text));
      box.appendChild(mover(h('div',{class:'line','data-id':b.id},[h('p',{},[h('span',{text:b.text+' '}),b.id?null:tag('Not in your Bullets','warn')]),
        h('div',{class:'acts'},[swap].concat(arrows(short(b.text),items,i,function(way){return 'b-'+way+'-'+i;},moved),[off,
          b.id?button('Edit in Bullets',function(){send({type:'tab',view:'bullets',at:b.id});},'','Edit in Bullets: '+short(b.text))
            :button('Add to Bullets',function(){toBullets(name,b.text);},'','Add to Bullets: '+short(b.text))]))]),items,i,function(n){place=null;moved(n);}));
      if(place===i)box.appendChild(pool());});
    if(place!==null&&place>=items.length)box.appendChild(pool());
    else if(ofJob(name).length){var add=button('Add from Bullets',function(){place=items.length;show();by('p-search');});add.id='b-add';box.appendChild(h('div',{class:'acts'},[add]));}
  }
  show();
  touched=form({key:'bullets:'+name,name:'bullets of '+name,kind:'A starting point: they are picked and reworded for each job. Their text is written in Bullets.',watch:[],
    first:{focus:function(){by(items.length?'b-switch-0':'b-add');}},nodes:[box],save:'Save bullets',
    value:function(){return {company:name,list:items.map(function(b){return b.id||{text:b.text};})};},change:function(v){return {bullets:v};}});
}

/* ---- the order of the sections */
function openArrange(){
  var box=h('div',{class:'lines'}),touched=function(){};
  function show(){
    box.textContent='';
    layout.order.forEach(function(k,i){
      var off=layout.hidden.indexOf(k)>=0,hide=null;
      if(FIXED.indexOf(k)<0){
        hide=button(off?'Show':'Hide',function(){layout.hidden=off?layout.hidden.filter(function(x){return x!==k;}):layout.hidden.concat([k]);moved(i,'hide');},'',(off?'Show: ':'Hide: ')+head(k));
        hide.id='s-hide-'+k;}
      box.appendChild(mover(h('div',{class:'line'+(off?' off':'')},[h('p',{text:head(k)+(off?' (hidden)':'')}),
        h('div',{class:'acts'},[hide].concat(arrows(head(k),layout.order,i,function(way){return 's-'+way+'-'+k;},moved)))]),layout.order,i,moved));});
  }
  function moved(i,way){var k=layout.order[i];show();draw();touched();follow('s-',way,'-'+k);}
  show();
  touched=form({key:'arrange',name:'order of the sections',kind:'Every new resume uses this order. A hidden section is left out of them and stays here.',watch:[],
    first:{focus:function(){by('s-down-'+layout.order[0]);}},nodes:[box],save:'Save order',
    value:function(){return {order:layout.order.slice(),hidden:layout.order.filter(function(k){return layout.hidden.indexOf(k)>=0;})};},
    change:function(v){return {arrange:v};},back:function(){arrangeBtn.focus();}});
}

/* ---- the sheet */
function p(text,cls){return text?h('p',cls?{class:cls,text:text}:{text:text}):null;}
function entries(key,look){return state[key].map(function(x,i){
  var name=x.name||x.institution;return part(key+':'+i,name,look(x),function(){openEntry(key,i);},entryGone(key,i,name));});}
function job(j){
  var n=ofJob(j.company).length,them=n===1?'Its bullet is':'Its '+n+' bullets are',c=state.jobs.length>1?{ask:'Remove '+j.company+'?',change:{remove_job:j.company},
    hint:!n?'':state.more_tracks?them+' removed from Bullets too, unless another track has this company. Your facts stay.':them+' removed from Bullets too. Your facts stay.'}:null;
  return [part('job:'+j.company,j.company,[h('h3',{text:j.position+', '+j.company+' ('+dates(j)+')'}),p(j.location,'muted')].concat(j.context.map(function(t){return p(t);})),function(){openJob(j);},c),
    part('bullets:'+j.company,'bullets of '+j.company,j.bullets.length?[h('ul',{},j.bullets.map(function(b){
      return h('li',{},[h('span',{text:b.text}),b.id?null:tag('Not in your Bullets','warn')]);}))]
      :[p(n?'No bullets are chosen for this job.':'This job has no bullets yet.','muted'),n?null:h('div',{class:'top'},[button('New bullet',function(){toBullets(j.company,'');})])],function(){openBullets(j);}),
    stackLine(j)];
}
function stackLine(j){
  var key='stack:'+j.company,name='tech stack line of '+j.company,open=function(){openStack(j);};
  if(j.stack.length||(editor&&editor.key===key))return part(key,name,[p('Tech stack: '+j.stack.join(', '),'stack')],open);
  var add=button('Add a tech stack line',open,'','Add a '+name);add.setAttribute('data-edit',key);add.disabled=!!editor;
  return h('div',{class:'top nostack'},[add]);
}
var SHOW={
  summary:function(){return [part('summary','Summary',[p(state.summary)],function(){openTop('summary');})];},
  skills:function(){return entries('skills',function(s){return [h('p',{},[h('strong',{text:s.name+': '}),h('span',{text:s.keywords.join(', ')})])];});},
  experience:function(){return [].concat.apply([],state.jobs.map(job));},
  projects:function(){return entries('projects',function(x){return [h('p',{},[h('strong',{text:x.name}),h('span',{text:x.description?': '+x.description:''})]),
    x.lines.length?h('ul',{},x.lines.map(function(t){return h('li',{text:t});})):null];});},
  education:function(){return entries('education',function(e){return [p([[e.degree,e.subject].filter(Boolean).join(' '),e.institution].filter(Boolean).join(', ')+(dates(e)?' ('+dates(e)+')':''))];});}};
function sections(key){   /* those with this name: a file made by hand may have two */
  return state.sections.map(function(s,i){return 'section:'+s.name===key?part('section:'+i,s.name,s.lines.map(function(t){return p(t);}),function(){openSection(i);},
    {ask:'Remove '+s.name+'?',hint:'To leave it out for now, hide it with Arrange sections.',change:{remove_section:i}}):null;}).filter(Boolean);}
function hiddenLine(key){
  var show=button('Show',function(){ask({arrange:{order:state.order,hidden:state.hidden.filter(function(k){return k!==key;})}},function(why){failed='Not saved: '+why;draw();});},'','Show '+head(key));
  show.disabled=!!editor;
  return h('div',{class:'part aside'},[h('p',{class:'body',text:head(key)+' is hidden. New resumes leave it out.'}),h('div',{class:'acts'},[show])]);
}
var WORD=@WORD@;
var ADD=[['job','+ Job',function(){openJob(null);}],['skills','+ Skills group',function(){openEntry('skills',null);}],['projects','+ Project',function(){openEntry('projects',null);}],
  ['education','+ Education',function(){openEntry('education',null);}],['section','+ Other section',function(){openSection(null);}]];
function draw(){
  var c=state.contact,arranging=!!editor&&editor.key==='arrange',word=(state.word||[]).map(function(k){return WORD[k]||k;});
  if(!arranging)reset();
  clear();
  if(failed)list.appendChild(h('p',{class:'note bad',role:'status',text:failed}));
  if(state.more_tracks)list.appendChild(p('You have more than one resume track. This is the first one, '+state.track+'.','note'));
  if(word.length)list.appendChild(p('Your Word file does not have the changes to your '+listed(word)+'. Until it does, new resumes use the built-in layout. Export resumes that are ready first: one checked with the old file has to be tailored again. Then change the file in Word, and ask Claude to import it.','note'));
  if(arranging)list.appendChild(h('section',{class:'card arranger'},[h('h2',{text:'Arrange sections'}),editor.node]));
  var sheet=h('div',{class:'sheet'},[
    part('contact','contact details',[p(c.name,'who'),p([c.place,c.phone,c.email].concat(c.links).filter(Boolean).join(' | '),'muted'),p(c.authorization,'muted')],openContact),
    part('headline','Headline',[p(state.headline,'role')],function(){openTop('headline');})]);
  layout.order.forEach(function(k){
    if(layout.hidden.indexOf(k)>=0){sheet.appendChild(hiddenLine(k));return;}
    sheet.appendChild(h('h2',{text:head(k)}));
    (SHOW[k]?SHOW[k]():sections(k)).forEach(function(n){sheet.appendChild(n);});});
  if(editor&&editor.key.charAt(0)==='+')sheet.appendChild(editor.node);
  sheet.appendChild(h('div',{class:'adds',role:'group','aria-label':'Add to your resume'},ADD.map(function(a){var b=button(a[1],a[2]);b.id='add-'+a[0];b.disabled=!!editor;return b;})));
  list.appendChild(sheet);list.appendChild(startOver());
  arrangeBtn.disabled=!!editor;
  fit();
}
arrangeBtn.onclick=openArrange;

/* ---- starting over. The app clears it, as it does for the clears on the Preferences page. */
var clearing=false;
function startOver(){
  var o=state.start_over,card=h('section',{class:'card arranger'},[h('h2',{text:'Start over'})]);
  if(o.why){card.appendChild(p('This cannot be done here: '+o.why+'.','muted'));return card;}
  if(!clearing){
    var b=button('Start over...',function(){clearing=true;draw();by('o-word');});b.id='o-start';b.disabled=!!editor;
    card.appendChild(p('Clear this resume and add one again from a file. A backup is made first.','muted'));card.appendChild(b);return card;}
  var word=input('o-word','',20),msg=h('p',{class:'bad',id:'o-msg',role:'status'});
  function go(){
    if(word.value.trim().toUpperCase()!=='CLEAR'){msg.textContent='Type CLEAR first.';word.focus();return;}
    msg.textContent='';send({type:'data',act:'clear',what:'resume'});}
  word.addEventListener('input',function(){msg.textContent='';});
  word.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();go();}});
  [p('This moves to a backup:'),h('ul',{},o.holds.map(function(t){return h('li',{text:t});})),
    p('Your preferences, job sources, jobs and exported resumes stay. You can bring the backup back under Preferences, in Your data.','muted'),
    o.ready?p((o.ready===1?'1 tailored resume is':o.ready+' tailored resumes are')+' ready but not exported. Export first, or tailor again afterwards.','warned'):null,
    field('Type CLEAR to go on','o-word',[word]),msg,
    h('div',{class:'acts'},[button('Back up and start over',go,'danger'),button('Cancel',function(){clearing=false;draw();by('o-start');})])
  ].forEach(function(n){if(n)card.appendChild(n);});
  return card;
}
window.addEventListener('message',function(e){
  var msg=document.getElementById('o-msg');
  if(e.source===parent&&e.data&&e.data.jitb===1&&e.data.type==='data'&&msg)msg.textContent=String(e.data.error||'Something went wrong.')+(/[.!?]$/.test(e.data.error||'')?'':'.');
});
""".replace("@MONTHS@", dashboard._json_block(list(MONTHS))).replace("@WORD@", dashboard._json_block(WORD_PARTS)).replace("@FIXED@", dashboard._json_block(list(ALWAYS_SHOWN)))


def render(state: dict[str, Any], counts: dict[str, int] | None = None) -> str:
    """The page for `resumeedit.current(home)`."""
    pages = f"{state['pages']:g}"
    return editkit.page("resume", "Resume", f"About {pages} {'page' if pages == '1' else 'pages'}. Every new resume starts from this one.", state,
                        '<button type="button" id="arrange">Arrange sections</button>', "", _CSS, _SCRIPT, counts)


def unreadable(why: str, counts: dict[str, int] | None = None) -> str:
    """The page when the main resume cannot be read. Bullets and Facts stay in reach."""
    script = "function draw(){clear();list.appendChild(h('section',{class:'card'},[h('h2',{text:'Your resume cannot be shown'}),h('p',{text:state.why})]));}"
    return editkit.page("resume", "Resume", "", {"why": why, "base": "", "can_undo": False}, "", "", "", script, counts)
