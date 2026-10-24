'use strict';
document.querySelector('#landing-admin-login').addEventListener('submit', async event => {
 event.preventDefault();
 const form=event.currentTarget,button=form.querySelector('button'),message=document.querySelector('#login-message');
 if(button.disabled)return;
 button.disabled=true;message.textContent='Выполняется вход…';
 try {
  const send=(url,payload)=>fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout(20000)});
  const session=await send('/api/session',{});
  if(!session.ok)throw new Error('Не удалось открыть административную сессию.');
  const response=await send('/api/admin/login',{password:form.elements.password.value});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||'Не удалось войти.');
  form.elements.password.value='';form.hidden=true;message.textContent='Вход выполнен.';
  document.querySelector('#reload-pilots').click();
 } catch(error) {message.textContent=error.message==='Failed to fetch'?'Нет соединения. Повторите вход.':error.message;}
 finally {button.disabled=false;}
});
