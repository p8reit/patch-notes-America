'use strict';
const $ = id => document.getElementById(id);
const layout = document.querySelector('.layout');
const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function site(url) {
  try {
    const u = new URL(url);
    if (['https:', 'http:'].includes(u.protocol) && !u.username && !u.password) return u.hostname.replace(/^www\./,'');
  } catch {}
  return '';
}
function link(url, title) {
  return site(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(title || site(url))} ↗</a>` : 'Link unavailable';
}
const date = s => s ? new Date(s.split(' ')[0]).toLocaleDateString(undefined, {month:'short',day:'numeric'}) : '';
const storage = {
  get(key) {try {return sessionStorage.getItem('desk.'+key) || '';} catch {return '';}},
  set(key,value) {try {sessionStorage.setItem('desk.'+key,value);} catch {}}
};
const labels = {collecting:'Collecting evidence',running:'Researching',review:'Ready for review',
  revising:'Revising',approved:'Approved',failed:'Research failed',interrupted:'Interrupted','source failed':'Check sources'};
const waiting = r => ['collecting','running','revising'].includes(r.status);
let state, items=[], pairs=new Map(), timer, serial=0, busy=false, cap=30;
let mode = storage.get('mode') || 'inbox', id=storage.get('id'), other=storage.get('other');
let picking=false, visible=[], stamp='', shown=!!id && mode==='work' && !storage.get('collapsed');
$('query').value=storage.get('q');
$('pairs').checked=storage.get('pairs')==='yes';
function message(text='', error=false) {
  $('notice').className=error?'error':'';
  $('notice').textContent=text;
}
function remember(){
  storage.set('mode',mode);storage.set('id',id);storage.set('other',other);
}
function filters() {
  const cat=$('category').value, q=$('query').value.toLowerCase().trim();
  storage.set('q',$('query').value);storage.set('cat',cat);storage.set('pairs',$('pairs').checked?'yes':'');
  const filtered=items.filter(i=>(!cat||i.category===cat) && (!$('pairs').checked||pairs.has(i.id)) &&
    [i.title,i.source,i.summary,site(i.url)].join(' ').toLowerCase().includes(q));
  if(!$('pairs').checked)return filtered;
  const seen=new Set();
  const preferred=filtered.find(i=>i.id===id);
  if(preferred)seen.add(pairs.get(preferred.id));
  return filtered.filter(i=>{
    if(seen.has(i.id))return false;
    seen.add(pairs.get(i.id));return true;
  });
}
const article = key=>items.find(i=>i.id===key);
const meta = i=>[i.source||site(i.url),date(i.published_at)].filter(Boolean).join(' · ');
function renderList() {
  $('filters').hidden=mode!=='inbox';
  for(const tab of ['inbox','work']) $(tab).setAttribute('aria-pressed',String(tab===mode));
  visible=mode==='inbox'?filters():state.research;
  if (!visible.some(x=>x.id===id)) {
    id=visible[0]?.id||''; other='';picking=false;shown=false;
  }
  if (mode==='inbox' && (!article(other)||!id||site(article(other).url)===site(article(id)?.url))) other=pairs.get(id)||'';
  remember();
  cap=Math.max(cap,visible.findIndex(x=>x.id===id)+1);
  const unit=mode==='work'?['story','stories']:$('pairs').checked?['pair','pairs']:['article','articles'];
  $('count').textContent=visible.length+' '+unit[visible.length===1?0:1];
  $('list').innerHTML=visible.slice(0,cap).map(i=>`<button class="story" data-key="${esc(i.id)}" aria-current="${id===i.id}">
    <span class="meta">${mode==='inbox'?esc(meta(i))+(pairs.has(i.id)?' · <span class="kicker">Pair</span>':''):esc(labels[i.status])}</span>${esc(i.title)}</button>`).join('')+
    (visible.length>cap?'<button id="more" class="story">Show more ↓</button>':'')+
    (!visible.length?`<div class="empty">${mode==='work'?'Select a story in Discover to begin research.':items.length?'No stories match. <button id="clear">Clear filters</button>':'Find new stories to fill your inbox.'}</div>`:'');
}
function card(i){
  return `<div class="box"><div class="spread">${link(i.url,i.source||site(i.url))}<time>${esc(date(i.published_at))}</time></div>
    <strong>${esc(i.title)}</strong><p>${esc(i.summary)}</p></div>`;
}
function choices(){
  const q=$('match').value.trim().toLowerCase();
  const lead=article(id);
  const matches=items.filter(x=>site(x.url)!==site(lead.url)&&[x.title,x.summary,x.source,site(x.url)].join(' ').toLowerCase().includes(q))
    .sort((a,b)=>Number(b.id===pairs.get(id))-Number(a.id===pairs.get(id))||Number(b.category===lead.category)-Number(a.category===lead.category));
  $('options').innerHTML=matches.slice(0,12).map(x=>`<button class="story" data-pick="${esc(x.id)}"><span class="meta">${esc(meta(x))}</span>${esc(x.title)}</button>`).join('')||
    '<p>No other outlet matches. Try fewer words or find new stories.</p>';
}
function discovery(i) {
  const partner=article(other);
  return `<div class="spread"><div class="eyeline"><span class="kicker">${esc(i.category)}</span><time>${esc(date(i.published_at))}</time></div>${visible.length>1?'<button id="next" class="quiet">Next story →</button>':''}</div>
    <h2>${esc(i.title)}</h2>${link(i.url,i.source||site(i.url))}<p class="lede">${esc(i.summary)}</p>
    <div class="line spread"><b>${partner?'Second source':'Choose a second source'}</b>
      ${partner?`<button id="change">${picking?'Keep current':'Change source'}</button>`:''}</div>
    ${picking||!partner?`<p class="muted">Search another outlet for coverage of the same event.</p>
      <label class="search"><input type="search" id="match" aria-label="Search second source" placeholder="Try a name, place or topic"></label><div id="options"></div>`:
      card(partner)+`<p class="muted">Check the reporting behind each link. Both sites may rely on the same source.</p>
      ${state.workers?`<div class="actions"><label class="check"><input type="checkbox" id="same"> Both articles cover the same story</label>
      <button id="select" class="primary" disabled>Start research →</button></div>
`:'<p class="warn">Research unavailable. Check the local model and evidence and research workers.</p>'}`}`;
}
function evidence(a){
  return `<details><summary>${esc(a.title)}</summary>${link(a.url)}
  ${a.excerpt?`<pre>${esc(a.excerpt)}</pre>`:''}
  ${['interrupted','failed'].includes(a.status)?`<p class="warn">Article unavailable.</p><button data-retry="${esc(a.id)}">Retry article</button>`:''}</details>`;
}
function research(r) {
  const d=r.document, articles=r.articles||[];
  const header=`<span class="tag">${esc(labels[r.status])}</span>${waiting(r)?' <span class="spin" aria-hidden="true"></span>':''} ${d?' · Revision '+r.revision:''}
    <h2>${esc(r.title)}</h2>
    ${r.status==='approved'?`<div class="scriptGo"><strong>Research approved</strong><a class="primary" href="/stories/script/${encodeURIComponent(r.id)}">Open script →</a></div>`:''}`;
  if(!d) return header+`<p>${waiting(r)?'You can keep browsing. Progress updates here automatically.':
    r.status==='source failed'?'Open the failed source below to retry collection.':'The draft could not be completed. Your source selection is saved.'}</p>
    ${articles.map(a=>`<div class="meta line">${esc(a.status)}</div>${evidence(a)}`).join('')}
    ${['failed','interrupted'].includes(r.status)?'<button class="primary" id="retry">Retry research</button>':''}`;
  const refs=new Map((d.source_excerpts||[]).map(a=>[a.id,a]));
  const sources=new Map(d.sources.map(s=>[s.id,{...s,excerpt:refs.get(s.id)?.excerpt}]));
  return header+`<h3>Story angle</h3><p class="lede">${esc(d.angle)}</p>
    ${d.claims.some(c=>c.status!=='supported')?'<p class="warn">Some claims need attention. Review the labels and evidence below.</p>':''}
    <h3>Sources · ${sources.size}</h3>${[...sources.values()].map(evidence).join('')}
    <h3>Claims · ${d.claims.length}</h3>
    ${d.claims.map((c,n)=>`<div class="claim"><div class="kicker ${c.status==='supported'?'':'warn'}">${n+1} · ${esc(c.status)}</div>
    <strong>${esc(c.statement)}</strong>${(c.evidence||[]).map(e=>`<p>${link(sources.get(e.source_id)?.url)} · ${esc(e.relation)}<br>${esc(e.note)}</p>`).join('')}</div>`).join('')}
    ${r.feedback.length?'<h3>Revision requests</h3>'+r.feedback.map(f=>`<p><span class="tag">${esc(f.status)}</span> ${esc(f.feedback)}</p>`).join(''):''}
    ${r.status==='approved'?'<p class="line">Script approval and release are separate decisions.</p>':
      r.status==='revising'?'<p class="line">Waiting for updated research. This page will refresh automatically.</p>':
      `<details><summary>Request changes</summary>
      <label for="feedback">What should be revised?</label><textarea id="feedback" maxlength="4000">${esc(storage.get('draft.'+id))}</textarea>
      <button id="revise">Send revision request</button></details>
      <div class="actions line"><label class="check"><input type="checkbox" id="confirm"> I reviewed the evidence and approve research revision ${r.revision}.</label>
      <button id="approve" class="primary" disabled>Approve research</button></div>
      <p class="muted">${state.autoWrite?'Approved research enters the writing schedule.':'You can start writing after approval.'} Recording requires separate script approval.</p>`}`;
}
function detail() {
  const i=visible.find(x=>x.id===id);
  $('detail').dataset.revision=id+':'+i?.digest;
  layout.classList.toggle('open',shown&&!!i);
  $('detail').innerHTML='<button class="back" id="back">← Back to stories</button>'+
    (!i?'<p>Choose a story from the list to see its details.</p>':mode==='inbox'?discovery(i):research(i));
  if($('match')) choices();
}
function redraw(){
  renderList();detail();
}
function schedule(){
  clearTimeout(timer);
  if(state && (state.research.some(waiting)||['running','queued'].includes(state.scan.status)))
    timer=setTimeout(()=>load(false),5000);
}
async function load(catalog=true,focus=false){
  const turn=++serial,selected=mode==='work'?id:'';
  clearTimeout(timer);
  try{
    const res=await fetch('/stories/state?catalog='+catalog+'&selected='+encodeURIComponent(selected),{headers:{'X-Studio':'stories'}});
    if(!res.ok)throw Error('Cannot load Story desk. Check Studio and refresh.');
    const data=await res.json();
    if(turn!==serial)return;
    if(!catalog&&state?.scan.status!==data.scan.status)return load(true,focus);
    const previous=state?.scan.status;
    const next=JSON.stringify([data.research,data.workers]);
    const changed=stamp!==next;
    stamp=next;state=data;
    if(catalog){
      items=data.items;
      pairs=new Map(data.pairs.flatMap(([a,b])=>[[a,b],[b,a]]));
      items.sort((a,b)=>Number(pairs.has(b.id))-Number(pairs.has(a.id)));
      const cats=[...new Set(items.map(x=>x.category))].sort();
      $('category').innerHTML='<option value="">All topics</option>'+cats.map(c=>`<option>${esc(c)}</option>`).join('');
      $('category').value=cats.includes(storage.get('cat'))?storage.get('cat'):'';
    }
    const scan=data.scan, active=['running','queued'].includes(scan.status);
    $('discover').disabled=active||!data.feeds;
    $('discover').textContent=active?'Finding stories…':'Find new stories';
    $('health').textContent=data.feeds+' feeds'+(scan.day?' · Last scan '+date(scan.day)+' · '+scan.count+' articles':'')+
      (data.auto?' · Automatic selection on':'');
    if(['running','queued'].includes(previous)&&!active) message(scan.status==='completed'?'Scan complete. '+scan.count+' articles returned.':'');
    if(changed && mode==='work' && !focus && !catalog && !data.research.find(r=>r.id===selected && waiting(r)))message('Research status updated.');
    const issuesOpen=$('scanNote').querySelector('details')?.open;
    $('scanNote').textContent=!data.feeds?'No feeds configured. Existing research remains available.':
      scan.status==='partial'?'Some feeds were unavailable. You can review the articles that arrived.':
      ['failed','interrupted'].includes(scan.status)?'Discovery stopped. Your inbox is preserved. Try finding stories again.':'';
    if(!active&&scan.issues?.length){
      const note=$('scanNote');
      const open=issuesOpen;
      note.innerHTML='<details'+(open?' open':'')+'><summary>'+scan.issues.length+' of '+data.feeds+' feeds returned no articles</summary><p>'+esc(scan.issues.join(' · '))+'</p></details>';
    }
    $('number').textContent=data.research.length;
    if(mode==='work' && data.research.length && !data.research.some(x=>x.id===selected)){
      id=data.research[0].id;remember();return load(false,focus);
    }
    if(catalog||focus||!visible.length||changed&&mode==='work'){
      const preserve=mode==='work' && !focus && $('feedback') &&
        $('detail').dataset.revision===selected+':'+data.research.find(r=>r.id===selected)?.digest &&
        data.research.find(r=>r.id===selected)?.status==='review';
      if(preserve)renderList();else redraw();
    }
    if(focus&&shown)$('detail').focus();
    if(catalog && selected && mode==='work')$('list').querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
    if(!catalog && changed && !focus && mode==='work' && $('detail').querySelector('.claim'))$('notice').textContent='Research updated.';
    if($('notice').classList.contains('error')&&catalog)message();
    schedule();
  }catch(err){
    if(turn!==serial)return;
    message('Unable to load stories. Check your connection and refresh.',true);
    if(!state)$('list').textContent='Story list unavailable.';
    schedule();
  }
}
async function send(action,fields={},button){
  if(busy||!state)return;
  clearTimeout(timer);serial++;busy=true;
  if(button)button.disabled=true;
  message('Saving…');
  try{
    const res=await fetch('/stories/action',{method:'POST',headers:{'Content-Type':'application/json','X-Story-Token':state.token},
      body:JSON.stringify({action,anchor:id,...fields})});
    if(!res.ok){const err=await res.json();throw Error(typeof err.detail==='string'?err.detail:'Refresh and try again.');}
    if(action==='select'){storage.set('last.inbox','');mode='work';storage.set('collapsed','');other='';shown=true;remember();}
    if(action==='feedback')storage.set('draft.'+id,'');
    message(({select:'Sources selected. Research queued.',discovery_now:'Discovery requested.',feedback:'Revision requested.',approve:'Research approved.'})[action]||'Retry requested.');
    await load(true,true);
  }catch(e){message(e.message+' Check the current status before retrying.',true);if(button)button.disabled=false;schedule();}
  finally{busy=false;}
}

function resetList(){
  if(!state||busy)return;
  cap=30;shown=false;picking=false;$('list').scrollTop=0;redraw();
}
$('query').oninput=resetList;
$('category').onchange=$('pairs').onchange=resetList;
document.addEventListener('input',e=>{
  if(e.target.id==='match')choices();
  if(e.target.id==='feedback')storage.set('draft.'+id,e.target.value);
  if(e.target.id==='same')$('select').disabled=!e.target.checked;
  if(e.target.id==='confirm')$('approve').disabled=!e.target.checked;
});
document.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b||busy)return;
  const key=b.id;
  if(key==='sync'){message('Refreshing…');load(true).then(()=>{if($('notice').textContent==='Refreshing…')message('Updated.');});return;}
  if(!state)return;
  if(key==='next'){
    const n=visible.findIndex(i=>i.id===id);
    let index=(n+1)%visible.length;
    if(visible.length>2&&visible[index].id===pairs.get(id))index=(index+1)%visible.length;
    id=visible[index].id;other='';picking=false;redraw();
    $('list').querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
    $('detail').focus();$('detail').scrollIntoView({block:'nearest'});return;
  }
  if(key==='closeDrafts')return $('drafts').close();
  if(key==='scripts'){
    const drafts=state.research.filter(r=>r.status==='approved');
    $('draftList').innerHTML=drafts.map(r=>`<a href="/stories/script/${encodeURIComponent(r.id)}"><small>${esc(r.scriptStatus)} →</small>${esc(r.title)}</a>`).join('')||
      '<p>Approve research to start a script. Your approved stories and drafts will appear here.</p><button id="goResearch">Review research</button>';
    $('drafts').showModal();return;
  }
  if(key==='goResearch'){$('drafts').close();$('work').click();return;}
  if(key==='discover')return send('discovery_now',{},b);
  if(key==='inbox'||key==='work'){
    if(mode===key)return;
    storage.set('last.'+mode,id);
    mode=key;id=storage.get('last.'+mode);other='';shown=false;picking=false;cap=30;remember();
    $('list').scrollTop=0;message();
    if(mode==='work'){ $('detail').textContent='Loading research…';return load(false,true);}
    serial++;redraw();schedule();return;
  }
  if(key==='more'){cap+=30;renderList();$('list').children[cap-30]?.focus();return;}
  if(key==='clear'){$('category').value=$('query').value='';$('pairs').checked=false;resetList();return;}
  if(key==='back'){shown=false;storage.set('collapsed','1');layout.classList.remove('open');$('list').querySelector('[aria-current=true]')?.focus();return;}
  if(b.dataset.key){
    id=b.dataset.key;shown=true;storage.set('collapsed','');other='';picking=false;remember();message();
    if(mode==='work'){ $('detail').textContent='Loading research…';return load(false,true);}
    serial++;redraw();schedule();$('detail').focus();return;
  }
  if(key==='change'){picking=!picking;detail();$('match')?.focus();return;}
  if(b.dataset.pick){other=b.dataset.pick;picking=false;remember();detail();$('same').focus();return;}
  if(key==='select')return send('select',{partner:other,versions:{[id]:article(id).version,[other]:article(other).version},confirmed:$('same').checked},b);
  if(b.dataset.retry)return send('retry_evidence',{id:b.dataset.retry},b);
  if(key==='retry')return send('retry_research',{},b);
  if(key==='approve'||key==='revise'){
    const active=state.research.find(r=>r.id===id);
    if(!active?.digest||$('detail').dataset.revision!==id+':'+active.digest)return;
    const {version,digest,revision}=active;
    if(key==='approve')return send('approve',{version,digest,revision,confirmed:$('confirm').checked},b);
    const feedback=$('feedback').value.trim();
    if(!feedback){$('feedback').focus();return;}
    return send('feedback',{version,digest,revision,feedback},b);
  }
});
load();

document.addEventListener('keydown', event=>{
  if(event.altKey||event.ctrlKey||event.metaKey||busy||!state)return;
  const target=event.target;
  if(target.matches('input,textarea,select'))return;
  if(event.key==='/'&&mode==='inbox'&&$('query').offsetWidth){
    event.preventDefault();$('query').focus();return;
  }
  if(event.key==='Escape'&&$('back')?.offsetWidth){$('back').click();return;}
  if(!target.matches('[data-key]')||!['ArrowDown','ArrowUp'].includes(event.key))return;
  event.preventDefault();
  const index=visible.findIndex(x=>x.id===target.dataset.key)+(event.key==='ArrowUp'?-1:1);
  if(index<0||index>=visible.length)return;
  if(index>=cap){cap+=30;renderList();}
  $('list').children[index]?.focus();
});
