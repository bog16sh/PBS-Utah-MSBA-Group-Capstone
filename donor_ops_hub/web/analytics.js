'use strict';

// All portfolio charts share this state. Validation has its own controls because
// those outcomes describe historical folds, not the filtered operational list.
const analyticsState = {capacity:1000, assigned:'', segment:'', band:'', search:'', sort:'rank', page:0};
const evidenceState = {capacity:1000, metric:'increases', comparisons:true};
const chartColors = {'Restricted boosting':'#2638C4','History logistic':'#486CD8','Amount logistic':'#AC3F27','Current giving':'#8890A8'};
const number = v => new Intl.NumberFormat('en-US',{maximumFractionDigits:0}).format(v);
const pct = v => (v*100).toFixed(1)+'%';
const sumRows = (rows,key) => rows.reduce((sum,row)=>sum+(+row[key]||0),0);
const givingBand = row => row.current<=10?'$1–$10':row.current<=50?'$11–$50':row.current<300?'$51–$299':'$300+';

function portfolioRows() {
  const f=analyticsState;
  return state.analytics.rows.filter(r=>r.rank<=f.capacity &&
    (!f.assigned || (f.assigned==='unassigned'?!r.assigned:r.assigned===f.assigned)) &&
    (!f.band || givingBand(r)===f.band) &&
    (!f.segment || (f.segment==='recurring'?r.recurring:f.segment==='former'?r.former:f.segment==='restricted'?r.restricted:f.segment==='needs-consent'?!r.consent:!r.in_workspace)) &&
    (!f.search || (r.id+' '+r.name).toLowerCase().includes(f.search.toLowerCase()))
  ).sort((a,b)=>f.sort==='giving'?b.current-a.current||a.rank-b.rank:f.sort==='previous'?(b.previous||0)-(a.previous||0)||a.rank-b.rank:a.rank-b.rank);
}

function reviewCapacityBadge(){return '<span class="badge">1,000-household review list</span>';}

function analyticsTabs(active) {
  return `<div class="analytics-tabs"><button data-analytics-tab="dashboard" class="${active==='dashboard'?'active':''}">Portfolio overview</button><button data-analytics-tab="evidence" class="${active==='evidence'?'active':''}">Model evidence <span>3 validation years</span></button></div>`;
}

function bindAnalyticsTabs() {
  document.querySelectorAll('[data-analytics-tab]').forEach(b=>b.onclick=()=>{state.view=b.dataset.analyticsTab;render();});
}

// Shared SVG scales always include zero. Inline <title> supports hover; direct
// labels and a companion data table also make the data available without hover.
function lineChart(series, {labels, percent=false, dollars=false, yLabel='', height=265}={}) {
  const width=760, left=64, right=100, top=28, bottom=40;
  const values=series.flatMap(s=>s.values);
  const lo=Math.min(0,...values), hi=Math.max(0,...values,1);
  const range=hi-lo||1;
  const min=lo<0?lo-range*.08:0, max=hi+range*.12;
  const x=i=>left+i*(width-left-right)/Math.max(1,labels.length-1);
  const y=v=>top+(max-v)/(max-min)*(height-top-bottom);
  const fmt=v=>percent?pct(v):dollars?money(v):number(v);
  return `<svg class="analytics-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(yLabel)}"><title>${esc(yLabel)}</title>
    ${Array.from({length:5},(_,i)=>{const v=min+(max-min)*i/4;return `<line x1="${left}" x2="${width-right}" y1="${y(v)}" y2="${y(v)}" class="gridline"/><text x="${left-10}" y="${y(v)+4}" text-anchor="end">${esc(fmt(v))}</text>`;}).join('')}
    ${lo<0?`<line x1="${left}" x2="${width-right}" y1="${y(0)}" y2="${y(0)}" stroke="#8890A8"/>`:''}
    ${labels.map((label,i)=>`<text x="${x(i)}" y="${height-13}" text-anchor="middle">${esc(label)}</text>`).join('')}
    ${series.map(s=>`<polyline points="${s.values.map((v,i)=>x(i)+','+y(v)).join(' ')}" fill="none" stroke="${s.color}" stroke-width="${s.emphasis?3.5:2}" ${s.dashed?'stroke-dasharray="6 5"':''}/>${s.values.map((v,i)=>`<circle cx="${x(i)}" cy="${y(v)}" r="${s.emphasis?4.5:3}" fill="${s.color}"><title>${esc(s.name)} · ${esc(labels[i])}: ${esc(fmt(v))}</title></circle>`).join('')}`).join('')}
    ${series.length===1?`<text x="${width-right+12}" y="${y(series[0].values.at(-1))+4}" class="end-label">${esc(fmt(series[0].values.at(-1)))}</text>`:''}
    </svg>`;
}

function historyChart(rows) {
  const years=[2021,2022,2023,2024,2025];
  return lineChart([{name:'Recognized giving',values:years.map(year=>rows.reduce((s,r)=>s+(+r.history[year]||0),0)),color:'#2638C4',emphasis:true}],{labels:years.map(y=>'FY'+y),dollars:true,yLabel:'Recognized giving in USD for the selected fixed household cohort'});
}

function analyticsPage() {
  const d=state.analytics, f=analyticsState, rows=portfolioRows(), total=sumRows(rows,'current');
  const previous=sumRows(rows,'previous'), change=total-previous;
  const roster=rows.filter(r=>r.in_workspace).length, unknown=rows.length-roster;
  const repeat=rows.filter(r=>r.recurring).length, former=rows.filter(r=>r.former).length;
  const priorFY=+d.manifest.score_date.slice(0,4)-1;
  $('#content').innerHTML=`${heading('DONOR INTELLIGENCE','A clearer view of your next conversation.','Explore the dollar-growth review portfolio, then open a household to understand its priority.',`<button id="analytics-refresh" class="refresh-button">↻ Refresh data</button>`)}
    ${analyticsTabs('dashboard')}
    <section class="portfolio-hero"><div><div class="eyebrow">DOLLAR-GROWTH REVIEW · FY2025</div><h2>Know the households behind the list.</h2><p>Prioritized for modeled hard-credit dollar growth. Review the selected 1,000 households in priority order. Contact eligibility is checked separately.</p></div><div class="capacity-box"><span>SELECTED REVIEW CAPACITY</span>${reviewCapacityBadge()}<small>Fixed scores · ${esc(d.manifest.selected_specification)}</small></div></section>
    <div class="analytics-filterbar"><div><label for="analytics-assigned">Fundraiser</label><select id="analytics-assigned"><option value="">${d.scoped?'My households':'All fundraisers'}</option><option value="unassigned" ${f.assigned==='unassigned'?'selected':''}>Unassigned</option>${state.staff.filter(s=>['manager','fundraiser'].includes(s.role)).map(s=>`<option value="${esc(s.id)}" ${f.assigned===s.id?'selected':''}>${esc(s.name)}</option>`).join('')}</select></div>
    <div><label for="analytics-segment">Household segment</label><select id="analytics-segment">${[['','All households'],['recurring','Recurring giving'],['former','Former major donors'],['needs-consent','Consent not recorded'],['restricted','Opt-out / DNC / no channel'],['not-imported','Needs workspace import']].map(([v,l])=>`<option value="${v}" ${f.segment===v?'selected':''}>${l}</option>`).join('')}</select></div>
    <div><label for="analytics-band">Current recognized giving</label><select id="analytics-band">${['','$1–$10','$11–$50','$51–$299','$300+'].map(v=>`<option value="${v}" ${f.band===v?'selected':''}>${v||'All giving levels'}</option>`).join('')}</select></div>
    <button id="analytics-reset" class="text-button">Reset filters</button><span class="filter-count">${number(rows.length)} households in view${d.scoped?' · Assigned to you':''}</span></div>
    <div class="analytics-kpis">${[
      ['Households in view',number(rows.length),`1,000-household list · filters applied`],
      ['Current recognized giving',money(total),`FY2025 · ${money(sumRows(rows,'current_hard'))} hard credit`],
      ['Recurring households',number(repeat),`${rows.length?pct(repeat/rows.length):'0%'} of this view`],
      ['Former major donors',number(former),'Reactivation tag within this list']
    ].map(([label,value,note])=>`<article><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join('')}</div>
    <div class="analytics-grid"><section class="panel trend-panel"><div class="panel-heading"><div><div class="eyebrow">HOUSEHOLD HISTORY</div><h2>Giving before the score date</h2></div><span class="chart-unit">Recognized USD</span></div>${historyChart(rows)}<p class="chart-note">${rows.length?`${money(total)} in FY2025, ${change>=0?'up':'down'} ${money(Math.abs(change))} from FY${priorFY} for these same households.`:'No households match these filters.'} This follows today’s selected cohort backward; it is not station-wide giving.</p><details class="data-details"><summary>View chart data & definition</summary>${table(['Fiscal year','Recognized giving'],[2021,2022,2023,2024,2025].map(y=>`<tr><td>FY${y}</td><td>${money(rows.reduce((s,r)=>s+(+r.history[y]||0),0))}</td></tr>`))}<p class="note">Linked members summed. No recorded positive giving in a year is displayed as $0. Recognized giving includes soft credits; it is not cash received. Portfolio giving is frozen at June 30, 2025; later demo CSV gifts are operational activity.</p></details></section>
    <section class="panel distribution-panel"><div class="eyebrow">LIST COMPOSITION</div><h2>Giving levels in this view</h2><p class="note">Select a bar to filter the entire portfolio.</p><div class="segment-bars">${['$1–$10','$11–$50','$51–$299','$300+'].map(b=>{const n=rows.filter(r=>givingBand(r)===b).length;return `<button data-band="${b}" class="segment-row ${f.band===b?'chosen':''}" aria-pressed="${f.band===b}"><span>${b}</span><span class="segment-track"><i style="width:${rows.length?n/rows.length*100:0}%"></i></span><strong>${number(n)}</strong></button>`;}).join('')}</div><p class="chart-note">${number(rows.filter(r=>r.current<=10).length)} households currently give $10 or less. Review direct giving and soft credits separately before allocating officer time.</p></section></div>
    <div class="analytics-grid secondary-grid"><section class="panel"><div class="eyebrow">OUTREACH PREPARATION</div><h2>What needs review</h2><div class="review-stats"><button data-segment="not-imported"><strong>${number(unknown)}</strong><span>Missing roster records</span><small>Roster / people links needed</small></button><button data-segment="needs-consent"><strong>${number(rows.filter(r=>!r.consent).length)}</strong><span>Consent not recorded</span><small>Check before outreach</small></button><button data-segment="restricted"><strong>${number(rows.filter(r=>r.restricted).length)}</strong><span>Restricted households</span><small>Opt-out, DNC or no channel</small></button></div><p class="chart-note">${d.review_required?'The 1,000-household capacity is selected. Contact enrollment and outreach exports await roster, consent, accounting and experiment review.':'Operational consent and cooldown rules still apply.'} Categories may overlap.</p></section>
    <section class="panel"><div class="eyebrow">DATA HEALTH</div><h2>Historical scores. Live demo workflow.</h2><dl class="freshness-list"><div><dt>Scoring cutoff</dt><dd>${date(d.manifest.score_date)}</dd></div><div><dt>Analytics loaded</dt><dd>${date(d.loaded_at)}</dd></div><div><dt>Operating schedule</dt><dd>Weekly imports · monthly ranks</dd></div><div><dt>Data connection</dt><dd><span class="status-dot"></span>Synthetic files + local SQLite</dd></div></dl><p class="note">No CRM is connected. CSV contracts are available in Data & imports. Schedule commands are documented; unattended jobs require deployment setup.</p></section></div>
    <section class="panel portfolio-table"><div class="panel-heading"><div><div class="eyebrow">EXPLORE THE PORTFOLIO</div><h2>One row. One household.</h2></div><span class="note">Priority reflects the dollar-growth ranking, with household giving shown separately.</span></div><div class="toolbar"><input id="analytics-search" aria-label="Search dollar-growth households" placeholder="Search household or ID" value="${esc(f.search)}"><select id="analytics-sort" aria-label="Sort portfolio">${[['rank','Priority rank'],['giving','Current giving: highest'],['previous','Previous giving: highest']].map(([v,l])=>`<option value="${v}" ${f.sort===v?'selected':''}>${l}</option>`).join('')}</select></div><div id="analytics-table"></div></section>
    <details class="data-details provenance"><summary>Sources, scope & safeguards</summary><p>All records and outcomes are synthetic, including project-created cultivation data. The portfolio uses the existing active $1–$1,199 person feature panel, with linked members’ giving summed to households. It does not cover all PBS donors. Historical evidence is exploratory, not a forecast or an estimate of outreach-caused revenue.</p><p>Ranking: <code>outputs/donation_value/household_rankings.csv</code><br>History: <code>outputs/donation_value/household_history.csv</code><br>Ranking SHA-256: <code>${esc(d.manifest.rankings_sha256)}</code></p><p class="note">A deterministic ordering is used for tied scores in this preview. Validation uses fractional tie-aware evaluation; a particular tied list need not reproduce the average exactly.</p></details>`;
  bindAnalyticsTabs();
  ['assigned','segment','band'].forEach(key=>$('#analytics-'+key).onchange=e=>{f[key]=e.target.value;f.page=0;analyticsPage();});
  document.querySelectorAll('[data-band]').forEach(b=>b.onclick=()=>{f.band=f.band===b.dataset.band?'':b.dataset.band;f.page=0;analyticsPage();});
  document.querySelectorAll('[data-segment]').forEach(b=>b.onclick=()=>{f.segment=f.segment===b.dataset.segment?'':b.dataset.segment;f.page=0;analyticsPage();});
  $('#analytics-reset').onclick=()=>{Object.assign(f,{assigned:'',segment:'',band:'',search:'',sort:'rank',page:0});analyticsPage();};
  $('#analytics-search').oninput=e=>{f.search=e.target.value;f.page=0;updatePortfolioSearch();};
  $('#analytics-sort').onchange=e=>{f.sort=e.target.value;f.page=0;drawPortfolioTable();};
  $('#analytics-refresh').onclick=async()=>{const b=$('#analytics-refresh');b.disabled=true;try{await load();analyticsPage();toast('Analytics refreshed from verified model files and local workflow.');}catch(e){toast(e.message);b.disabled=false;}};
  drawPortfolioTable();
}

function updatePortfolioSearch() {
  // Search also updates all KPIs/charts; retain focus/caret through the render.
  const pos=$('#analytics-search').selectionStart;
  analyticsPage();const input=$('#analytics-search');input.focus();input.setSelectionRange(pos,pos);
}

function drawPortfolioTable() {
  const f=analyticsState, rows=portfolioRows();
  f.page=Math.min(f.page,Math.max(0,Math.ceil(rows.length/12)-1));
  $('#analytics-table').innerHTML=table(['Rank','Household','Current / previous FY','Fundraiser','Workflow','Last activity','Details'],rows.slice(f.page*12,(f.page+1)*12).map(r=>`<tr><td class="rank-cell">#${r.rank}</td><td><span class="name">${esc(r.name)}</span><span class="sub">${esc(r.id)}${r.former?' · Former major':''}${r.recurring?' · Recurring':''}</span></td><td>${money(r.current)} <span class="muted">/ ${r.previous===null?'—':money(r.previous)}</span></td><td>${esc(r.fundraiser||'Unassigned')}</td><td>${badge(r.restricted?'Restricted':r.in_workspace?r.status:'Needs import',r.restricted?'amber':'grey')}</td><td>${date(r.last_activity)}</td><td><button class="row-open" data-profile="${esc(r.id)}" aria-label="Open ${esc(r.name)}">Open ↗</button></td></tr>`))+`<div class="pagination"><span>${number(rows.length)} households · Page ${f.page+1} of ${Math.max(1,Math.ceil(rows.length/12))}</span><div class="actions"><button id="analytics-prev" ${f.page===0?'disabled':''}>Previous</button><button id="analytics-next" ${(f.page+1)*12>=rows.length?'disabled':''}>Next</button></div></div>`;
  $('#analytics-prev').onclick=()=>{f.page--;drawPortfolioTable();};$('#analytics-next').onclick=()=>{f.page++;drawPortfolioTable();};
  document.querySelectorAll('[data-profile]').forEach(b=>b.onclick=()=>portfolioProfile(b.dataset.profile));
}

function portfolioProfile(id) {
  const r=state.analytics.rows.find(row=>row.id===id);if(!r)return;
  const dialog=document.createElement('dialog');dialog.className='portfolio-dialog';
  dialog.innerHTML=`<button class="dialog-close" aria-label="Close household details">✕</button><div class="eyebrow">HOUSEHOLD PRIORITY #${r.rank} · SYNTHETIC</div><h2>${esc(r.name)}</h2><p class="note">${esc(r.id)} · ${esc(r.fundraiser||'Unassigned')}</p><div class="profile-values"><div><span>Current recognized giving</span><strong>${money(r.current)}</strong></div><div><span>Previous recognized giving</span><strong>${r.previous===null?'—':money(r.previous)}</strong></div><div><span>Recurring</span><strong>${r.recurring?'Yes':'No'}</strong></div><div><span>Former major donor</span><strong>${r.former?'Yes':'No'}</strong></div></div><h3>Giving history</h3>${historyChart([r])}<h3>Why this household appears</h3><p>The selected ${esc(state.analytics.manifest.selected_specification.toLowerCase())} model ranks this household #${r.rank} for hard-credit dollar growth within the 1,000-household review list. It uses historical giving and score-date-safe donor features. This is a model-level explanation, not a claim that any one feature caused its score.</p><p class="note">Model scores are used for ordering and are not household revenue forecasts. Current hard credit ${money(r.current_hard)}; recognized giving can include soft credit.</p><div class="hint">${r.in_workspace?'A workspace record exists. The current review uses household sums; preferences and activity remain in the operational ledger.':'This household is new to the revised review ranking. A linked people roster, assignment and verified contact preferences are needed before it can enter operational outreach.'} ${state.analytics.review_required?'The replacement outreach pilot has not been enrolled.':''}</div>${r.in_workspace?'<button class="primary" id="open-workflow">Open notes & contact preferences</button>':''}`;
  document.body.appendChild(dialog);dialog.showModal();
  dialog.querySelector('.dialog-close').onclick=()=>dialog.close();dialog.addEventListener('close',()=>dialog.remove());
  const open=dialog.querySelector('#open-workflow');if(open)open.onclick=()=>{dialog.close();household(r.id);};
}

function evidencePage(){donationValuePage();}
