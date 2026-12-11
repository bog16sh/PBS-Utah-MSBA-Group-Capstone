/* Script-level integration checks, using a minimal DOM test double, not a browser.
   Run: node donor_ops_hub/verify_analytics_js.cjs
   This verifies state/render wiring; it does not verify visual layout. */
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const elements=new Map();
const get=selector=>{
  if(!elements.has(selector)) elements.set(selector,{innerHTML:'',textContent:'',value:'',focus(){},setSelectionRange(){}});
  return elements.get(selector);
};
const document={querySelector:get,querySelectorAll:()=>[]};
const context=vm.createContext({document,Intl,console,Date,URL,Blob,setTimeout,fetch:()=>{throw Error('Unexpected network call in unit harness');}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'web/analytics.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'web/donation-value.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'web/workspace.js'),'utf8'),context);
const app=fs.readFileSync(path.join(__dirname,'web/app.js'),'utf8');
vm.runInContext(app.slice(0,app.lastIndexOf('(async()=>')),context);
const run=code=>vm.runInContext(code,context);
run(`
state.user={id:'manager',name:'Manager',role:'manager'};
state.staff=[{id:'avery',name:'Avery',role:'fundraiser'}];
state.analytics={available:true,scoped:false,review_required:true,loaded_at:'2026-11-15',
 manifest:{score_date:'2025-06-30',selected_specification:'Restricted boosting',rankings_sha256:'test'},
 rows:[
 {id:'one',name:'Demo One',rank:1,current:5,current_hard:5,previous:10,score:.5,history:{2024:10,2025:5},recurring:true,former:false,assigned:'avery',fundraiser:'Avery',consent:true,in_workspace:true,status:'ready'},
 {id:'two',name:'Demo Two',rank:700,current:600,current_hard:500,previous:300,score:.4,history:{2024:300,2025:600},recurring:false,former:true,consent:false,in_workspace:false}
 ],curves:[],folds:[],intervals:[{comparison:'Additional households 501–1000, selected model',metric:'increased',low_95:180.6,high_95:206}]
};
for(const method of ['Restricted boosting','History logistic','Amount logistic','Current giving'])
 for(const capacity of [125,250,500,750,1000]) state.analytics.curves.push({specification:method,capacity,increases:capacity*.4,precision:.4,meaningful_increases:capacity*.14,net_recognized_change:2000,net_hard_change:1000,current_selected_giving:capacity*5});
for(const fy of [2022,2023,2024])state.analytics.folds.push({specification:'Restricted boosting',capacity:1000,score_fy:fy,precision:.4,increases:400,rows:30000,events:4500});
analyticsPage();
`);
assert.match(get('#content').innerHTML,/\$605/);
assert.match(get('#analytics-table').innerHTML,/Demo Two/);
assert.doesNotMatch(get('#content').innerHTML,/NaN|undefined/);
assert.doesNotMatch(get('#content').innerHTML,/data-portfolio-capacity|500 households|First 500/);
run("analyticsState.capacity=1000;analyticsState.segment='former';analyticsPage();");
assert.match(get('#analytics-table').innerHTML,/Demo Two/);
assert.doesNotMatch(get('#analytics-table').innerHTML,/Demo One/);
run("analyticsState.segment='';analyticsState.assigned='avery';analyticsPage();");
assert.doesNotMatch(get('#analytics-table').innerHTML,/Demo Two/);
run("analyticsState.assigned='';analyticsState.search='no-match';analyticsPage();");
assert.match(get('#analytics-table').innerHTML,/No records yet/);
assert.doesNotMatch(get('#content').innerHTML,/NaN|undefined/);
run(`
state.donationValue={available:true,manifest:{selected_specification:'Net hard-credit growth'},scoped:false,
  folds:[], intervals:[{comparison:'Net hard-credit growth absolute',capacity:1000,metric:'hard_delta',low_95:25000,high_95:33000}],
  metrics:[],specifications:[],rankings:[{id:'h',name:'Demo Household',rank:1,method:'Net hard-credit growth',current:600,current_hard:0,in_workspace:false}]};
for(const name of ['Net hard-credit growth','Any giving increase','Next-year hard-credit dollars']) {
 state.donationValue.specifications.push({specification:name,status:'comparison'});
 for(const capacity of [1000])state.donationValue.metrics.push({specification:name,capacity,net_hard_change:capacity*30,next_hard_giving:capacity*50,net_recognized_change:-capacity*10,current_hard_150plus:5,current_150plus:200});
}
for(const name of ['Net hard-credit growth','Any giving increase','Next-year hard-credit dollars']) for(const fy of [2022,2023,2024])state.donationValue.folds.push({specification:name,score_fy:fy,capacity:1000,net_hard_change:30000});
donationValuePage();
`);
assert.match(get('#content').innerHTML,/\$30,000/);
assert.match(get('#content').innerHTML,/Credit-mix review is essential/);
assert.match(get('#content').innerHTML,/Soft dominant/);
assert.doesNotMatch(get('#content').innerHTML,/NaN|undefined/);
get('#value-credit').onchange({target:{value:'direct'}});
assert.match(get('#content').innerHTML,/0 accessible households/);
assert.doesNotMatch(get('#content').innerHTML,/Demo Household/);
console.log('Dollar-priority script checks passed: dollars, credit-mix warning, direct-giving filter and empty state.');

assert.doesNotMatch(get('#content').innerHTML,/data-value-capacity|First 500|Additional 500/);
