/* Runs actual UI handlers with a minimal DOM substitute. No browser or layout test. */
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const script=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
function environment(fixture){
 const nodes=new Map(),handlers={},rendered={};
 const node=()=>({innerHTML:'',value:'',disabled:false,classList:{toggle(){}},addEventListener(){}});
 const memory=new Map();
 const sandbox={fixture,rendered,console,crypto:require('node:crypto').webcrypto,URL,AbortSignal,setTimeout:()=>0,clearTimeout(){},setInterval(){},sessionStorage:{getItem:key=>memory.get(key)||null,setItem:(key,value)=>memory.set(key,value),removeItem:key=>memory.delete(key)},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s)},querySelectorAll:()=>[],addEventListener:(type,fn)=>handlers[type]=fn,body:node()}};
 vm.createContext(sandbox);vm.runInContext(script,sandbox);
 vm.runInContext('state=fixture.state;session=fixture.session;setHTML=(selector,html)=>rendered[selector]=html;',sandbox);
 return {sandbox,handlers,nodes,rendered,memory};
}
async function main(){
 const ambiguous=fixtures.find(f=>f.name==='ambiguous-staff');
 const env=environment(ambiguous);
 const alert=ambiguous.state.alerts.find(a=>a.kind==='identity');
 vm.runInContext(`selectedAlert=${JSON.stringify(alert.id)};update();`,env.sandbox);
 let html=env.rendered['#alert-detail'];
 assert.match(html,/<option value="">Выберите проверенную сумку<\/option>/);
 assert.doesNotMatch(html,/<option value="DEMO-\d+" selected/);
 assert.match(html,/data-focus="employee-confirm" disabled/);
 await env.handlers.change({target:{id:'candidate-select',value:'DEMO-005'}});
 assert.doesNotMatch(env.rendered['#alert-detail'],/data-focus="employee-confirm" disabled/);
 vm.runInContext('state.demo.clock+=2;update();',env.sandbox);
 html=env.rendered['#alert-detail'];
 assert.match(html,/<option value="DEMO-005" selected/);
 assert.doesNotMatch(html,/data-focus="employee-confirm" disabled/);
 vm.runInContext('selectedAlert=null;update();',env.sandbox);
 vm.runInContext(`selectedAlert=${JSON.stringify(alert.id)};update();`,env.sandbox);
 assert.match(env.rendered['#alert-detail'],/<option value="DEMO-005" selected/);
 const missing=fixtures.find(f=>f.name==='missing-stage-staff');
 const noteEnv=environment(missing);
 const missingAlert=missing.state.alerts.find(a=>a.kind==='missing');
 vm.runInContext(`selectedAlert=${JSON.stringify(missingAlert.id)};update();`,noteEnv.sandbox);
 noteEnv.handlers.input({target:{id:'resolution-note',value:'Проверили <бирку> и фотографии'}});
 vm.runInContext('state.demo.clock+=2;update();',noteEnv.sandbox);
 assert.match(noteEnv.rendered['#alert-detail'],/>Проверили &lt;бирку&gt; и фотографии<\/textarea>/);
 const restored=environment(fixtures.find(f=>f.name==='restored-passenger'));
 vm.runInContext("selectedBag='DEMO-001';update();",restored.sandbox);
 assert.doesNotMatch(restored.rendered['#workspace-main'],/workspace-warning/);
 assert.doesNotMatch(restored.rendered['#workspace-main'],/Остаётся закрыть|Предупреждение ожидает закрытия|Проверьте кандидатов|Отметьте объект/);
 assert.doesNotMatch(restored.rendered['#workspace-main'],/<h3>Отклонение маршрута/);
 // An identity warning intentionally leads the list: route title and copy must stay related.
 const wrong=environment(fixtures.find(f=>f.name==='wrong-passenger'));
 const route=wrong.sandbox.fixture.state.alerts.find(a=>a.kind==='route');
 wrong.sandbox.fixture.state.alerts.unshift({...route,id:'identity-first',kind:'identity',reason:'Проверьте кандидатов. Отметьте объект как неизвестный.'});
 vm.runInContext(`selectedBag=${JSON.stringify(route.bag_id)};update();`,wrong.sandbox);
 assert.match(wrong.rendered['#workspace-main'],/Отклонение маршрута/);
 assert.doesNotMatch(wrong.rendered['#workspace-main'],/Проверьте кандидатов|Отметьте объект/);
 const staff=environment(fixtures.find(f=>f.name==='ambiguous-staff'));
 const identity=staff.sandbox.fixture.state.alerts.find(a=>a.kind==='identity');
 vm.runInContext(`selectedAlert=${JSON.stringify(identity.id)};update();`,staff.sandbox);
 assert.match(staff.rendered['#alert-detail'],/Требуется подтверждение/);
 assert.match(staff.rendered['#alert-detail'],/не означает вероятность правильного ответа/);
 // New bag selection survives VM reload and is isolated by role/owner.
 vm.runInContext("selectBag('chosen-bag');selectedBag=null;selectedBag=savedBag();",env.sandbox);
 assert.equal(vm.runInContext('selectedBag',env.sandbox),'chosen-bag');
 vm.runInContext("mode='user';session={role:'passenger'};",env.sandbox);
 assert.equal(vm.runInContext('savedBag()',env.sandbox),null);
 // Old visible buttons cannot apply to another selected warning.
 staff.sandbox.requests=[];vm.runInContext('api=async(path,payload)=>{requests.push({path,payload});return {};};toast=()=>{};',staff.sandbox);
 const stale={dataset:{employee:'unknown',alertId:'stale-alert'},disabled:false};
 await staff.handlers.click({target:{closest:()=>stale}});
 assert.equal(staff.sandbox.requests.length,0);
 // Two clicks while a request is pending send exactly one event.
 vm.runInContext(`reviewDraft(${JSON.stringify(identity.id)}).bagId='DEMO-005';`,staff.sandbox);
 vm.runInContext('api=(path,payload)=>{requests.push({path,payload});return new Promise(resolve=>globalThis.finish=resolve);};refresh=async()=>{};',staff.sandbox);
 const confirm={dataset:{employee:'confirm',alertId:identity.id},disabled:false};
 const first=staff.handlers.click({target:{closest:()=>confirm}});
 await staff.handlers.click({target:{closest:()=>confirm}});
 assert.equal(staff.sandbox.requests.length,1);staff.sandbox.finish({});await first;
 // Repeated submit events (including Enter) do not run a second image/API operation.
 const registration=environment(fixtures.find(f=>f.name==='registration-passenger'));
 const submitButton={innerHTML:'Зарегистрировать',disabled:false},formError={textContent:''};
 const form={id:'register-form',isConnected:true,dataset:{},elements:{images:{files:[{}]}},querySelector:selector=>selector==='[type="submit"]'?submitButton:formError};
 registration.nodes.set('#modal',{close(){}});
 registration.sandbox.requests=[];
 registration.sandbox.FormData=class{get(key){return key==='name'?'New bag':'BV101';}};
 vm.runInContext('readFiles=async()=>[{}];api=(path,payload)=>{requests.push({path,payload});return new Promise(resolve=>globalThis.finish=resolve);};refresh=async()=>{};toast=()=>{};',registration.sandbox);
 const submitted=registration.handlers.submit({target:form,preventDefault(){}});
 await registration.handlers.submit({target:form,preventDefault(){}});
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(registration.sandbox.requests.length,1);
 registration.sandbox.finish({bag_id:'created-bag'});await submitted;
 assert.equal(form.dataset.busy,'false');assert.equal(submitButton.disabled,false);
 assert.equal(vm.runInContext('savedBag()',registration.sandbox),'created-bag');
 // Empty optional name still sends a valid, stable server-side name.
 registration.sandbox.FormData=class{get(key){return key==='name'?'':'BV101';}};
 form.dataset={};
 registration.sandbox.requests=[];
 vm.runInContext('api=async(path,payload)=>{requests.push({path,payload});return {bag_id:"default-name-bag"};};',registration.sandbox);
 await registration.handlers.submit({target:form,preventDefault(){}});
 const defaultName=registration.sandbox.requests[0].payload.name;
 assert.ok(typeof defaultName==='string'&&defaultName.trim().length>=2&&defaultName.length<=80);
 console.log('OK: 11 UI regression groups, including valid optional name, repeated submit and employee double click. No browser used.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
