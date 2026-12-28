"""The Bullets page of the desktop app: the bullet bank by role, with search, and one bullet edited at a time."""
from __future__ import annotations

from typing import Any

from jobinthebag import dashboard, editkit
from jobinthebag.bulletedit import MAX_TEXT

_CSS = """
.group{border-top:1px solid var(--line)}
.rows>.group:first-child{border-top:0}
.group>.row{border-top:0;padding-bottom:14px}
.rows>.group:first-child>.row{padding-top:0}
.wordings{margin:0 0 14px;padding-left:16px;border-left:2px solid var(--line)}
.wording{margin:0 0 14px;padding-left:12px;border-left:2px solid var(--line)}
.wording p{margin:0 0 6px;overflow-wrap:anywhere}
.wording button{white-space:normal;text-align:left}
.card h2.named{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap}
.named .most{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin-left:auto;font-size:13.5px;font-weight:400;color:var(--muted)}
.named .most label{display:flex;gap:8px;align-items:center}
.named select,.bar select{max-width:100%}
.named select{font:inherit;font-size:13.5px;padding:5px 10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--text)}
.fits{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;margin:0 0 14px;padding:12px 18px;border-radius:14px;background:var(--accent-bg)}
.fits p{margin:0;flex:1 1 320px}
.fits .bad{flex:1 1 100%}
.fits .bad:empty{display:none}
.aimed{outline:2px solid var(--accent);outline-offset:6px;border-radius:6px}
mark{background:var(--accent-soft,rgba(124,92,255,.28));color:inherit;border-radius:4px;padding:0 3px}
"""

_SCRIPT = """
var search=document.getElementById('search'),pick=document.getElementById('role'),add=document.getElementById('add');
function role(name){return state.roles.filter(function(r){return r.name===name;})[0];}
function trackBoxes(name,chosen,changed){   /* none chosen in the file means no limit, so all are ticked */
  var on=role(name).tracks.slice(),all=!chosen.length;
  chosen.forEach(function(t){if(on.indexOf(t)<0)on.push(t);});
  var boxes=on.map(function(t){
    var c=h('input',{type:'checkbox',value:t});c.checked=all||chosen.indexOf(t)>=0;c.onchange=changed;return c;});
  return {nodes:boxes.map(function(c){return h('label',{},[c,h('span',{text:c.value})]);}),
    value:function(){return boxes.filter(function(c){return c.checked;}).map(function(c){return c.value;});}};
}
function trackField(checks){
  return h('div',{class:'field',role:'group','aria-label':'Resume tracks'},[h('label',{text:'Resume tracks'}),checks]);}

function open(b,fill){   /* b is the bullet to change, or null for a new one; fill is {role,text} to start with */
  var known=state.roles.filter(function(r){return r.tracks.length;}),touched=function(){};
  function changed(){touched();}
  var text=h('textarea',{id:'f-text',maxlength:'@TEXT@'});text.value=b?b.text:'';
  var where=h('select',{id:'f-role'},known.map(function(r){return h('option',{value:r.name,text:r.name});}));
  if(!b&&fill&&fill.role)where.value=fill.role;
  else if(!b)where.value=known.some(function(r){return r.name===pick.value;})?pick.value:known[0].name;
  function at(){return b?b.role:where.value;}
  var checks=h('div',{class:'checks'}),boxes;
  function tracks(){
    boxes=trackBoxes(at(),b?b.tracks:[],changed);
    checks.textContent='';boxes.nodes.forEach(function(n){checks.appendChild(n);});
  }
  tracks();
  var skills=chips('skills','Skills it shows',b?b.skills:[],'Pick from the skills your facts confirm for this role.',
    function(){return role(at()).skills;},changed);
  var tags=chips('tags','Tags',b?b.tags:[],'Your own words, to help pick bullets.',null,changed);
  var help=role(at()).tracks.length?helper({role:at,skill:function(){return '';},bullet:b?b.id:'',text:function(){return text.value;},changed:changed,
    use:function(place,said){
      if(place===(b?b.id:'new')){text.value=said;changed();text.focus();}
      else open(place==='new'?null:byId[place],{role:b?b.role:'',text:said});}}):null;
  text.addEventListener('input',changed);
  where.addEventListener('change',function(){tracks();skills.draw();changed();});
  touched=edit({key:b?b.id:'',label:b?'Edit bullet':'New bullet',save:'Save bullet',chips:[skills,tags],first:text,text:text,help:help,
    nodes:[b?null:field('Role','f-role',[where]),
      field('Bullet','f-text',[text],'One sentence, true as written. It is checked against your facts when you save.'),
      help&&help.node,skills.node,tags.node,trackField(checks)],
    value:function(){
      var v={text:text.value.trim(),skills:skills.values.slice(),tags:tags.values.slice(),tracks:boxes.value()};
      if(b)v.id=b.id;else v.role=where.value;
      return v;},
    problem:function(){if(text.value.trim())return '';text.focus();return 'write the bullet first.';},
    change:function(v){return b?{edit:v}:{add:v};},
    back:function(){if(b)focusOn('data-edit',b.id);else add.focus();}});
  if(fill){text.value=fill.text;changed();}   /* after it opened, so that it counts as a change */
}

/* Several wordings of one achievement: shown as one entry, and merged into one bullet when the user says so. */
var byId={},opened={},SMALL='a an and as at by for from in of on or that the to which with'.split(' ');
state.bullets.forEach(function(b){byId[b.id]=b;});
function plainWord(w){return w.toLowerCase().replace(/^[^a-z0-9#+]+|[^a-z0-9#+]+$/g,'');}
function extras(theirs,mine){   /* [first, last] word of each part of theirs that mine does not say */
  var have={},out=[];mine.split(/\\s+/).forEach(function(w){have[plainWord(w)]=1;});
  theirs.forEach(function(w,i){
    var p=plainWord(w);if(!p||have[p]||SMALL.indexOf(p)>=0)return;
    if(out.length&&i-out[out.length-1][1]<=3)out[out.length-1][1]=i;else out.push([i,i]);});
  function ends(i){return /[.,;:!?]$/.test(theirs[i])||i===theirs.length-1;}
  out.forEach(function(r){
    while(r[0]>0&&!ends(r[0]-1)&&SMALL.indexOf(plainWord(theirs[r[0]-1]))>=0)r[0]--;
    for(var i=r[1];i<=r[1]+3&&i<theirs.length;i++)if(ends(i)){r[1]=i;break;}});   /* up to the end of the phrase when it is near */
  return out;
}
function union(items,key){
  var out=[];items.forEach(function(b){b[key].forEach(function(x){if(out.indexOf(x)<0)out.push(x);});});return out;}

function openMerge(g){
  var touched=function(){};function changed(){touched();}
  var text=h('textarea',{id:'f-text',maxlength:'@TEXT@'});text.value=g[0].text;
  var others=h('div',{});
  function show(){
    others.textContent='';
    g.forEach(function(b){
      if(b.text===text.value.trim())return;
      var words=b.text.split(/\\s+/),parts=extras(words,text.value),p=h('p',{}),at=0;
      function plain(to){if(to>at)p.appendChild(h('span',{text:words.slice(at,to).join(' ')+' '}));at=to;}
      parts.forEach(function(r){plain(r[0]);p.appendChild(h('mark',{text:words.slice(r[0],r[1]+1).join(' ')}));
        p.appendChild(h('span',{text:' '}));at=r[1]+1;});
      plain(words.length);
      others.appendChild(h('div',{class:'wording'},[p].concat(parts.length?[h('div',{class:'top'},parts.map(function(r){
        var says=words.slice(r[0],r[1]+1).join(' ').replace(/^and /i,'').replace(/^[,;]+|[.,;:]+$/g,'');
        if(says.split('(').length!==says.split(')').length||/^\\([^()]*\\)$/.test(says))says=says.replace(/^\\(|\\)$/g,'');
        var own=r[0]===0||/[.]$/.test(words[r[0]-1]);   /* a sentence of its own stays one */
        return button(parts.length===1?'Add this detail':'+ '+short(says),function(){
          text.value=text.value.trim().replace(/[.]$/,'')+(own?'. ':', ')+says+'.';show();changed();text.focus();},'','Add: '+says);}))]
        :[h('p',{class:'hint',text:'Nothing extra.'})])));});
  }
  show();
  var skills=chips('skills','Skills it shows',union(g,'skills'),'Pick from the skills your facts confirm for this role.',
    function(){return role(g[0].role).skills;},changed);
  var tags=chips('tags','Tags',union(g,'tags'),'Your own words, to help pick bullets.',null,changed);
  var boxes=trackBoxes(g[0].role,g.some(function(b){return !b.tracks.length;})?[]:union(g,'tracks'),changed);
  text.addEventListener('input',function(){show();changed();});
  touched=edit({key:'m:'+g[0].id,label:'Merge '+g.length+' wordings',save:'Save as one bullet',chips:[skills,tags],first:text,text:text,ready:true,
    nodes:[h('strong',{text:'Merge '+g.length+' wordings into one'}),
      field('Bullet','f-text',[text],'This text replaces all '+g.length+' wordings.'),
      h('div',{class:'field',role:'group','aria-label':'What the other wordings say'},[h('label',{text:'What the other wordings say'}),others]),
      skills.node,tags.node,trackField(h('div',{class:'checks'},boxes.nodes))],
    value:function(){return {ids:g.map(function(b){return b.id;}),text:text.value.trim(),skills:skills.values.slice(),
      tags:tags.values.slice(),tracks:boxes.value()};},
    problem:function(){if(text.value.trim())return '';text.focus();return 'write the bullet first.';},
    change:function(v){return {merge:v};},
    back:function(){focusOn('data-merge',g[0].id);}});
}
function inside(g){return g.some(function(b){return (editor&&editor.key===b.id)||asking===b.id;});}
var aim='';   /* the bullet a link asked for */
function front(g){   /* the wording to show: the one asked for or just changed, else the fullest */
  return g.filter(function(b){return b.id===aim;})[0]||g.filter(function(b){return b.id===state.fresh;})[0]||g[0];}
function entry(g){
  var key=g[0].id,one=front(g);
  if(g.length===1)return row(g[0]);
  if(editor&&editor.key==='m:'+key)return editor.node;
  var all=opened[key]||inside(g);
  var see=button(all?'Hide':'Show all',function(){opened[key]=!all;draw();focusOn('data-see',key);},'',(all?'Hide':'Show all')+' wordings: '+short(g[0].text));
  see.setAttribute('data-see',key);see.setAttribute('aria-expanded',String(!!all));
  var merge=button('Merge',function(){openMerge(g);},'','Merge the wordings: '+short(g[0].text));merge.setAttribute('data-merge',key);
  merge.disabled=!!editor;see.disabled=!!editor||inside(g);
  return h('div',{class:'group'},[h('div',{class:'row'+(one.id===aim?' aimed':'')},[h('div',{class:'body'},all?[h('strong',{text:g.length+' wordings of one achievement'})]
      :[h('p',{text:one.text}),h('div',{class:'meta'},[tag(g.length+' wordings','warn')].concat(
        union(g,'skills').map(function(s){return tag(s,'accent');}),union(g,'tags').map(function(s){return tag(s);})))]),
    h('div',{class:'acts'},[see,merge])]),all?h('div',{class:'wordings'},g.map(row)):null]);
}

function row(b){
  if(editor&&editor.key===b.id)return editor.node;
  var many=state.roles.some(function(r){return r.tracks.length>1;});
  var body=h('div',{class:'body'},[h('p',{text:b.text}),h('div',{class:'meta'},
    b.skills.map(function(s){return tag(s,'accent');}).concat(b.tags.map(function(s){return tag(s);}))
    .concat([many&&b.tracks.length?h('span',{class:'muted small',text:'Tracks: '+b.tracks.join(', ')}):null]))]);
  if(asking===b.id)return h('div',{class:'row'},[body,sure('Delete this bullet?','',{delete:b.id},function(){focusOn('data-delete',b.id);})]);
  var change=button('Edit',function(){open(b);},'','Edit: '+short(b.text));change.setAttribute('data-edit',b.id);
  var del=button('Delete',function(){asks(b.id);},'','Delete: '+short(b.text));del.setAttribute('data-delete',b.id);
  change.disabled=del.disabled=!!editor;
  return h('div',{class:'row'+(b.id===aim?' aimed':'')},[body,h('div',{class:'acts'},[change,del])]);
}
/* The most bullets of each company on one resume, for each track. */
var LIMITED=Object.keys(state.limits),limitWhy='';
function setMost(most){ask({most:most},function(why){limitWhy='Not saved: '+why;draw();});}
function mostOf(r,have){
  var on=LIMITED.filter(function(t){return state.limits[t].fits[r.name];});
  if(!on.length)return null;
  return h('span',{class:'most'},[h('span',{text:'Most on a resume'})].concat(on.map(function(t){
    var l=state.limits[t],many=LIMITED.length>1;
    var n=mostMenu('Most bullets of '+r.name+' on a resume'+(many?', track '+t:''),l.most[r.name],l.fits[r.name],have,function(v){
      var one={},all={};one[r.name]=v;all[t]=one;setMost(all);});
    n.disabled=!!editor;
    return many?h('label',{},[h('span',{text:t}),n]):n;})));
}
function fitNote(){   /* only when a resume can run past 2 pages with what is set */
  var all={},says=[],own=false;
  LIMITED.forEach(function(t){
    var l=state.limits[t],names=Object.keys(l.fits),diff=names.filter(function(r){return l.most[r]!==l.fits[r];});
    if(!diff.length||l.pages<=2)return;
    all[t]={};diff.forEach(function(r){all[t][r]=l.fits[r];});
    own=own||l.template;
    says.push((LIMITED.length>1?t+': ':'')+names.map(function(r){return r+' '+l.fits[r];}).join(', '));});
  if(!says.length&&!limitWhy)return null;
  var use=button('Use recommended',function(){setMost(all);});use.disabled=!!editor;
  return h('div',{class:'fits'},[says.length?h('p',{text:'With what is set now, a resume can run past 2 pages. To stay within them, keep at most this many bullets: '+says.join('. ')+'.'
    +(own?' This is an estimate: your own Word template may fit more or fewer.':'')}):null,says.length?use:null,h('p',{class:'bad',role:'status',text:limitWhy})]);
}
function draw(){
  var terms=words(search),shown=0,tip=fitNote();
  clear();
  if(tip)list.appendChild(tip);
  if(editor&&editor.key==='')list.appendChild(h('section',{class:'card'},[h('h2',{text:'New bullet'}),editor.node]));
  state.roles.forEach(function(r){
    var all=state.groups.map(function(g){return g.map(function(id){return byId[id];});}).filter(function(g){return g[0].role===r.name;});
    var some=all.filter(function(g){
      if(inside(g)||(editor&&editor.key==='m:'+g[0].id))return true;   /* what is being typed never disappears */
      return (!pick.value||pick.value===r.name)&&g.some(function(b){return matches(terms,[b.text,b.role].concat(b.skills,b.tags));});});
    if(!some.length)return;
    shown+=some.length;
    var count=some.length===all.length?String(all.length):some.length+' of '+all.length;
    var said=some.reduce(function(n,g){return n+g.length;},0);if(said>some.length)count+=(all.length===1?' bullet, ':' bullets, ')+said+' wordings';
    list.appendChild(h('section',{class:'card'},[
      h('h2',{class:'named'},[h('span',{},[h('span',{text:r.name+' '}),h('span',{class:'muted',text:count})]),mostOf(r,all.length)]),rows(some.map(entry))]));
  });
  if(!shown)list.appendChild(h('p',{class:'muted',text:'No bullets match.'}));
  add.disabled=!!editor||!state.roles.some(function(r){return r.tracks.length;});
  fit();
}
function filter(){asking=null;aim='';toTop();draw();note();remember({r:pick.value,q:search.value.trim()});}

pick.appendChild(h('option',{value:'',text:'All roles'}));
state.roles.forEach(function(r){pick.appendChild(h('option',{value:r.name,text:r.name}));});
var was=remembered();search.value=(was.q||'').slice(0,100);if(role(was.r))pick.value=was.r;
if(byId[was.b]){aim=was.b;delete kept.b;arrive=function(){var n=list.querySelectorAll('.aimed')[0];if(n)n.scrollIntoView({block:'center'});};}
if(was.n){   /* My resume asked for a new bullet of this company */
  delete kept.n;delete kept.t;
  if(role(was.n)&&role(was.n).tracks.length)arrive=function(){open(null,{role:was.n,text:was.t||''});};}
search.addEventListener('input',filter);pick.addEventListener('change',filter);
add.onclick=function(){open(null);};
""".replace("@TEXT@", str(MAX_TEXT))


def render(state: dict[str, Any], counts: dict[str, int] | None = None) -> str:
    """The page for `bulletedit.current(home)`."""
    count = dashboard._plural(len(state["bullets"]), "approved bullet", "approved bullets")
    if len(state["groups"]) < len(state["bullets"]):
        count += f", for {dashboard._plural(len(state['groups']), 'achievement', 'achievements')}"
    return editkit.page("bullets", "Resume", f"{count}. Your resumes are built only from these.", state,
                        '<button type="button" class="primary" id="add">+ Add bullet</button>',
                        '<input type="search" id="search" maxlength="100" placeholder="Search text, skills and tags" '
                        'aria-label="Search bullets"><select id="role" aria-label="Role"></select>', _CSS, _SCRIPT, counts)
