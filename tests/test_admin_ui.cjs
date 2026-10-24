/* Actual fetch wrapper and form handler in a DOM stub. Not a browser test. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8')),fixture=fixtures.find(f=>f.mode==='admin');
const source=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
const nodes=new Map(),events={},requests=[],replies=[];
const node=()=>({innerHTML:'',textContent:'',hidden:false,open:false,dataset:{},contains:()=>false,querySelectorAll:()=>[],classList:{toggle(){}},addEventListener(){}});
const ctx={fixture,AbortSignal,URL,console,crypto:require('node:crypto').webcrypto,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},
 FormData:class{constructor(form){this.form=form;}get(key){return this.form.fields[key];}},
 document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll:()=>[],addEventListener:(k,v)=>events[k]=v,body:node()},
 fetch:async(path,options)=>{requests.push({path,...options});const next=replies.shift();if(next instanceof Error)throw next;if(!next)throw Error('Missing fake response');return {ok:next.status<400,status:next.status,json:async()=>next.data};}};
vm.createContext(ctx);vm.runInContext(source,ctx);
const run=s=>vm.runInContext(s,ctx);
function form(){const button={disabled:false,innerHTML:'Войти',textContent:''},error={textContent:''};return {id:'admin-login-form',isConnected:true,dataset:{},fields:{password:'Тестовый-пароль-кириллица'},button,error,reset(){this.resetCalled=true;},querySelector:s=>s==='.form-error'?error:button};}
(async()=>{
 run("mode='admin';setHTML=(s,h)=>document.querySelector(s).innerHTML=h;renderShell=()=>{needsShell=false;};update=()=>{};");
 replies.push({status:401,data:{error:'Требуется вход администратора.'}});await run('refresh()');
 assert.match(nodes.get('#main').innerHTML,/Вход администратора/);assert.equal(run('disconnected'),false);assert.match(nodes.get('#connection').innerHTML,/Подключено/);
 const missing=form();replies.push({status:404,data:{error:'Метод не найден.'}});await events.submit({target:missing,preventDefault(){}});
 assert.match(missing.error.textContent,/HTTP 404.*Перезапустите/);assert.equal(run('disconnected'),false);assert.ok(!missing.resetCalled);
 const request=requests.at(-1);assert.equal(request.path,'/api/admin/login');assert.equal(request.method,'POST');assert.equal(request.credentials,'same-origin');assert.equal(request.cache,'no-store');assert.deepEqual(JSON.parse(request.body),{password:missing.fields.password});
 const wrong=form();replies.push({status:401,data:{error:'Неверный пароль.'}});await events.submit({target:wrong,preventDefault(){}});assert.equal(wrong.error.textContent,'Неверный пароль.');assert.ok(!wrong.resetCalled);assert.equal(run('disconnected'),false);
 const good=form();replies.push({status:200,data:{admin:true}},{status:200,data:fixture.state});await events.submit({target:good,preventDefault(){}});assert.ok(good.resetCalled);assert.equal(run('state.mode'),'admin');assert.equal(run('disconnected'),false);
 replies.push(new Error('network blocked'));await assert.rejects(run("api('/api/state')"));assert.equal(run('disconnected'),true);assert.match(nodes.get('#connection').innerHTML,/Нет соединения/);
 replies.push({status:503,data:{error:'Временно недоступно'}});await assert.rejects(run("api('/api/state')"));assert.equal(run('disconnected'),false);
 // A rejected request from an abandoned view must not mark the new view offline.
 ctx.fetch=()=>new Promise((resolve,reject)=>ctx.rejectOld=reject);
 const late=run("api('/api/state')");run("chooseMode();mode='admin';connection(true)");ctx.rejectOld(new Error('late network failure'));
 await assert.rejects(late);assert.equal(run('disconnected'),false);
 console.log('OK: admin form URL/POST/UTF-8 JSON, 401/404/503 stay connected, network failure is offline, fields retained. DOM stub only.');
})().catch(e=>{console.error(e);process.exitCode=1;});
