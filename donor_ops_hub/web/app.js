'use strict';
const state={user:null,csrf:'',workspace:null,rows:[],staff:[],runs:[],view:'home',householdId:null,renderToken:0};
const $=s=>document.querySelector(s);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money=v=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0}).format(v||0);
const date=v=>v?new Date(/^\d{4}-\d{2}-\d{2}$/.test(v)?v+'T12:00:00':v).toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric'}):'No activity';
const manager=()=>['administrator','manager'].includes(state.user.role);
const writable=()=>state.user.role!=='analyst';
async function api(path,data){const r=await fetch('/api/'+path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf},body:data?JSON.stringify(data):undefined});const v=await r.json();if(!r.ok)throw Error(v.error||'Request failed');return v;}
function toast(text){$('#toast').textContent=text;$('#toast').style.display='block';setTimeout(()=>$('#toast').style.display='none',6000);}
function badge(text,type=''){return `<span class="badge ${type}">${esc(text)}</span>`;}
function heading(kicker,title,desc,action=''){return `<div class="pagehead"><div><div class="eyebrow">${esc(kicker)}</div><h1>${esc(title)}</h1><p>${esc(desc)}</p></div>${action}</div>`;}
function table(headers,rows){return `<div class="tablewrap"><table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')||`<tr><td colspan="${headers.length}" class="empty">No records yet</td></tr>`}</tbody></table></div>`;}
function metrics(items){return `<div class="metrics">${items.map(([name,value,note])=>`<div class="metric"><span>${esc(name)}</span><b>${esc(value)}</b><small>${esc(note)}</small></div>`).join('')}</div>`;}
function download(name,text){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/csv'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
function login(){state.user=null;state.workspace=null;state.analytics=null;state.donationValue=null;state.runs=[];state.rows=[];state.view='home';Object.assign(workState,{search:'',owner:'',status:'',giving:'',sort:'rank',page:0});$('#app').innerHTML=`<div class="login"><div class="loginintro"><div class="brand">PBS / Utah<small>DONOR OPERATIONS</small></div><h1>Thoughtful outreach.<br>Stronger relationships.</h1><p>A shared workspace for the people building the next chapter of public media.</p><div>${badge('Synthetic demonstration','amber')}</div></div><form class="loginform" id="login"><div class="eyebrow">WELCOME BACK</div><h1>Your fundraising workspace</h1><p>Sign in to review your household outreach list.</p><label for="username">Username</label><input id="username" autocomplete="username" value="bogdan" required><label for="password">Password</label><input id="password" type="password" autocomplete="current-password" value="Demo-Only-2026!" required><div id="loginerror" class="error" role="alert"></div><button class="primary">Sign in</button><p class="note">Demo accounts: bogdan, chance, anna, matthew, admin, analyst.<br>All use Demo-Only-2026! Local synthetic demo only.</p></form></div>`;$('#login').onsubmit=async e=>{e.preventDefault();try{const result=await api('login',{id:$('#username').value,password:$('#password').value});Object.assign(state,{user:result.user,csrf:result.csrf,view:'home'});await load();render();}catch(e){$('#loginerror').textContent=e.message;}};}
function shell(){
  const role=state.user.role,labels={administrator:'Administrator',manager:'Fundraising manager',fundraiser:'Fundraiser',analyst:'Read-only analyst'};
  const nav=[['home','Today','home'],['prospects','Households','people'],['followups','Follow-ups','clock'],...(manager()?[['team','Team','people']]:[])];
  const tools=[...(manager()?[['imports','Upload updates'],['activity-log','Activity log']]:[]),...(['administrator','analyst'].includes(role)?[['research','Analysis reference'],['governance','System history'],['measurement','Archived experiments']]:[]),...(role==='administrator'?[['settings','Outreach rules']]:[])];
  $('#app').innerHTML=`<div class="shell"><aside class="sidebar"><div class="brand">PBS <span class="muted">/</span> Utah<small>OUTREACH WORKSPACE</small></div><nav class="nav" aria-label="Main navigation">${nav.map(([id,label,icon])=>`<button data-view="${id}" class="${state.view===id||(id==='prospects'&&state.view==='household')?'active':''}">${workIcon(icon)}${label}</button>`).join('')}${tools.length?`<details class="nav-tools" ${tools.some(([id])=>state.view===id)?'open':''}><summary>${manager()?'Manager tools':'Reference tools'}</summary>${tools.map(([id,label])=>`<button data-view="${id}" class="${state.view===id?'active':''}">${label}</button>`).join('')}</details>`:''}</nav><div class="account"><strong>${esc(state.user.name)}</strong><span class="account-role">${labels[role]}</span><br><button id="logout">Sign out</button></div></aside><main class="main"><header class="topbar"><span class="work-top-label">${state.view==='household'?'HOUSEHOLD RECORD':'FUNDRAISER WORKSPACE'}</span><span class="work-top-right"><span class="work-top-date">${new Date().toLocaleDateString('en-US',{weekday:'long',month:'short',day:'numeric'})}</span>${badge('Synthetic demo','amber')}${state.view!=='household'?`<button class="work-refresh" id="work-refresh" aria-label="Refresh households" title="Refresh households">${workIcon('refresh')}</button>`:''}<button class="mobile-only work-mobile-logout" id="mobile-logout">Sign out</button></span></header><div class="content" id="content"></div></main></div>`;
  document.querySelectorAll('[data-view]').forEach(button=>button.onclick=()=>{const view=button.dataset.view;if(['prospects','followups'].includes(view))Object.assign(workState,{search:'',owner:'',status:'',giving:'',sort:'rank',page:0});goWork(view);});
  const logout=async()=>{await api('logout',{});login();};$('#logout').onclick=logout;$('#mobile-logout').onclick=logout;
  if($('#work-refresh'))$('#work-refresh').onclick=async()=>{const b=$('#work-refresh'),token=state.renderToken;b.disabled=true;try{await load();if(token===state.renderToken)render();toast('Household list refreshed.');}catch(error){toast(error.message);}finally{b.disabled=false;}};
}
async function load(){
  const [workspace,staff]=await Promise.all([api('workspace'),api('staff')]);
  state.workspace=workspace;state.rows=workspace.rows;state.staff=staff;
}
async function loadResearch(){
  [state.analytics,state.donationValue,state.runs]=await Promise.all([api('analytics'),api('donation-value'),api('runs')]);
}
async function governance(){
  const audit=await api('audit');if(state.view!=='governance')return;
  $('#content').innerHTML=heading('SYSTEM REFERENCE','Run and audit history','Technical reference for administrators and analysts.')+`<section class="panel"><h2>Analysis runs</h2>${table(['Run','Created','Period','Type','Details'],state.runs.map(r=>`<tr><td>${esc(r.id)}</td><td>${date(r.created)}</td><td>${esc(r.period)}</td><td>${esc(r.kind)}</td><td>${esc(r.metadata)}</td></tr>`))}</section><section class="panel"><h2>Audit trail</h2>${table(['Timestamp','Staff','Action','Target'],audit.map(r=>`<tr><td>${esc(r.created)}</td><td>${esc(r.actor)}</td><td>${esc(r.action)}</td><td>${esc(r.target)}</td></tr>`))}</section>`;
}
async function settings(){
  const data=await api('settings');if(state.view!=='settings')return;
  $('#content').innerHTML=heading('OUTREACH RULES','Contact cooldowns','Set how long the team should wait before another contact.')+`<section class="panel"><form id="rules"><div class="formrow">${[['contact_days','Wait after contact (days)'],['donation_days','Wait after a donation (days)'],['major_gift','Flag gifts of this amount or more ($)']].map(([key,label])=>`<div><label for="${key}">${label}</label><input type="number" min="1" max="10000" id="${key}" value="${esc(data[key])}"></div>`).join('')}</div><button class="primary widebutton">Save outreach rules</button></form></section>`;
  $('#rules').onsubmit=async e=>{e.preventDefault();try{await api('settings',Object.fromEntries(['contact_days','donation_days','major_gift'].map(k=>[k,$('#'+k).value])));toast('Outreach rules saved.');}catch(error){toast(error.message);}};
}
async function measurement(){
  const data=await api('measurement');if(state.view!=='measurement')return;
  $('#content').innerHTML=heading('ARCHIVED REFERENCE','Previous experiment records','Historical demo groups are separate from the current household list.')+`<section class="panel">${table(['Experiment','Queue','Fundraiser','Group','Households','Contacted','Donors','Direct gifts'],data.map(r=>`<tr><td>${esc(r.experiment)}</td><td>${esc(r.queue)}</td><td>${esc(r.fundraiser||'Unassigned')}</td><td>${esc(r.arm)}</td><td>${r.households}</td><td>${r.contacted}</td><td>${r.donors}</td><td>${money(r.hard_giving)}</td></tr>`))}<p class="work-smallprint">Synthetic historical outcomes. These do not establish additional revenue caused by outreach.</p></section>`;
}
async function render(){
  const token=++state.renderToken;shell();
  const daily=['home','prospects','followups','team','household'];
  if(daily.includes(state.view)){
    if(!state.workspace?.available){$('#content').innerHTML='<section class="panel work-connection-error"><h1>Your review list is being prepared</h1><p>Your manager will let you know when households are available.</p></section>';return;}
    if(state.view==='home')workHome();else if(state.view==='prospects')workProspects();else if(state.view==='followups')workProspects(true);else if(state.view==='team')workTeam();else await household(state.householdId);
    if(token!==state.renderToken)return;
    if(state.view!=='household')$('#content').insertAdjacentHTML('beforeend',`<div class="work-footer">Giving history through ${date(state.workspace.giving_as_of)} · Sample donor records only</div>`);
    return;
  }
  $('#content').innerHTML='<div class="work-loading" role="status">Opening tools…</div>';
  try{
    if(state.view==='imports'&&manager())return workImports();
    if(state.view==='activity-log'&&manager())return await workActivityLog();
    if(!['administrator','analyst'].includes(state.user.role))return goWork('home');
    if(state.view==='settings'&&state.user.role==='administrator')return await settings();
    await loadResearch();if(token!==state.renderToken)return;
    if(state.view==='research')donationValuePage();else if(state.view==='governance')await governance();else if(state.view==='measurement')await measurement();else goWork('home');
  }catch(error){if(token===state.renderToken)$('#content').innerHTML='<section class="panel work-empty"><h2>We couldn’t open this page</h2><p>'+esc(error.message)+'</p></section>';}
}
(async()=>{
  try{const session=await api('me');Object.assign(state,session);}catch{login();return;}
  try{await load();render();}catch(error){shell();$('#content').innerHTML='<section class="panel work-connection-error"><h1>We couldn’t load your households</h1><p>Please refresh the page and try again.</p></section>';}
})();
