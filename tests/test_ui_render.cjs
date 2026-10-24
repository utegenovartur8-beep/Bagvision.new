/* Real templates + snapshots, no browser/layout/cloud claim. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const script=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
let checked=0;
for(const fixture of fixtures){
 const nodes=new Map(),rendered={};const node=()=>({innerHTML:'',textContent:'',value:'',hidden:false,classList:{toggle(){}},addEventListener(){}});
 const context={fixture,rendered,URL,AbortSignal,console,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll:()=>[],addEventListener(){},body:node()}};
 vm.createContext(context);vm.runInContext(script,context);vm.runInContext('state=fixture.state;session={role:"staff",owner:"presentation",workspace:true,token:"test"};setHTML=(key,value)=>rendered[key]=value;',context);
 assert.doesNotMatch(vm.runInContext('workspaceShell()',context),/profile-select|data-demo|data-profile/);
 for(const bag of fixture.state.bags){
  vm.runInContext(`selectedBag=${JSON.stringify(bag.id)};selectedAlert=null;update();`,context);
  const html=rendered['#workspace-main'];assert.ok(html.includes(bag.id));assert.ok(html.includes('История'));
  assert.doesNotMatch(html,/undefined|<script>/);assert.equal((html.match(/<li class="(?:done)? ?(?:current)?"/g)||[]).length,4);
  for(const id of fixture.state.bags.filter(b=>b.demo).flatMap(b=>b.photos))assert.ok(!html.includes('/api/photos/'+id),'No generated images requested');
  checked++;
 }
 for(const alert of fixture.state.alerts.filter(a=>a.state!=='closed'&&a.restored==null&&a.kind!=='route')){
  vm.runInContext(`selectedAlert=${JSON.stringify(alert.id)};update();`,context);
  assert.ok(rendered['#alert-detail'].includes(`data-alert-state="${alert.id}"`));
  assert.ok(rendered['#alert-detail'].includes(`data-alert-kind="${alert.kind}"`));checked++;
 }
 vm.runInContext('state.bags=[];state.alerts=[];state.observations=[];state.actions=[];selectedBag=null;update();',context);
 assert.equal((rendered['#workspace-main'].match(/data-action="register"/g)||[]).length,1);
 assert.doesNotMatch(rendered['#workspace-main'],/<img|<svg|DEMO/);
}
console.log(`OK: ${checked} workspace/decision template renders against ${fixtures.length} isolated snapshots. No browser used.`);
