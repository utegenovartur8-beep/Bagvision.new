/* Actual templates and delegated actions; DOM simulated, not a browser/layout check. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8')),fixture=fixtures.find(f=>f.name==='sort-user');
const source=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
const html={},nodes=new Map(),events={};const node=()=>({innerHTML:'',textContent:'',value:'',dataset:{},hidden:false,open:false,classList:{toggle(){}},addEventListener(){},showModal(){this.open=true;},close(){this.open=false;}});
const context={fixture:structuredClone(fixture),html,console,URL,AbortSignal,crypto:require('node:crypto').webcrypto,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll:()=>[],addEventListener:(k,v)=>events[k]=v,body:node()}};
vm.createContext(context);const run=s=>vm.runInContext(s,context);run(source);run("mode='user';state=fixture.state;selectedBag=state.bags[0].id;setHTML=(s,h)=>html[s]=h;");
(async()=>{
 // A newer unconfirmed search cannot replace the stable binding or tracking screen.
 run("state.queries.push({...state.queries[0],id:'new-search',created:Date.now()/1000+10,selected:null,route:null});userWorkspace()");
 assert.match(html['#user-content'],/На сортировке/);assert.match(html['#user-content'],/Последнее подтверждённое наблюдение/);
 assert.doesNotMatch(html['#user-content'],/data-candidate-id|data-action="prepare-personal-delete"|Ранжирование признаков/);
 assert.match(html['#user-content'],/data-action="open-personal-search"/);
 run('personalDetails(selectedBag)');assert.match(nodes.get('#modal-content').innerHTML,/Удалить из моего багажа/);
 const own=fixture.state.bags[0].id;
 await events.click({target:{closest:()=>({dataset:{action:'prepare-personal-delete',personal:own}})}});
 assert.match(nodes.get('#modal-content').innerHTML,/Запись в общем каталоге сохранится/);
 // Delete waits for server success; then stale snapshots cannot resurrect the card.
 context.calls=[];run("api=(path,payload)=>{calls.push({path,payload});return new Promise(resolve=>globalThis.finish=resolve);};refresh=async()=>{};toast=()=>{};");
 const button={dataset:{action:'delete-personal',personal:own},disabled:false};
 const first=events.click({target:{closest:()=>button}});await events.click({target:{closest:()=>button}});
 assert.equal(run('state.bags.length'),1);assert.equal(context.calls.length,1);assert.equal(context.calls[0].path,'/api/user/delete');context.finish({ok:true});await first;
 assert.equal(run('state.bags.length'),0);assert.match(html['#user-content'],/Добавьте свой багаж/);assert.equal(run('removedPersonal.has('+JSON.stringify(own)+')'),true);
 console.log('OK: stable trip after a new search, private delete only in details, explicit server-confirmed deletion, double click and empty state. DOM simulated.');
})().catch(e=>{console.error(e);process.exitCode=1;});
