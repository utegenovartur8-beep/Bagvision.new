// Real browser + two tabs + actual FastAPI routes over stdio. No live-site writes.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),readline=require('node:readline');
const {spawn}=require('node:child_process');
const ROOT=path.resolve(__dirname,'..');
const playwrightPath=path.join(ROOT,'.tools/pitch-browser/node_modules/playwright');
const {chromium}=require(fs.existsSync(playwrightPath)?playwrightPath:'playwright');
// Keep failed runs separate from older successful screenshots/reports.
const output=path.join(ROOT,'data/pitch-screenshots',new Date().toISOString().replace(/[.:]/g,'-')+'-'+process.pid);fs.mkdirSync(output,{recursive:true});
fs.writeFileSync(path.join(output,'report.json'),JSON.stringify({ok:false,status:'running',scope:'Browser check not completed'})+'\n');
const child=spawn(path.join(ROOT,'.venv/bin/python'),['-u',path.join(__dirname,'pitch_browser_bridge.py'),...process.argv.slice(2)],{cwd:ROOT,stdio:['pipe','pipe','inherit'],env:process.env});
let sequence=0;const pending=new Map();
readline.createInterface({input:child.stdout}).on('line',line=>{try{const message=JSON.parse(line),task=pending.get(message.id);if(task){pending.delete(message.id);message.error?task.reject(new Error('Bridge: '+message.error)):task.resolve(message.result);}}catch{for(const task of pending.values())task.reject(new Error('Invalid test bridge response'));}});
child.on('exit',code=>{for(const task of pending.values())task.reject(new Error('Test bridge exited: '+code));pending.clear();});
function rpc(message){return new Promise((resolve,reject)=>{const id=++sequence;pending.set(id,{resolve,reject});child.stdin.write(JSON.stringify({...message,id})+'\n');});}
const base='https://bagvision-pitch.test';const errors=[],screenshots=[];
async function routeContext(context){
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.origin!==base){await route.abort();return;}
  const result=await rpc({path:url.pathname+url.search,method:request.method(),headers:await request.allHeaders(),body:request.postDataBuffer()?.toString('base64')||''});
  await route.fulfill({status:result.status,headers:result.headers,body:Buffer.from(result.body,'base64')});
 });
 context.on('page',page=>page.on('pageerror',error=>errors.push(error.message)));
}
async function screenshot(page,name,fullPage=false){
 const file=path.join(output,name);await page.screenshot({path:file,fullPage,animations:'disabled'});screenshots.push(name);
}
async function noOverflow(page){const size=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));assert.ok(size.scroll<=size.width+1,JSON.stringify(size));}
async function doubleClick(page,selector){await page.locator(selector).evaluate(el=>{el.click();el.click();});}
async function submitTwice(page,id){await page.locator(id).evaluate(form=>{form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));form.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));});}
// Browser camera simulation from an explicitly supplied test image, never a physical camera.
async function fakeCamera(page,jpeg){
 await page.evaluate(async jpeg=>{
  const image=new Image();image.src='data:image/jpeg;base64,'+jpeg;await image.decode();
  const canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;canvas.getContext('2d').drawImage(image,0,0);
  globalThis.testCamera={requests:[],tracks:[]};
  Object.defineProperty(navigator,'mediaDevices',{configurable:true,value:{getUserMedia:async constraints=>{
   testCamera.requests.push(constraints);const stream=canvas.captureStream(10);testCamera.tracks.push(...stream.getTracks());return stream;
  }}});
 },jpeg);
}
async function cameraPhoto(page,jpeg){
 await fakeCamera(page,jpeg);await page.locator('[data-action="take-photo"]').click();
 await page.locator('[data-camera-action="shoot"]').waitFor();await page.locator('[data-camera-action="shoot"]').click();
 await page.locator('[data-camera-action="use"]').waitFor();
 assert.equal(await page.evaluate(()=>testCamera.tracks.every(track=>track.readyState==='ended')),true,'Tracks must stop before image confirmation');
 assert.equal(await page.evaluate(()=>testCamera.requests.every(c=>c.audio===false&&c.video.facingMode.ideal==='environment')),true);
 await page.locator('[data-camera-action="use"]').click();assert.equal(await page.locator('#camera-dialog').isVisible(),false);
}
let browser;
(async()=>{
 const files=await rpc({op:'fixtures'});
 browser=await chromium.launch({headless:true});
 const desktop=await browser.newContext({viewport:{width:1366,height:768},reducedMotion:'reduce'});await routeContext(desktop);
 const mobile=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,reducedMotion:'reduce'});await routeContext(mobile);
 const admin=await desktop.newPage(),a=await desktop.newPage(),b=await mobile.newPage();
 for(const page of [admin,a,b]){await page.goto(base+'/prototype');await page.locator('[data-mode="user"]').waitFor();await noOverflow(page);}
 await screenshot(admin,'00-mode-laptop.png');await screenshot(b,'01-mode-phone.png',true);
 await admin.locator('[data-mode="admin"]').click();await admin.locator('[name="password"]').fill('isolated-wrong-password');await admin.locator('#admin-login-form [type="submit"]').click();
 await admin.waitForFunction(()=>document.querySelector('#admin-login-form .form-error')?.textContent.includes('Неверный пароль'));
 assert.match(await admin.locator('#connection').textContent(),/Подключено/);
 await admin.locator('[name="password"]').fill(files.admin_password);await admin.locator('#admin-login-form [type="submit"]').click();
 await admin.waitForFunction(()=>state?.mode==='admin');assert.equal(await admin.evaluate(()=>state.bags.length),0);
 await admin.locator('[data-action="register"]').first().click();await admin.locator('[name="name"]').fill('Рюкзак в каталоге');await admin.locator('[name="flight"]').selectOption('BV101');
 await cameraPhoto(admin,files.reference);assert.equal((await rpc({op:'stats'})).requests.catalog||0,0);
 await admin.locator('[name="images"]').setInputFiles({name:'second.jpg',mimeType:'image/jpeg',buffer:Buffer.from(files.reference,'base64')});
 await submitTwice(admin,'#register-form');await admin.waitForFunction(()=>state?.bags.length===1);
 const catalog=await admin.evaluate(()=>state.bags[0].id);await noOverflow(admin);await screenshot(admin,'02-catalog-laptop.png',true);
 for(const page of [a,b]){await page.locator('[data-mode="user"]').click();await page.waitForFunction(()=>state?.mode==='user');assert.equal(await page.evaluate(()=>state.bags.length),0);}
 assert.equal(await admin.locator('#mode-label').textContent(),'Администратор');
 assert.equal(await a.evaluate(()=>document.cookie.includes('bv_guest')||document.cookie.includes('bv_admin')),false,'Secrets are HttpOnly');
 const cookieA=(await desktop.cookies()).find(c=>c.name==='bv_guest').value,cookieB=(await mobile.cookies()).find(c=>c.name==='bv_guest').value;assert.notEqual(cookieA,cookieB);
 async function personal(page,jpeg,name){
  await page.locator('[data-action="register"]').first().click();await page.locator('[name="name"]').fill(name);
  await cameraPhoto(page,jpeg);assert.equal(await page.locator('[name="name"]').inputValue(),name);
  await submitTwice(page,'#register-form');await page.waitForFunction(()=>state?.bags.length===1);return page.evaluate(()=>state.bags[0].id);
 }
 const bagA=await personal(a,files.query,'Личная сумка A'),bagB=await personal(b,files.unknown||files.query,'Мой красный рюкзак с длинным названием для проверки экрана телефона');
 await a.evaluate(()=>refresh());assert.equal(await a.evaluate(()=>state.bags[0].id),bagA);assert.notEqual(bagA,bagB);
 const photoA=await a.evaluate(()=>state.bags[0].photos[0]);
 assert.equal(await b.evaluate(async id=>(await fetch('/api/user/bags/'+id)).status,bagA),404);
 assert.equal(await b.evaluate(async id=>(await fetch('/api/photos/'+id)).status,photoA),404);
 for(const page of [a,b]){await page.locator('[data-action="search-personal"].primary').click();await page.waitForFunction(()=>state?.queries.length>0);assert.equal(await page.evaluate(()=>state.queries[0].selected),null);}
 assert.equal(await a.locator('.search-candidate').count(),1,'Multiple views are one candidate');
 await noOverflow(a);await noOverflow(b);await screenshot(a,'03-search-laptop.png',true);await screenshot(b,'04-search-phone.png',true);
 await a.locator('.search-candidate .photo-zoom').first().focus();await a.keyboard.press('Enter');assert.equal(await a.locator('#photo-modal').isVisible(),true);await a.keyboard.press('Escape');
 // Explicit ROI: preview/cancel has no server effect; keyboard controls work on both viewports.
 for(const [page,label] of [[a,'laptop'],[b,'phone']]){
  const query=await page.evaluate(()=>state.queries[0].id);
  const before=(await rpc({op:'stats'})).requests.search;
  await page.locator('[data-action="choose-region"]').click();
  await page.waitForFunction(()=>!document.querySelector('.region-fields input').disabled);
  assert.equal(await page.locator('[data-region-use]').isDisabled(),true,'No automatic region choice');
  await page.keyboard.press('Escape');await page.waitForFunction(()=>!busy);
  assert.equal((await rpc({op:'stats'})).requests.search,before);
  await page.locator('[data-action="choose-region"]').click();
  const fields=page.locator('.region-fields input');
  await page.waitForFunction(()=>!document.querySelector('.region-fields input').disabled);
  await page.locator('.region-dialog details summary').click();
  for(let i=0;i<4;i++)await fields.nth(i).fill(String([0,0,100,100][i]));
  assert.equal(await page.locator('[data-region-use]').isDisabled(),false);
  await noOverflow(page);await screenshot(page,'region-'+label+'.png');
  await page.locator('[data-region-use]').click();await page.waitForFunction(()=>!busy);
  const after=await page.evaluate(()=>state.queries[0]);assert.equal(after.id,query);assert.deepEqual(after.source.region,[0,0,1,1]);
  assert.equal(await page.evaluate(()=>state.queries.length),1,'ROI does not duplicate queries');
 }
 await a.locator('[data-action="select-personal"]').click();await a.waitForFunction(()=>state?.queries.some(q=>q.selected));assert.match(await a.locator('#user-content').textContent(),/Отметок маршрута пока нет/);
 // An additional view stays on the same personal card and does not remove the binding.
 await a.locator('[data-action="personal-add-view"]').first().click();
 await a.locator('[name="images"]').setInputFiles({name:'extra-view.jpg',mimeType:'image/jpeg',buffer:Buffer.from(files.query,'base64')});
 await submitTwice(a,'#register-form');await a.waitForFunction(()=>state.bags[0].photos.length===2);
 assert.equal(await a.evaluate(()=>state.bags.length),1);assert.equal(await a.evaluate(()=>state.bags[0].id),bagA);assert.equal(await a.evaluate(()=>state.bags[0].link.catalog_id),catalog);
 await a.locator('[data-action="open-personal-search"]').click();await a.locator('[data-query-photo]').nth(1).click();await a.waitForFunction(()=>!busy);
 assert.equal(await a.evaluate(()=>state.bags[0].link.catalog_id),catalog);assert.equal(await a.locator('[data-action="select-personal"]').count(),0);
 await a.locator('[data-action="close-personal-search"]').click();
 await b.locator('#ticket-description').fill('Красный рюкзак, ни один вариант не принят');
 await b.locator('[data-action="search-personal"].primary').click();await b.waitForFunction(()=>!busy);assert.equal(await b.locator('#ticket-description').inputValue(),'Красный рюкзак, ни один вариант не принят','Draft survives blur and replacement after a real search');await doubleClick(b,'[data-action="create-ticket"]');await b.waitForFunction(()=>state?.tickets.length===1);
 await admin.evaluate(()=>refresh());assert.equal(await admin.locator('.ticket-admin').count(),1);
 const ticket=await b.evaluate(()=>state.tickets[0].id);
 await admin.locator('.ticket-admin summary').first().click();await admin.locator('[data-ticket-action="claim"]').click();await admin.waitForFunction(()=>state?.tickets[0]?.state==='working');
 await b.evaluate(()=>refresh());assert.match(await b.locator('.ticket-status').textContent(),/Специалист проверяет/);assert.equal(await a.evaluate(()=>state.tickets.length),0);
 await screenshot(admin,'05-tickets-laptop.png',true);await screenshot(b,'06-ticket-phone.png',true);
 await admin.locator(`[data-bag="${catalog}"]`).click();
 let routeId;
 for(const zone of ['checkin','sort','b','a','aircraft_a']){
  await admin.locator('[data-action="observe"]').click();await admin.locator('[name="zone"]').selectOption(zone);await admin.locator('[name="zone"]').focus();await admin.evaluate(()=>refresh());assert.equal(await admin.locator('[name="zone"]').inputValue(),zone);
  await admin.locator('[name="image"]').setInputFiles({name:'zone.jpg',mimeType:'image/jpeg',buffer:Buffer.from(files.query,'base64')});await submitTwice(admin,'#observe-form');
  await admin.waitForFunction(()=>Boolean(selectedAlert));const task=await admin.evaluate(()=>selectedAlert);
  assert.equal(await admin.locator('[data-employee="confirm"]').isDisabled(),true);
  if(zone==='a')assert.equal(await admin.locator('[data-employee="restore"]').isDisabled(),true);
  await admin.locator('#candidate-select').selectOption(catalog);await doubleClick(admin,'[data-employee="confirm"]');await admin.waitForFunction(()=>!busy);await a.waitForFunction(zone=>state?.bags[0]?.route?.observations[0]?.zone===zone,zone);
  assert.equal(await a.evaluate(()=>state.queries.find(q=>q.selected).route.observations[0].zone),zone);
  assert.equal(await admin.locator(`[data-alert="${task}"]`).count(),0);
  if(zone==='b'){routeId=await admin.evaluate(()=>state.alerts.find(t=>t.kind==='route'&&t.state!=='closed').id);assert.equal(await admin.locator('[data-employee="restore"]').isDisabled(),true);}
  if(zone==='a'){await admin.locator(`[data-employee="restore"][data-alert-id="${routeId}"]`).click();await admin.waitForFunction(()=>!busy);}
 }
 await a.reload();await a.waitForFunction(()=>state?.queries.some(q=>q.route?.observations[0]?.zone==='aircraft_a'));await noOverflow(a);await screenshot(a,'07-route-laptop.png',true);
 // Retract the latest boarding confirmation; polling must expose the previous valid event.
 const boarded=await admin.evaluate(()=>state.observations.find(o=>o.zone==='aircraft_a'&&o.result==='confirmed').id);
 const history=admin.locator(`[data-section="history-${catalog}"]`);if(!await history.evaluate(el=>el.open))await history.locator('summary').click();
 await admin.locator(`[data-action="correct-observation"][data-observation="${boarded}"]`).click();await admin.locator('[name="note"]').fill('Ошибочно подтверждённый снимок');await submitTwice(admin,'#correction-form');
 await a.waitForFunction(()=>state?.bags[0]?.route?.observations[0]?.zone==='a');assert.equal(await a.evaluate(()=>state.bags[0].link.catalog_id),catalog);await screenshot(a,'09-corrected-route.png',true);
 await b.reload();await b.waitForFunction(()=>state?.tickets.length===1);assert.equal(await b.evaluate(()=>state.bags[0].id),bagB);
 await admin.locator('#resolution-'+ticket).fill('Совпадение не подтверждено; нужен другой ракурс');await admin.locator('[data-ticket-action="close"]').click();await admin.waitForFunction(()=>state?.tickets[0]?.state==='closed');await b.evaluate(()=>refresh());assert.equal(await b.evaluate(()=>state.tickets[0].state),'closed');
 await b.locator('[data-action="personal-details"]').click();await b.locator('[data-action="prepare-personal-delete"]').click();
 await b.locator('#modal [data-action="close-modal"]').first().click();assert.equal(await b.evaluate(()=>state.bags.length),1,'Cancel preserves personal card');
 await b.locator('[data-action="personal-details"]').click();await b.locator('[data-action="prepare-personal-delete"]').click();await doubleClick(b,'[data-action="delete-personal"]');await b.waitForFunction(()=>state.bags.length===0);
 await admin.evaluate(()=>refresh());assert.equal(await admin.evaluate(()=>state.bags.length),1,'Personal removal preserves catalogue');assert.equal(await a.evaluate(()=>state.bags[0].link.catalog_id),catalog);
 // Actual multi-object branch, when the private diagnostic frame is present.
 if(files.multiple){
  const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});await routeContext(context);
  const c=await context.newPage();await c.goto(base+'/prototype');await c.locator('[data-mode="user"]').click();await c.waitForFunction(()=>state?.mode==='user');
  await c.locator('[data-action="register"]').first().click();await c.locator('[name="name"]').fill('Две сумки в кадре');
  await c.locator('[name="images"]').setInputFiles({name:'multiple.jpg',mimeType:'image/jpeg',buffer:Buffer.from(files.multiple,'base64')});await c.locator('#register-form [type="submit"]').click();await c.waitForFunction(()=>state?.bags.length===1);
  await c.locator('[data-action="search-personal"].primary').click();await c.waitForFunction(()=>state?.queries[0]?.selection_required);
  assert.equal(await c.locator('.search-candidate').count(),0);
  const qid=await c.evaluate(()=>state.queries[0].id);
  await c.locator('[data-action="choose-region"]').click();await c.waitForFunction(()=>!document.querySelector('.region-fields input').disabled);
  const canvas=c.locator('[data-region-canvas]'),bounds=await canvas.boundingBox();
  await canvas.tap({position:{x:bounds.width*.35,y:bounds.height*.5}});
  assert.equal(await c.locator('[data-region-use]').isDisabled(),false);await noOverflow(c);await screenshot(c,'08-multiple-phone.png');
  await c.locator('[data-region-use]').click();await c.waitForFunction(()=>!busy);assert.equal(await c.evaluate(()=>state.queries[0].id),qid);
  assert.equal(await c.evaluate(()=>state.queries[0].source.crop_method),'user-region');assert.equal(await c.evaluate(()=>state.bags.length),1);assert.equal(await c.locator('.search-candidate').count(),1);
 }
 await a.locator('[data-action="switch-mode"]').click();assert.equal(await admin.locator('#mode-label').textContent(),'Администратор','Tab mode must stay independent');
 await admin.locator('[data-action="admin-logout"]').click();await admin.locator('[data-mode="admin"]').waitFor();
 assert.equal(await admin.evaluate(async()=>(await fetch('/api/state',{headers:{'X-BagVision-Mode':'admin'}})).status),401);
 assert.deepEqual(errors,[]);const stats=await rpc({op:'stats'});
 fs.writeFileSync(path.join(output,'report.json'),JSON.stringify({ok:true,scope:'Real browser, independent cookie contexts, ASGI; Supabase simulated',real_models:files.real_models,multi_object_frame_checked:Boolean(files.multiple),camera:'canvas stream simulation, not physical camera',screenshots,requests:stats.requests,checks:['two modes','server admin password','HttpOnly cookies','A/B private IDs and photos','no self-index','grouped views','manual user match','empty factual route','request/claim and owner-only update','manual full route and recovery','closed task history','reload','double click','phone/laptop overflow','keyboard zoom','camera before-submit','ROI preview/cancel/keyboard','draft after repeated search','wrong password','logout','stable binding after new search','extra personal view','polling without passenger confirmation','correction rollback','private delete/cancel']},null,2)+'\n');console.log('OK: two modes, isolation, route and tickets. Screenshots:',output);
})().catch(error=>{fs.writeFileSync(path.join(output,'failure.txt'),error.message+'\n');fs.writeFileSync(path.join(output,'report.json'),JSON.stringify({ok:false,status:'failed',error:error.message,screenshots,scope:'Only completed steps in this run; no live Supabase or physical camera'})+'\n');console.error('BROWSER CHECK FAILED:',error.message);process.exitCode=1;}).finally(async()=>{if(browser)await browser.close();child.stdin.end();child.kill();});
