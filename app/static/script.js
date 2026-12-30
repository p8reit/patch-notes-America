'use strict';
const $ = id => document.getElementById(id);
const escapeText = s => String(s ?? '').replace(/[&<>"']/g, ch =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const fields=['cold_open','transcript','description','image_prompt'];
const titles=['Cold open','Narration','Description','Artwork notes'];
const names=Object.fromEntries(fields.map((k,i)=>[k,titles[i]]));
const root=location.pathname, key='desk.script.'+root;
let data, dirty=false, manual=false, reading=false, posting=false, stale=false, generation=0, timer;
let local=true;
function stash(suffix,value){
  try {
    if(value===null)sessionStorage.removeItem(key+suffix);
    else sessionStorage.setItem(key+suffix,value);
  } catch {local=false;}
}
function stored(suffix){
  try{return sessionStorage.getItem(key+suffix)||'';}catch{local=false;return '';}
}
function notify(text='',bad=false){
  $('notice').textContent=text;
  $('notice').classList.toggle('error',bad);
}
function current(){
  return Object.fromEntries(fields.map(k=>[k,$(k).value]));
}
function minutes(){
  return $('minutes')?Number($('minutes').value):data.minutes;
}
function count(){
  const m=minutes(), rate=data.rates[m];
  if(!data.revision)$('series').textContent=data.host+'  /  Hotfix'+(rate?'  /  '+m+' min':'');
  const words=($('cold_open').value+' '+$('transcript').value).trim().split(/\s+/).filter(Boolean).length;
  $('countWords').textContent=rate?words.toLocaleString()+' / '+(rate*m).toLocaleString()+' words':'Choose 2–60 minutes';
  const seconds=rate?Math.round(words*60/rate):0;
  $('runtime').textContent=words&&rate?'About '+Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'):'Opening included once';
  if($('write'))$('write').disabled=posting||!rate||!data.writer||stale;
}
function measureText(el,text){
  const clone=el.cloneNode();
  clone.removeAttribute('id');
  clone.rows=1;clone.value=text;
  Object.assign(clone.style,{position:'absolute',left:'0',top:'0',width:el.offsetWidth+'px',height:'0',visibility:'hidden'});
  el.after(clone);
  const height=clone.scrollHeight;
  clone.remove();
  return height;
}
function size(){
  if($('editor').hidden)return;
  for(const k of fields.slice(0,2)){
    const el=$(k);
    el.style.height=(measureText(el,el.value)+3)+'px';
  }
}
function locked(){
  return data.approved||data.pending||['queued','running'].includes(data.writing.status)||
    ['pending','running'].includes(data.check.status)||stale;
}
function controls(){
  count();
  const blocked=locked()||posting;
  for(const k of fields)$(k).readOnly=blocked||reading;
  if($('minutes'))$('minutes').disabled=posting||stale;
  $('save').disabled=blocked||!dirty||!data.verifier||!data.writer||!data.rates[minutes()];
  $('discard').hidden=!dirty;
  $('discard').disabled=posting;
  $('save').hidden=data.approved;
  $('saved').textContent=dirty?(local?'Unsaved · kept in this tab':'Unsaved · keep this tab open'):
    data.approved?'Approved revision':data.revision?'Saved in Studio':'New draft';
  if($('confirmScript'))$('confirmScript').disabled=blocked||dirty;
  if($('approveScript'))$('approveScript').disabled=blocked||dirty||!$('confirmScript').checked;
  if($('request'))$('request').disabled=blocked||dirty||!$('instructions').value.trim()||!data.writer;
  if($('retryCheck'))$('retryCheck').disabled=blocked||dirty||!data.verifier;
}
function onEdit(){
  dirty=fields.some(k=>$(k).value!==data.script[k]);
  if($('confirmScript'))$('confirmScript').checked=false;
  stash('.edit',dirty?JSON.stringify({version:data.version,research:data.research,script:current(),minutes:minutes()}):null);
  size();controls();
}
function renderStart(){
  const job=data.writing, queued=job.status==='queued', running=job.status==='running';
  if(data.revision){$('start').innerHTML='';return;}
  const intro=running?'Writing your first draft…':queued?'Draft scheduled':manual?'Write your first draft':'Start with approved research';
  const due=queued?new Date(job.due*1000).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'}):'';
  const warning=['failed','interrupted','stale'].includes(job.status)?
    '<p class="warn">Writing stopped before a draft was saved. Check the local writer and try again, or write your own.</p>':'';
  $('start').innerHTML=`<h3>${intro}</h3>${warning}
    <p>${running?'You can return to Story desk. This page updates automatically.':queued?
      'Scheduled for '+escapeText(due)+'. Write now uses this same job.':escapeText(data.document.angle)}</p>
    ${running?'':`<div class="actions"><label>Target<input id="minutes" type="number" min="2" max="60" step="1" value="${Number(data.minutes)}">minutes</label>
      ${manual?'':`<button class="primary" id="write">Write now</button><button class="quiet" id="manual">${queued?'Cancel schedule & write myself':'Write myself'}</button>`}</div>`}
    ${!data.writer||!data.verifier?'<p class="warn">Writing or verification is offline. Approval is unavailable.</p>':''}`;
}
function research(){
  const d=data.document;
  const refs=new Map((d.source_excerpts||[]).map(s=>[s.id,s.excerpt]));
  const sources=d.sources.map((s,i)=>{
    const link=/^https?:\/\//i.test(s.url)?`<a href="${escapeText(s.url)}" target="_blank" rel="noopener noreferrer">Open article ↗</a>`:'';
    return `<details><summary>${i+1}. ${escapeText(s.title)}</summary>${link}<pre>${escapeText(refs.get(s.id)||'No retained excerpt')}</pre></details>`;
  });
  const claims=d.claims.map(c=>`<details><summary>${escapeText(c.statement)}</summary><p>${escapeText(c.status)}</p>
    ${(c.evidence||[]).map(e=>`<p>Source ${1+d.sources.findIndex(s=>s.id===e.source_id)} · ${escapeText(e.relation)}<br>${escapeText(e.note)}</p>`).join('')}</details>`);
  $('sources').innerHTML=`<h3>Approved angle</h3><p>${escapeText(d.angle)}</p><h3>Sources</h3>${sources.join('')}<h3>Claims</h3>${claims.join('')}`;
}
function changes(){
  $('changes').innerHTML='<h3>Since the previous revision</h3>'+
    (data.changes.map(c=>`<div class="line"><b>${names[c.field]}</b>
      ${c.before?'<del>'+escapeText(c.before)+'</del>':''}${c.after?'<ins>'+escapeText(c.after)+'</ins>':''}</div>`).join('')||
      '<p>Saved text changes will appear here.</p>')+
    (data.feedback.length?'<h3>Revision requests</h3>'+data.feedback.map(f=>`<p>${escapeText(f.status)} · ${escapeText(f.feedback)}</p>`).join(''):'');
}
function mobileReview(open){
  $('sidebar').classList.toggle('expanded',open);
  $('toggleReview').setAttribute('aria-expanded',String(open));
  $('toggleIcon').textContent=open?'−':'+';
}
function matches(quote) {
  const hits=[];
  if(!quote)return hits;
  for(const k of fields){
    const value=$(k).value;
    for(let pos=value.indexOf(quote);pos>=0;pos=value.indexOf(quote,pos+quote.length)){
      hits.push([k,pos]);
    }
  }
  return hits;
}
function duration(seconds){
  return Math.floor(seconds/60)+'m '+String(seconds%60).padStart(2,'0')+'s';
}
function verificationProgress(c){
  const p=c.progress;
  if(c.status==='pending')return '<p>The local verifier has not started this revision yet. It checks for waiting drafts every 30 seconds between jobs.</p>';
  if(!p)return '<p>The local verifier is working. Waiting for the next progress update.</p>';
  let stage='Preparing the review', detail='Checking the saved revision and approved research.';
  let completed='';
  if(p.stage==='expanding'){
    stage='Writing passage '+(p.accepted+1);
    detail=p.accepted+' accepted · '+p.words.toLocaleString()+' words so far · target about '+p.target.toLocaleString();
    if(p.attempt>1)detail+=' · Retrying this passage (attempt '+p.attempt+' of '+p.limit+')';
  }else if(p.stage==='expanded'){
    stage='Preparing evidence checks';
    detail='Grouping narration into review batches.';
  }else if(p.stage==='review'){
    stage=p.edges?'Checking the opening and ending together':'Checking claims against the research';
    detail=p.batches>1?'Batch '+p.batch+' of '+p.batches:'Review pass '+(p.reviewPass||1);
    if(p.splitDepth)detail+=' · Checking smaller groups after a length limit';
    if(p.quoteGroup)detail+=' · Checking passage assignments '+p.quoteGroup+' of '+p.quoteGroups;
    else if(p.group)detail+=' · Rechecking passage references in group '+p.group+' of 2';
    else if(p.retry)detail+=' · Retrying an invalid review response';
  }else if(p.stage==='correcting'){
    stage='Revising the draft';
    detail='Working through '+p.blockers+' blocking '+(p.blockers===1?'finding':'findings')+'.';
  }else if(p.stage==='finalizing'){
    stage='Finishing verification';
    detail='Checking that the saved revision is still current.';
  }
  if(p.stage!=='expanding' && p.accepted)
    completed='<p>Expansion complete · '+p.accepted+' passages added · '+p.words.toLocaleString()+' words in working draft</p>';
  return '<div class="verifyLive"><div role="status"><strong>'+escapeText(stage)+'</strong><p>'+
    escapeText(detail)+'</p>'+completed+'</div><small>'+duration(p.elapsed)+' elapsed · Last update '+
    duration(p.sinceUpdate)+' ago</small></div>';
}
function review(){
  const target=$('checks'), c=data.check;
  $('reviewTitle').textContent=data.approved?'Script approved':!data.revision?'Research & writing brief':
    data.pending?'Revising…':c.status==='reviewed'?'Review & approve':c.status==='attention'?'Review blockers':'Review & verification';
  if(c.status==='attention')mobileReview(true);
  if(!data.revision){
    target.innerHTML='<span class="tag">Research approved</span><h3>Writing brief</h3><p>'+escapeText(data.document.angle)+
      '</p><p>Open Research for sources and claims. Studio checks each saved revision and may save corrections. You decide what to approve.</p>';
    return;
  }
  const findings=c.findings||[];
  const blocking=findings.filter(f=>f.severity==='blocking').length;
  const labels={pending:'Waiting for verification',running:'Checking this revision…',reviewed:'Review complete',
    attention:'Changes needed',failed:'Verification failed',interrupted:'Verification interrupted',
    offline:'Verification offline',stale:'Verification out of date'};
  let html='<h3>'+escapeText(data.approved?'Script approved':data.pending?'Revising your script…':labels[c.status])+'</h3>';
  if(data.approved)html+='<p>Revision '+data.revision+' approved. Release still requires a separate decision.</p>';
  if(c.findings){
    html+=`<p>${blocking} blocking · ${findings.length-blocking} advisory · ${c.passes} ${c.passes===1?'pass':'passes'}</p>
      <p>This checks consistency with the research. Review the evidence and read the full script.</p>`;
    if(c.passes>1)html+='<p>Studio made corrections. Compare the saved text under Changes.</p>';
  }
  if(c.status==='failed'&&c.reason)html+='<p class="warn">'+escapeText(c.reason)+'</p>';
  if(['failed','interrupted'].includes(c.status))html+='<p>The draft is safe. Retry verification on the saved revision.</p><button id="retryCheck">Retry verification</button>';
  if(!data.pending&&['pending','running'].includes(c.status))
    html+='<div id="verificationProgress">'+verificationProgress(c)+'</div>';
  if(['pending','running'].includes(c.status)||data.pending)html+='<p>Editing resumes after Studio finishes. The page updates automatically.</p>';
  if(!data.verifier||!data.writer)html+='<p class="warn">Check the local verification worker. Approval requires completed checks.</p>';
  if(['failed','interrupted','stale'].includes(data.feedback[0]?.status))html+=`<p class="warn">Revision request unsuccessful. ${escapeText(data.feedbackFailure || "")} See Changes, then edit or retry.</p>`;
  findings.forEach((f,i)=>{
    const match=matches(f.quote).length;
    html+=`<div class="finding"><span class="${f.severity==='blocking'?'warn':'muted'}">${f.severity==='blocking'?'Blocking':'Advisory'}</span>
      <p>${escapeText(f.reason)}</p>${match?'<button data-find="'+i+'">↗ '+escapeText(f.quote.slice(0,160))+(match>1?' <small>· Next of '+match+'</small>':'')+'</button>':'<p>'+escapeText(f.quote)+'</p>'}</div>`;
  });
  if(!data.approved&&!locked()){
    html+=`<details><summary>Request a revision</summary><label for="instructions">What should change?</label>
      <textarea id="instructions" rows="4" maxlength="4000" placeholder="Give Wade a stronger opening…">${escapeText(stored('.notes'))}</textarea>
      <button id="request">Request revision</button></details>`;
    if(c.status==='reviewed'&&!blocking&&data.verifier&&data.writer){
      html+=`<div class="line"><label class="check"><input id="confirmScript" type="checkbox">I reviewed the full script and approve revision ${data.revision} for rendering.</label>
        <p>${data.autoRender?'Automatic rendering is enabled. Approval can start audio production.':'Rendering is off. This saves your approval only.'}</p>
        <button id="approveScript" class="primary">Approve script</button></div>`;
    }
  }
  target.innerHTML=html;
}

function tab(name){
  for(const b of document.querySelectorAll('[data-view]')){
    const selected=b.dataset.view===name;
    b.setAttribute('aria-pressed',String(selected));
    $(b.dataset.view).hidden=!selected;
  }
}
function render(){
  let draft;
  try{draft=JSON.parse(stored('.edit')||'null');}catch{local=false;}
  if(draft&&!data.revision&&!data.writing.status)manual=true;
  $('workspace').hidden=false;
  $('title').textContent=data.title;
  document.title=data.title+' · Script';
  $('series').textContent=data.host+'  /  '+data.format.replaceAll('_',' ')+'  /  '+data.minutes+' min';
  $('version').textContent=data.revision?'Revision '+data.revision:'Research approved';
  $('editor').hidden=!data.revision&&!manual;
  $('read').hidden=$('editor').hidden;
  renderStart();
  for(const k of fields)$(k).value=data.script[k];
  dirty=false;
  if(draft&&draft.version===data.version&&draft.research===data.research&&!data.approved){
    if($('minutes'))$('minutes').value=draft.minutes;
    for(const k of fields)$(k).value=draft.script[k];
    dirty=true;
    $('editor').hidden=false;
    $('read').hidden=false;
  }else if(draft){
    notify('Studio has a newer version. Your unsaved text is available under Changes.',true);
  }
  review();research();changes();
  if(draft&&draft.version!==data.version){
    $('changes').insertAdjacentHTML('afterbegin','<details><summary>Recover unsaved text</summary><pre>'+
      escapeText(fields.map(k=>draft.script[k]).join('\n\n'))+'</pre></details>');
  }
  controls();size();
}
function schedule(){
  clearTimeout(timer);
  if(!data||stale||posting||data.approved)return;
  if(data.pending||['pending','running'].includes(data.check.status)||
    ['queued','running'].includes(data.writing.status)||(!data.revision&&data.autoWrite&&!data.writing.status)){
    timer=setTimeout(()=>load(false),4000);
  }
}
function signature(s){
  return JSON.stringify([s.version,s.approved,s.pending,s.writing,s.check.status,s.feedback,s.autoRender,s.verifier]);
}
async function load(full=true){
  const n=++generation;
  clearTimeout(timer);
  try{
    const response=await fetch(root+'/state?full='+full,{headers:{'X-Studio':'stories'}});
    if(n!==generation)return;
    if(!response.ok)throw Error((await response.json()).detail);
    const next=await response.json();
    if(n!==generation)return;
    if(!full){
      if(signature(data)!==signature(next))return load(true);
      if(next.check.status==='running' && $('verificationProgress')){
        data.check=next.check;
        $('verificationProgress').innerHTML=verificationProgress(next.check);
      }
      schedule();return;
    }
    if(data&&dirty&&next.version!==data.version){
      stale=true;controls();
      notify('A newer revision is available. Your edits are kept in this tab. Reload to compare them under Changes.',true);
      return;
    }
    data=next;stale=false;notify();render();schedule();
  }catch(e){
    notify(e.message||'Unable to load this story. Return to Story desk and try again.',true);
    schedule();
  }
}
async function send(action,extra={}){
  if(posting||stale)return;
  posting=true;generation++;clearTimeout(timer);controls();
  notify('Saving…');
  const version=data.version;
  try{
    const res=await fetch(root+'/action',{method:'POST',headers:{'Content-Type':'application/json','X-Story-Token':data.token},
      body:JSON.stringify({action,version,revision:data.revision,digest:data.digest,research:data.research,...extra})});
    if(!res.ok)throw Error((await res.json()).detail);
    if(action==='save'){dirty=false;manual=false;stash('.edit',null);}
    if(action==='feedback')stash('.notes',null);
    if(action==='cancel')manual=true;
    await load();
  }catch(e){
    notify(e.message+' Check the latest status before retrying.',true);
    $('notice').scrollIntoView({block:'nearest'});
  }finally{posting=false;controls();schedule();}
}
function find(index){
  const q=data.check.findings[index].quote;
  const hits=matches(q);
  if(!hits.length){notify('That passage has been edited. Save to verify the new text.',true);return;}
  const button=document.querySelector('[data-find="'+index+'"]');
  const next=Number(button.dataset.next||0)%hits.length;
  const [k,pos]=hits[next];
  button.dataset.next=String(next+1);
  if(button.querySelector('small'))button.querySelector('small').textContent=' · '+(next+1)+' of '+hits.length;
  if(fields.indexOf(k)>1)$('notes').open=true;
  const el=$(k);
  el.focus({preventScroll:true});
  el.setSelectionRange(pos,pos+q.length);
  const offset=measureText(el,el.value.slice(0,pos));
  el.scrollTop=Math.max(0,offset-60);
  window.scrollBy(0,el.getBoundingClientRect().top+offset-el.scrollTop-innerHeight*.4);
}
document.addEventListener('input',e=>{
  if(fields.includes(e.target.id))onEdit();
  if(e.target.id==='minutes'){if(manual)onEdit();else count();}
  if(e.target.id==='instructions'){stash('.notes',e.target.value);controls();}
  if(e.target.id==='confirmScript')controls();
});
document.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b||posting)return;
  if(b.id==='refresh')return load();
  if(!data)return;
  if(b.id==='toggleReview')return mobileReview(!$('sidebar').classList.contains('expanded'));
  if(b.dataset.view)return tab(b.dataset.view);
  if(b.dataset.find!==undefined)return find(+b.dataset.find);
  switch(b.id){
    case 'read':
      reading=!reading;
      $('paper').classList.toggle('reading',reading);
      b.setAttribute('aria-pressed',String(reading));
      b.textContent=reading?'Exit reading':'Read through';
      controls();size();break;
    case 'write':return send('write',{minutes:minutes()});
    case 'manual':
      if(data.writing.status==='queued')return send('cancel',{job:data.writing.id});
      manual=true;data.minutes=minutes()||data.minutes;render();$('cold_open').focus();break;
    case 'discard':
      if(window.confirm('Discard unsaved edits and return to the Studio copy?')){
        stash('.edit',null);dirty=false;load();
      }break;
    case 'save':
      if(reading)return;
      for(const k of fields)if(!$(k).value.trim()){
        if(fields.indexOf(k)>1)$('notes').open=true;
        $(k).focus();$('saved').textContent='Enter '+names[k].toLowerCase()+' first.';return;
      }
      return send('save',{minutes:minutes(),script:current()});
    case 'request':return send('feedback',{feedback:$('instructions').value.trim()});
    case 'retryCheck':return send('retry');
    case 'approveScript':
      if(!dirty&&$('confirmScript').checked)return send('approve',{confirmed:true,autoRender:data.autoRender});
  }
});
window.addEventListener('resize',size);
window.addEventListener('pageshow',e=>{if(e.persisted)load();});
window.addEventListener('beforeunload',event=>{
  if(dirty&&!local){event.preventDefault();event.returnValue='';}
});
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){
    e.preventDefault();if(dirty&&!$('save').disabled)$('save').click();
  }
});
load();
