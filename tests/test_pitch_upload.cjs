// Browser preprocessing logic with mocked Canvas/decoder; no browser rendering.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('frontend/app.js','utf8');
const links={mode:'user'};vm.createContext(links);
vm.runInContext(source.match(/^const photoURL=.*;$/m)[0]+'\nthis.photoURL=photoURL;',links);
assert.equal(links.photoURL('ref'),'/api/photos/ref?mode=user');links.mode='admin';assert.equal(links.photoURL('ref'),'/api/photos/ref?mode=admin');
assert.ok(!links.photoURL('ref').includes('token='),'Photo links never include browser identity secrets');
const fragment=source.slice(source.indexOf('async function readFiles('),source.indexOf('\nlet previewURLs='));
let closed=0,dimensions=[],background=0;
const sandbox={createImageBitmap:async file=>({width:file.width||4000,height:file.height||3000,close(){closed++;}}),
 document:{createElement:()=>{const canvas={width:0,height:0,getContext:()=>({fillRect(){background++;},drawImage(){dimensions.push([canvas.width,canvas.height]);}}),toDataURL:(type,q)=>{assert.equal(type,'image/jpeg');assert.equal(q,.85);return 'data:image/jpeg;base64,AAAA';}};return canvas;}}};
vm.createContext(sandbox);vm.runInContext(fragment+'\nthis.readFiles=readFiles;',sandbox);
(async()=>{
 const file={type:'image/png',size:12345};
 const images=await sandbox.readFiles([file,file,file,file]);
 assert.equal(images.length,4);assert.ok(images.every(i=>i.type==='image/jpeg'&&i.data==='AAAA'));
 assert.deepEqual(dimensions,Array(4).fill([1000,750]));assert.equal(closed,4);assert.equal(background,4);
 await assert.rejects(()=>sandbox.readFiles([]));
 await assert.rejects(()=>sandbox.readFiles(Array(5).fill(file)));
 await assert.rejects(()=>sandbox.readFiles([{...file,size:6*1024*1024}]));
 await assert.rejects(()=>sandbox.readFiles([{...file,type:'text/plain'}]));
 await assert.rejects(()=>sandbox.readFiles([{...file,width:5000,height:4000}]));
 assert.equal(closed,5,'Oversized bitmap must be released, including rejection paths');
 console.log('OK: upload resizing, JPEG conversion, pixel/byte/count/type limits and bitmap cleanup. Canvas mocked.');
})().catch(error=>{console.error(error);process.exitCode=1;});
