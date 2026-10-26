'use strict';
const icons = {
 grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
 plane:'<path d="m21 3-7 18-3-8-8-3 18-7ZM11 13l5-5"/>',
 pin:'<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 0 1 14 0Z"/><circle cx="12" cy="10" r="2"/>',
 clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
 check:'<path d="m5 12 4 4L19 6"/>',
 plus:'<path d="M12 5v14M5 12h14"/>',
 alert:'<path d="M10 4 2 18a2 2 0 0 0 2 3h16a2 2 0 0 0 2-3L14 4a2 2 0 0 0-4 0Z"/><path d="M12 9v4m0 4v.1"/>',
 upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
 arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
 search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
 close:'<path d="m6 6 12 12M6 18 18 6"/>',
 play:'<path d="m8 4 12 8-12 8V4Z"/>',
 shield:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-5"/>'
};
const icon = (name, cls='') => `<svg class="icon ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]||icons.search}</svg>`;
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const $ = s=>document.querySelector(s);
const esc = v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let session=null,mode=null;
try{mode=sessionStorage.getItem('bagvision-mode');}catch{}
if(!['user','admin'].includes(mode))mode=null;
session={role:mode==='admin'?'staff':'passenger',mode};
let state=null, selectedBag=null, selectedAlert=null, polling=false, disconnected=false;
let refreshPromise=null,refreshSerial=0;
let filters={search:'',flight:'',status:'',problem:false};
let toastTimer, busy=false, needsShell=false, contextVersion=0, regionPicker=null;
const failedPhotos=new Set(), photoAttempts=new Map();
const reviewDrafts=new Map();
const inputDrafts=new Map();
function reviewDraft(id){if(!reviewDrafts.has(id))reviewDrafts.set(id,{bagId:"",note:""});return reviewDrafts.get(id);}
const sourceNames={simulation:'Симуляция',upload:'Загруженное фото',camera:'Камера'};
const kinds={route:'Отклонение маршрута',delay:'Нет нового наблюдения',identity:'Проверка сумки',missing:'Пропущенный этап'};
const results={matched:'Совпадение по признакам',ambiguous:'Неоднозначный результат',unknown:'Совпадение не найдено',confirmed:'Подтверждено сотрудником',rejected:'Неизвестный объект'};
const time = ts=>{if(!ts)return '—';const date=new Date(ts*1000);const clock=date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});return date.toDateString()===new Date().toDateString()?clock:date.toLocaleDateString('ru-RU',{day:'2-digit',month:'2-digit'})+' '+clock;};
const age = seconds=>seconds==null?'нет наблюдений':seconds<60?`${Math.floor(seconds)} с назад`:seconds<3600?`${Math.floor(seconds/60)} мин назад`:`${Math.floor(seconds/3600)} ч назад`;
const zone = id=>state.zones.find(z=>z.id===id)?.name||'Не наблюдался';
const flight = bag=>state.flights.find(f=>f.id===bag.flight);
const plural = (n,one,few,many)=>{const d=n%10,h=n%100;return n+' '+(d===1&&h!==11?one:d>=2&&d<=4&&(h<12||h>14)?few:many);};
const photoURL=id=>`/api/photos/${encodeURIComponent(id)}?mode=${mode==='admin'?'admin':'user'}`;
function demoPhoto(id){return Boolean(id&&(state?.bags?.some(b=>b.demo&&b.photos.includes(id))||state?.observations?.some(o=>o.demo&&o.photo_id===id)));}
function photoSrc(id){const url=photoURL(id);return photoAttempts.has(id)?url+(url.includes('?')?'&':'?')+'retry='+photoAttempts.get(id):url;}
function noPhoto(demo=false){return `<span class="photo-placeholder">${demo?'Демонстрационная запись':'Нет фотографии'}</span>`;}
function photoError(id){return `<div class="photo-error" role="status">${icon('alert')}<span>Фото не загрузилось</span><button class="text-button" data-retry-photo="${esc(id)}">Повторить загрузку</button></div>`;}
function img(id,alt,cls=''){
 if(!id||demoPhoto(id))return noPhoto(demoPhoto(id));
 if(failedPhotos.has(id))return cls==='candidate-photo'?`<span class="photo-placeholder" role="img" aria-label="Фото не загрузилось">${icon('alert')}</span>`:photoError(id);
 return `<img src="${esc(photoSrc(id))}" data-photo-id="${esc(id)}" alt="${esc(alt)}" class="${cls}" loading="lazy">`;
}
const badge=(text,style='neutral')=>`<span class="badge ${style}">${esc(text)}</span>`;
const activeAlerts=bag=>state.alerts.filter(a=>a.state!=='closed'&&a.restored==null&&(!bag||a.bag_id===bag.id));
function selectionKey(){return `bagvision-selection:${mode}`;}
function savedBag(){try{return sessionStorage.getItem(selectionKey());}catch{return null;}}
function selectBag(id){selectedBag=id;try{if(id)sessionStorage.setItem(selectionKey(),id);else sessionStorage.removeItem(selectionKey());}catch{}}
function zoomPhoto(id,alt){
 if(!id||demoPhoto(id))return `<div class="photo-empty"><p>${demoPhoto(id)?'Демонстрационная запись без настоящего снимка':'Снимок ещё не добавлен'}</p></div>`;
 if(failedPhotos.has(id))return photoError(id);
 return `<button class="photo-zoom" data-photo="${esc(id)}" aria-label="Увеличить: ${esc(alt)}">${img(id,alt)}<span class="zoom-hint">${icon('search')} Увеличить</span></button>`;
}
function stageLabel(b){return {registered:'Ожидает приёма',accepted:'Багаж принят',sorting:'На сортировке',loading:'В зоне погрузки',loaded:'Багаж на борту'}[b.status]||'Ожидает приёма';}
function eventStamp(ts,demo=false){return time(ts)+(demo?' · сценарное время':'');}
function lastStamp(b){return !b.last?'После первого подтверждённого снимка':b.demo?time(b.last.ts)+' · '+(state.demo.running?'сценарий идёт':'сценарий на паузе'):time(b.last.ts)+' · '+age(b.age_seconds);}
function passengerAlert(a){
 if(a.kind==='route'){
  if(a.restored)return 'Маршрут восстановлен по новому подтверждённому снимку.';
  const b=state.bags.find(b=>b.id===a.bag_id);
  if(restoreAllowed(a,b))return a.state==='working'?'Новый снимок подтверждает нужную зону. Сотрудник проверяет восстановление маршрута.':'Новый снимок подтверждает нужную зону. Восстановление маршрута ещё нужно подтвердить.';
  return a.state==='working'?'Багаж обнаружен вне назначенной зоны. Сотрудник проверяет маршрут.':'Багаж обнаружен вне назначенной зоны. Требуется проверка маршрута.';
 }
 if(a.kind==='delay')return a.restored?'Получен новый подтверждённый снимок.':'Давно нет нового снимка. Последнее обнаружение сохранено — это не означает потерю багажа.';
 if(a.kind==='missing')return a.state==='closed'?'Запись о пропущенном этапе проверена. Последнее обнаружение сохранено.':'Один из предыдущих этапов не зафиксирован. Последнее обнаружение багажа сохранено.';
 return 'Новый снимок проверен сотрудником.';
}
function alertTitle(a){
 if(a.kind!=='identity')return a.restored&&a.kind==='route'?'Маршрут восстановлен':a.restored&&a.kind==='delay'?'Наблюдение обновлено':a.kind==='route'&&restoreAllowed(a,state.bags.find(b=>b.id===a.bag_id))?'Проверка восстановления':kinds[a.kind];
 const o=state.observations.find(o=>o.id===a.observation_id);
 return o?.bag_id?'Сумка подтверждена':o?.result==='rejected'?'Неизвестная сумка':o?.candidates?.length?'Требуется подтверждение':'Совпадение не найдено';
}
function alertExplanation(a){
 if(a.kind==='identity'){
  const o=state.observations.find(o=>o.id===a.observation_id);
  if(o?.demo)return o.bag_id?'Сумка подтверждена в демонстрационном сценарии. Пассажиру виден сценарный этап.':o.result==='rejected'?'В сценарии сумка отмечена как неизвестная.':'Это сценарная задача. Выберите сумку для демонстрации; реальные снимки здесь не сопоставляются.';
  return !o?'Снимок пока недоступен. Обновите данные и попробуйте ещё раз.':o.bag_id?'Сумка подтверждена сотрудником по снимку. Этап виден пассажиру.':o.result==='rejected'?'Объект отмечен как неизвестный. Он не связан с багажом пассажира.':o.candidates.length?'Нейросеть предложила кандидатов. Сравните фотографии и подтвердите совпадение вручную.':'Подходящая сумка не найдена. Проверьте доступные сумки или отметьте объект как неизвестный.';
 }
 if(a.restored&&a.kind==='route')return 'Восстановление маршрута подтверждено сотрудником по новому наблюдению в допустимой зоне.';
 if(a.restored&&a.kind==='delay')return 'Новое наблюдение получено; сотрудник подтвердил восстановление.';
 if(a.kind==='route'&&restoreAllowed(a,state.bags.find(b=>b.id===a.bag_id)))return 'Получено новое подтверждённое наблюдение в допустимой зоне. Проверьте его и подтвердите восстановление маршрута.';
 return a.reason;
}
function restoreAllowed(a,b){
 if(!b?.last||b.last.ts<=a.created)return false;
 const f=flight(b),allowed=a.kind==='route'?[f.zone,f.aircraft]:['checkin','sort',f.zone,f.aircraft];
 return allowed.includes(b.last.zone)&&(b.last.zone===f.aircraft||b.age_seconds<=state.settings.wait_seconds);
}
function toast(message,error=false){const el=$('#toast');el.textContent=message;el.classList.toggle('error',error);el.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,5000);}
async function api(path,body){
 const requestedContext=contextVersion;
 let response;try{response=await fetch(path,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-BagVision-Mode':mode||'user'},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(['/api/user/bags','/api/user/search','/api/admin/catalog','/api/admin/observations'].includes(path)&&body?300000:30000)});}catch{if(requestedContext===contextVersion)connection(false);const error=new Error('Не удалось связаться с сервисом. Проверьте соединение и повторите попытку.');error.network=true;throw error;}
 // An HTTP rejection still proves that the server answered, including 401 before login.
 if(requestedContext===contextVersion)connection(true);
 let data;try{data=await response.json();}catch{const error=new Error(response.status===413?'Фотографии слишком большие. Выберите меньшие файлы.':'Не удалось получить ответ сервиса. Попробуйте ещё раз.');error.status=response.status;throw error;}
 if(!response.ok){let message=typeof data.error==='string'?data.error:'Не удалось выполнить запрос. Попробуйте ещё раз.';
 if(response.status===404&&['/api/session','/api/state','/api/admin/login','/api/admin/logout'].includes(path))message='Сервер не поддерживает текущий интерфейс входа (HTTP 404). Перезапустите BagVision из актуальной папки проекта и обновите страницу с Ctrl+Shift+R.';
 if(/нейросетевую операцию/i.test(message))message='Нейросетевой поиск сейчас недоступен. Попробуйте позже. Другой алгоритм не использовался.';
 else if(/event_id/i.test(message))message='Не удалось повторить отправку. Обновите данные и проверьте, сохранился ли результат.';
 const error=new Error(message);error.status=response.status;throw error;}return data;
}
function connection(ok){
 disconnected=!ok;$('#connection').innerHTML=`<span class="live-dot ${ok?'':'offline'}"></span>${ok?'Подключено':'Нет соединения'}`;
 const banner=$('#connection-banner');banner.hidden=ok||!state;banner.textContent='Соединение с сервером потеряно. Показаны последние полученные данные; время наблюдений сохранено. Повторяем подключение…';
}
function chooseMode(){
 contextVersion++;refreshSerial++;busy=false;regionPicker?.close();
 $('#main')._html=null;mode=null;state=null;selectedAlert=null;try{sessionStorage.removeItem('bagvision-mode');}catch{}
 $('#main').innerHTML=`<section class="mode-intro"><p class="subtle-label">BagVision · прототип</p><h1>Ваша сумка. Понятный маршрут.</h1><p>Найдите похожую сумку по фото и посмотрите подтверждённые этапы перевозки.</p></section><div class="mode-cards"><button data-mode="user"><h2>Пользователь</h2><p>Найти свою сумку и посмотреть маршрут</p>${icon('arrow')}</button><button data-mode="admin"><h2>Администратор</h2><p>Управлять каталогом и заявками</p>${icon('arrow')}</button></div>`;
 $('#mode-label').textContent='Выберите режим';
}
async function setMode(next){
 contextVersion++;busy=false;regionPicker?.close();
 failedPhotos.clear();photoAttempts.clear();
 mode=next;session={role:next==='admin'?'staff':'passenger',mode:next};state=null;selectedBag=savedBag();selectedAlert=null;
 try{sessionStorage.setItem('bagvision-mode',next);}catch{}
 renderShell();await refresh();
}
function adminLogin(){
 needsShell=true;
 setHTML('#main',`<section class="login-card"><h1>Вход администратора</h1><p>Каталог и заявки доступны после проверки серверного пароля.</p><form id="admin-login-form"><label>Пароль<input type="password" name="password" autocomplete="current-password" maxlength="512" required></label><p class="form-error" role="alert"></p><button class="primary" type="submit">Войти</button><button type="button" data-action="switch-mode">Назад к выбору режима</button></form></section>`);
}
async function login(){try{await api('/api/session',{});if(mode)await setMode(mode);else chooseMode();}catch(e){setHTML('#main',`<section class="empty-state"><h1>Не удалось открыть приложение</h1><p>${esc(e.message)}</p><button data-action="retry">Повторить</button></section>`);}}
function renderShell(){
 $('#main')._html=null;$('#mode-label').textContent=mode==='admin'?'Администратор':'Пользователь';
 if(!state){needsShell=true;$('#main').innerHTML='<div class="skeleton-page" role="status"><div class="skeleton skeleton-card"></div><p>Загружаем данные…</p></div>';return;}
 needsShell=false;$('#main').innerHTML=mode==='user'?userShell():workspaceShell();
}
async function refresh(){
 if(!mode)return;refreshSerial++;
 if(refreshPromise)return refreshPromise;
 polling=true;
 refreshPromise=(async()=>{
  let serial;
  do{
   serial=refreshSerial;const requestedMode=mode;
   try{const next=await api('/api/state');if(mode!==requestedMode||serial!==refreshSerial)continue;if(mode==='user'){next.bags=next.bags.filter(b=>!removedPersonal.has(b.id));next.queries=(next.queries||[]).filter(q=>!removedPersonal.has(q.bag_id));next.tickets=(next.tickets||[]).filter(t=>!removedPersonal.has(t.bag_id));}state=next;connection(true);if(needsShell)renderShell();if(!state.bags.some(b=>b.id===selectedBag))selectBag(mode==='user'?state.bags[0]?.id||null:null);update();}
   catch(e){if(mode!==requestedMode||serial!==refreshSerial)continue;if(e.status===401||e.status===403){state=null;if(mode==='admin')adminLogin();else{try{await api('/api/session',{});}catch{}needsShell=true;}}else if(!state){needsShell=true;setHTML('#main',`<section class="empty-state"><h1>Данные недоступны</h1><p>${esc(e.message)}</p><button data-action="retry">Повторить загрузку</button></section>`);}else toast(e.message,true);}
  }while(mode&&serial!==refreshSerial);
 })();
 try{await refreshPromise;}finally{refreshPromise=null;polling=false;}
}
function setHTML(selector,html){const el=$(selector);if(!el)return;if(el._html===html)return;
 // Keep keyboard focus and scroll position when live data changes.
 const focus=el.contains(document.activeElement)?document.activeElement:null;
 if(focus&&['INPUT','SELECT','TEXTAREA'].includes(focus.tagName)&&selector!=='#alert-detail')return;
 for(const field of el.querySelectorAll('input,textarea,select')){if(/^(ticket-description$|proposal-|resolution-)/.test(field.id))inputDrafts.set(field.id==='ticket-description'?(el._draftScope||mode+':'+selectedBag)+':'+field.id:'admin:'+field.id,field.value);}
 const key=focus?.getAttribute('data-focus');const top=el.scrollTop;
 const scrolls=[...el.querySelectorAll('.history')].map(node=>node.scrollTop);
 const selection=focus?.tagName==='TEXTAREA'?[focus.selectionStart,focus.selectionEnd]:null;
 const disclosures=new Map([...el.querySelectorAll('details[data-section]')].map(node=>[node.dataset.section,node.open]));
 const oldImages=new Map();for(const node of el.querySelectorAll('img')){const src=node.getAttribute('src');if(!oldImages.has(src))oldImages.set(src,[]);oldImages.get(src).push(node);}
 const template=document.createElement('template');template.innerHTML=html;
 for(const next of template.content.querySelectorAll('img')){const old=oldImages.get(next.getAttribute('src'))?.shift();if(old){old.alt=next.alt;old.className=next.className;next.replaceWith(old);}}
 el.replaceChildren(template.content);el._html=html;el.scrollTop=top;el._draftScope=mode+':'+selectedBag;
 for(const field of el.querySelectorAll('input,textarea,select')){const draft=inputDrafts.get(field.id==='ticket-description'?mode+':'+selectedBag+':'+field.id:'admin:'+field.id);if(/^(ticket-description$|proposal-|resolution-)/.test(field.id)&&draft!==undefined)field.value=draft;}
 el.querySelectorAll('details[data-section]').forEach(node=>{if(disclosures.has(node.dataset.section))node.open=disclosures.get(node.dataset.section);});
 el.querySelectorAll('.history').forEach((node,index)=>node.scrollTop=scrolls[index]||0);
 if(key){const next=el.querySelector(`[data-focus="${CSS.escape(key)}"]`);next?.focus({preventScroll:true});if(selection&&next?.setSelectionRange)next.setSelectionRange(...selection);}
}
function workspaceShell(){return `<div id="workspace-heading"></div><div id="bag-list"></div><div id="workspace-main"></div><section id="task-summary" aria-label="Незавершённые проверки"></section><div id="alert-detail"></div><div id="extra-history"></div><section id="ticket-queue"></section><details class="disclosure" data-section="technology"><summary>Дополнительные настройки</summary><div id="matching-engine"></div><p class="card-note">Административный каталог общий. Личные фото и заявки изолированы гостевыми сессиями. Автоматические камеры контрольных зон не подключены. Снимки добавляются вручную. Рейсы и зоны — тестовая схема.</p><button data-action="settings">Настройки сравнения</button></details>`;}
function workspace(){
 const b=state.bags.find(x=>x.id===selectedBag),active=activeAlerts();
 if(selectedAlert&&!active.some(a=>a.id===selectedAlert))selectedAlert=null;
 setHTML('#workspace-heading',true?`<div class="page-heading"><div><h1>Каталог багажа</h1><p>Фото → проверка → подтверждённый этап</p></div><button data-action="register">Добавить в каталог</button><a class="pilot-admin-link" href="/pilot-requests">Заявки на внедрение</a><button data-action="admin-logout">Выйти</button></div>`:'');
 table();
 if(!b){setHTML('#workspace-main',state.bags.length?'<p class="list-empty">Выберите объект каталога, чтобы посмотреть фотографии и маршрут.</p>':`<section class="empty-state"><h2>Каталог пока пуст</h2><p>Добавьте настоящие фотографии или выполните подготовленный импорт.</p><button class="primary" data-action="register">Добавить в каталог</button></section>`);}

 else{
 const f=flight(b)||{},obs=state.observations.filter(o=>o.bag_id===b.id&&o.result!=='retracted'),route=active.find(a=>a.bag_id===b.id&&a.kind==='route');
 setHTML('#workspace-main',`<article class="trip-card" aria-labelledby="trip-title"><header class="trip-header"><div class="flight-heading"><strong>${esc(f.number||'Без рейса')}</strong><span>${f.destination?'Москва → '+esc(f.destination):'Рейс не назначен'}</span></div><span class="subtle-label">Тестовый рейс</span></header><div class="presentation-trip"><div class="registered-photo">${zoomPhoto(b.photos[0],b.name)}</div><div class="trip-overview"><h2 id="trip-title">${esc(b.name)}</h2><p class="bag-id">${esc(b.id)}</p><h3 class="current-status">${esc(b.last?stageLabel(b):b.flight?'Ожидает приёма':'В каталоге')}</h3><dl class="last-detection"><div><dt>Последнее подтверждённое наблюдение</dt><dd>${esc(b.last?zone(b.last.zone):'Ожидаем снимок из зоны приёма')}</dd></div><div><dt>Время загрузки</dt><dd>${b.last?esc(lastStamp(b)):'Ещё не принят в аэропорту'}</dd></div></dl><button class="primary next-step" data-action="observe">${icon('upload')} Добавить снимок из зоны</button><div class="button-row"><button data-action="add-views">Добавить ракурсы</button>${!b.last?'<button data-action="plan">Назначить тестовый рейс</button>':''}</div></div><section class="journey" aria-label="Маршрут багажа">${timeline(b,obs)}</section>${route?`<aside class="workspace-warning" role="note"><strong>Отклонение маршрута</strong><p>Назначена: ${esc(zone(f.zone))}. Обнаружена: ${esc(zone(state.observations.find(o=>o.id===route.observation_id)?.zone))}.</p><p>${restoreAllowed(route,b)?'Новый снимок в допустимой зоне подтверждён. Теперь можно восстановить маршрут.':'Для восстановления добавьте и подтвердите новый снимок в назначенной зоне.'}</p><button data-employee="restore" data-alert-id="${route.id}" data-focus="restore-${route.id}" ${restoreAllowed(route,b)?'':'disabled'}>Подтвердить восстановление</button></aside>`:''}<p class="tracking-note">Этапы появляются после проверки снимка. Между контрольными точками местоположение неизвестно.</p></div></article><details class="disclosure" data-section="history-${b.id}"><summary>История перевозки и решений <span>${obs.length} подтверждённых снимков</span></summary>${history(b)}</details>${sourceDetails(b)}`);
 }
 const tasks=active.filter(a=>a.kind!=='route'||a.bag_id!==b?.id);
 setHTML('#task-summary',active.length?`<div class="section-heading"><h2>Требуется действие <span class="badge warning">${active.length}</span></h2></div>${tasks.map(a=>`<button class="pending-task ${selectedAlert===a.id?'selected':''}" data-alert="${a.id}" data-focus="alert-${a.id}"><span><strong>${esc(alertTitle(a))}</strong><small>${esc(a.bag_id?state.bags.find(b=>b.id===a.bag_id)?.name:zone(state.observations.find(o=>o.id===a.observation_id)?.zone))} · ${eventStamp(a.created,Boolean(a.demo))}</small></span>${icon('arrow')}</button>`).join('')}`:state.observations.length?'<p class="queue-empty">Незавершённых проверок нет</p>':'');
 setHTML('#alert-detail',alertDetail());
 const unknown=state.observations.filter(o=>o.result==='rejected');
 setHTML('#extra-history',unknown.length?`<details class="disclosure" data-section="unknown-history"><summary>Проверки без совпадения <span>${unknown.length}</span></summary><ol class="history">${unknown.map(o=>`<li><div><strong>Подходящей сумки нет</strong><p>${esc(zone(o.zone))} · ${eventStamp(o.ts,Boolean(o.demo))}</p>${zoomPhoto(o.photo_id,'Снимок без совпадения')}</div></li>`).join('')}</ol></details>`:'');
 renderTickets();
 setHTML('#matching-engine',`<p><strong>${esc(state.matching?.name||'Движок недоступен')}</strong></p><p class="card-note">Сходство — мера похожести снимков, не вероятность правильного ответа. Совпадение всегда подтверждается вручную.</p>`);
}
function table(){
 const bags=state.bags.filter(b=>!filters.search||`${b.name} ${b.id}`.toLocaleLowerCase('ru').includes(filters.search.toLocaleLowerCase('ru')));
 setHTML('#bag-list',state.bags.length?`<div class="bag-picker"><label class="search-field">${icon('search')}<input id="search" placeholder="Найти сумку" aria-label="Поиск сумки"></label><div id="bag-choices" class="bag-choices"></div></div>`:'');
 setHTML('#bag-choices',bags.map(b=>`<button class="bag-choice ${b.id===selectedBag?'selected':''}" data-bag="${b.id}" data-focus="bag-${b.id}" aria-pressed="${b.id===selectedBag}">${img(b.photos[0],b.name,'candidate-photo')}<span><strong>${esc(b.name)}</strong><small>${esc(flight(b)?.number||'Без рейса')} · ${plural(b.photos.length,'ракурс','ракурса','ракурсов')}${b.catalog?.status==='error'?' · Не готов к поиску':mode==='admin'&&!b.catalog?' · Архив, не в поиске':''}</small></span></button>`).join('')||'<p>Сумка не найдена. Измените запрос.</p>');
}
function timeline(b,obs){
 const f=flight(b);if(!f)return '<p class="card-note">Отметок маршрута пока нет</p>';const stages=[['checkin','Приём'],['sort','Сортировка'],[f.zone,'Зона погрузки'],[f.aircraft,'На борту']];
 return `<ol class="timeline">${stages.map(([id,name],i)=>{const o=obs.find(x=>x.zone===id);return `<li class="${o?'done':''} ${b.last?.zone===id?'current':''}" ${b.last?.zone===id?'aria-current="step"':''}><span class="step-dot">${o?icon('check'):i+1}</span><strong>${name}</strong><span class="step-time">${o?time(o.ts):''}</span></li>`;}).join('')}</ol>`;
}
function history(b){
 const obs=state.observations.filter(o=>o.bag_id===b.id).map(o=>({ts:o.ts,title:zone(o.zone),desc:sourceNames[o.source]+(o.source==='simulation'?' · сценарное событие':o.result==='confirmed'?' · подтверждено сотрудником':o.result==='retracted'?' · подтверждение отменено':' · наблюдение сохранено'),type:'observation',demo:o.demo,observation:o}));
 const staff=session.role==='staff';
 const actions=state.actions.filter(a=>a.bag_id===b.id&&(staff||a.kind==='registered')).map(a=>({ts:a.ts,title:staff?a.note:'Сумка добавлена',desc:staff?'Решение сохранено':'Фото сохранены. Приём в аэропорту ещё ожидается.',type:'action',demo:a.demo}));
 const alerts=state.alerts.filter(a=>a.bag_id===b.id&&(staff||a.kind!=='identity')).map(a=>({ts:!staff&&a.restored?a.restored:a.created,title:!staff&&a.restored?(a.kind==='route'?'Маршрут восстановлен':'Наблюдение обновлено'):kinds[a.kind],desc:staff?a.reason:passengerAlert(a),type:'alert',demo:a.demo}));
 const events=[...obs,...actions,...alerts].sort((a,b)=>b.ts-a.ts);
 return events.length?`<ol class="history">${events.map(e=>`<li class="${e.type}"><span class="event-dot">${icon(e.type==='alert'?'alert':e.type==='action'?'shield':'pin')}</span><div><strong>${esc(e.title)}</strong><p>${esc(e.desc)}</p>${e.observation?.result==='confirmed'&&mode==='admin'?`<button class="text-button" data-action="correct-observation" data-observation="${esc(e.observation.id)}">Исправить наблюдение</button>`:''}</div><time>${eventStamp(e.ts,Boolean(e.demo))}</time></li>`).join('')}</ol>`:'<div class="empty small">Событий пока нет. Ожидаем первое наблюдение.</div>';
}
function alertDetail(){
 const a=activeAlerts().find(x=>x.id===selectedAlert);if(!a||a.kind==='route')return '';
 const o=state.observations.find(x=>x.id===a.observation_id),b=state.bags.find(x=>x.id===a.bag_id),draft=reviewDraft(a.id);
 const title=alertTitle(a);
 const explanation=alertExplanation(a);let content='';
 if(a.kind==='identity'){
  const pending=o&&!o.bag_id&&o.result!=='rejected';
  const preview=state.bags.find(x=>x.id===(o?.bag_id||draft.bagId));
  content=`<div class="identity-review"><div class="compare-photos"><figure><figcaption>Снимок из зоны <small>${esc(o?zone(o.zone):'—')} · ${o?eventStamp(o.ts,Boolean(o.demo)):'—'} · ${esc(o?sourceNames[o.source]:'')}</small></figcaption>${zoomPhoto(o?.photo_id,'Снимок из контрольной зоны')}</figure><figure><figcaption>Фото при регистрации<small>${preview?esc(preview.name):'Выберите сумку'}</small></figcaption>${preview?zoomPhoto(preview.photos[0],preview.name):'<div class="photo-empty"><p>Выберите сумку ниже, чтобы сравнить снимки</p></div>'}<div class="reference-strip">${(preview?.photos.slice(1)||[]).map(id=>zoomPhoto(id,preview.name)).join('')}</div></figure></div>
  <p class="similarity-note">Сходство помогает сравнить варианты, но не означает вероятность правильного ответа. ${o?.demo?'В этой задаче варианты заданы сценарием, нейросеть не запускалась.':'Высокое сходство не заменяет решение сотрудника.'}</p>
  <div class="candidate-list">${(o?.candidates||[]).map(c=>{const bag=state.bags.find(b=>b.id===c.bag_id);return `<button class="candidate ${draft.bagId===c.bag_id?'selected':''}" data-candidate="${esc(c.bag_id)}" data-focus="choice-${a.id}-${esc(c.bag_id)}" data-alert-id="${a.id}" aria-pressed="${draft.bagId===c.bag_id}" ${pending?'':'disabled'}>${img(bag?.photos[0],bag?.name||c.bag_id,'candidate-photo')}<span><strong>${esc(bag?.name||c.bag_id)}</strong><small>${esc(c.bag_id)}</small></span>${o.demo?'<span class="candidate-score">Сценарный вариант</span>':`<span class="candidate-score">Сходство<strong>${c.score.toFixed(3)}</strong></span>`}</button>`;}).join('')||'<p>Подходящих вариантов нет. Вы можете выбрать сумку из списка или отметить, что её нет в базе.</p>'}</div>
  <div class="media-retries">${(o?.candidates||[]).map(c=>state.bags.find(b=>b.id===c.bag_id)).filter(b=>b&&!b.demo&&failedPhotos.has(b.photos[0])).map(b=>`<button class="text-button" data-retry-photo="${esc(b.photos[0])}">Повторить фото: ${esc(b.name)}</button>`).join('')}</div>
  ${pending?`<label>Выбор сумки<select id="candidate-select" data-focus="candidate-${a.id}"><option value="">Выберите проверенную сумку</option>${state.bags.filter(b=>Boolean(b.demo)===Boolean(o.demo)).map(b=>`<option value="${b.id}" ${draft.bagId===b.id?'selected':''}>${esc(b.id)} · ${esc(b.name)}</option>`).join('')}</select></label><div class="button-row identity-actions"><button class="primary" data-employee="confirm" data-alert-id="${a.id}" data-focus="employee-confirm" ${draft.bagId?'':'disabled'}>Подтвердить совпадение</button><button data-employee="unknown" data-alert-id="${a.id}" data-focus="employee-unknown">Подходящей сумки нет</button></div>`:badge(o?.bag_id?`Сумка подтверждена · ${o.bag_id}`:'Сумка не выбрана',o?.bag_id?'good':'neutral')}</div>`;
 }else{
  const latest=b?.last;
  content=`<div class="evidence-grid"><div><span class="label">Назначенная зона</span><strong>${esc(b?zone(flight(b).zone):'—')}</strong><p>Приём → сортировка → ${b?esc(zone(flight(b).zone)):'—'} → борт</p></div><div><span class="label">Где возникло отклонение</span><strong>${esc(o?zone(o.zone):'—')}</strong><p>${o?`${eventStamp(o.ts,Boolean(o.demo))} · ${esc(sourceNames[o.source])}`:'—'}</p></div><div><span class="label">Последнее обнаружение</span><strong>${esc(latest?zone(latest.zone):'Нет')}</strong><p>${latest?`${lastStamp(b)}`:'Ожидаем наблюдение'}</p></div></div>`;
  if(a.kind==='missing')content+=`<label>Результат проверки<textarea id="resolution-note" data-focus="note-${a.id}" maxlength="500" placeholder="Почему этап не наблюдался и что проверил сотрудник">${esc(draft.note)}</textarea></label>`;
 }
 const canRestore=['route','delay'].includes(a.kind)&&!a.restored;
 return `<section class="card alert-detail" data-alert-state="${a.id}" data-alert-kind="${a.kind}"><div class="section-heading"><h2>${esc(title)}</h2><button class="icon-button" data-action="close-alert-panel" aria-label="Закрыть проверку">${icon('close')}</button></div><p class="alert-explanation">${esc(explanation)}</p>${content}${a.kind==='missing'?`<button class="primary" data-employee="close" data-alert-id="${a.id}" data-focus="employee-close">Сохранить результат проверки</button>`:canRestore?`<button class="primary" data-employee="restore" data-alert-id="${a.id}" ${restoreAllowed(a,b)?'':'disabled'}>Подтвердить восстановление</button>`:''}</section>`;
}
function update(){if(state){if(mode==='user'){
 userWorkspace();const detail=$('#personal-detail-route');if($('#modal').open&&detail?.dataset?.personal){const bag=state.bags.find(b=>b.id===detail.dataset.personal);if(bag)setHTML('#personal-detail-route',bag.link?userRoute(bag.route):'<p>Подтвердите свою сумку среди результатов поиска.</p>');else $('#modal').close();}
 }else workspace();}}
function modal(title,body){$('#modal-content').innerHTML=`<div class="modal-head"><h2 id="modal-title">${title}</h2><button class="icon-button" data-action="close-modal" aria-label="Закрыть">${icon('close')}</button></div>${body}`;$('#modal').showModal();}
function uploadField(name,title,multiple=false){return `<section class="upload-zone" aria-label="${title}">${icon('upload')}<strong>${title}</strong><div class="photo-source-actions"><button type="button" data-action="take-photo">Сделать фото</button><button type="button" data-action="choose-files">Выбрать из файлов</button></div><span>JPEG, PNG, WebP · до 5 МБ${multiple?' · до 4 фото':''}</span><input id="${name==='images'?'register-files':'observe-file'}" class="file-input" name="${name}" type="file" accept="image/jpeg,image/png,image/webp" ${multiple?'multiple':''} aria-label="Выбрать ${multiple?'фотографии':'фотографию'} из файлов"></section><div class="file-previews" id="file-previews" aria-live="polite"></div>`;}
function registerDialog(existing=null){
 const bag=existing?state.bags.find(b=>b.id===existing):null,remaining=mode==='user'&&bag?4-bag.photos.length:4;
 if(remaining<=0){toast('Сохранены четыре ракурса этой сумки.');return;}
 modal(existing?'Добавить ракурс':mode==='admin'?'Добавить в каталог':'Фото моего багажа',`<p class="form-intro">Сфотографируйте сумку целиком. Можно добавить несколько ракурсов.</p><form id="register-form" data-max-photos="${remaining}" ${existing?`data-catalog-id="${esc(existing)}"`:''}>${uploadField('images','Добавить фото сумки',true)}${mode==='admin'&&!existing?`<label>Тестовый рейс (необязательно)<select name="flight"><option value="">Без рейса</option>${state.flights.map(f=>`<option value="${f.id}">${esc(f.number)} · ${esc(f.destination)}</option>`).join('')}</select></label>`:''}${!existing?'<label>Название сумки<input name="name" maxlength="80" placeholder="Моя сумка"></label>':'<p>Новый снимок добавится к этой карточке. Привязка и маршрут сохранятся.</p>'}<p class="form-error" role="alert"></p><button type="submit" class="primary">${existing?'Добавить ракурс':mode==='admin'?'Сохранить в каталоге':'Сохранить мой багаж'}</button></form>`);
}
function observeDialog(){let saved;try{saved=sessionStorage.getItem('bagvision-working-zone');}catch{}modal('Добавить наблюдение',`<p class="form-intro">Выберите зону, сделайте фото и сравните его с каталогом. Наблюдение запишется только после вашего подтверждения.</p><form id="observe-form"><label>Контрольная зона<select name="zone">${state.zones.map(z=>`<option value="${z.id}" ${z.id===saved?'selected':''}>${esc(z.name)}</option>`).join('')}</select></label>${uploadField('image','Фото из контрольной зоны')}<p class="form-error" role="alert"></p><button type="submit" class="primary">Сравнить фото</button></form>`);}
function correctionDialog(id){
 const o=state.observations.find(o=>o.id===id);if(!o||o.result!=='confirmed')return;
 modal('Исправить наблюдение',`<p>Исходная отметка останется в истории как отменённая. Выберите правильную сумку и зону либо оставьте «Снять подтверждение». Время исходного снимка сохранится.</p><div class="correction-photo">${zoomPhoto(o.photo_id,'Исправляемый снимок')}</div><form id="correction-form" data-observation-id="${esc(id)}"><label>Результат проверки<select name="catalog_id"><option value="">Снять подтверждение без замены</option>${state.bags.map(b=>`<option value="${b.id}">${esc(b.name)}</option>`).join('')}</select></label><label>Правильная зона<select name="zone">${state.zones.map(z=>`<option value="${z.id}" ${z.id===o.zone?'selected':''}>${esc(z.name)}</option>`).join('')}</select></label><label>Причина исправления<textarea name="note" required minlength="3" maxlength="500"></textarea></label><p class="form-error" role="alert"></p><button type="submit" class="primary">Сохранить исправление</button></form>`);
}
function settingsDialog(){modal('Настройки сравнения',`<form id="settings-form"><label>Минимальное сходство<input name="threshold" type="number" min="0.5" max="1" step="0.01" value="${state.settings.threshold}" required></label><label>Минимальная разница между первым и вторым вариантом<input name="margin" type="number" min="0.01" max="0.5" step="0.01" value="${state.settings.margin}" required></label><label>Срок актуальности снимка для восстановления, секунды<input name="wait_seconds" type="number" min="10" max="86400" value="${state.settings.wait_seconds}" required></label><p class="card-note">Сходство не является вероятностью. Изменения применяются к следующим проверкам.</p><p class="form-error" role="alert"></p><button class="primary" type="submit">Сохранить настройки</button></form>`);}
async function readFiles(files){
 if(!files.length||files.length>4)throw new Error('Выберите от одной до четырёх фотографий.');
 const images=[];
 for(const file of files){
  if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024)throw new Error('Допустимы JPEG, PNG, WebP до 5 МБ.');
  let bitmap;
  try{bitmap=await createImageBitmap(file);}catch{throw new Error('Не удалось прочитать изображение. Выберите другой файл.');}
  try{
   if(bitmap.width*bitmap.height>16000000)throw new Error('Фотография должна содержать не более 16 Мп.');
   const scale=Math.min(1,1000/Math.max(bitmap.width,bitmap.height));
   const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));
   const context=canvas.getContext('2d');context.fillStyle='#ffffff';context.fillRect(0,0,canvas.width,canvas.height);context.drawImage(bitmap,0,0,canvas.width,canvas.height);
   const data=canvas.toDataURL('image/jpeg',.85).split(',')[1];
   if(data.length>800000)throw new Error('Слишком подробное изображение. Уменьшите фотографию и повторите.');
   images.push({type:'image/jpeg',data});
  }finally{bitmap.close();}
 }
 return images;
}
let previewURLs=[];
const formPhotos=new WeakMap();
let camera=null;
function clearPreviews(){previewURLs.forEach(URL.revokeObjectURL);previewURLs=[];}
function selectedFiles(form,name){return formPhotos.get(form)||[...(form.elements[name]?.files||[])];}
function renderPreviews(form){
 clearPreviews();const target=form.querySelector('.file-previews');target.replaceChildren();
 const files=formPhotos.get(form)||[];
 files.forEach((file,index)=>{
  const figure=document.createElement('figure'),photo=document.createElement('img'),remove=document.createElement('button');
  const url=URL.createObjectURL(file);previewURLs.push(url);photo.src=url;photo.alt='Выбранное фото '+(index+1);
  remove.type='button';remove.textContent='Удалить';remove.dataset.removePhoto=String(index);remove.setAttribute('aria-label','Удалить фото '+(index+1));
  figure.append(photo,remove);target.append(figure);
 });
 const full=form.id==='register-form'&&files.length>=(Number(form.dataset.maxPhotos)||4);
 for(const node of form.querySelectorAll('[data-action="take-photo"],[data-action="choose-files"]'))node.disabled=full;
}
function addFormPhotos(form,incoming){
 if(form.dataset.busy==='true')throw new Error('Дождитесь окончания отправки.');
 const multiple=form.id==='register-form',next=multiple?[...(formPhotos.get(form)||[]),...incoming]:[...incoming];
 if(!incoming.length)return;
 if(next.length>(multiple?(Number(form.dataset.maxPhotos)||4):1))throw new Error(multiple?'Можно добавить не больше четырёх фото. Удалите лишний ракурс.':'Выберите одну фотографию.');
 for(const file of incoming)if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024)throw new Error('Допустимы JPEG, PNG, WebP до 5 МБ.');
 formPhotos.set(form,next);form.querySelector('.form-error').textContent='';renderPreviews(form);
}
function openCamera(form){
 camera ||= new BagVisionCamera($('#camera-dialog'));
 camera.open(file=>{if(!form.isConnected)throw new Error('Форма закрыта. Откройте её и повторите.');addFormPhotos(form,[file]);},()=>{if(form.isConnected)form.querySelector('input[type="file"]').click();});
}
$('#modal').addEventListener('close',()=>{camera?.close();clearPreviews();});
globalThis.addEventListener?.('pagehide',()=>{camera?.close();regionPicker?.close();});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&camera?.mode!=='native')camera?.close();});
document.addEventListener('error',e=>{
 if(e.target.id==='photo-full'){$('#photo-full').hidden=true;$('#photo-error').hidden=false;const retry=$('#photo-error [data-retry-photo]');if(retry)retry.dataset.retryPhoto=e.target.dataset.photoId;return;}
 const id=e.target.dataset?.photoId;if(e.target.tagName==='IMG'&&id){failedPhotos.add(id);update();}
},true);
document.addEventListener('change',async e=>{
 if(e.target.id==='candidate-select'&&selectedAlert){reviewDraft(selectedAlert).bagId=e.target.value;update();return;}
 if(e.target.id==='filter-flight')filters.flight=e.target.value;
 if(e.target.id==='filter-status')filters.status=e.target.value;
 if(e.target.id==='filter-problem')filters.problem=e.target.checked;
 if(e.target.id.startsWith('filter-'))table();
 if(e.target.type==='file'&&e.target.name){
 const form=e.target.closest('form');if(!form)return;
 try{addFormPhotos(form,[...e.target.files]);}catch(error){form.querySelector('.form-error').textContent=error.message;}
 finally{e.target.value='';}
 }

});
document.addEventListener('input',e=>{if(e.target.id==='search'){filters.search=e.target.value;table();}if(e.target.id==='resolution-note'&&selectedAlert)reviewDraft(selectedAlert).note=e.target.value;});
document.addEventListener('click',async e=>{
 const button=e.target.closest('button');if(!button){const trip=e.target.closest('[data-trip-card]');if(trip)personalDetails(trip.dataset.tripCard);return;}
 if(button.dataset.mode){await setMode(button.dataset.mode);return;}
 if(button.dataset.bag){selectBag(button.dataset.bag);selectedAlert=null;update();return;}
 if(button.dataset.alert){selectedAlert=button.dataset.alert;const alert=state.alerts.find(a=>a.id===selectedAlert);if(alert?.bag_id)selectBag(alert.bag_id);update();(alert?.kind==='route'?$('#workspace-main'):$('#alert-detail')).scrollIntoView({block:'nearest'});return;}
 if(button.dataset.retryPhoto){const id=button.dataset.retryPhoto;await refresh();failedPhotos.delete(id);photoAttempts.set(id,(photoAttempts.get(id)||0)+1);update();if($('#photo-modal').open&&$('#photo-full').dataset.photoId===id){$('#photo-error').hidden=true;$('#photo-full').hidden=false;$('#photo-full').src=photoSrc(id);}return;}
 if(button.dataset.photo){if(demoPhoto(button.dataset.photo))return;const dialog=$('#photo-modal');$('#photo-error').hidden=true;$('#photo-full').hidden=false;$('#photo-full').dataset.photoId=button.dataset.photo;$('#photo-full').src=photoSrc(button.dataset.photo);$('#photo-full').alt=button.querySelector('img')?.alt||'Фото багажа';$('#photo-title').textContent=$('#photo-full').alt;dialog.showModal();return;}
 if(button.dataset.candidate){if(button.dataset.alertId!==selectedAlert)return;reviewDraft(selectedAlert).bagId=button.dataset.candidate;update();return;}
 const action=button.dataset.action;
 if(action==='personal-details'){personalDetails(button.dataset.personal);return;}
 if(action==='personal-add-view'){registerDialog(button.dataset.personal);return;}
 if(action==='open-personal-search'||action==='close-personal-search'){if(action==='open-personal-search')personalSearchOpen.add(button.dataset.personal);else personalSearchOpen.delete(button.dataset.personal);update();return;}
 if(action==='prepare-personal-delete'){modal('Удалить из моего багажа',`<p>Убрать эту сумку из вашего списка? Запись в общем каталоге сохранится.</p><div class="button-row"><button data-action="close-modal">Отмена</button><button data-action="delete-personal" data-personal="${esc(button.dataset.personal)}">Удалить</button></div>`);return;}
 if(action==='correct-observation'){correctionDialog(button.dataset.observation);return;}
 if(action==='take-photo'||action==='choose-files'){
  const form=button.closest('form');if(!form||form.dataset.busy==='true')return;
  if(action==='take-photo')openCamera(form);else form.querySelector('input[type="file"]').click();return;
 }
 if(button.dataset.removePhoto!==undefined){
  const form=button.closest('form');if(!form||form.dataset.busy==='true')return;
  const files=[...(formPhotos.get(form)||[])];files.splice(Number(button.dataset.removePhoto),1);formPhotos.set(form,files);renderPreviews(form);return;
 }
 if(action==='switch-mode'){camera?.close();if($('#modal').open)$('#modal').close();chooseMode();return;}
 if(action==='admin-logout'){try{await api('/api/admin/logout',{});chooseMode();}catch(error){toast(error.message,true);}return;}
 if(action==='add-views'){registerDialog(selectedBag);return;}
 if(action==='plan'){modal('Назначить тестовый рейс',`<form id="plan-form"><p>Назначение рейса не создаёт отметку перевозки.</p><label>Рейс<select name="flight">${state.flights.map(f=>`<option value="${f.id}">${esc(f.number)} · ${esc(f.destination)}</option>`).join('')}</select></label><p class="form-error" role="alert"></p><button class="primary" type="submit">Назначить рейс</button></form>`);return;}
 if(['search-personal','select-personal','create-ticket','choose-region','delete-personal'].includes(action)){await personalAction(button);return;}
 if(button.dataset.ticketAction){await ticketAction(button);return;}
 if(action==='close-photo'){$('#photo-modal').close();return;}
 if(action==='close-modal'){$('#modal').close();return;}
 if(action==='retry'){if(mode)await refresh();else await login();return;}
 if(action==='register'){if(!state){toast('Дождитесь загрузки данных.',true);return;}registerDialog();return;}
 if(action==='observe'){if(!state?.bags.length){toast('Сначала добавьте сумку.',true);return;}observeDialog();return;}
 if(action==='settings'){settingsDialog();return;}
 if(action==='close-alert-panel'||action==='close-bag'){selectedAlert=null;update();return;}
 if(busy)return;
 if(button.dataset.employee){
 const alertId=button.dataset.alertId,kind=button.dataset.employee,alert=activeAlerts().find(a=>a.id===alertId);
 if(!alert||(alert.kind==='identity'&&alertId!==selectedAlert)){toast('Проверка уже завершена или обновлена. Обновите данные.',true);return;}
 if(disconnected){toast('Нет соединения. Дождитесь подключения к серверу.',true);return;}
 busy=true;button.disabled=true;const requestContext=contextVersion,selectedAtStart=selectedBag;
 try{
 const draft=reviewDraft(alertId);draft.events ||= {};draft.events[kind] ||= crypto.randomUUID();const payload={event_id:draft.events[kind],kind,alert_id:alertId};
 if(kind==='confirm'){payload.bag_id=draft.bagId;if(!payload.bag_id)throw new Error('Выберите сумку после сравнения фотографий.');}
 if(kind==='close')payload.note=draft.note;
 await api('/api/admin/actions',payload);
 if(requestContext!==contextVersion)return;
 if(kind==='confirm'&&selectedBag===selectedAtStart)selectBag(payload.bag_id);
 if(selectedAlert===alertId)selectedAlert=null;
 toast(kind==='confirm'?'Сумка подтверждена. Этап перевозки обновлён.':kind==='unknown'?'Совпадение отклонено. Маршрут багажа не изменён.':kind==='restore'?'Маршрут восстановлен по новому подтверждённому снимку.':'Результат проверки сохранён.');await refresh();
 }catch(err){if(requestContext===contextVersion)toast(err.message,true);}finally{if(requestContext===contextVersion)busy=false;button.disabled=false;}
 }
});
document.addEventListener('submit',async e=>{
 if(!['register-form','observe-form','settings-form','admin-login-form','plan-form','correction-form'].includes(e.target.id))return;e.preventDefault();const form=e.target;if(form.dataset.busy==='true')return;form.dataset.busy='true';const button=form.querySelector('[type="submit"]'),error=form.querySelector('.form-error');button.disabled=true;const original=button.innerHTML;button.textContent=(form.id==='observe-form'||form.id==='register-form')?'Анализируем фото…':'Сохраняем…';error.textContent='';
 try{
 const fields=new FormData(form),submittedMode=mode,submittedContext=contextVersion;let response;form.dataset.eventId ||= crypto.randomUUID();
 if(form.id==='register-form'){const images=await readFiles(selectedFiles(form,'images'));if(contextVersion!==submittedContext||!form.isConnected)return;response=await api(submittedMode==='admin'?'/api/admin/catalog':'/api/user/bags',{bag_id:form.dataset.catalogId||undefined,event_id:form.dataset.eventId,name:String(fields.get('name')||'').trim()||'Моя сумка',flight:fields.get('flight'),images});if(contextVersion!==submittedContext||!form.isConnected)return;selectBag(response.bag_id);toast(submittedMode==='admin'?'Фотографии сохранены в каталоге.':form.dataset.catalogId?'Ракурс добавлен. Привязка сохранена.':'Личная фотография сохранена. Теперь можно найти похожие.');}
 else if(form.id==='observe-form'){
  const image=(await readFiles(selectedFiles(form,'image')))[0];
  if(contextVersion!==submittedContext||!form.isConnected)return;
  const payload={event_id:form.dataset.eventId,zone:fields.get('zone'),source:'upload',image};
  response=await api('/api/admin/observations',payload);
  if(contextVersion!==submittedContext||!form.isConnected)return;
  if(response.selection_required){
   const region=await openRegion('data:image/jpeg;base64,'+image.data,response.regions||[]);
   if(!region||!form.isConnected||contextVersion!==submittedContext)return;
   response=await api('/api/admin/observations',{...payload,region});
  }
  if(contextVersion!==submittedContext||!form.isConnected)return;
  try{sessionStorage.setItem('bagvision-working-zone',fields.get('zone'));}catch{}
  toast(response.candidates?.length&&response.result!=='matched'?'Кандидаты найдены. Требуется подтверждение.':results[response.result]);
 }
 else if(form.id==='admin-login-form'){await api('/api/admin/login',{password:fields.get('password')});if(contextVersion!==submittedContext||!form.isConnected)return;form.reset();needsShell=true;}
 else if(form.id==='correction-form'){await api('/api/admin/corrections',{event_id:form.dataset.eventId,observation_id:form.dataset.observationId,catalog_id:fields.get('catalog_id'),zone:fields.get('zone'),note:fields.get('note')});toast('Наблюдение исправлено. Маршрут пересчитан.');}
 else if(form.id==='plan-form'){await api('/api/admin/plan',{event_id:form.dataset.eventId,bag_id:selectedBag,flight:fields.get('flight')});}
 else{await api('/api/admin/settings',Object.fromEntries(fields));toast('Настройки сохранены.');}
 if(contextVersion!==submittedContext||!form.isConnected)return;
 if($('#modal').open)$('#modal').close();await refresh();
 if(form.id==='observe-form'){const alert=state.alerts.find(a=>a.observation_id===response.observation_id&&a.state!=='closed');if(alert){selectedAlert=alert.id;update();$('#alert-detail').scrollIntoView({block:'nearest'});}}
 }catch(err){error.textContent=err.message;}finally{form.dataset.busy='false';button.disabled=false;button.innerHTML=original;}
});
const productEvents=new Map();
function eventFor(key){if(!productEvents.has(key))productEvents.set(key,crypto.randomUUID());return productEvents.get(key);}
function sourceDetails(b){
 const c=b.catalog;if(!c)return mode==='admin'?'<p class="card-note">Старая запись с неустановленным владельцем. Видна только администратору и не включена в поиск. Явное добавление пригодных фото включает объект в каталог.</p>':'';
 const audit=c.reference_audit,readiness=c.status==='ready'?(audit?`В поиске: ${audit.accepted_photo_ids.length} из ${b.photos.length} фото`:'Признаки рассчитаны'):`Не готов к поиску: ${(c.errors||[]).join(' ')}`;
 const exclusions=mode==='admin'&&audit?.excluded.length?`<ul>${audit.excluded.map(v=>`<li>${esc(v.file)}: ${esc(v.message)} В поиск не включено.</li>`).join('')}</ul>`:'';
 const link=(url,label)=>/^https?:\/\//i.test(url||'')?`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`:esc(label);
 return `<details class="disclosure" data-section="source-${b.id}"><summary>Источники фотографий</summary><p>${esc(c.origin==='personal-local'?'Личные фотографии владельца проекта':c.origin==='web-demo'?'Открытый фотокаталог':'Добавлено администратором')}</p>${c.author?`<p>Автор: ${esc(c.author)}. ${link(c.license_url,c.license||'')}</p>`:''}${c.source_url?`<p>${link(c.source_url,c.source_title||'Источник')}</p>`:''}<p>${esc(c.changes||'')}</p><p>${mode==='admin'?esc(readiness):''}</p>${exclusions}</details>`;
}
function userShell(){return '<div id="user-heading"></div><div id="bag-list"></div><div id="user-content"></div>';}
const personalSearchOpen=new Set(),removedPersonal=new Set();
function userWorkspace(){
 const b=state.bags.find(x=>x.id===selectedBag);
 setHTML('#user-heading',`<div class="page-heading"><div><h1>Мой багаж</h1><p>Подтверждённые этапы вашей поездки</p></div>${state.bags.length?'<button data-action="register">Добавить другой багаж</button>':''}</div>`);
 table();
 if(!b){setHTML('#user-content','<section class="empty-state"><h2>Добавьте свой багаж</h2><p>Сфотографируйте сумку, найдите её в каталоге и сохраните связь с её маршрутом.</p><button class="primary" data-action="register">Добавить свой багаж</button></section>');return;}
 const q=state.queries.filter(q=>q.bag_id===b.id).sort((a,b)=>b.created-a.created)[0];
 const ticket=state.tickets.filter(t=>t.bag_id===b.id).sort((a,b)=>b.created-a.created)[0];
 let content=`<article class="trip-card" data-trip-card="${esc(b.id)}"><div class="trip-photo">${zoomPhoto(b.photos[0],b.name)}</div><div class="trip-body"><h2>${esc(b.name)}</h2>${b.link?userRoute(b.route):'<p class="trip-status">Найдите свою сумку</p><p>Сравните снимки и подтвердите подходящий вариант. Это сохранит связь с маршрутом.</p>'}<button class="text-button" data-action="personal-details" data-personal="${b.id}">Подробнее о багаже</button></div></article>`;
 content+=`<div class="button-row passenger-actions">${!b.link&&!q?.selection_required?`<button class="primary" data-action="search-personal" data-personal="${b.id}">${q?'Повторить поиск':'Найти похожие'}</button>`:b.link?`<button data-action="open-personal-search" data-personal="${b.id}">Поиск по фото</button>`:''}<button data-action="personal-add-view" data-personal="${b.id}" ${b.photos.length>=4?'disabled':''}>Добавить ракурс</button></div>`;
 if(!b.link||personalSearchOpen.has(b.id))content+=personalSearchPanel(b,q,ticket);
 if(ticket){
  const status=ticket.state==='open'?`Совпадение пока не подтверждено. Заявка №${ticket.number} передана в центр поиска. Мы сохранили фотографию и описание вашей сумки. Следить за статусом можно на этой странице`:ticket.state==='working'||ticket.state==='proposed'?'Специалист проверяет вашу заявку':`Обработка заявки завершена. ${ticket.resolution||'Вы подтвердили совпадение.'}`;
  content+=`<section class="ticket-status"><h2>Заявка №${esc(ticket.number)}</h2><p>${esc(status)}</p><p class="card-note">${time(ticket.created)} · статус обновляется на странице</p>${ticket.proposed_bag&&!b.link?`<h3>Администратор предлагает проверить</h3><div class="proposed-photo">${zoomPhoto(ticket.proposed_bag.photos[0],ticket.proposed_bag.name)}</div><p>${esc(ticket.proposed_bag.name)}</p><button class="primary" data-action="select-personal" data-query="${ticket.query_id}" data-catalog="${ticket.proposal}">Это моя сумка</button>`:''}</section>`;
 }
 if(b.link)content+=`<details class="disclosure" data-section="route-history-${b.id}"><summary>История этапов</summary>${passengerHistory(b.route)}</details>`;
 content+=`<details class="disclosure" data-section="personal-history-${b.id}"><summary>Мои действия</summary><ol class="history">${state.actions.filter(a=>a.bag_id===b.id).map(a=>`<li><div><strong>${esc(a.note)}</strong></div><time>${time(a.ts)}</time></li>`).join('')}</ol></details>`;
 setHTML('#user-content',content);
}
function personalSearchPanel(b,q,ticket){
 let html=`<section class="personal-search"><div class="section-heading"><h2>Поиск по фотографии</h2>${b.link?`<button class="text-button" data-action="close-personal-search" data-personal="${b.id}">Скрыть поиск</button>`:''}</div><p>Личные фото не добавляются в общий каталог. Выбор в прототипе не является проверкой права владения.</p><div class="personal-views">${b.photos.map(id=>`<div>${zoomPhoto(id,'Мой снимок')}<button data-action="search-personal" data-personal="${b.id}" data-query-photo="${id}" aria-pressed="${id===(q?.source?.photo_id||b.photos[0])}">Искать этот ракурс</button></div>`).join('')}</div>`;
 if(q&&!q.selected){
  if(q.selection_required)html+=`<section class="personal-results" data-query-id="${esc(q.id)}"><h3>Выберите сумку на фото</h3><p>Найдено несколько объектов. Укажите, какую сумку искать.</p></section>`;
  else html+=`<section class="personal-results" data-query-id="${esc(q.id)}" data-source-photo="${esc(q.source?.photo_id||b.photos[0])}" data-input-sha256="${esc(q.source?.input_sha256||'')}"><h3>${q.reason==='empty_index'?'Каталог пока не готов':'Похожие сумки'}</h3><p>${q.reason==='empty_index'?'В каталоге пока нет готовых к поиску объектов.':q.reason==='object_not_found'?'На снимке не удалось выделить сумку. Варианты найдены по признакам полного кадра — проверьте их особенно внимательно.':q.reason==='low_similarity'||q.result==='unknown'?'Точного совпадения может не быть. Проверьте предложенные варианты или добавьте другой снимок':'Сравните детали и выберите только свою сумку.'} Сходство — не вероятность правильного ответа.</p><div class="search-comparison"><div class="query-photo">${zoomPhoto(q.source?.photo_id||b.photos[0],'Ваш снимок')}</div><div class="search-candidates">${q.candidates.map(c=>`<article class="search-candidate" data-candidate-id="${esc(c.bag_id)}" data-score="${c.score.toFixed(4)}"><h3>${esc(c.bag.name)}</h3><div class="search-candidate-photo">${zoomPhoto(c.bag.photos[0],c.bag.name)}</div><div class="reference-strip">${c.bag.photos.slice(1).map(id=>zoomPhoto(id,'Другой ракурс '+c.bag.name)).join('')}</div><p>Сходство ${c.score.toFixed(3)}</p>${!b.link?`<button class="primary" data-action="select-personal" data-query="${q.id}" data-catalog="${c.bag_id}">Это моя сумка</button>`:'<p class="card-note">Текущая привязка и маршрут сохранены.</p>'}${sourceDetails(c.bag)}</article>`).join('')}</div></div></section>`;
  html+=`<button class="${q.selection_required?'primary':''}" data-action="choose-region" data-query="${esc(q.id)}">${q.selection_required?'Выбрать сумку на фото':'Изменить область поиска'}</button>${q.source?.region?'<p class="card-note">Область выбрана вручную.</p>':''}`;
  if(!b.link&&(!ticket||ticket.state==='closed'))html+=`<section class="request-search"><label>Описание сумки<textarea id="ticket-description" maxlength="1000">${esc(b.name)}</textarea></label><button data-action="create-ticket" data-query="${q.id}">${q.candidates.length?'Моей сумки нет среди вариантов':'Создать заявку на поиск'}</button><p class="card-note">Центр поиска прототипа — очередь администратора. Внешняя служба аэропорта не подключена.</p></section>`;
 }
 return html+'</section>';
}
function passengerHistory(route){const rows=route?.history||route?.observations||[];return rows.length?`<ol class="history">${rows.map(o=>`<li><div><strong>${esc(zone(o.zone))}</strong>${o.corrected?'<p>Отметка отменена после исправления сотрудником.</p>':'<p>Подтверждено сотрудником</p>'}</div><time>${time(o.ts)}</time></li>`).join('')}</ol>`:'<p>Отметок маршрута пока нет</p>';}
function personalDetails(id){const b=state.bags.find(b=>b.id===id);if(!b)return;modal('Ваш багаж',`<h3>${esc(b.name)}</h3><div class="personal-views">${b.photos.map(id=>zoomPhoto(id,b.name)).join('')}</div><div id="personal-detail-route" data-personal="${esc(b.id)}">${b.link?userRoute(b.route):'<p>Подтвердите свою сумку среди результатов поиска.</p>'}</div><p class="card-note">Привязка в прототипе не является юридической проверкой владения.</p><button data-action="personal-add-view" data-personal="${b.id}" ${b.photos.length>=4?'disabled':''}>Добавить ракурс</button><div class="personal-remove"><button class="text-button danger" data-action="prepare-personal-delete" data-personal="${b.id}">Удалить из моего багажа</button></div>`);}
function userRoute(route){
 if(!route?.observations.length){const f=state.flights.find(f=>f.id===route?.flight);return `<div class="route-result"><h3>Ожидаем первое наблюдение</h3>${f?`<p>${esc(f.number)} · ${esc(f.destination)}</p>`:''}<p>Отметок маршрута пока нет</p>${f?timeline({flight:route.flight},[]):''}</div>`;}
 const last=route.observations[0],flightPlan=state.flights.find(f=>f.id===route.flight);
 const bag={flight:route.flight,last},label=(flightPlan&&last.zone.startsWith('aircraft_')&&last.zone!==flightPlan.aircraft)?'Багаж обнаружен на другом борту':{checkin:'Багаж принят',sort:'На сортировке',a:'В зоне погрузки',b:'В зоне погрузки',aircraft_a:'Багаж на борту',aircraft_b:'Багаж на борту'}[last.zone];
 const warning=route.alerts.find(a=>a.kind==='route'&&a.state!=='closed'&&a.restored==null);
 return `<div class="route-result"><h3>${esc(label||'Наблюдение подтверждено')}</h3><p>${flightPlan?`${esc(flightPlan.number)} · ${esc(flightPlan.destination)}`:'Рейс не назначен'}</p><dl class="last-detection"><div><dt>Последнее подтверждённое наблюдение</dt><dd>${esc(zone(last.zone))}</dd></div><div><dt>Время наблюдения</dt><dd>${time(last.ts)}</dd></div></dl>${timeline(bag,route.observations)}${warning?`<aside class="workspace-warning"><strong>Отклонение маршрута</strong><p>${esc(warning.reason)}</p><p>Маршрут требует проверки администратора.</p></aside>`:''}<p class="card-note">Только подтверждённые контрольные точки. Между ними местоположение неизвестно.</p></div>`;
}
function openRegion(url,regions){regionPicker?.close();regionPicker=new BagVisionRegion();return regionPicker.open(url,regions);}
async function personalAction(button){
 if(busy)return;busy=true;button.disabled=true;const requestContext=contextVersion;
 const action=button.dataset.action;
 try{
 if(action==='delete-personal'){
  const id=button.dataset.personal;await api('/api/user/delete',{event_id:eventFor('delete:'+id),bag_id:id});if(contextVersion!==requestContext)return;
  removedPersonal.add(id);personalSearchOpen.delete(id);refreshSerial++;state.bags=state.bags.filter(b=>b.id!==id);state.queries=state.queries.filter(q=>q.bag_id!==id);state.tickets=state.tickets.filter(t=>t.bag_id!==id);selectBag(state.bags[0]?.id||null);$('#modal').close();update();toast('Карточка убрана из вашего багажа.');
 }
 if(action==='search-personal'){
  personalSearchOpen.add(button.dataset.personal);
  const old=state.queries.filter(q=>q.bag_id===button.dataset.personal).sort((a,b)=>b.created-a.created)[0];
  const photo=button.dataset.queryPhoto||old?.source?.photo_id;
  const key='search:'+button.dataset.personal+':'+(photo||'first');
  await api('/api/user/search',{event_id:eventFor(key),bag_id:button.dataset.personal,photo_id:photo,region:button.dataset.queryPhoto?undefined:old?.source?.region});productEvents.delete(key);
 }
 if(action==='choose-region'){
  const q=state.queries.find(q=>q.id===button.dataset.query);
  const region=await openRegion(photoURL(q.source.photo_id),q.regions||[]);
  if(!region||contextVersion!==requestContext)return;
  const key='region:'+q.id+':'+JSON.stringify(region);
  await api('/api/user/search',{event_id:eventFor(key),query_id:q.id,bag_id:q.bag_id,photo_id:q.source.photo_id,region});productEvents.delete(key);
 }
 if(action==='select-personal'){await api('/api/user/select',{event_id:eventFor('select:'+button.dataset.query+':'+button.dataset.catalog),query_id:button.dataset.query,catalog_id:button.dataset.catalog});if(contextVersion===requestContext){const q=state.queries.find(q=>q.id===button.dataset.query);if(q)personalSearchOpen.delete(q.bag_id);}}
 if(action==='create-ticket'){
  const result=await api('/api/user/tickets',{event_id:eventFor('ticket:'+button.dataset.query),query_id:button.dataset.query,description:$('#ticket-description')?.value||''});
  if(contextVersion!==requestContext)return;
  toast('Заявка №'+result.number+' сохранена.');
 }
 if(contextVersion===requestContext)await refresh();
 }catch(error){if(contextVersion===requestContext)toast(error.message,true);}finally{if(contextVersion===requestContext)busy=false;button.disabled=false;}
}
function renderTickets(){
 const tickets=state.tickets||[],active=tickets.filter(t=>t.state!=='closed');
 const card=t=>`<details class="disclosure ticket-admin" data-section="ticket-${t.id}"><summary>Заявка №${esc(t.number)} · ${esc({open:'Новая',working:'В работе',proposed:'Предложен вариант',closed:'Завершена'}[t.state])}</summary><p>${esc(t.description)}</p><p class="card-note">${time(t.created)}</p><div class="reference-photos">${t.photos.map(id=>zoomPhoto(id,'Фото из заявки')).join('')}</div>${t.state==='open'?`<button class="primary" data-ticket-action="claim" data-ticket="${t.id}">Взять в работу</button>`:t.state!=='closed'?`<label>Предложить объект каталога<select id="proposal-${t.id}"><option value="">Выберите после проверки фото</option>${state.bags.map(b=>`<option value="${b.id}">${esc(b.name)}</option>`).join('')}</select></label><button data-ticket-action="propose" data-ticket="${t.id}">Предложить соответствие</button><label>Результат обработки<textarea id="resolution-${t.id}" maxlength="1000"></textarea></label><button data-ticket-action="close" data-ticket="${t.id}">Завершить обработку</button>`:`<p>${esc(t.resolution||'Пользователь подтвердил соответствие')}</p>`}</details>`;
 setHTML('#ticket-queue',`<div class="section-heading"><h2>Заявки на поиск</h2><span>${active.length} активных</span></div>${active.map(card).join('')||'<p class="queue-empty">Новых заявок нет</p>'}${tickets.some(t=>t.state==='closed')?`<details class="disclosure" data-section="tickets-history"><summary>История заявок</summary>${tickets.filter(t=>t.state==='closed').map(card).join('')}</details>`:''}`);
}
async function ticketAction(button){
 if(busy)return;busy=true;button.disabled=true;const requestContext=contextVersion;
 const id=button.dataset.ticket,kind=button.dataset.ticketAction;
 try{await api('/api/admin/tickets',{event_id:eventFor('ticket-action:'+id+':'+kind+':'+($('#proposal-'+id)?.value||'')),ticket_id:id,kind,catalog_id:$('#proposal-'+id)?.value,note:$('#resolution-'+id)?.value});if(contextVersion!==requestContext)return;await refresh();toast('Заявка обновлена.');}
 catch(error){if(contextVersion===requestContext)toast(error.message,true);}finally{if(contextVersion===requestContext)busy=false;button.disabled=false;}
}

async function init(){await login();const poll=async()=>{if(!document.hidden&&mode)await refresh();setTimeout(poll,5000);};setTimeout(poll,5000);}
init();
