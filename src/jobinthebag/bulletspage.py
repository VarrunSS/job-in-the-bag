"""The Bullets page of the desktop app: the bullet bank by role, with search, and one bullet edited at a time."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard, editkit
from jobinthebag.bulletedit import MAX_TEXT

_SCRIPT = """
var search=document.getElementById('search'),pick=document.getElementById('role'),add=document.getElementById('add');
function role(name){return state.roles.filter(function(r){return r.name===name;})[0];}
function companies(b){
  var u=b.used_by;return u.length>3?u.slice(0,3).join(', ')+' and '+(u.length-3)+' more':u.join(', ');}

function open(b){   /* b is the bullet to change, or null for a new one */
  var known=state.roles.filter(function(r){return r.tracks.length;}),touched=function(){};
  function changed(){touched();}
  var text=h('textarea',{id:'f-text',maxlength:'@TEXT@'});text.value=b?b.text:'';
  var where=h('select',{id:'f-role'},known.map(function(r){return h('option',{value:r.name,text:r.name});}));
  if(!b)where.value=known.some(function(r){return r.name===pick.value;})?pick.value:known[0].name;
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
  var skills=chips('skills','Skills it shows',b?b.skills:[],'Pick from the skills your facts confirm for this role.',
    function(){return role(at()).skills;},changed);
  var tags=chips('tags','Tags',b?b.tags:[],'Your own words, to help pick bullets.',null,changed);
  text.addEventListener('input',changed);
  where.addEventListener('change',function(){tracks();skills.draw();changed();});
  touched=edit({key:b?b.id:'',label:b?'Edit bullet':'New bullet',save:'Save bullet',chips:[skills,tags],first:text,
    nodes:[b?null:field('Role','f-role',[where]),
      field('Bullet','f-text',[text],'One sentence, true as written. It is checked against your facts when you save.'),
      skills.node,tags.node,
      h('div',{class:'field',role:'group','aria-label':'Resume tracks'},[h('label',{text:'Resume tracks'}),checks])],
    note:b&&b.used_by.length?'A resume waiting for you uses this bullet: '+companies(b)+'. Check it again before you send it.':'',
    value:function(){
      var v={text:text.value.trim(),skills:skills.values.slice(),tags:tags.values.slice(),
        tracks:boxes.filter(function(c){return c.checked;}).map(function(c){return c.value;})};
      if(b)v.id=b.id;else v.role=where.value;
      return v;},
    problem:function(){if(text.value.trim())return '';text.focus();return 'write the bullet first.';},
    change:function(v){return b?{edit:v}:{add:v};},
    back:function(){if(b)focusOn('data-edit',b.id);else add.focus();}});
}

function row(b){
  if(editor&&editor.key===b.id)return editor.node;
  var many=state.roles.some(function(r){return r.tracks.length>1;});
  var body=h('div',{class:'body'},[h('p',{text:b.text}),h('div',{class:'meta'},
    b.skills.map(function(s){return tag(s,'accent');}).concat(b.tags.map(function(s){return tag(s);}))
    .concat([many?h('span',{class:'muted small',text:'Tracks: '+b.tracks.join(', ')}):null,
      b.used_by.length?tag('In a waiting resume: '+companies(b),'warn'):null]))]);
  if(asking===b.id)return h('div',{class:'row'},[body,sure('Delete this bullet?',
    b.used_by.length?'The resume waiting for '+companies(b)+' uses it, and cannot be exported until you tailor it again.':'',
    {delete:b.id},function(){focusOn('data-delete',b.id);})]);
  var change=button('Edit',function(){open(b);},'','Edit: '+short(b.text));change.setAttribute('data-edit',b.id);
  var del=button('Delete',function(){asks(b.id);},'','Delete: '+short(b.text));del.setAttribute('data-delete',b.id);
  change.disabled=del.disabled=!!editor;
  return h('div',{class:'row'},[body,h('div',{class:'acts'},[change,del])]);
}
function draw(){
  var terms=words(search),shown=0;
  clear();
  if(editor&&editor.key==='')list.appendChild(h('section',{class:'card'},[h('h2',{text:'New bullet'}),editor.node]));
  state.roles.forEach(function(r){
    var all=state.bullets.filter(function(b){return b.role===r.name;});
    var some=all.filter(function(b){
      if(editor&&editor.key===b.id)return true;   /* what is being typed never disappears */
      return (!pick.value||pick.value===r.name)&&matches(terms,[b.text,b.role].concat(b.skills,b.tags));});
    if(!some.length)return;
    shown+=some.length;
    var count=some.length===all.length?String(all.length):some.length+' of '+all.length;
    list.appendChild(h('section',{class:'card'},[
      h('h2',{},[h('span',{text:r.name+' '}),h('span',{class:'muted',text:count})]),rows(some.map(row))]));
  });
  if(!shown)list.appendChild(h('p',{class:'muted',text:'No bullets match.'}));
  add.disabled=!!editor||!state.roles.some(function(r){return r.tracks.length;});
  fit();
}
function filter(){asking=null;toTop();draw();note();remember({r:pick.value,q:search.value.trim()});}

pick.appendChild(h('option',{value:'',text:'All roles'}));
state.roles.forEach(function(r){pick.appendChild(h('option',{value:r.name,text:r.name}));});
var was=remembered();search.value=(was.q||'').slice(0,100);if(role(was.r))pick.value=was.r;
search.addEventListener('input',filter);pick.addEventListener('change',filter);
add.onclick=function(){open(null);};
""".replace("@TEXT@", str(MAX_TEXT))


def render(state: dict[str, Any]) -> str:
    """The page for `bulletedit.current(home)`."""
    count = dashboard._plural(len(state["bullets"]), "approved bullet", "approved bullets")
    return editkit.page("bullets", "Bullets", f"{count}. Your resumes are built only from these.", state,
                        '<button type="button" class="primary" id="add">+ Add bullet</button>',
                        '<input type="search" id="search" maxlength="100" placeholder="Search text, skills and tags" '
                        'aria-label="Search bullets"><select id="role" aria-label="Role"></select>', "", _SCRIPT)
