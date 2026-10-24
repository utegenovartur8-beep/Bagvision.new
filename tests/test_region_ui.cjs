/* Component behavior with canvas/DOM doubles. NOT a rendered browser test. */
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function environment({reject=false,delayed=false}={}){
 const drawCalls=[],all=[],listeners={};let imageResolve;
 function node(){return {children:[],value:'',disabled:false,setAttribute(){},append(...x){this.children.push(...x);},addEventListener(k,v){this[k]=v;},getContext(){return {drawImage(...args){drawCalls.push(args);},strokeRect(){},fillText(){}};},getBoundingClientRect(){return {left:50,top:20,width:200,height:100};},setPointerCapture(){},showModal(){},close(){},remove(){this.removed=true;}};}
 const targets=Object.fromEntries(['canvas','preview','use','error','options'].map(k=>['[data-region-'+k+']',node()]));
 targets['[data-region-use]'].disabled=true; // disabled attribute in the real dialog markup
 targets['.region-fields']=node();const cancel=node(),dialog=node();dialog.querySelector=s=>targets[s];dialog.querySelectorAll=()=>[cancel];
 const ctx={document:{createElement(tag){if(tag==='dialog')return dialog;const n=node();all.push(n);return n;},body:node()},
  Image:class {constructor(){this.naturalWidth=400;this.naturalHeight=200;}decode(){if(delayed)return new Promise(r=>imageResolve=r);return reject?Promise.reject(new Error('bad image')):Promise.resolve();}},console};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('frontend/region.js','utf8')+'\nglobalThis.picker=new BagVisionRegion();',ctx);
 return {ctx,dialog,targets,cancel,drawCalls,resolveImage:()=>imageResolve?.()};
}
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 let e=environment();let promise=e.ctx.picker.open('/private-photo',[{box:[.1,.2,.8,.9]}]);await tick();
 assert.equal(e.targets['[data-region-use]'].disabled,true,'Never choose a bag automatically');
 e.targets['[data-region-options]'].children[0].onclick();assert.equal(e.targets['[data-region-use]'].disabled,false);
 e.targets['[data-region-use]'].onclick();assert.deepEqual(Array.from(await promise),[.1,.2,.8,.9]);
 e=environment();promise=e.ctx.picker.open('/private-photo',[]);await tick();
 const canvas=e.targets['[data-region-canvas]'];canvas.onpointerdown({clientX:70,clientY:40,pointerId:1});canvas.onpointermove({clientX:210,clientY:100});canvas.onpointerup({clientX:210,clientY:100});
 const fields=e.targets['.region-fields'].children.map(label=>label.children[0]);
 assert.deepEqual(fields.map(f=>Number(f.value)),[10,20,80,80]);
 const last=e.drawCalls.at(-1);assert.deepEqual(last.slice(1,5),[40,40,280,120.00000000000001]);
 fields[2].value='10';fields[2].oninput();assert.equal(e.targets['[data-region-use]'].disabled,true,'Zero width is invalid');
 fields[2].value='75';fields[2].oninput();e.targets['[data-region-use]'].onclick();assert.deepEqual(Array.from(await promise),[.1,.2,.75,.8]);
 e=environment({delayed:true});promise=e.ctx.picker.open('/slow-image');e.targets['[data-region-canvas]'].onpointerdown({clientX:70,clientY:40,pointerId:1});e.targets['[data-region-canvas]'].onpointermove({clientX:210,clientY:100});assert.equal(e.drawCalls.length,0,'No interaction before image decode');e.cancel.onclick();assert.equal(await promise,null,'Cancel must not wait for image/network');e.resolveImage();await tick();assert.equal(e.dialog.removed,true);
 e=environment();promise=e.ctx.picker.open('/photo');await tick();
 const c=e.targets['[data-region-canvas]'];c.onpointerdown({clientX:70,clientY:40,pointerId:1});c.onpointermove({clientX:210,clientY:100});c.onpointercancel();assert.equal(e.targets['[data-region-use]'].disabled,true,'Canceled pointer gesture is not a selected region');e.cancel.onclick();await promise;
 e=environment({reject:true});promise=e.ctx.picker.open('/broken-image');await tick();assert.match(e.targets['[data-region-error]'].textContent,/Не удалось/);e.cancel.onclick();assert.equal(await promise,null);
 console.log('OK: region pointer geometry, keyboard bounds, explicit choice, preview pixels, cancel/late load and image error. DOM/canvas simulated; no browser.');
})().catch(e=>{console.error(e);process.exitCode=1;});
