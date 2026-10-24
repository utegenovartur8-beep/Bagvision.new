/* Real templates/handlers and service snapshots. DOM stub; NOT browser/layout/cloud. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
let count=0;
function environment(fixture){
 const html={},nodes=new Map(),events={};const node=()=>({innerHTML:'',value:'',textContent:'',hidden:false,open:false,dataset:{},classList:{toggle(){}},addEventListener(){},showModal(){},close(){},scrollIntoView(){}});
 const ctx={fixture:structuredClone(fixture),html,URL,AbortSignal,console,crypto:require('node:crypto').webcrypto,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll:()=>[],addEventListener:(type,fn)=>events[type]=fn,body:node()}};
 vm.createContext(ctx);vm.runInContext(source,ctx);vm.runInContext('mode=fixture.mode;session={mode,role:mode==="admin"?"staff":"passenger"};state=fixture.state;setHTML=(s,h)=>html[s]=h;',ctx);
 return {ctx,html,nodes,events,run:s=>vm.runInContext(s,ctx)};
}
for(const fixture of fixtures){
 const env=environment(fixture);env.run('selectedBag=state.bags[0]?.id||null;update();');
 const html=Object.values(env.html).join('');assert.doesNotMatch(html,/undefined|<script>/,fixture.name);
 if(fixture.mode==='user'){
  assert.doesNotMatch(html,/data-action="observe"|data-employee=|data-action="settings"|data-ticket-action=/,'User cannot see staff controls');
  if(fixture.name.startsWith('empty'))assert.match(html,/Добавить свой багаж/);
  if(fixture.name.startsWith('ranked')){assert.match(html,/Это моя сумка/);assert.match(html,/Моей сумки нет среди вариантов/);assert.doesNotMatch(html,/На борту/);}
  if(fixture.name.startsWith('ticket-open')){assert.match(html,/передана в центр поиска/);assert.doesNotMatch(html,/Специалист проверяет/);}
  if(fixture.name.startsWith('working'))assert.match(html,/Специалист проверяет вашу заявку/);
  if(fixture.name.startsWith('selected'))assert.match(html,/Отметок маршрута пока нет/);
  if(fixture.name.startsWith('b-user'))assert.match(html,/Отклонение маршрута/);
  if(fixture.name.startsWith('aircraft_a'))assert.match(html,/Багаж на борту/);
 }else{
  assert.match(html,/Заявки на поиск/);
  const completed=fixture.state.alerts.filter(a=>a.kind==='identity'&&a.state==='closed');
  for(const task of completed)assert.ok(!env.html['#task-summary'].includes(`data-alert="${task.id}"`));
 }
 count++;
}
// Weak scores and full-frame features remain actionable only by explicit choice.
for(const reason of ['low_similarity','object_not_found','multiple_objects','empty_index']){
 const fixture=structuredClone(fixtures.find(f=>f.name==='ranked-user'));
 const q=fixture.state.queries[0];q.reason=reason;q.result='unknown';
 q.candidates=q.candidates.map((c,i)=>({...c,score:.35-i*.02}));
 if(reason==='empty_index'||reason==='multiple_objects')q.candidates=[];
 q.selection_required=reason==='multiple_objects';
 const env=environment(fixture);env.run('selectedBag=state.bags[0].id;update();');
 const content=env.html['#user-content'];
 assert.match(content,reason==='empty_index'?/Каталог пока не готов/:reason==='multiple_objects'?/Выберите сумку на фото/:/Похожие сумки/);
 assert.equal((content.match(/data-candidate-id=/g)||[]).length,q.candidates.length);
 if(reason==='low_similarity')assert.match(content,/Точного совпадения может не быть/);
 if(reason==='object_not_found')assert.match(content,/признакам полного кадра/);
 assert.match(content,/data-action="create-ticket"/);
}
// A confirmed sighting on the wrong aircraft is not successful boarding on the assigned flight.
{
 const env=environment(fixtures.find(f=>f.name==='ranked-user'));
 const wrong=env.run("userRoute({flight:'BV101',observations:[{zone:'aircraft_b',ts:1}],alerts:[]})");
 assert.match(wrong,/Багаж обнаружен на другом борту/);assert.doesNotMatch(wrong,/<h3>Багаж на борту<\/h3>/);
 const right=env.run("userRoute({flight:'BV101',observations:[{zone:'aircraft_a',ts:1}],alerts:[]})");
 assert.match(right,/<h3>Багаж на борту<\/h3>/);
}
(async()=>{
 const a=environment(fixtures.find(f=>f.name==='ranked-user')),b=environment(fixtures.find(f=>f.name==='ranked-admin'));
 a.run('chooseMode();');assert.equal(b.run('mode'),'admin','Mode switch in one tab cannot mutate another runtime');
 assert.match(a.nodes.get('#main').innerHTML,/data-mode="user"/);assert.match(a.nodes.get('#main').innerHTML,/data-mode="admin"/);
 a.run("mode='user';state=fixture.state;selectedBag=state.bags[0].id;");a.ctx.calls=[];
 a.run('api=(path,payload)=>{calls.push({path,payload});return new Promise(resolve=>globalThis.finish=resolve);};refresh=async()=>{};toast=()=>{};');
 const button={dataset:{action:'create-ticket',query:a.ctx.fixture.state.queries[0].id},disabled:false};
 a.nodes.set('#ticket-description',{value:'Black backpack'});
 const first=a.events.click({target:{closest:()=>button}});await a.events.click({target:{closest:()=>button}});assert.equal(a.ctx.calls.length,1);assert.equal(a.ctx.calls[0].path,'/api/user/tickets');a.ctx.finish({number:'00001'});await first;
 // An old response, even after switching away and back to the same mode,
 // cannot show a toast, refresh the new view, or unlock its in-flight action.
 const race=environment(fixtures.find(f=>f.name==='ranked-user'));race.ctx.toasts=[];race.ctx.refreshes=0;
 race.run("api=()=>new Promise(resolve=>globalThis.complete=resolve);toast=message=>toasts.push(message);refresh=async()=>{refreshes++;};");
 const oldButton={dataset:{action:'create-ticket',query:race.ctx.fixture.state.queries[0].id},disabled:false};race.nodes.set('#ticket-description',{value:'Test description'});
 const old=race.events.click({target:{closest:()=>oldButton}});
 race.run('chooseMode()');await race.run("setMode('admin')");await race.run("setMode('user')");race.run('busy=true');
 const refreshes=race.ctx.refreshes;race.ctx.complete({number:'old'});await old;
 assert.equal(race.run('busy'),true);assert.equal(race.ctx.toasts.length,0);assert.equal(race.ctx.refreshes,refreshes);
 console.log(`OK: ${count} product snapshots, isolated mode runtimes, ticket double-click, private views, manual selection and factual route states. No browser used.`);
})().catch(e=>{console.error(e);process.exitCode=1;});
