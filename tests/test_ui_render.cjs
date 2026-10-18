/* Checks actual templates against server snapshots. This is not a browser test. */
const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const script=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
let checked=0;
for(const fixture of fixtures){
 const nodes=new Map();
 const node=()=>({innerHTML:'',textContent:'',value:'',hidden:false,classList:{toggle(){}},addEventListener(){}});
 const rendered={};
 const sandbox={console,rendered,fixture,URL,AbortSignal,setTimeout:()=>0,clearTimeout(){},setInterval(){},sessionStorage:{getItem:()=>null},document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s)},querySelectorAll:()=>[],addEventListener(){},body:node()}};
 vm.createContext(sandbox);vm.runInContext(script,sandbox);
 vm.runInContext('state=fixture.state;session=fixture.session;setHTML=(selector,html)=>rendered[selector]=html;renderShell();',sandbox);
 if(fixture.session.role==='staff'){
  vm.runInContext('update();',sandbox);
  const engine=rendered['#matching-engine'];
  assert.ok(engine.includes(fixture.state.matching?.neural?'НЕЙРОСЕТЬ':'БАЗОВЫЙ АЛГОРИТМ'));
  assert.ok(!engine.includes('undefined'),'matching engine undefined field');
 }
 for(const bag of fixture.state.bags){
  vm.runInContext(`selectedBag=${JSON.stringify(bag.id)};update();`,sandbox);
  const html=fixture.session.role==='staff'?rendered['#staff-bag-detail']:rendered['#passenger-data'];
  assert.ok(html.includes(bag.id),fixture.name);
  assert.ok(!html.includes('undefined'),fixture.name+' undefined template field');
  assert.ok(!html.includes('<script>'),fixture.name+' unescaped user input');
  assert.ok(html.includes('История'),fixture.name+' missing history');
  checked++;
 }
 if(fixture.session.role==='staff'){
  for(const alert of fixture.state.alerts.filter(a=>a.state!=='closed')){
   vm.runInContext(`selectedAlert=${JSON.stringify(alert.id)};update();`,sandbox);
   const html=rendered['#alert-detail'];assert.ok(html.includes('ПРОВЕРКА ПРЕДУПРЕЖДЕНИЯ'));
   if(alert.kind==='identity')assert.ok(html.includes('кандидат')||html.includes('Кандидат'));
   checked++;
  }
  vm.runInContext("filters={search:'несуществующая сумка',flight:'',status:'',problem:false};table();",sandbox);
  assert.ok(rendered['#bag-table'].includes('Ничего не найдено'));
 }
}
console.log(`OK: ${checked} template renders against ${fixtures.length} actual server snapshots. No browser was used.`);
