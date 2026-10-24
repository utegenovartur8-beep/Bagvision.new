/* Camera lifecycle with simulated DOM, tracks and canvas. NO physical camera/browser. */
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {File,Blob}=require('node:buffer');
const source=fs.readFileSync('frontend/camera.js','utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function node(){return {hidden:false,disabled:false,open:false,value:'',src:'',textContent:'',events:{},attrs:{},addEventListener(type,fn){this.events[type]=fn;},setAttribute(k,v){this.attrs[k]=v;},removeAttribute(k){delete this[k];},focus(){this.focused=true;},click(){this.clicked=(this.clicked||0)+1;}};}
function stream(count=2){const tracks=Array.from({length:count},()=>({stops:0,onended:null,stop(){this.stops++;}}));return {tracks,getTracks:()=>tracks};}
function setup(options={}){
 const nodes=new Map(),dialog=node(),calls=[],streams=[],used=[],revoked=[],filesOpened=[];
 dialog.querySelector=selector=>{if(!nodes.has(selector))nodes.set(selector,node());return nodes.get(selector);};
 dialog.showModal=()=>dialog.open=true;dialog.close=()=>{dialog.open=false;dialog.events.close?.();};
 const video=dialog.querySelector('video');Object.assign(video,{videoWidth:1280,videoHeight:960,readyState:2,play:async()=>{},pause(){this.pauses=(this.pauses||0)+1;}});
 let urlId=0,canvasCount=0;
 const context={console,File,Blob,isSecureContext:options.secure!==false,URL:{createObjectURL:()=>`blob:test-${++urlId}`,revokeObjectURL:url=>revoked.push(url)},navigator:{mediaDevices:options.unsupported?undefined:{getUserMedia:async constraints=>{
  calls.push(constraints);if(options.getUserMedia)return options.getUserMedia(constraints);
  if(options.error)throw {name:options.error};const value=stream();streams.push(value);return value;
 }}},document:{createElement:()=>{canvasCount++;return {getContext:()=>({drawImage(){}}),toBlob:(callback,type,quality)=>{assert.equal(type,'image/jpeg');assert.equal(quality,.85);if(options.toBlob)options.toBlob(callback);else callback(new Blob(['fake-jpeg'],{type}));}};}}};
 vm.createContext(context);vm.runInContext(source+'\nglobalThis.Camera=BagVisionCamera;',context);
 const camera=new context.Camera(dialog);
 function open(){camera.open(file=>used.push(file),()=>filesOpened.push(true));}
 function action(action){dialog.events.click({target:{closest:()=>({dataset:{cameraAction:action}})}});}
 return {camera,dialog,video,nodes,calls,streams,used,revoked,filesOpened,open,action,get canvasCount(){return canvasCount;}};
}
(async()=>{
 const capture=setup();assert.equal(capture.calls.length,0,'No permission request on page construction');
 capture.open();await tick();assert.equal(capture.camera.mode,'live');assert.equal(capture.calls[0].audio,false);assert.equal(capture.calls[0].video.facingMode.ideal,'environment');
 capture.action('shoot');capture.action('shoot');await tick();assert.equal(capture.canvasCount,1);assert.equal(capture.camera.mode,'review');assert.equal(capture.used.length,0,'Preview must not add/send the image');assert.ok(capture.streams[0].tracks.every(t=>t.stops===1));
 capture.action('use');capture.action('use');assert.equal(capture.used.length,1);assert.equal(capture.used[0].type,'image/jpeg');assert.equal(capture.dialog.open,false);assert.equal(capture.camera.file,null);assert.equal(capture.revoked.length,1);
 const repeat=setup();repeat.open();await tick();repeat.action('switch');assert.ok(repeat.streams[0].tracks.every(t=>t.stops===1));await tick();assert.equal(repeat.calls[1].video.facingMode.ideal,'user');repeat.action('shoot');await tick();repeat.action('retake');await tick();assert.equal(repeat.calls.length,3);assert.equal(repeat.camera.mode,'live');repeat.action('cancel');assert.ok(repeat.streams.every(s=>s.tracks.every(t=>t.stops===1)));
 const pending=[];const race=setup({getUserMedia:()=>new Promise(resolve=>pending.push(resolve))});race.open();race.action('cancel');race.open();const stale=stream();pending[0](stale);await tick();assert.ok(stale.tracks.every(t=>t.stops===1));assert.equal(race.video.srcObject,null);const current=stream();pending[1](current);await tick();assert.equal(race.video.srcObject,current);race.dialog.events.cancel();assert.ok(current.tracks.every(t=>t.stops===1));
 const insecure=setup({secure:false});insecure.open();await tick();assert.equal(insecure.calls.length,0);assert.match(insecure.camera.message.textContent,/HTTPS.*localhost/);assert.equal(insecure.camera.button('files').hidden,false);
 const unsupported=setup({unsupported:true});unsupported.open();await tick();assert.equal(unsupported.camera.mode,'error');assert.match(unsupported.camera.message.textContent,/не поддерживает/);
 for(const [error,text] of [['NotAllowedError',/запрещён/],['NotFoundError',/не найдена/],['NotReadableError',/занята/],['SecurityError',/запретил/],['OverconstrainedError',/не поддерживает/],['AbortError',/Не удалось/]]){
  const failed=setup({error});failed.open();await tick();assert.match(failed.camera.message.textContent,text);assert.equal(failed.used.length,0);failed.action('files');assert.equal(failed.filesOpened.length,1);assert.equal(failed.dialog.open,false);
 }
 const native=setup();native.open();await tick();native.action('native');assert.ok(native.streams[0].tracks.every(t=>t.stops===1));assert.equal(native.camera.nativeInput.clicked,1);
 const jpeg=new File(['native-photo'],'native.jpg',{type:'image/jpeg'});native.camera.nativeInput.files=[jpeg];native.camera.nativeInput.events.change();assert.equal(native.camera.mode,'review');assert.equal(native.used.length,0);native.action('retake');assert.equal(native.camera.nativeInput.clicked,2);assert.equal(native.calls.length,1,'Native retake uses the native picker');native.camera.nativeInput.events.cancel();assert.equal(native.camera.mode,'error');
 native.camera.nativeInput.files=[jpeg];native.camera.nativeInput.events.change();native.action('use');assert.equal(native.used[0],jpeg);
 const invalid=setup();invalid.open();await tick();invalid.camera.review(new File(['x'],'photo.heic',{type:'image/heic'}));assert.equal(invalid.camera.mode,'error');assert.equal(invalid.camera.file,null);invalid.camera.review({type:'image/jpeg',size:6*1024*1024});assert.equal(invalid.camera.mode,'error');invalid.action('cancel');
 const unplug=setup();unplug.open();await tick();unplug.streams[0].tracks[0].onended();assert.equal(unplug.camera.mode,'error');assert.ok(unplug.streams[0].tracks.every(t=>t.stops===1));
 let encode;const encoding=setup({toBlob:callback=>encode=callback});encoding.open();await tick();encoding.action('shoot');assert.ok(encoding.streams[0].tracks.every(t=>t.stops===1));encoding.action('cancel');encode(new Blob(['late']));await tick();assert.equal(encoding.camera.file,null);assert.equal(encoding.used.length,0);
 const broken=setup();broken.open();await tick();broken.action('shoot');await tick();broken.camera.image.events.error();assert.equal(broken.camera.mode,'error');assert.equal(broken.camera.file,null);assert.equal(broken.revoked.length,1);
 console.log('OK: simulated camera permission/secure context, capture/use/retake/native, duplicate actions, switch/cancel/late-stream races, track cleanup, media/encoding errors. No browser or physical camera.');
})().catch(error=>{console.error(error);process.exitCode=1;});
