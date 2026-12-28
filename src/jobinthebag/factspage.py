"""The Facts page of the desktop app: skills, the never-claim list and allowed numbers, one edited at a time."""
from __future__ import annotations

from typing import Any

from jobinthebag import editkit

_CSS = """
.cardhead{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:0 0 12px}
.cardhead h2{margin:0}
.card>.hint{margin:0 0 14px}
.name{font-weight:650}
.roledepth{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:44px}
.field .roledepth label{display:flex;gap:8px;align-items:center;margin:0;font-weight:400;overflow-wrap:anywhere}
.editor .roledepth select{width:auto;padding:5px 10px}
.sure ul{margin:6px 0 0;padding-left:18px;font-size:13px;color:var(--muted)}
"""

_SCRIPT = """
var search=document.getElementById('search');
var DEPTH={strong:'Strong',working:'Working knowledge'};
var PLACE={tech_stack:'tech stack lines',skills:'skills lines'};
function select(id,options,value){
  var s=h('select',{id:id},options.map(function(o){return h('option',{value:o[0],text:o[1]});}));s.value=value;return s;}
function adds(key){return '+'+key;}

function openSkill(s){   /* s is the skill to change, or null for a new one */
  var touched=function(){};function changed(){touched();}
  var name=h('input',{type:'text',id:'f-name',maxlength:'100',autocomplete:'off'});
  var depth=select('f-depth',[['strong','Strong: used hands on, fine in a bullet or the summary'],
    ['working','Working knowledge: a skills line only']],s?s.depth:'strong');
  var years=h('input',{type:'number',id:'f-years',min:'1',max:'60',step:'1'});if(s&&s.years!==null)years.value=s.years;
  var names=state.roles.slice();
  (s?s.roles.concat(Object.keys(s.depth_by_role)):[]).forEach(function(r){if(r!=='*'&&names.indexOf(r)<0)names.push(r);});
  var any=h('input',{type:'checkbox',id:'f-any'});any.checked=!!s&&s.roles.indexOf('*')>=0;
  var rows=names.map(function(r,i){
    var on=h('input',{type:'checkbox',id:'f-r'+i});on.checked=!!s&&s.roles.indexOf(r)>=0;
    var how=select('f-d'+i,[['','Same as above'],['strong','Strong here'],['working','Working knowledge here']],
      s&&s.depth_by_role[r]||'');
    how.setAttribute('aria-label','Depth at '+r);
    on.onchange=how.onchange=function(){show();changed();};
    return {role:r,on:on,how:how,node:h('div',{class:'roledepth'},[h('label',{for:'f-r'+i},[on,h('span',{text:r})]),how])};
  });
  function show(){rows.forEach(function(r){r.on.disabled=any.checked;r.how.hidden=!any.checked&&!r.on.checked;});}
  any.onchange=function(){show();changed();};show();
  var aliases=chips('aliases','Other names',s?s.aliases:[],'Spellings that mean the same skill.',null,changed);
  [name,depth,years].forEach(function(n){n.addEventListener('input',changed);});
  touched=edit({key:s?'s:'+s.name:adds('skill'),label:s?'Edit '+s.name:'New skill',save:'Save skill',chips:[aliases],
    first:s?depth:name,
    nodes:[s?h('p',{class:'field name',text:s.name}):field('Skill','f-name',[name],'As it should read on a resume. It cannot be renamed later.'),
      field('How well','f-depth',[depth]),
      h('div',{class:'field',role:'group','aria-label':'Where you used it'},[h('label',{text:'Where you used it'}),
        h('div',{class:'roledepth'},[h('label',{for:'f-any'},[any,h('span',{text:'Any role'})])])]
        .concat(rows.map(function(r){return r.node;}),
          [h('p',{class:'hint',text:'With no role ticked, it can appear only outside your role bullets.'})])),
      field('Most years you can claim','f-years',[years],'Leave empty to claim none.'),aliases.node],
    value:function(){
      var v={name:s?s.name:name.value.trim(),depth:depth.value,years:years.value===''&&!years.validity.badInput?null:Number(years.value),
        roles:any.checked?['*']:rows.filter(function(r){return r.on.checked;}).map(function(r){return r.role;}),
        depth_by_role:{},aliases:aliases.values.slice()};
      rows.forEach(function(r){if((any.checked||r.on.checked)&&r.how.value)v.depth_by_role[r.role]=r.how.value;});
      if(s){   /* the same roles in the file's own order are not a change */
        if(v.roles.slice().sort().join('\\n')===s.roles.slice().sort().join('\\n'))v.roles=s.roles;
        if(Object.keys(v.depth_by_role).length===Object.keys(s.depth_by_role).length&&
          Object.keys(s.depth_by_role).every(function(r){return v.depth_by_role[r]===s.depth_by_role[r];}))v.depth_by_role=s.depth_by_role;
      }
      return v;},
    problem:function(){
      if(!s&&!name.value.trim()){name.focus();return 'name the skill first.';}
      if(!years.validity.valid){years.focus();return 'the years must be a whole number from 1 to 60, or empty.';}
      return '';},
    change:function(v){return s?{edit_skill:v}:{add_skill:v};},
    back:function(){focusOn('data-edit',s?'s:'+s.name:adds('skill'));}});
}
function openNever(n){
  var touched=function(){};function changed(){touched();}
  var name=h('input',{type:'text',id:'f-name',maxlength:'100',autocomplete:'off'});
  var aliases=chips('aliases','Other spellings',n?n.aliases:[],'Case, dots, hyphens and spaces do not matter. A short form such as K8s does.',null,changed);
  name.addEventListener('input',changed);
  touched=edit({key:n?'n:'+n.name:adds('never'),label:n?'Edit '+n.name:'New never-claim entry',save:'Save entry',chips:[aliases],
    first:n?aliases.node.querySelector('input'):name,
    nodes:[n?h('p',{class:'field name',text:n.name}):field('Never claim','f-name',[name],'Something that is not true of you.'),aliases.node],
    value:function(){return {name:n?n.name:name.value.trim(),aliases:aliases.values.slice()};},
    problem:function(){if(n||name.value.trim())return '';name.focus();return 'say what to never claim first.';},
    change:function(v){return n?{edit_never:v}:{add_never:v};},
    back:function(){focusOn('data-edit',n?'n:'+n.name:adds('never'));}});
}
function openNumbers(n){
  var touched=function(){};
  var items=chips('numbers',scope(n),n.items,'For example 40%, 3x or 9 years.',null,function(){touched();});
  touched=edit({key:'#:'+n.scope,label:'Edit allowed numbers',save:'Save numbers',chips:[items],first:items.node.querySelector('input'),
    nodes:[items.node],value:function(){return {scope:n.scope,items:items.values.slice()};},
    problem:function(){return '';},change:function(v){return {numbers:v};},
    back:function(){focusOn('data-edit','#:'+n.scope);}});
}
function scope(n){return n.scope==='*'?'Anywhere':'Only at '+n.scope;}

function opener(text,key,act,label,cls){
  var b=button(text,act,cls,label);b.setAttribute('data-edit',key);b.disabled=!!editor;return b;}
function acts(key,name,open){
  var del=button('Delete',function(){asks(key);},'','Delete '+name);del.setAttribute('data-delete',key);del.disabled=!!editor;
  return h('div',{class:'acts'},[opener('Edit',key,open,'Edit '+name),del]);
}
function where(s){
  if(s.roles.indexOf('*')>=0)return [tag('Any role')];
  if(!s.roles.length)return [tag('No role')];
  return s.roles.map(function(r){var d=s.depth_by_role[r];return tag(r+(d&&d!==s.depth?': '+DEPTH[d].toLowerCase():''));});
}
function skillRow(s){
  var key='s:'+s.name;
  if(editor&&editor.key===key)return editor.node;
  var body=h('div',{class:'body'},[h('p',{class:'name',text:s.name}),h('div',{class:'meta'},
    [tag(DEPTH[s.depth],s.depth==='strong'?'ok':'warn')].concat(where(s),[
      s.years!==null?tag('Up to '+s.years+(s.years===1?' year':' years')):null,
      s.placement.length?tag('Only in '+s.placement.map(function(p){return PLACE[p]||p;}).join(' and ')):null,
      s.aliases.length?h('span',{class:'muted small',text:'Also: '+s.aliases.join(', ')}):null,
      s.used.length?h('span',{class:'muted small',text:'In '+s.used.length+(s.used.length===1?' bullet':' bullets')}):null]))]);
  if(asking!==key)return h('div',{class:'row'},[body,acts(key,s.name,function(){openSkill(s);})]);
  function back(){focusOn('data-delete',key);}
  if(!s.used.length)return h('div',{class:'row'},[body,sure('Delete '+s.name+'?',
    'Resumes can no longer name it. A waiting resume that does will not export.',{delete_skill:s.name},back)]);
  var ok=button('OK',function(){asking=null;draw();back();});ok.id='sure';
  return h('div',{class:'row'},[body,h('div',{class:'sure',role:'group','aria-label':'Cannot delete '+s.name},[
    h('strong',{text:'Change these bullets first'}),
    h('ul',{},s.used.slice(0,5).map(function(u){return h('li',{text:u});})
      .concat(s.used.length>5?[h('li',{text:'and '+(s.used.length-5)+' more'})]:[])),
    h('div',{class:'acts'},[ok])])]);
}
function neverRow(n){
  var key='n:'+n.name;
  if(editor&&editor.key===key)return editor.node;
  var body=h('div',{class:'body'},[h('p',{class:'name',text:n.name}),
    n.aliases.length?h('div',{class:'muted small',text:'Also: '+n.aliases.join(', ')}):null]);
  return h('div',{class:'row'},[body,asking===key
    ?sure('Delete '+n.name+'?','The checks will no longer stop a resume that claims it.',{delete_never:n.name},
      function(){focusOn('data-delete',key);})
    :acts(key,n.name,function(){openNever(n);})]);
}
function wordRow(w){
  var msg=h('p',{class:'bad',role:'status'});
  var out=button('Remove',function(){ask({delete_word:w},function(why){msg.textContent='Not removed: '+why;out.focus();});},'','Remove '+w);
  out.disabled=!!editor;
  return h('div',{class:'row'},[h('div',{class:'body'},[h('p',{class:'name',text:w}),msg]),h('div',{class:'acts'},[out])]);
}
function numberRow(n){
  var key='#:'+n.scope;
  if(editor&&editor.key===key)return editor.node;
  return h('div',{class:'row'},[h('div',{class:'body'},[state.numbers.length>1?h('p',{class:'name',text:scope(n)}):null,
    h('div',{class:'meta'},n.items.length?n.items.map(function(x){return tag(x);}):[h('span',{class:'muted',text:'None yet.'})])]),
    h('div',{class:'acts'},[opener('Edit',key,function(){openNumbers(n);},'Edit allowed numbers: '+scope(n))])]);
}
function card(title,hint,all,some,make,add,key,counted){
  var count=some.length===all.length?String(all.length):some.length+' of '+all.length;
  var news=add&&editor&&editor.key===key?editor.node:null;
  if(!some.length&&!news&&words(search).length)return null;
  return h('section',{class:'card'},[
    h('div',{class:'cardhead'},[h('h2',{},[h('span',{text:title+' '}),counted?h('span',{class:'muted',text:count}):null]),
      add?opener(add[0],key,add[1],'','primary'):null]),
    hint?h('p',{class:'hint',text:hint}):null,news,rows(some.map(make))]);
}
function draw(){
  var terms=words(search);
  function some(items,prefix,parts){return items.filter(function(x){
    return editor&&editor.key===prefix+x.name||matches(terms,parts(x));});}
  clear();
  [card('Skills',state.bank_ok?'What you can claim, and where. A resume can name only these.'
      :'Your bullet bank cannot be read, so this page cannot say which bullets use a skill, and none can be deleted.',state.skills,
      some(state.skills,'s:',function(s){return [s.name,DEPTH[s.depth]].concat(s.aliases,s.roles);}),skillRow,
      ['+ Add skill',function(){openSkill(null);}],adds('skill'),true),
    card('Never claim','Not true of you. Any of these on a resume stops it.',state.never,
      some(state.never,'n:',function(n){return [n.name].concat(n.aliases);}),neverRow,
      ['+ Add entry',function(){openNever(null);}],adds('never'),true),
    card('Allowed numbers','Numbers a summary or a reworded bullet may use. A bullet can always keep its own.',state.numbers,
      state.numbers.filter(function(n){return editor&&editor.key==='#:'+n.scope||matches(terms,n.items);}),numberRow,null,''),
    state.words.length?card('Not skills','Your bullets can use these without a question. Remove one, and a new bullet with it is asked about again, unless another bullet has it.',
      state.words,state.words.filter(function(w){return matches(terms,[w]);}),wordRow,null,'',true):null
  ].forEach(function(c){if(c)list.appendChild(c);});
  if(!list.children.length)list.appendChild(h('p',{class:'muted',text:'Nothing matches.'}));
  fit();
}
search.value=(remembered().q||'').slice(0,100);
search.addEventListener('input',function(){asking=null;toTop();draw();note();remember({q:search.value.trim()});});
"""


def render(state: dict[str, Any], counts: dict[str, int] | None = None) -> str:
    """The page for `factsedit.current(home)`."""
    return editkit.page("facts", "Resume", "What is true about you. Every resume is checked against this.", state, "",
                        '<input type="search" id="search" maxlength="100" placeholder="Search your facts" '
                        'aria-label="Search facts">', _CSS, _SCRIPT, counts)
