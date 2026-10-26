'use strict';
function validPilotContact(value){return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)||(/^\+?[\d() .-]+$/.test(value)&&(value.match(/\d/g)||[]).length>=7&&(value.match(/\d/g)||[]).length<=15)||/^@[A-Za-z0-9_]{5,32}$/.test(value);}
if(typeof module!=='undefined')module.exports={validPilotContact};
if(typeof document!=='undefined'){
 const form=document.querySelector('#pilot-form');
 if(form){
  let busy=false,saved=false;const eventId=crypto.randomUUID();
  form.addEventListener('submit',async e=>{
   e.preventDefault();if(busy||saved)return;
   const contact=form.elements.contact;contact.setCustomValidity('');
   if(!validPilotContact(contact.value.trim()))contact.setCustomValidity('Укажите email, телефон (7–15 цифр) или @username.');
   if(!form.reportValidity())return;
   const payload={event_id:eventId,...Object.fromEntries(new FormData(form))};
   const button=form.querySelector('[type="submit"]'),message=document.querySelector('#pilot-message');
   busy=true;button.disabled=true;button.textContent='Сохраняем заявку…';form.setAttribute('aria-busy','true');message.className='form-message';message.textContent='Отправляем заявку на сервер.';
   try{
    const response=await fetch('/api/pilot-requests',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'same-origin',body:JSON.stringify(payload),signal:AbortSignal.timeout(20000)});
    let result;try{result=await response.json();}catch{throw new Error('Не удалось получить подтверждение сохранения. Повторите отправку.');}
    if(!response.ok)throw new Error(typeof result.error==='string'?result.error:'Не удалось сохранить заявку. Повторите отправку.');
    if(result.saved!==true||!result.request_id)throw new Error('Сервер не подтвердил сохранение. Повторите отправку.');
    saved=true;message.className='form-message success';message.textContent='Заявка сохранена. Команда BagVision свяжется с вами по указанному контакту.';button.textContent='Заявка сохранена';
    for(const field of form.querySelectorAll('input,textarea'))field.readOnly=true;
   }catch(error){
    message.className='form-message error';message.textContent=error.name==='TimeoutError'||error.name==='TypeError'?'Подтверждение от сервера не получено. Проверьте соединение и повторите отправку: повтор с теми же данными не создаст вторую заявку.':error.message;button.disabled=false;button.textContent='Повторить отправку';
   }finally{busy=false;form.removeAttribute('aria-busy');message.focus();}
  });
  form.elements.contact.addEventListener('input',()=>form.elements.contact.setCustomValidity(''));
 }
}
