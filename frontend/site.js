'use strict';
function calculateEconomy(values) {
 const bounds={requests:1000000,manual:10080,assisted:10080,hourly:1000000,fee:10000000,trialFee:10000000,trialRequests:1000000};
 const data={};
 for(const [key,max] of Object.entries(bounds)){
  const raw=values[key];
  if(raw===undefined||raw===null||String(raw).trim()==='')throw new Error('Заполните все параметры числами от нуля.');
  const n=Number(raw);
  if(!Number.isFinite(n)||n<0||n>max||(['requests','trialRequests'].includes(key)&&!Number.isInteger(n)))throw new Error('Проверьте значения: обращения — целые от 0 до 1 000 000, время — до 10 080 минут, ставка — до 1 000 000 ₽, плата — до 10 000 000 ₽.');
  data[key]=n;
 }
 const valuePerCase=(data.manual-data.assisted)/60*data.hourly;
 const hours=data.requests*(data.manual-data.assisted)/60;
 const labor=hours*data.hourly;
 const threshold=data.fee===0?0:valuePerCase>0?Math.ceil(data.fee/valuePerCase):null;
 const trialLabor=data.trialRequests*valuePerCase;
 const trialThreshold=data.trialFee===0?0:valuePerCase>0?Math.ceil(data.trialFee/valuePerCase):null;
 return {hours,labor,net:labor-data.fee,threshold,trialLabor,trialNet:trialLabor-data.trialFee,valuePerCase,trialThreshold};
}
function validPilotContact(value){return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)||(/^\+?[\d() .-]+$/.test(value)&&(value.match(/\d/g)||[]).length>=7&&(value.match(/\d/g)||[]).length<=15)||/^@[A-Za-z0-9_]{5,32}$/.test(value);}
if(typeof module!=='undefined')module.exports={calculateEconomy,validPilotContact};
if(typeof document!=='undefined'){
 const money=n=>new Intl.NumberFormat('ru-RU',{style:'currency',currency:'RUB',maximumFractionDigits:0}).format(n);
 function renderTeam(){
  const teamForm=document.querySelector('#team-form');if(!teamForm)return;
  const error=document.querySelector('#team-error'),rows=document.querySelector('#team-rows');
  try{
   const model=globalThis.BagVisionEconomics.calculateTeam(Object.fromEntries(new FormData(teamForm)));
   const customer=document.querySelector('#economy-form');
   const value=calculateEconomy(Object.fromEntries(new FormData(customer))).valuePerCase;
   error.hidden=true;rows.replaceChildren();
   const trial=model.trial;
   document.querySelector('#trial-team-result').textContent='Труд: '+money(trial.labor)+' ('+trial.hours+' ч). Платформа и расход: '+money(trial.base+trial.extra)+'. Всего: '+money(trial.total)+'. Расчётный доход: '+money(trial.revenue)+'. Остаток до прочих расходов: '+money(trial.balance)+'.';
   document.querySelector('#integration-result').textContent='Пример отдельно: '+model.assumptions.integrationHours+' ч × '+money(model.assumptions.hourCost)+' = '+money(model.integrationLabor)+' только труда. Обследование, оборудование, сторонние лицензии и сопровождение интеграции оцениваются дополнительно.';
   for(const item of model.scenarios){
    const tr=document.createElement('tr');
    const cell=text=>{const td=document.createElement('td');td.textContent=text;tr.append(td);};
    cell(item.name+' · '+item.cases+' обращений, '+item.photos+' новых фото; '+item.tabHours+' ч окон; '+item.aggregateMB+' МБ данных на запрос');
    cell(money(item.total));cell(money(item.revenue));cell(money(item.balance));cell(money(item.cases*value));
    let note=item.total>item.cases*value?'Учтённые затраты команды выше стоимости времени клиента. При этих предположениях цена, покрывающая затраты, не обоснована пользой.':item.balance<0?'Польза потенциально выше затрат, но выбранная цена не покрывает затраты команды.':'Остаток положительный только до неучтённых расходов; ценность ещё не измерена.';
    if(!item.withinVolume)note+=' За пределами базового объёма: расширение оценивается отдельно.';
    cell(note);rows.append(tr);
   }
   document.querySelector('#team-resource-result').textContent=model.scenarios.map(item=>item.name+': '+Math.round(item.refreshes).toLocaleString('ru-RU')+' обновлений; '+item.storedGB.toFixed(2)+' ГБ хранения; '+item.sourceEgressGB.toFixed(1)+' ГБ из хранилища/базы; труд '+money(item.labor)+', базовая платформа '+money(item.base)+', превышение квот '+money(item.extra)+'.').join(' ');
  }catch(e){error.textContent=e.message;error.hidden=false;rows.replaceChildren();document.querySelector('#trial-team-result').textContent='—';document.querySelector('#team-resource-result').textContent='—';document.querySelector('#integration-result').textContent='—';}
 }
 const assumptionGroups={
  labor:{hourCost:'Стоимость часа команды, ₽/ч',catalogHours:'Подготовка каталога, ч',setupHours:'Настройка, ч',trainingHours:'Обучение, ч',reviewHours:'Разбор результатов, ч',supportHours:'Поддержка, ч/период',maintenanceHours:'Обслуживание, ч/период',integrationHours:'Разработка интеграции, ч'},
  volume:{trialPrice:'Пробное внедрение, ₽',monthlyPrice:'Регулярная плата, ₽/месяц',trialPhotos:'Новых фото за испытание',trialCases:'Поисков за испытание',trialCatalogPhotos:'Начальных эталонных фото на испытании',trialTabHours:'Часов активных окон за испытание',trialAggregateMB:'Общий объём данных на запрос в испытании, МБ',photosPerCase:'Новых фото на обращение в месячных сценариях',catalogPhotos:'Начальных эталонных фото в регулярной работе',featureKB:'Признаки одной фотографии, КБ; измеренное среднее 17,3',photoMB:'Средний сохранённый снимок, МБ',retentionMonths:'Горизонт накопления фото, месяцев',smallCases:'Короткие сеансы: обращений/месяц',smallTabHours:'Короткие сеансы: часов окон/месяц',smallAggregateMB:'Короткие сеансы: прочие данные и история, МБ',mediumCases:'Одно рабочее окно: обращений/месяц',mediumTabHours:'Одно рабочее окно: часов окон/месяц',mediumAggregateMB:'Одно рабочее окно: прочие данные и история, МБ',largeCases:'Несколько окон: обращений/месяц',largeTabHours:'Несколько окон: часов окон/месяц',largeAggregateMB:'Несколько окон: прочие данные и история, МБ'},
  load:{viewsPerCase:'Просмотров изображений на обращение',roiPerCase:'Дополнительных обработок области на обращение',extraCallsPerCase:'Прочих запросов на обращение',pollSeconds:'Интервал обновления, секунд',responseMB:'Ответ страницы, МБ',newCpuSeconds:'Новое фото: активный CPU, секунд',newElapsedSeconds:'Новое фото: длительность с ожиданием, секунд',searchCpuSeconds:'Поиск по признакам: CPU, секунд',searchElapsedSeconds:'Поиск по признакам: длительность, секунд',readCpuSeconds:'Прочие чтения: CPU, секунд',readElapsedSeconds:'Прочие чтения: длительность, секунд',memoryGB:'Память функции, ГБ'},
  rates:{usdRub:'Условный курс для бюджета, ₽/$',vercelBaseUsd:'Vercel Pro, $/месяц',vercelCreditUsd:'Кредит потребления Vercel, $/месяц',databaseBaseUsd:'Supabase Pro, $/месяц',cpuUsd:'Активный CPU, $/ч',memoryUsd:'Память, $/ГБ·ч',invocationsUsd:'Вызовы, $/млн',storageIncludedGB:'Хранение в базовой плате, ГБ',storageUsd:'Сверх квоты хранения, $/ГБ·месяц',egressIncludedGB:'Исходящий трафик Supabase в базовой плате, ГБ',egressUsd:'Сверх квоты трафика, $/ГБ',originIncludedGB:'Передача от функции к CDN в базовой плате, ГБ',originUsd:'Передача от функции к CDN сверх квоты, $/ГБ'}
 };
 const teamForm=document.querySelector('#team-form');
 if(teamForm){for(const [group,fields] of Object.entries(assumptionGroups))for(const [key,label] of Object.entries(fields)){
  const wrapper=document.createElement('label');wrapper.textContent=label;const input=document.createElement('input');input.type='number';input.name=key;input.value=globalThis.BagVisionEconomics.defaults[key];input.min='0';input.max='100000000';input.step='any';wrapper.append(input);teamForm.querySelector('[data-assumptions="'+group+'"]').append(wrapper);
 }teamForm.addEventListener('input',renderTeam);teamForm.addEventListener('submit',e=>e.preventDefault());renderTeam();}

 const economy=document.querySelector('#economy-form');
 if(economy){
  const money=n=>new Intl.NumberFormat('ru-RU',{style:'currency',currency:'RUB',maximumFractionDigits:0}).format(n);
  function updateEconomy(){
   const error=document.querySelector('#economy-error');
   try{
    const result=calculateEconomy(Object.fromEntries(new FormData(economy)));
    document.querySelector('#labor-result').textContent=money(result.labor)+' / мес.';
    document.querySelector('#net-result').textContent=money(result.net)+' / мес.';
    document.querySelector('#coverage-result').textContent=result.threshold===null?'Нет конечного порога: положительного высвобождения времени в предположениях нет.':result.threshold===0?'Плата равна нулю; покрывать её не требуется.':'Порог покрытия регулярной платы: '+result.threshold+' обращений в месяц. Это равенство стоимости времени и платы, а не срок окупаемости.';
    document.querySelector('#trial-coverage-result').textContent=result.trialThreshold===null?'Для разовой платы нет конечного порога при этих предположениях.':'Для покрытия разовой стоимости значением высвобождённого времени — '+result.trialThreshold+' обращений за четыре недели; без добавления месячной платы.';
    document.querySelector('#trial-result').textContent=money(result.trialLabor)+' − '+money(Number(economy.elements.trialFee.value))+' = '+money(result.trialNet)+' за 4 недели';
    document.querySelector('#economy-meaning').textContent=result.net>0?'В этом примере стоимость высвобождённого времени превышает плату за сервис. Предположения ещё нужно проверить.':result.net<0?'В этом примере плата превышает оценку пользы. При таких предположениях подписка не покрывается стоимостью высвобождённого времени.':'В этом примере стоимость времени равна плате. Прочие затраты внедрения не учтены.';
    error.hidden=true;
   }catch(e){
    error.textContent=e.message;error.hidden=false;document.querySelector('#coverage-result').textContent='';document.querySelector('#trial-result').textContent='—';document.querySelector('#trial-coverage-result').textContent='';
    document.querySelector('#labor-result').textContent='—';document.querySelector('#net-result').textContent='—';document.querySelector('#economy-meaning').textContent='Расчёт недоступен, пока значения не исправлены.';
   }
  }
  economy.addEventListener('input',()=>{updateEconomy();renderTeam();});economy.addEventListener('submit',e=>e.preventDefault());updateEconomy();
 }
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
