'use strict';
let loading=false;
async function loadPilots(){
 if(loading)return;loading=true;
 const button=document.querySelector('#reload-pilots'),message=document.querySelector('#inbox-message'),list=document.querySelector('#inbox-list');
 button.disabled=true;list.replaceChildren();message.className='form-message';message.textContent='Загружаем заявки…';
 try{
  const response=await fetch('/api/admin/pilot-requests',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
  if(response.status===401||response.status===403)throw new Error('Требуется вход администратора. Откройте прототип, войдите и вернитесь на эту страницу.');
  const result=await response.json();if(!response.ok||!Array.isArray(result.requests))throw new Error('Не удалось загрузить заявки. Повторите запрос.');
  message.textContent=result.requests.length?'Заявок: '+result.requests.length:'Заявок пока нет.';
  for(const item of result.requests){
   const li=document.createElement('li'),h=document.createElement('h2');h.textContent=item.name;li.append(h);
   for(const text of ['Контакт: '+item.contact,'Организация: '+(item.organization||'не указана'),item.comment]){if(!text)continue;const p=document.createElement('p');p.textContent=text;li.append(p);}
   const time=document.createElement('time');time.dateTime=new Date(item.created*1000).toISOString();time.textContent=new Date(item.created*1000).toLocaleString('ru-RU');li.append(time);list.append(li);
  }
 }catch(e){message.className='form-message error';message.textContent=e.message==='Failed to fetch'?'Нет соединения. Повторите загрузку.':e.message;}
 finally{loading=false;button.disabled=false;}
}
document.querySelector('#reload-pilots').addEventListener('click',loadPilots);loadPilots();
