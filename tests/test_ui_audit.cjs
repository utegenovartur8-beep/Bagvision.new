/* Runs actual UI handlers with a minimal DOM substitute. No browser or layout test. */
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const script=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
function environment(fixture){
 const nodes=new Map(),handlers={},rendered={};
 const node=()=>({innerHTML:'',value:'',disabled:false,classList:{toggle(){}},addEventListener(){}});
 const sandbox={fixture,rendered,console,URL,AbortSignal,setTimeout:()=>0,clearTimeout(){},setInterval(){},sessionStorage:{getItem:()=>null},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s)},querySelectorAll:()=>[],addEventListener:(type,fn)=>handlers[type]=fn,body:node()}};
 vm.createContext(sandbox);vm.runInContext(script,sandbox);
 vm.runInContext('state=fixture.state;session=fixture.session;setHTML=(selector,html)=>rendered[selector]=html;',sandbox);
 return {sandbox,handlers,nodes,rendered};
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
 assert.equal(env.nodes.get('#alert-detail [data-employee="confirm"]').disabled,false);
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
 assert.match(restored.rendered['#passenger-data'],/Предупреждение ожидает закрытия/);
 assert.doesNotMatch(restored.rendered['#passenger-data'],/<h3>Отклонение маршрута/);
 console.log('OK: 4 UI regression scenarios (explicit choice, retained choice, retained note, restored passenger status); no browser used.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
