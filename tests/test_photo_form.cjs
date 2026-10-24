/* Actual application form handlers; DOM/camera/decoder simulated. No real camera. */
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
function node(){return {dataset:{},events:{},children:[],value:'',isConnected:true,hidden:false,classList:{toggle(){}},addEventListener(type,fn){this.events[type]=fn;},setAttribute(){},replaceChildren(){this.children=[];},append(...nodes){this.children.push(...nodes);},click(){this.clicks=(this.clicks||0)+1;},close(){this.events.close?.();},showModal(){},removeAttribute(){}};}
const nodes=new Map(),events={},lifecycle={},usedFiles=[],requests=[];
const context={URL:{createObjectURL:()=>`blob:test`,revokeObjectURL(){}},AbortSignal,crypto:require('node:crypto').webcrypto,console,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},addEventListener:(type,fn)=>lifecycle[type]=fn,
 document:{querySelector:key=>{if(!nodes.has(key))nodes.set(key,node());return nodes.get(key);},querySelectorAll:()=>[],createElement:()=>node(),addEventListener:(type,fn)=>events[type]=fn,body:node()},
 BagVisionCamera:class{constructor(){this.active=false;this.closed=0;}open(use,files){this.use=use;this.files=files;this.active=true;}close(){this.closed++;this.active=false;}}
};
vm.createContext(context);vm.runInContext(fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,''),context);
function form(id){const value=node(),preview=node(),error=node(),input=node(),submit=node(),actions=[node(),node()];
 value.id=id;value.querySelector=selector=>selector==='.file-previews'?preview:selector==='.form-error'?error:selector==='[type="submit"]'?submit:input;value.querySelectorAll=()=>actions;
 value.elements={images:input,image:input};input.name=id==='register-form'?'images':'image';input.type='file';input.id=id==='register-form'?'register-files':'observe-file';input.files=[];input.closest=()=>value;
 return {value,preview,error,input,submit,actions};}
function click(dataset,form){return events.click({target:{closest:()=>({dataset,closest:()=>form})}});}
(async()=>{
 const registration=form('register-form');context.form=registration.value;context.photo={type:'image/jpeg',size:100,name:'capture.jpg'};
 context.fields={name:'Сохранённое название',flight:'BV101',zone:'sort'};context.FormData=class{get(key){return context.fields[key];}};
 context.requests=requests;context.usedFiles=usedFiles;
 vm.runInContext('session={token:"test",workspace:true};state={bags:[],alerts:[],flights:[],zones:[]};readFiles=async files=>{usedFiles.push([...files]);return files.map(file=>({type:file.type,data:"processed"}));};api=async(path,payload)=>{requests.push({path,payload});return {bag_id:"created"};};refresh=async()=>{};toast=()=>{};',context);
 await click({action:'take-photo'},registration.value);
 assert.equal(requests.length,0);assert.equal(vm.runInContext('camera.active',context),true);
 vm.runInContext('camera.use(photo)',context);
 assert.equal(requests.length,0);assert.equal(usedFiles.length,0);assert.equal(registration.preview.children.length,1);assert.equal(context.fields.name,'Сохранённое название');
 registration.input.files=[context.photo];await events.change({target:registration.input});assert.equal(registration.preview.children.length,2);
 vm.runInContext('addFormPhotos(form,[photo,photo])',context);assert.equal(registration.preview.children.length,4);assert.ok(registration.actions.every(button=>button.disabled));
 assert.throws(()=>vm.runInContext('addFormPhotos(form,[photo])',context),/четырёх/);assert.equal(registration.preview.children.length,4);
 assert.throws(()=>vm.runInContext('addFormPhotos(form,[{type:"text/plain",size:1}])',context));assert.equal(context.fields.flight,'BV101');
 await click({removePhoto:'1'},registration.value);assert.equal(registration.preview.children.length,3);assert.ok(registration.actions.every(button=>!button.disabled));
 await click({action:'choose-files'},registration.value);assert.equal(registration.input.clicks,1);assert.equal(registration.preview.children.length,3);
 await events.submit({target:registration.value,preventDefault(){}});assert.equal(requests.length,1);assert.equal(requests[0].path,'/api/user/bags');assert.equal(requests[0].payload.images.length,3);assert.equal(usedFiles[0].length,3);assert.equal(requests[0].payload.name,'Сохранённое название');
 const observation=form('observe-form');context.form=observation.value;
 vm.runInContext('addFormPhotos(form,[photo])',context);assert.equal(observation.preview.children.length,1);
 const replacement={type:'image/png',size:99,name:'another.png'};observation.input.files=[replacement];await events.change({target:observation.input});assert.equal(observation.preview.children.length,1);
 context.selected=null;vm.runInContext('globalThis.selected=selectedFiles(form,"image")[0]',context);assert.equal(context.selected,replacement);
 observation.input.files=[{type:'image/heic',size:100}];await events.change({target:observation.input});assert.match(observation.error.textContent,/JPEG/);vm.runInContext('globalThis.selected=selectedFiles(form,"image")[0]',context);assert.equal(context.selected,replacement);assert.equal(context.fields.zone,'sort');
 await click({action:'take-photo'},observation.value);vm.runInContext('camera.files()',context);assert.equal(observation.input.clicks,1);assert.equal(requests.length,1);
 vm.runInContext('camera.active=true;camera.mode="native";document.hidden=true;',context);events.visibilitychange();assert.equal(vm.runInContext('camera.active',context),true,'Native OS picker must survive temporary page hiding');vm.runInContext('camera.mode="live";',context);events.visibilitychange();assert.equal(vm.runInContext('camera.active',context),false);lifecycle.pagehide();nodes.get('#modal').events.close();assert.ok(vm.runInContext('camera.closed',context)>=3);
 // Closing a form while client preprocessing runs cancels the not-yet-sent upload.
 const canceled=form('register-form');context.form=canceled.value;context.pendingFile=context.photo;
 vm.runInContext('addFormPhotos(form,[pendingFile]);readFiles=()=>new Promise(resolve=>globalThis.finishDecode=resolve);',context);
 const before=requests.length;const canceledSubmit=events.submit({target:canceled.value,preventDefault(){}});canceled.value.isConnected=false;
 context.finishDecode([{type:'image/jpeg',data:'processed'}]);await canceledSubmit;assert.equal(requests.length,before);
 console.log('OK: simulated form/camera integration, no early upload, mixed 4 views/remove, invalid file preserves fields/photos, one reusable camera, file fallback and lifecycle cleanup. No browser/physical camera.');
})().catch(error=>{console.error(error);process.exitCode=1;});
