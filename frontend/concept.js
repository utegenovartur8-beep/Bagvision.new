'use strict';
// Deliberately local: no fetch, cookies, database or model calls.
const conceptStages=[{name:'Приём',status:'Багаж принят',zone:'Стойка приёма · участок A',time:'10:20'},{name:'Сортировка',status:'На сортировке',zone:'Сортировочный участок',time:'10:34'},{name:'Погрузка',status:'В зоне погрузки',zone:'Зона погрузки A',time:'10:48'}];
for(const button of document.querySelectorAll('[data-concept-stage]'))button.addEventListener('click',()=>{
 const index=Number(button.dataset.conceptStage),stage=conceptStages[index];
 document.querySelector('#concept-status').textContent=stage.status;document.querySelector('#concept-zone').textContent=stage.zone;document.querySelector('#concept-time').textContent=stage.time;
 document.querySelectorAll('[data-concept-stage]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
 const list=document.querySelector('#concept-history');list.replaceChildren();
 for(const item of conceptStages.slice(0,index+1)){const li=document.createElement('li');li.textContent=item.name+' · '+item.zone+' — ';const time=document.createElement('time');time.textContent=item.time;li.append(time);list.append(li);}
});
