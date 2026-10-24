/* Actual setHTML state preservation; DOM/template replacement simulated, no browser. */
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const nodes=new Map();
const node=()=>({fields:[],_html:'old',scrollTop:0,addEventListener(){},contains(){return false;},querySelectorAll(selector){return selector==='input,textarea,select'?this.fields:[];},replaceChildren(content){this.fields=content.fields;}});
const context={console,URL,AbortSignal,crypto:require('node:crypto').webcrypto,setTimeout:()=>0,clearTimeout(){},sessionStorage:{getItem:()=>null},
 document:{activeElement:null,querySelector(selector){if(!nodes.has(selector))nodes.set(selector,node());return nodes.get(selector);},querySelectorAll:()=>[],addEventListener(){},body:node(),
 createElement(){return {content:{fields:context.nextFields,querySelectorAll:()=>[]}};}}};
vm.createContext(context);vm.runInContext(fs.readFileSync('frontend/app.js','utf8').replace(/\ninit\(\);\s*$/,''),context);
const run=code=>vm.runInContext(code,context),parent=node();nodes.set('#panel',parent);
const field=(id,value)=>({id,value,type:'textarea'});
run("mode='user';selectedBag='bag-B'");parent._draftScope='user:bag-A';parent.fields=[field('ticket-description','Описание A, изменённое после потери фокуса')];
context.nextFields=[field('ticket-description','Название B')];run("setHTML('#panel','B')");assert.equal(parent.fields[0].value,'Название B','Do not copy A draft to B');
run("selectedBag='bag-A'");context.nextFields=[field('ticket-description','Название A')];run("setHTML('#panel','A')");assert.match(parent.fields[0].value,/Описание A/,'A draft survives bag navigation');
parent.fields=[field('resolution-ticket-1','Ответ по заявке'),field('proposal-ticket-1','catalog-1')];parent._draftScope='admin:catalog-1';
run("mode='admin';selectedBag='catalog-2'");context.nextFields=[field('resolution-ticket-1',''),field('proposal-ticket-1','')];run("setHTML('#panel','admin-new-bag')");
assert.equal(parent.fields[0].value,'Ответ по заявке');assert.equal(parent.fields[1].value,'catalog-1','Ticket draft belongs to its ticket, independent of selected catalogue bag');
console.log('OK: drafts survive blur/updates and bag navigation; personal A/B scopes and admin ticket scopes stay distinct. DOM simulated.');
