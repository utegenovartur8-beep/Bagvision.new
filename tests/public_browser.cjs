// Real Chromium + actual ASGI routes; model/storage replaced by isolated fixtures.
'use strict';
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict'),readline=require('readline');
const {spawn}=require('child_process');
const ROOT=path.resolve(__dirname,'..'),{chromium}=require(path.join(ROOT,'.tools/pitch-browser/node_modules/playwright'));
const out=path.join(ROOT,'data/landing-browser',new Date().toISOString().replace(/[.:]/g,'-'));fs.mkdirSync(out,{recursive:true});
const child=spawn(path.join(ROOT,'.venv/bin/python'),['-u',path.join(__dirname,'public_browser_bridge.py')],{cwd:ROOT,stdio:['pipe','pipe','inherit'],env:process.env});
let serial=0;const pending=new Map();
readline.createInterface({input:child.stdout}).on('line',line=>{const m=JSON.parse(line),p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(new Error(m.error)):p.resolve(m.result);}});
function rpc(m){return new Promise((resolve,reject)=>{const id=++serial;pending.set(id,{resolve,reject});child.stdin.write(JSON.stringify({...m,id})+'\n');});}
const origin='https://bagvision-pitch.test';let browser;const errors=[],screenshots=[];
async function overflow(p){assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'Horizontal overflow: '+p.url());}
async function shot(p,name){await p.bringToFront();await p.evaluate(async()=>{for(const img of document.images)img.loading='eager';await Promise.all([...document.images].map(img=>img.decode()));});await p.evaluate(()=>{if(document.activeElement?.matches('.skip'))document.activeElement.blur();});await overflow(p);await p.screenshot({path:path.join(out,name),fullPage:true,animations:'disabled'});screenshots.push(name);}
async function context(viewport){const c=await browser.newContext({viewport,bypassCSP:true,reducedMotion:'reduce'});await c.route('**/*',async route=>{const req=route.request(),u=new URL(req.url());assert.equal(u.origin,origin,'Unexpected external request');if(['/public/search.webp','/public/compare.webp','/public/route.webp'].includes(u.pathname)&&!fs.existsSync(path.join(ROOT,'frontend/public-assets',path.basename(u.pathname)))){if(!process.env.BAGVISION_CAPTURE_PROOF)throw new Error('Public screenshot is missing');await route.abort();return;}const r=await rpc({path:u.pathname+u.search,method:req.method(),headers:await req.allHeaders(),body:req.postDataBuffer()?.toString('base64')||''});await route.fulfill({status:r.status,headers:r.headers,body:Buffer.from(r.body,'base64')});});c.on('page',p=>p.on('pageerror',e=>errors.push(e.message)));return c;}
async function register(page,name){await page.locator('[data-action="register"]').first().click();await page.locator('[name="name"]').fill(name);await page.locator('[name="images"]').setInputFiles(path.join(ROOT,'frontend/public-assets/backpack.jpg'));await page.locator('#register-form [type="submit"]').click();await page.waitForFunction(()=>state.bags.length===1);}
async function proof(page,selector,name){await page.bringToFront();await page.locator('#toast').waitFor({state:'hidden',timeout:7000});await page.locator(selector).screenshot({path:path.join(out,name+'.png'),animations:'disabled'});}
(async()=>{
 browser=await chromium.launch({headless:true,channel:'chromium'});
 const desktop=await context({width:1366,height:768}),mobile=await context({width:390,height:844});
 const page=await desktop.newPage(),phone=await mobile.newPage();
 if(process.argv.includes('--economics-review')){
  for(const width of [360,390,400,1366]){await page.setViewportSize({width,height:width===1366?768:844});await page.goto(origin);await page.locator('#team-rows tr').first().waitFor();assert.equal(await page.locator('#team-rows tr').count(),3);await page.evaluate(()=>scrollTo(0,0));await shot(page,'economics-landing-'+width+'.png');}
  await page.setViewportSize({width:1366,height:768});
  assert.match(await page.locator('#coverage-result').textContent(),/200 обращений/);
  assert.match(await page.locator('#trial-result').textContent(),/18\s?000/);
  assert.match(await page.locator('#team-rows').textContent(),/135\s?327/);
  await page.locator('#economy-form [name="requests"]').fill('199');assert.match(await page.locator('#net-result').textContent(),/-60/);
  await page.locator('#economy-form [name="requests"]').fill('200');assert.match(await page.locator('#net-result').textContent(),/^0/);
  await page.locator('#economy-form [name="assisted"]').fill('12');assert.match(await page.locator('#coverage-result').textContent(),/Нет конечного порога/);
  await page.locator('#economy-form [name="manual"]').fill('-1');assert.equal(await page.locator('#economy-error').isVisible(),true);assert.equal(await page.locator('#net-result').textContent(),'—');
  await page.reload();await page.locator('#team-rows tr').first().waitFor();
  const input=page.locator('#team-form [name="mediumTabHours"]');await input.evaluate(e=>{for(let d=e.closest('details');d;d=d.parentElement?.closest('details'))d.open=true;});await input.fill('0');assert.doesNotMatch(await page.locator('#team-rows tr').nth(1).textContent(),/135\s?327/);
  await input.fill('176');assert.match(await page.locator('#team-rows tr').nth(1).textContent(),/135\s?327/);
  const record=JSON.parse(fs.readFileSync(path.join(ROOT,'experiments/landing-search-example.json')));
  const score=record.ranked[0].score.toFixed(4).replace('.',',');assert.match(await page.locator('.neural-result').textContent(),new RegExp(score));assert.equal(record.expected_rank,1);assert.equal(record.query_previously_reference,true);
  await page.getByRole('link',{name:'Увеличить новый снимок',exact:true}).focus();await Promise.all([page.waitForURL('**/public/example-query.jpg'),page.keyboard.press('Enter')]);assert(page.url().endsWith('/public/example-query.jpg'));await page.goBack();await page.locator('#pilot-form').waitFor();
  await page.goto(origin);await page.locator('#team-rows tr').first().waitFor();await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(out,'economics-hero-1366.png'),fullPage:false});
  for(const width of [1366,390]){await page.setViewportSize({width,height:width===1366?768:844});await page.goto(origin);await page.locator('#team-rows tr').first().waitFor();for(const [selector,name]of [['#neural-example','real-search'],['#pricing','pricing']]){await page.evaluate(async()=>{document.activeElement?.blur();scrollTo(0,0);await Promise.all([...document.images].map(img=>img.decode()));});await page.locator(selector).screenshot({path:path.join(out,name+'-'+width+'.png'),animations:'disabled'});}}
  assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({ok:true,scope:'Real Chromium; static genuine model result from separate offline run, economy tests, no working DB writes',screenshots,checks:['360/390/400/1366 no overflow','positive/negative/zero monthly result','separate one-off trial cost','coverage threshold and non-positive time saving','invalid inputs','editable team assumptions','real model report matches displayed score','image enlargement with keyboard and back']},null,2));console.log('OK:',out);return;
 }

 if(process.argv.includes('--screenshots-only')){
  for(const width of [360,390,400,1366]){await page.setViewportSize({width,height:width===1366?768:844});await page.goto(origin);await page.locator('#pilot-form').waitFor();await shot(page,'landing-'+width+'.png');assert(await page.locator('.evidence-grid img').evaluateAll(es=>es.every(e=>e.complete&&e.naturalWidth>0)));await page.goto(origin+'/concept');await page.locator('[data-concept-stage="2"]').click();await shot(page,'concept-'+width+'.png');}
  await page.setViewportSize({width:1366,height:768});await page.goto(origin);await page.screenshot({path:path.join(out,'hero-1366.png'),fullPage:false});await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(out,'hero-390.png'),fullPage:false});
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({ok:true,scope:'Final static page screenshots in real Chromium; all public images loaded',screenshots},null,2));console.log('OK:',out);return;
 }

 // Direct links, refresh and ordinary browser history.
 for(const p of [page,phone]){await p.goto(origin);await p.locator('#pilot-form').waitFor();await p.getByRole('link',{name:'Концепция',exact:true}).focus();await p.keyboard.press('Enter');await p.locator('[data-concept-stage="2"]').focus();await p.keyboard.press('Space');assert.match(await p.locator('#concept-status').textContent(),/погрузки/);assert.equal(await p.locator('#concept-history li').count(),3);await p.reload();assert.match(await p.locator('#concept-status').textContent(),/принят/);await p.goBack();await p.locator('#pilot-form').waitFor();}
 for(const width of [360,390,400,1366]){await page.setViewportSize({width,height:width===1366?768:844});await shot(page,'landing-'+width+'.png');await page.goto(origin+'/concept');await page.locator('[data-concept-stage="2"]').click();await shot(page,'concept-'+width+'.png');await page.goto(origin);}
 await page.setViewportSize({width:1366,height:768});
 const cta=await page.locator('.hero .primary').boundingBox();assert(cta.y+cta.height<=768,'Hero CTA below first screen');
 await page.locator('#economy-form [name="requests"]').fill('10');assert.match(await page.locator('#net-result').textContent(),/11\s?400/);assert.match(await page.locator('#economy-meaning').textContent(),/превышает/);await page.locator('#economy-form [name="manual"]').fill('-1');assert.equal(await page.locator('#economy-error').isVisible(),true);assert.equal(await page.locator('#net-result').textContent(),'—');await page.reload();
 // Real persistence, response loss, duplicate click, admin-only access.
 await page.locator('.hero .primary').click();await page.locator('#pilot-form [name="name"]').fill('Тестовый участник');await page.locator('#pilot-form [name="contact"]').fill('test@example.org');await page.locator('#pilot-form [name="organization"]').fill('Тестовый оператор');
 let postCount=0,failOnce=true;
 await page.route('**/api/pilot-requests',async route=>{postCount++;if(failOnce){failOnce=false;await route.fulfill({status:503,json:{error:'Тестовая недоступность. Повторите отправку.'}});}else await route.fallback();});
 await page.locator('#pilot-form [type="submit"]').click();await page.locator('#pilot-message.error').waitFor();await shot(page,'pilot-error.png');
 await page.locator('#pilot-form').evaluate(f=>{f.requestSubmit();f.requestSubmit();});await page.locator('#pilot-message.success').waitFor();assert.equal(postCount,2);await shot(page,'pilot-success.png');
 await phone.goto(origin+'/pilot-requests');await phone.locator('#inbox-message.error').waitFor();assert.equal(await phone.locator('#inbox-list li').count(),0);
 const admin=await desktop.newPage();await admin.goto(origin+'/prototype');await admin.locator('[data-mode="admin"]').click();await admin.locator('[name="password"]').fill('browser-test-administrator');await admin.locator('#admin-login-form [type="submit"]').click();await admin.waitForFunction(()=>state?.mode==='admin');
 await admin.getByRole('link',{name:'Заявки на внедрение',exact:true}).click();await admin.locator('#inbox-list li').waitFor();assert.equal(await admin.locator('#inbox-list li').count(),1);await admin.reload();await admin.locator('#inbox-list li').waitFor();await shot(admin,'pilot-inbox.png');
 // Obtain genuine screenshots from the existing application and real service state.
 await admin.goto(origin+'/prototype');await admin.waitForFunction(()=>state?.mode==='admin');await register(admin,'Серый рюкзак · тестовая запись');
 await phone.goto(origin+'/prototype');await phone.locator('[data-mode="user"]').click();await phone.waitForFunction(()=>state?.mode==='user');await register(phone,'Мой серый рюкзак');await phone.locator('[data-action="search-personal"].primary').click();await phone.waitForFunction(()=>state?.queries.length===1);
 await phone.setViewportSize({width:1366,height:768});await proof(phone,'.personal-results','search');
 await phone.locator('[data-action="select-personal"]').click();await phone.waitForFunction(()=>state.queries.some(q=>q.selected));
 const catalog=await admin.evaluate(()=>state.bags[0].id);
 // Assign the test flight explicitly; never auto-import or seed a real catalogue.
 await admin.locator('[data-action="plan"]').click();await admin.locator('[name="flight"]').selectOption('BV101');await admin.locator('#plan-form [type="submit"]').click();await admin.waitForFunction(()=>state.bags[0].flight==='BV101');
 for(const zone of ['checkin','sort','a']){await admin.locator('[data-action="observe"]').click();await admin.locator('[name="zone"]').selectOption(zone);await admin.locator('[name="image"]').setInputFiles(path.join(ROOT,'frontend/public-assets/backpack.jpg'));await admin.locator('#observe-form [type="submit"]').click();await admin.waitForFunction(()=>Boolean(selectedAlert));await admin.locator('#candidate-select').selectOption(catalog);if(zone==='checkin')await proof(admin,'#alert-detail','compare');await admin.locator('[data-employee="confirm"]').click();await admin.waitForFunction(()=>!busy);}
 await phone.evaluate(()=>refresh());await phone.waitForFunction(()=>state.bags[0].route.observations[0].zone==='a');await phone.locator('[data-section^="route-history"] summary').click();await proof(phone,'#user-content','route');
 await phone.setViewportSize({width:390,height:844});await shot(phone,'prototype-passenger-390.png');await shot(admin,'prototype-admin-1366.png');
 const before=await rpc({op:'stats'});await page.goto(origin+'/concept');for(const i of [0,1,2,0])await page.locator('[data-concept-stage="'+i+'"]').click();const after=await rpc({op:'stats'});assert.equal(after.revision,before.revision,'Concept must not change shared state');assert.deepEqual(after.requests,before.requests);
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({ok:true,scope:'Real Chromium + actual ASGI; matching and Supabase simulated; public CC0 photo',screenshots,checks:['three sections and direct URLs','back/reload','360/390/400/1366 overflow','hero CTA above fold','negative/invalid economy','submission error then retry','double submission blocked','server persistence and admin-only list','prototype search/manual link/three observations','concept has no writes'],proof:['search.png','compare.png','route.png']},null,2));console.log('OK:',out);
})().catch(e=>{fs.writeFileSync(path.join(out,'failure.txt'),e.stack);console.error(e);process.exitCode=1;}).finally(async()=>{if(browser)await browser.close();child.stdin.end();child.kill();});
