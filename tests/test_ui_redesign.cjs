// State/handler checks for the redesign. No browser, layout or live cloud used.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
function setup(fixture){
 const nodes=new Map(),events={},html={};
 const node=()=>({innerHTML:'',textContent:'',value:'',hidden:false,open:false,classList:{toggle(){}},addEventListener(){},showModal(){this.open=true;},close(){this.open=false;}});
 const context={fixture:structuredClone(fixture),html,URL,AbortSignal,console,crypto:require('node:crypto').webcrypto,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},document:{querySelector:key=>{if(!nodes.has(key))nodes.set(key,node());return nodes.get(key);},querySelectorAll:()=>[],addEventListener:(type,fn)=>events[type]=fn,body:node()}};
 vm.createContext(context);vm.runInContext(source,context);vm.runInContext('session=fixture.session;state=fixture.state;setHTML=(key,value)=>html[key]=value;',context);
 return {context,nodes,events,run:code=>vm.runInContext(code,context)};
}
(async()=>{
 const demo=setup(fixtures.find(f=>f.name==='initial-passenger'));
 demo.run('selectedBag=state.bags[0].id;update();');
 assert.doesNotMatch(demo.context.html['#workspace-main'],/<img\b/,'Demo record must not request an illustration');
 assert.match(demo.context.html['#workspace-main'],/Демонстрационная запись/);
 assert.match(demo.run('lastStamp(state.bags[0])'),/сценарий/);
 assert.doesNotMatch(demo.run('lastStamp(state.bags[0])'),/с назад|мин назад/,'Scenario time must not look like a live update');
 const empty=setup(fixtures.find(f=>f.name==='initial-passenger'));
 empty.run('state.bags=[];state.alerts=[];state.actions=[];state.observations=[];update();');
 assert.match(empty.context.html['#workspace-heading'],/Каталог/);
 assert.equal((empty.context.html['#workspace-main'].match(/data-action="register"/g)||[]).length,1,'Empty state has one primary next step');
 const staff=setup(fixtures.find(f=>f.name==='ambiguous-staff'));
 staff.run('update();');assert.match(staff.context.html['#workspace-main'],/Выберите объект|Каталог пока пуст/);assert.equal(staff.context.html['#alert-detail'],'');
 const identity=staff.context.fixture.state.alerts.find(a=>a.kind==='identity');
 staff.run(`selectedAlert=${JSON.stringify(identity.id)};update();`);
 assert.equal(staff.run(`reviewDraft(${JSON.stringify(identity.id)}).bagId`),'');
 assert.doesNotMatch(staff.context.html['#alert-detail'],/<img\b/,'Scenario comparison must also hide generated images');
 assert.match(staff.context.html['#alert-detail'],/data-focus="employee-confirm" disabled/);
 const real=setup(fixtures.find(f=>f.name==='registration-passenger'));
 const bag=real.context.fixture.state.bags.find(b=>!b.demo),photo=bag.photos[0];
 real.run(`selectedBag=${JSON.stringify(bag.id)};update();`);
 assert.ok(real.context.html['#workspace-main'].includes('data-photo-id="'+photo+'"'),'An uploaded photo remains visible');
 real.events.error({target:{id:'',tagName:'IMG',dataset:{photoId:photo}}});
 assert.ok(real.run(`failedPhotos.has(${JSON.stringify(photo)})`));
 assert.match(real.context.html['#workspace-main'],/data-retry-photo/);
 real.run('refresh=async()=>{};');
 await real.events.click({target:{closest:()=>({dataset:{retryPhoto:photo}})}});
 assert.equal(real.run(`failedPhotos.has(${JSON.stringify(photo)})`),false);
 assert.match(real.context.html['#workspace-main'],/retry=1/,'Retry creates a fresh request, without changing the photo');
 const wrong=setup(fixtures.find(f=>f.name==='wrong-passenger'));
 const alert=wrong.context.fixture.state.alerts.find(a=>a.kind==='route');
 wrong.run(`selectedBag=${JSON.stringify(alert.bag_id)};update();`);
 assert.doesNotMatch(wrong.context.html['#workspace-main'],/Сотрудник проверяет маршрут/,'Unclaimed task is not described as in progress');
 assert.match(wrong.context.html['#workspace-main'],/Назначена:|Обнаружена:/);
 // Completed identity checks must not appear in the actionable queue.
 wrong.run(`state.alerts.push({id:'done-identity',kind:'identity',state:'open',restored:1});update();`);
 assert.doesNotMatch(wrong.context.html['#task-summary'],/done-identity|Сумка подтверждена/);
 const unavailable=setup(fixtures.find(f=>f.name==='initial-passenger'));
 unavailable.run('mode="admin";state=null;renderShell();api=async()=>{throw new Error("Нет соединения");};');
 await unavailable.run('refresh();');
 assert.match(unavailable.context.html['#main'],/data-action="retry"/);
 unavailable.run('api=async()=>fixture.state;');await unavailable.run('refresh();');
 assert.ok(unavailable.context.html['#workspace-heading'].includes('Каталог'),'Successful retry restores the view');
 console.log('OK: demo media suppressed, real photos/retry preserved, explicit candidate selection, completed checks excluded, empty/error recovery. No browser used.');
})().catch(error=>{console.error(error);process.exitCode=1;});
