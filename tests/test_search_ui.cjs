/* Actual search templates and refresh scheduler. DOM stub, not a browser. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const fixtures=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,'');
function environment(fixture){
 const html={},nodes=new Map();const node=()=>({innerHTML:'',textContent:'',hidden:false,open:false,dataset:{},classList:{toggle(){}},addEventListener(){}});
 const ctx={fixture:structuredClone(fixture),html,console,URL,AbortSignal,crypto:require('node:crypto').webcrypto,
  setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},
  document:{querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},querySelectorAll:()=>[],addEventListener(){},body:node()}};
 vm.createContext(ctx);const run=s=>vm.runInContext(s,ctx);run(source);
 run("mode='user';session={role:'passenger',mode};state=fixture.state;selectedBag=fixture.selectedBag;setHTML=(s,h)=>html[s]=h;");
 return {ctx,html,run};
}
(async()=>{
 const results=[];
 for(const fixture of fixtures){
  const env=environment(fixture);env.run('userWorkspace()');const content=env.html['#user-content'];
  const query=fixture.state.queries.find(q=>q.id===fixture.query_id);
  assert.match(content,new RegExp(`data-query-id="${query.id}"`));
  assert.ok(content.includes(`data-input-sha256="${query.source.input_sha256}"`));
  const displayed=[...content.matchAll(/data-candidate-id="([^"]+)" data-score="([^"]+)"/g)].map(m=>({bag_id:m[1],score:Number(m[2])}));
  const expected=query.candidates.map(c=>({bag_id:c.bag_id,score:c.score}));assert.deepEqual(displayed,expected);
  results.push({name:fixture.name,query_id:query.id,input_sha256:query.source.input_sha256,objects:query.index.objects,api_candidates:expected,ui_candidates:displayed});
  // A past manual selection must not replace the most recent search result.
  env.ctx.old={...query,id:'old-selected-query',created:query.created-10,selected:'older-selection'};
  env.run('state.queries.push(old);userWorkspace()');assert.match(env.html['#user-content'],new RegExp(`data-query-id="${query.id}"`));
 }
 const env=environment(fixtures[0]);const pending=[],seen=[];
 env.ctx.api=()=>new Promise(resolve=>pending.push(resolve));env.ctx.seen=seen;
 env.run("needsShell=false;selectBag=id=>selectedBag=id;update=()=>seen.push(state.queries[0].id);globalThis.first=refresh();globalThis.second=refresh();");
 assert.equal(pending.length,1);
 pending[0]({bags:[],queries:[{id:'obsolete'}]});await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(seen,[]);assert.equal(pending.length,2,'Refresh after a mutation must not be dropped');
 pending[1]({bags:[],queries:[{id:'newest'}]});await Promise.all([env.ctx.first,env.ctx.second]);assert.deepEqual(seen,['newest']);
 if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(results,null,2)+'\n',{mode:0o600});
 console.log(JSON.stringify({ok:true,transport:'DOM stub; no browser',latest_response_race_checked:true,items:results},null,2));
})().catch(error=>{console.error(error);process.exitCode=1;});
