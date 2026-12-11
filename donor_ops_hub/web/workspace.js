'use strict';

// The everyday workspace uses operational records only. Research loads on demand.
const workState={search:'',owner:'',status:'',giving:'',sort:'rank',page:0,back:'home'};
const workStatuses={ready:'Not started',contacted:'Contacted','meeting scheduled':'Meeting booked',
  'follow-up needed':'Follow-up needed',donated:'Gift reported',declined:'Declined',paused:'Paused',excluded:'Excluded'};
const followupStatuses=['follow-up needed','meeting scheduled'];
const contactOutcomes=['contacted','meeting scheduled','follow-up needed'];

function workIcon(name){
  const paths={home:'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z',
    people:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 4a4 4 0 0 1 0 8M22 21v-2a4 4 0 0 0-3-3.87M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
    clock:'M12 8v4l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
    arrow:'M5 12h14m-6-6 6 6-6 6',refresh:'M20 7v5h-5M4 17v-5h5M6 7a7 7 0 0 1 12-2l2 2M18 17a7 7 0 0 1-12 2l-2-2',
    check:'m5 12 4 4L19 6',lock:'M5 10h14v11H5ZM8 10V6a4 4 0 0 1 8 0v4',note:'M4 3h16v18H4ZM8 8h8M8 12h8M8 16h5'};
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${name==='people'?'<path d="'+paths.people+'"/>':'<path d="'+(paths[name]||paths.note)+'"/>'}</svg>`;
}
function staffMoney(value){return value===null||value===undefined?'—':money(value);}
function givingYear(){return state.workspace?.giving_as_of?.slice(0,4)||'recorded year';}
function workStatus(row){return row.opt_out||row.dnc?'Do not contact':workStatuses[row.status]||'Not started';}
function workNeedsDetails(row){return !row.opt_out&&!row.dnc&&!['excluded','declined','paused'].includes(row.status)&&(!row.consent||row.channel==='none');}
function recentWork(row){
  if(!row.last_activity)return false;
  const t=new Date(row.last_activity.length===10?row.last_activity+'T12:00:00':row.last_activity).getTime();
  return t<=Date.now()&&t>=Date.now()-7*86400000;
}
function workNextStep(row){
  if(row.opt_out||row.dnc)return 'Do not contact';
  if(['excluded','declined','paused'].includes(row.status))return 'Keep paused';
  if(manager()&&!row.assigned)return 'Assign an owner';
  if(!row.consent)return 'Confirm contact permission';
  if(row.channel==='none')return 'Add a contact preference';
  if(row.pause_until&&row.pause_until>=new Date().toLocaleDateString('en-CA'))return 'Paused through '+date(row.pause_until);
  if(row.status==='meeting scheduled')return 'Prepare for the meeting';
  if(row.status==='donated')return 'Review the reported gift';
  if(!row.can_contact)return 'Review household';
  return row.status==='follow-up needed'?'Follow up':'Review before reaching out';
}
function workTags(row){return `${row.former?'<span class="work-tag">Past major giver</span>':''}${row.recurring?'<span class="work-tag">Recurring history</span>':''}`;}
function goWork(view){state.view=view;state.householdId=null;render();}
function openWorkHousehold(id){workState.back=state.view==='household'?workState.back:state.view;state.householdId=id;state.view='household';render();}
function openWorkList(filter={}){Object.assign(workState,{search:'',owner:'',status:'',giving:'',sort:'rank',page:0},filter);goWork('prospects');}
function filteredWorkRows(followups=false){
  return state.rows.filter(r=>(!followups||followupStatuses.includes(r.status))&&
    (!workState.search||(r.name+' '+r.id).toLowerCase().includes(workState.search.toLowerCase()))&&
    (!workState.owner||(workState.owner==='unassigned'?!r.assigned:r.assigned===workState.owner))&&
    (!workState.giving||(+r.current_hard>=+workState.giving))&&
    (!workState.status||(workState.status==='needs-details'?workNeedsDetails(r):workState.status==='closed'?['paused','declined','excluded'].includes(r.status):workState.status==='ready-to-contact'?r.can_contact:
      workState.status==='do-not-contact'?r.opt_out||r.dnc:r.status===workState.status))
  ).sort((a,b)=>workState.sort==='giving'?(+b.current_hard||0)-(+a.current_hard||0)||a.rank-b.rank:
    workState.sort==='activity'?String(b.last_activity||'').localeCompare(a.last_activity||'')||a.rank-b.rank:a.rank-b.rank);
}
function workMetrics(items){return `<div class="work-metrics">${items.map(([label,value,note,key])=>`<button class="work-metric" data-work-metric="${key}"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></button>`).join('')}</div>`;}
function workTable(rows,{compact=false}={}){
  const owner=manager()&&!compact;
  return `<div class="tablewrap work-table"><table><thead><tr><th>Household</th><th>Direct giving <span>FY${givingYear()}</span></th>${owner?'<th>Assigned to</th>':''}<th>Status & next step</th><th><span class="sr-only">Open household</span></th></tr></thead><tbody>${rows.map(r=>`<tr><td><div class="work-person"><span class="priority-mark">#${r.rank}</span><div><button class="household-link" data-work-open="${esc(r.id)}">${esc(r.name)}</button><div class="work-tags">${workTags(r)}</div><span class="work-meta">${r.last_activity?'Last activity '+date(r.last_activity):'No activity recorded'}</span></div></div></td><td class="work-amount">${staffMoney(r.current_hard)}</td>${owner?`<td>${r.fundraiser?`<span class="owner-name">${esc(r.fundraiser)}</span>`:'<span class="unassigned-label">Unassigned</span>'}</td>`:''}<td><span class="work-status ${r.opt_out||r.dnc?'blocked':r.status==='meeting scheduled'?'meeting':''}">${esc(workStatus(r))}</span><span class="work-meta next-step">${esc(workNextStep(r))}</span></td><td><button class="open-record" data-work-open="${esc(r.id)}" aria-label="Open ${esc(r.name)}">${workIcon('arrow')}</button></td></tr>`).join('')||`<tr><td colspan="${owner?5:4}" class="work-empty"><strong>No households here yet</strong><p>${state.view==='followups'?'Households marked for follow-up or a meeting will appear here.':'Try a different search or clear your filters.'}</p></td></tr>`}</tbody></table></div>`;
}
function bindWorkRows(){document.querySelectorAll('[data-work-open]').forEach(b=>b.onclick=()=>openWorkHousehold(b.dataset.workOpen));}
function workHome(){
  const rows=state.rows,followups=rows.filter(r=>followupStatuses.includes(r.status)),ready=rows.filter(r=>r.can_contact);
  const attention=manager()?rows.filter(r=>!r.assigned):rows.filter(workNeedsDetails);
  const next=[...rows].filter(r=>!['paused','excluded','declined'].includes(r.status)&&!r.dnc&&!r.opt_out).sort((a,b)=>a.rank-b.rank).slice(0,5);
  const latest=rows.filter(r=>r.last_activity).sort((a,b)=>String(b.last_activity).localeCompare(a.last_activity)).slice(0,4);
  const buckets=[['Not started','ready'],['Follow-up needed','follow-up needed'],['Meeting booked','meeting scheduled'],['Contacted','contacted'],['Gift reported','donated'],['Paused / closed','closed']];
  $('#content').innerHTML=`<div class="work-pagehead"><div><div class="eyebrow">${manager()?'TEAM WORKSPACE':'YOUR WORKSPACE'}</div><h1>What’s next today</h1><p>Review your priorities and keep every household conversation organized.</p></div><button class="primary work-primary" id="work-view-all">View households ${workIcon('arrow')}</button></div>
    ${workMetrics([[manager()?'Households in review':'My households',rows.length,manager()?'One shared list · 1,000 households':'Assigned to you','all'],['Follow-ups',followups.length,'Follow-up needed or meeting booked','followups'],['Ready for outreach',ready.length,'Contact checks passed','ready'],[manager()?'Unassigned':'Needs contact details',attention.length,manager()?'Give each household an owner':'Permission or preference missing','attention']])}
    <section class="panel work-priority-panel"><div class="work-panelhead"><div><div class="eyebrow">START HERE</div><h2>Next households to review</h2><p>Highest priority first. Open a record before deciding your next step.</p></div><button class="work-text-link" id="work-review-list">See full list ${workIcon('arrow')}</button></div>${workTable(next,{compact:true})}</section>
    <div class="work-two-column"><section class="panel"><div class="work-panelhead"><div><h2>${manager()?'Team workload':'My workload'}</h2><p>Recorded work status. Contact permission is checked separately.</p></div></div><div class="work-status-bars">${buckets.map(([label,key])=>{const count=rows.filter(r=>key==='closed'?['paused','declined','excluded'].includes(r.status):r.status===key).length;return `<button data-work-status="${key}"><span>${label}</span><span class="work-bar"><i style="width:${rows.length?count/rows.length*100:0}%"></i></span><strong>${count}</strong></button>`;}).join('')}</div></section><section class="panel"><div class="work-panelhead"><div><h2>Recent activity</h2><p>${rows.filter(recentWork).length} households with activity in the last 7 days.</p></div></div>${latest.length?`<div class="recent-work">${latest.map(r=>`<button data-work-open="${esc(r.id)}"><span class="activity-dot"></span><span><strong>${esc(r.name)}</strong><small>${esc(workStatus(r))} · ${date(r.last_activity)}</small></span>${workIcon('arrow')}</button>`).join('')}</div>`:'<div class="work-empty recent-empty">'+workIcon('note')+'<strong>No activity recorded yet</strong><p>Open a household to add a note or record an outcome.</p></div>'}</section></div>`;
  $('#work-view-all').onclick=()=>openWorkList();$('#work-review-list').onclick=()=>openWorkList();
  document.querySelectorAll('[data-work-status]').forEach(b=>b.onclick=()=>openWorkList({status:b.dataset.workStatus}));
  document.querySelectorAll('[data-work-metric]').forEach(b=>b.onclick=()=>{
    const key=b.dataset.workMetric;
    if(key==='followups'){Object.assign(workState,{search:'',owner:'',status:'',giving:'',page:0});goWork('followups');}
    else openWorkList(key==='ready'?{status:'ready-to-contact'}:key==='attention'?(manager()?{owner:'unassigned'}:{status:'needs-details'}):{});
  });bindWorkRows();
}
function workProspects(followups=false){
  $('#content').innerHTML=heading(followups?'KEEP CONVERSATIONS MOVING':'HOUSEHOLD OUTREACH',followups?'Follow-ups & meetings':'Households',followups?'Review households with a follow-up needed or a meeting booked.':'Work through the shared priority list, one household at a time.')+
    `<div class="work-filterbar"><div class="work-search">${workIcon('people')}<input id="work-search" aria-label="Search households" placeholder="Search households" value="${esc(workState.search)}"></div>${manager()?`<select id="work-owner" aria-label="Assigned fundraiser"><option value="">All owners</option><option value="unassigned" ${workState.owner==='unassigned'?'selected':''}>Unassigned</option>${state.staff.filter(s=>s.role!=='analyst').map(s=>`<option value="${esc(s.id)}" ${workState.owner===s.id?'selected':''}>${esc(s.name)}</option>`).join('')}</select>`:''}<select id="work-status" aria-label="Household status"><option value="">All statuses</option>${Object.entries(workStatuses).filter(([key])=>!followups||followupStatuses.includes(key)).map(([key,label])=>`<option value="${key}" ${workState.status===key?'selected':''}>${label}</option>`).join('')}${!followups?`<option value="closed" ${workState.status==='closed'?'selected':''}>Paused / closed</option><option value="needs-details" ${workState.status==='needs-details'?'selected':''}>Contact details needed</option><option value="ready-to-contact" ${workState.status==='ready-to-contact'?'selected':''}>Ready for outreach</option><option value="do-not-contact" ${workState.status==='do-not-contact'?'selected':''}>Do not contact</option>`:''}</select><select id="work-giving" aria-label="Annual direct giving"><option value="">Any giving amount</option>${[50,150,300,500].map(n=>`<option value="${n}" ${+workState.giving===n?'selected':''}>$${n}+ direct giving</option>`).join('')}</select><button id="work-clear" class="work-text-link">Clear filters</button></div><div class="work-listhead"><span id="work-list-count"></span><select id="work-sort" aria-label="Sort households">${[['rank','Priority order'],['giving','Direct giving: highest'],['activity','Recent activity']].map(([key,label])=>`<option value="${key}" ${workState.sort===key?'selected':''}>${label}</option>`).join('')}</select></div><section class="panel work-list-panel" id="work-list"></section><p class="work-smallprint">Annual giving is historical through ${date(state.workspace.giving_as_of)}. Giving history and contact restrictions are available in each household record.</p>`;
  $('#work-search').oninput=e=>{workState.search=e.target.value;workState.page=0;drawWorkList(followups);};
  for(const key of ['owner','status','giving','sort']){const el=$('#work-'+key);if(el)el.onchange=e=>{workState[key]=e.target.value;workState.page=0;drawWorkList(followups);};}
  $('#work-clear').onclick=()=>{Object.assign(workState,{search:'',owner:'',status:'',giving:'',sort:'rank',page:0});workProspects(followups);};drawWorkList(followups);
}
function drawWorkList(followups=false){
  const rows=filteredWorkRows(followups);workState.page=Math.min(workState.page,Math.max(0,Math.ceil(rows.length/15)-1));
  $('#work-list-count').textContent=rows.length+' households';
  $('#work-list').innerHTML=workTable(rows.slice(workState.page*15,(workState.page+1)*15))+`<div class="pagination"><span>Page ${workState.page+1} of ${Math.max(1,Math.ceil(rows.length/15))}</span><div class="actions"><button id="work-prev" ${workState.page===0?'disabled':''}>Previous</button><button id="work-next" ${(workState.page+1)*15>=rows.length?'disabled':''}>Next</button></div></div>`;
  $('#work-prev').onclick=()=>{workState.page--;drawWorkList(followups);};$('#work-next').onclick=()=>{workState.page++;drawWorkList(followups);};bindWorkRows();
}
function workTeam(){
  if(!manager())return goWork('home');
  const groups=[{id:'',name:'Unassigned'},...state.staff.filter(s=>s.role!=='analyst')].map(s=>({...s,rows:state.rows.filter(r=>(r.assigned||'')===s.id)})).filter(s=>s.rows.length||s.id==='');
  $('#content').innerHTML=heading('TEAM COORDINATION','Give every household an owner','Review assignments and help your team keep conversations moving.')+
    `<div class="work-team-grid">${groups.map(s=>`<section class="panel work-owner-card"><div class="owner-card-head"><span class="work-avatar ${!s.id?'unassigned-avatar':''}">${s.id?esc(s.name.split(' ').map(p=>p[0]).slice(0,2).join('')):'—'}</span><div><h2>${esc(s.name)}</h2><p>${s.rows.length} households</p></div></div><dl><div><dt>Follow-ups & meetings</dt><dd>${s.rows.filter(r=>followupStatuses.includes(r.status)).length}</dd></div><div><dt>Ready for outreach</dt><dd>${s.rows.filter(r=>r.can_contact).length}</dd></div><div><dt>Activity this week</dt><dd>${s.rows.filter(recentWork).length}</dd></div></dl><button class="widebutton" data-work-owner="${esc(s.id||'unassigned')}">${s.id?'View households':'Assign households'} ${workIcon('arrow')}</button></section>`).join('')}</div>`;
  document.querySelectorAll('[data-work-owner]').forEach(b=>b.onclick=()=>openWorkList({owner:b.dataset.workOwner}));
}
function contactNotice(row){
  if(row.opt_out||row.dnc)return '<div class="work-alert danger">'+workIcon('lock')+'<div><strong>Do not contact this household</strong><p>Respect the recorded opt-out and contact restrictions.</p></div></div>';
  if(row.contact_blockers?.length)return `<div class="work-alert">${workIcon('lock')}<div><strong>${row.consent?'Review contact restrictions':'Contact permission needs review'}</strong><p>${row.contact_blockers.map(r=>esc(r.startsWith('Contact paused through ')?'Contact paused through '+date(r.slice(23)):r)).join(' · ')}</p></div></div>`;
  return '<div class="work-alert clear">'+workIcon('check')+'<div><strong>Contact checks passed</strong><p>Follow the household’s preferred channel and review recent notes first.</p></div></div>';
}
async function household(id){
  if(state.view!=='household'){workState.back=state.view;state.householdId=id;state.view='household';return render();}
  $('#content').innerHTML='<div class="work-loading" role="status">Opening household…</div>';
  try{
    const raw=await api('household/'+encodeURIComponent(id));
    if(state.view!=='household'||state.householdId!==id)return;
    const row=state.rows.find(r=>r.id===id)||{...raw,current_hard:null,can_contact:false,contact_blockers:['Not in the current review list']};
    const history=!Array.isArray(row.history)&&Object.keys(row.history||{}).length?Object.entries(row.history).map(([year,giving])=>({year,giving})):raw.history;
    const credited=row.current===undefined?raw.current:row.current;
    const other=row.current_hard===null||row.current_hard===undefined?null:Math.max(0,credited-row.current_hard);
    const reasons=['Prioritized for a review of future giving growth.',row.former?'Past major-donor history may be useful for the conversation.':'',row.recurring?'Recurring gifts were recorded in the giving history.':''].filter(Boolean);
    $('#content').innerHTML=`<button class="work-back" id="work-back">← Back to ${workState.back==='home'?'Today':workState.back==='followups'?'Follow-ups':'Households'}</button><div class="work-pagehead record-heading"><div><div class="eyebrow">${row.rank?'PRIORITY #'+row.rank:'HOUSEHOLD RECORD'}</div><h1>${esc(raw.name)}</h1><div class="work-tags">${workTags(row)}<span class="work-status">${esc(workStatus(row))}</span></div></div><span class="record-owner">Assigned to <strong>${esc(row.fundraiser||'Unassigned')}</strong></span></div>
      ${contactNotice(row)}<div class="work-detail-grid"><div><section class="panel"><div class="work-record-giving"><div><span>Direct giving · FY${givingYear()}</span><strong>${staffMoney(row.current_hard)}</strong></div><div><span>Other credited giving · FY${givingYear()}</span><strong>${staffMoney(other)}</strong></div></div><p class="work-smallprint">Other credited giving includes gifts attributed to the household through another source. Confirm these details before making an ask.</p><div class="work-reason"><h2>Why review this household</h2><ul>${reasons.map(text=>`<li>${esc(text)}</li>`).join('')}</ul></div>${other!==null&&other>row.current_hard?'<div class="work-credit-note">Most recorded giving comes from other credited gifts. Review the gift details before deciding an ask amount.</div>':''}</section>
      <section class="panel"><h2>Giving history</h2><p class="work-subtitle">Total credited giving by fiscal year, including direct and other credited gifts.</p><div class="work-history">${history.map(h=>`<div><span>${staffMoney(h.giving)}</span><i style="height:${+h.giving/Math.max(...history.map(x=>+x.giving),1)*100}px"></i><small>FY${esc(h.year)}</small></div>`).join('')||'<p>No giving history available.</p>'}</div>${raw.gifts.length?`<details class="work-disclosure"><summary>Recent recorded gifts</summary>${table(['Date','Amount','Type'],raw.gifts.map(g=>`<tr><td>${date(g.date)}</td><td>${staffMoney(g.amount)}</td><td>${g.kind==='hard'?'Direct gift':'Credited gift'}</td></tr>`))}</details>`:''}</section>
      <section class="panel"><h2>Notes & activity</h2><div class="work-timeline">${raw.activities.map(a=>`<article><span class="timeline-marker"></span><div><strong>${esc(a.kind==='note'?'Note added':workStatuses[a.kind]||a.kind)}</strong><small>${date(a.created)} · ${esc(state.staff.find(s=>s.id===a.actor)?.name||'Team member')}</small>${a.note?`<p>${esc(a.note)}</p>`:''}</div></article>`).join('')||'<div class="work-empty"><strong>Start the conversation history</strong><p>Add useful context so everyone on the team knows the next step.</p></div>'}</div></section>
      <details class="panel work-disclosure"><summary>People in this household</summary><p class="work-smallprint">Coordinate one outreach plan for the household.</p>${raw.people.map(p=>`<p>${esc(p.name)}${p.id===raw.primary_person?' <span class="work-tag">Primary record</span>':''}</p>`).join('')}</details></div>
      <div><section class="panel work-note-panel"><h2>Add a note or outcome</h2>${writable()?`<form id="work-note-form"><label for="work-outcome">What happened?</label><select id="work-outcome">${[['note','Add a note'],['contacted','Contacted'],['meeting scheduled','Meeting booked'],['follow-up needed','Follow-up needed'],['donated','Gift reported'],['declined','Declined']].map(([v,l])=>`<option value="${v}" ${contactOutcomes.includes(v)&&!row.can_contact?'disabled':''}>${l}</option>`).join('')}</select>${!row.can_contact?'<p class="work-smallprint">Contact outcomes are unavailable until the household is cleared for outreach. You can still save notes.</p>':''}<label for="work-note">Notes</label><textarea id="work-note" rows="5" maxlength="4000" placeholder="Conversation context, interests, or a helpful next step"></textarea><button class="primary widebutton">Save update</button><p id="work-note-result" class="work-smallprint" role="status"></p></form>`:'<p>You have read-only access to this household.</p>'}</section>
      <section class="panel"><h2>Owner & contact preferences</h2><p class="work-smallprint">Phone numbers and email addresses are not included in these demo records.</p><form id="work-preferences"><label for="work-record-owner">Assigned to</label><select id="work-record-owner" ${!manager()?'disabled':''}><option value="" ${!raw.assigned?'selected':''}>Unassigned</option>${state.staff.filter(s=>s.role!=='analyst').map(s=>`<option value="${esc(s.id)}" ${raw.assigned===s.id?'selected':''}>${esc(s.name)}</option>`).join('')}</select><label for="work-channel">Preferred contact</label><select id="work-channel" ${!writable()?'disabled':''}>${[['none','Not set'],['phone','Phone'],['email','Email'],['mail','Mail']].map(([v,l])=>`<option value="${v}" ${raw.channel===v?'selected':''}>${l}</option>`).join('')}</select>${[['consent','Contact permission recorded'],['opt_out','Opted out of outreach'],['dnc','Do not contact']].map(([key,label])=>`<label class="check"><input id="work-${key}" type="checkbox" ${raw[key]?'checked':''} ${!writable()?'disabled':''}>${label}</label>`).join('')}${writable()?'<button class="widebutton">Save preferences</button>':''}<p id="work-pref-result" class="work-smallprint" role="status"></p></form>${row.pause_until?`<p class="work-smallprint">Contact paused through ${date(row.pause_until)}.</p>`:''}${writable()?`<button id="work-pause" class="work-text-link">${raw.status==='paused'?'Resume household review':'Pause household'}</button>`:''}</section></div></div>`;
    $('#work-back').onclick=()=>goWork(['home','prospects','followups','team'].includes(workState.back)?workState.back:'prospects');
    if($('#work-note-form'))$('#work-note-form').onsubmit=async event=>{
      event.preventDefault();const note=$('#work-note').value.trim(),kind=$('#work-outcome').value;
      if(kind==='note'&&!note){$('#work-note-result').textContent='Add a note before saving.';return;}
      const button=$('#work-note-form button'),result=$('#work-note-result');button.disabled=true;
      try{await api('activity',{household:id,kind,note});await load();toast('Household update saved.');if(state.view==='household'&&state.householdId===id)render();}catch(error){result.textContent=error.message;button.disabled=false;}
    };
    $('#work-preferences').onsubmit=async event=>{
      event.preventDefault();if(!writable())return;
      const fields={channel:$('#work-channel').value,consent:$('#work-consent').checked,opt_out:$('#work-opt_out').checked,dnc:$('#work-dnc').checked};
      if(manager())fields.assigned=$('#work-record-owner').value;
      const button=$('#work-preferences button'),result=$('#work-pref-result');button.disabled=true;
      try{await api('update',{household:id,fields});await load();toast('Preferences saved.');
        if(state.view==='household'&&state.householdId===id){if(state.user.role==='fundraiser'&&!state.rows.some(r=>r.id===id))goWork('prospects');else render();}
      }catch(error){result.textContent=error.message;button.disabled=false;}
    };
    if($('#work-pause'))$('#work-pause').onclick=async()=>{try{await api('update',{household:id,fields:{status:raw.status==='paused'?'ready':'paused'}});await load();toast(raw.status==='paused'?'Household returned to review.':'Household paused.');render();}catch(error){toast(error.message);}};
  }catch(error){if(state.view==='household'&&state.householdId===id)$('#content').innerHTML='<section class="panel work-empty"><h2>We couldn’t open this household</h2><p>'+esc(error.message)+'</p><button id="work-detail-back">Back to households</button></section>';if($('#work-detail-back'))$('#work-detail-back').onclick=()=>goWork('prospects');}
}

function workImports(){
  const templates={payments:'payment_id,person_id,date,amount,kind,recurring\n',
    activities:'activity_id,household_id,date,outcome,note\n',
    preferences:'household_id,consent,opt_out,dnc,channel\n'};
  $('#content').innerHTML=heading('MANAGER TOOLS','Upload updates','Keep donations, activity and contact preferences up to date.')+
    `<div class="work-two-column"><section class="panel"><h2>Choose a prepared CSV file</h2><p class="work-subtitle">Updates are checked before they are saved. Use synthetic files in this demo.</p><label for="work-import-kind">What are you updating?</label><select id="work-import-kind"><option value="payments">Donations</option><option value="activities">Contact activity</option><option value="preferences">Contact preferences</option></select><p><button id="work-template" class="work-text-link">Download a blank template</button></p><label for="work-import-file">CSV file · up to 8 MB</label><input id="work-import-file" type="file" accept=".csv"><button id="work-upload" class="primary widebutton">Check & upload</button><p id="work-import-result" class="work-smallprint" role="status"></p></section><section class="panel"><h2>What happens after an upload</h2><ul class="work-help-list"><li>New gifts and activity appear in household records.</li><li>Contact preferences and restrictions take effect immediately.</li><li>Duplicate updates are skipped.</li><li>New records are saved only when the whole file passes its checks.</li></ul><p class="work-smallprint">Uploading activity does not change the priority order or the historical annual giving shown on the review list.</p></section></div>`;
  $('#work-template').onclick=()=>download($('#work-import-kind').value+'-template.csv',templates[$('#work-import-kind').value]);
  $('#work-upload').onclick=async()=>{
    const file=$('#work-import-file').files[0],result=$('#work-import-result');
    if(!file){result.textContent='Choose a CSV file first.';return;}
    if(file.size>8000000){result.textContent='This file is too large. Choose a file under 8 MB.';return;}
    const button=$('#work-upload'),kind=$('#work-import-kind').value;button.disabled=true;result.textContent='Checking your file…';
    try{const saved=await api('import',{kind,csv:await file.text()});await load();if(state.view!=='imports')return;result.textContent=`${saved.inserted} updates saved. ${saved.duplicates} duplicates skipped.`;}
    catch(error){if(state.view==='imports')result.textContent=error.message;}
    finally{button.disabled=false;}
  };
}

async function workActivityLog(){
  const rows=await api('audit');if(state.view!=='activity-log')return;
  const labels={import:'File uploaded',household_update:'Household preferences or status updated',
    activity:'Note or outcome recorded',donation:'Donation recorded',export:'Contact list downloaded',
    review_roster_sync:'Household list updated'};
  const visible=rows.filter(row=>labels[row.action]);
  $('#content').innerHTML=heading('MANAGER TOOLS','Team activity log','Recent household changes and uploads, with the team member who made them.')+
    `<section class="panel">${table(['When','Team member','Update','Household'],visible.map(row=>`<tr><td>${date(row.created)}</td><td>${esc(state.staff.find(s=>s.id===row.actor)?.name||'System update')}</td><td>${labels[row.action]}</td><td>${esc(state.rows.find(r=>r.id===row.target)?.name||'—')}</td></tr>`))}<p class="work-smallprint">Updates from the most recent 200 logged actions. This is a record of changes, not a count of donor conversations.</p></section>`;
}
