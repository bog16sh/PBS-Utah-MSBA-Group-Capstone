/* Daily workspace integration checks with a DOM double; not visual browser QA. */
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const elements=new Map();
const get=key=>{if(!elements.has(key))elements.set(key,{innerHTML:'',textContent:'',value:'',checked:false,disabled:false});return elements.get(key);};
const rows=[
 {id:'h1',name:'River household',rank:1,current:600,current_hard:0,previous:600,history:{2024:600,2025:600},assigned:'avery',fundraiser:'Avery',status:'ready',channel:'phone',consent:true,can_contact:false,contact_blockers:['Demo outreach is paused']},
 {id:'h2',name:'Hill household',rank:2,current:500,current_hard:500,previous:400,history:{2024:400,2025:500},assigned:'jordan',fundraiser:'Jordan',status:'follow-up needed',former:true,channel:'email',consent:true,can_contact:false,contact_blockers:['Demo outreach is paused']},
 {id:'h3',name:'Lake household',rank:3,current:50,current_hard:50,previous:50,history:{2024:50,2025:50},assigned:null,status:'ready',channel:'none',consent:false,can_contact:false,contact_blockers:['Contact permission needed','Contact preference needed','Demo outreach is paused']}
];
const workspace={available:true,rows,synthetic:true,review_capacity:1000,giving_as_of:'2025-06-30',outreach_paused:true};
const staff=[{id:'avery',name:'Avery',role:'fundraiser'},{id:'jordan',name:'Jordan',role:'fundraiser'}];
const requests=[];
const context=vm.createContext({document:{querySelector:get,querySelectorAll:()=>[]},Intl,Date,URL,Blob,
  setTimeout:()=>0,console,fetch:async(url,options)=>{
    requests.push({url,options});
    let data;
    if(url==='/api/workspace')data=workspace;
    else if(url==='/api/staff')data=staff;
    else if(url.startsWith('/api/household/'))data={...rows[0],primary_person:'p1',recurring:0,opt_out:0,dnc:0,
      history:[{year:2025,giving:600}],people:[{id:'p1',name:'Demo member'}],gifts:[],
      activities:[{kind:'note',created:'2026-11-15',actor:'avery',note:'<script>unsafe()</script>'}]};
    else if(url==='/api/activity'||url==='/api/update')data={saved:true};
    else throw Error('Unexpected daily API call: '+url);
    return {ok:true,json:async()=>data};
  }});
for(const file of ['analytics.js','donation-value.js','workspace.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'web',file),'utf8'),context);
const app=fs.readFileSync(path.join(__dirname,'web/app.js'),'utf8');vm.runInContext(app.slice(0,app.lastIndexOf('(async()=>')),context);
const run=code=>vm.runInContext(code,context);
const noResearch=markup=>assert.doesNotMatch(markup,/bootstrap|cross.validation|restricted boosting|logistic|manifest|confidence interval|selection metric|expected revenue/i);
(async()=>{
  run("state.user={id:'boss',name:'Manager',role:'manager'};");
  await run('load()');
  assert.deepEqual(requests.map(r=>r.url),['/api/workspace','/api/staff']);
  run('workHome()');
  noResearch(get('#content').innerHTML);
  assert.match(get('#content').innerHTML,/What’s next today/);
  assert.match(get('#content').innerHTML,/Follow-ups/);
  assert.doesNotMatch(get('#content').innerHTML,/\$34,300/);
  run("workState.owner='unassigned';workProspects();");
  assert.match(get('#work-list').innerHTML,/Lake household/);
  assert.doesNotMatch(get('#work-list').innerHTML,/River household/);
  run("Object.assign(workState,{owner:'',status:'needs-details'});drawWorkList();");
  assert.match(get('#work-list').innerHTML,/Lake household/);
  run("workState.status='';workProspects(true);");
  assert.match(get('#work-list').innerHTML,/Hill household/);
  assert.doesNotMatch(get('#work-list').innerHTML,/River household/);
  run("workState.search='nothing-matches';drawWorkList(true);");
  assert.match(get('#work-list').innerHTML,/No households here yet/);
  run("state.user={id:'avery',name:'Avery',role:'fundraiser'};state.view='home';shell();");
  assert.doesNotMatch(get('#app').innerHTML,/Analysis reference|System history|Upload updates|Manager tools|data-view="team"/);
  assert.match(get('#app').innerHTML,/Today/);assert.match(get('#app').innerHTML,/Households/);
  run("state.view='household';state.householdId='h1';");await run("household('h1')");
  let detail=get('#content').innerHTML;noResearch(detail);
  assert.match(detail,/Direct giving/);assert.match(detail,/Other credited giving/);
  assert.match(detail,/value="contacted" disabled/);
  assert.match(detail,/&lt;script&gt;unsafe\(\)&lt;\/script&gt;/);
  assert.doesNotMatch(detail,/<script>unsafe/);
  get('#work-note').value='Please review before follow-up.';get('#work-outcome').value='note';
  run('render=()=>{};');
  await get('#work-note-form').onsubmit({preventDefault(){}});
  const note=requests.find(r=>r.url==='/api/activity');assert.equal(JSON.parse(note.options.body).kind,'note');
  run("state.user={id:'analyst',name:'Analyst',role:'analyst'};");await run("household('h1')");
  detail=get('#content').innerHTML;assert.doesNotMatch(detail,/<form id="work-note-form"/);assert.match(detail,/read-only access/);
  run("state.user={id:'boss',name:'Manager',role:'manager'};state.view='team';workTeam();");
  assert.match(get('#content').innerHTML,/Assign households/);noResearch(get('#content').innerHTML);
  console.log('Staff workspace checks passed: light API load, role navigation, task filters, follow-ups, safe notes, contact guards and credit labels.');
})().catch(error=>{console.error(error);process.exitCode=1;});
