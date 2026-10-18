'use strict';
const icons = {
 bag:'<rect x="5" y="7" width="14" height="14" rx="3"/><path d="M9 7V4h6v3M9 11v6m6-6v6"/>',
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
const icon = (name, cls='') => `<svg class="icon ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]||icons.bag}</svg>`;
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const $ = s=>document.querySelector(s);
const esc = v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let session = null;
try {session = JSON.parse(sessionStorage.getItem('bagvision-session'));} catch {}
let state=null, selectedBag=null, selectedAlert=null, polling=false, disconnected=false;
let filters={search:'',flight:'',status:'',problem:false};
let toastTimer, busy=false;
const reviewDrafts=new Map();
function reviewDraft(id){if(!reviewDrafts.has(id))reviewDrafts.set(id,{bagId:"",note:""});return reviewDrafts.get(id);}
const sourceNames={simulation:'Симуляция',upload:'Загруженное фото',camera:'Камера'};
const kinds={route:'Отклонение маршрута',delay:'Нет нового наблюдения',identity:'Проверка личности',missing:'Пропущенный этап'};
const results={matched:'Совпадение по признакам',ambiguous:'Неоднозначный результат',unknown:'Совпадение не найдено',confirmed:'Подтверждено сотрудником',rejected:'Неизвестный объект'};
const time = ts=>{if(!ts)return '—';const date=new Date(ts*1000);const clock=date.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});return date.toDateString()===new Date().toDateString()?clock:date.toLocaleDateString('ru-RU',{day:'2-digit',month:'2-digit'})+' '+clock;};
const age = seconds=>seconds==null?'нет наблюдений':seconds<60?`${Math.floor(seconds)} с назад`:seconds<3600?`${Math.floor(seconds/60)} мин назад`:`${Math.floor(seconds/3600)} ч назад`;
const zone = id=>state.zones.find(z=>z.id===id)?.name||'Не наблюдался';
const flight = bag=>state.flights.find(f=>f.id===bag.flight);
const photoURL=id=>`/api/photos/${encodeURIComponent(id)}?token=${encodeURIComponent(session.token)}`;
const img=(id,alt,cls='')=>id?`<img src="${photoURL(id)}" alt="${esc(alt)}" class="${cls}" loading="lazy">`:`<div class="photo-placeholder">${icon('bag')}<span>Нет фотографии</span></div>`;
const badge=(text,style='neutral')=>`<span class="badge ${style}">${esc(text)}</span>`;
const activeAlerts=bag=>state.alerts.filter(a=>a.state!=='closed'&&(!bag||a.bag_id===bag.id));
function toast(message,error=false){const el=$('#toast');el.textContent=message;el.classList.toggle('error',error);el.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,5000);}
async function api(path,body){
 let response;try{response=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json',...(session?{Authorization:`Bearer ${session.token}`}:{})},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(['/api/bags','/api/observations'].includes(path)&&body?120000:15000)});}catch{throw new Error('Не удалось связаться с сервером. Проверьте, что BagVision запущен.');}
 const data=await response.json();if(!response.ok){const error=new Error(data.error||'Не удалось выполнить запрос.');error.status=response.status;throw error;}return data;
}
function connection(ok){
 disconnected=!ok;$('#connection').innerHTML=`<span class="live-dot ${ok?'':'offline'}"></span>${ok?'Подключено':'Нет соединения'}`;
 const banner=$('#connection-banner');banner.hidden=ok;banner.textContent='Соединение с сервером потеряно. Показаны последние полученные данные; время наблюдений сохранено. Повторяем подключение…';
}
async function login(profile){
 if($('#modal').open)$('#modal').close();
 try{session=await api('/api/demo/login',{profile});sessionStorage.setItem('bagvision-session',JSON.stringify(session));selectedBag=null;selectedAlert=null;reviewDrafts.clear();state=null;filters={search:'',flight:'',status:'',problem:false};renderShell();await refresh();}
 catch(e){toast(e.message,true);$('#main').innerHTML=`<div class="empty"><h1>Не удалось подключиться</h1><p>${esc(e.message)}</p><button data-action="retry">Повторить подключение</button></div>`;}
}
function renderShell(){
 const staff=session?.role==='staff';document.body.classList.toggle('staff',staff);
 $('#nav-passenger').classList.toggle('active',!staff);$('#nav-staff').classList.toggle('active',staff);
 $('#profile-select').value=session?.profile||'passenger';
 $('#profile-name').innerHTML=staff?'Сотрудник<small>Тестовый рабочий профиль</small>':`${session?.owner==='p2'?'Мария':'Александр'}<small>Тестовый пассажир</small>`;
 $('#breadcrumb').innerHTML=staff?'Рабочий экран <span>/</span> Контроль маршрутов':'Кабинет пассажира <span>/</span> Мой багаж';
 $('#main').innerHTML=staff?staffShell():passengerShell();
}
async function refresh(){
 if(polling||!session)return;polling=true;const requestedToken=session.token;
 try{const next=await api('/api/state');if(session.token!==requestedToken)return;state=next;connection(true);if(!state.bags.some(b=>b.id===selectedBag))selectedBag=state.bags[0]?.id||null;update();}
 catch(e){if(e.status===401){try{session=await api('/api/demo/login',{profile:session.profile||'passenger'});sessionStorage.setItem('bagvision-session',JSON.stringify(session));}catch{} }connection(false);if(!state)toast(e.message,true);}
 finally{polling=false;if(session.token!==requestedToken)queueMicrotask(refresh);}
}
function setHTML(selector,html){const el=$(selector);if(!el)return;if(el._html===html)return;
 // Keep keyboard focus and scroll position when live data changes.
 const focus=el.contains(document.activeElement)?document.activeElement:null;
 if(focus&&['INPUT','SELECT','TEXTAREA'].includes(focus.tagName))return;
 const key=focus?.getAttribute('data-focus');const top=el.scrollTop;
 const scrolls=[...el.querySelectorAll('.history')].map(node=>node.scrollTop);
 const oldImages=new Map();for(const node of el.querySelectorAll('img')){const src=node.getAttribute('src');if(!oldImages.has(src))oldImages.set(src,[]);oldImages.get(src).push(node);}
 const template=document.createElement('template');template.innerHTML=html;
 for(const next of template.content.querySelectorAll('img')){const old=oldImages.get(next.getAttribute('src'))?.shift();if(old){old.alt=next.alt;old.className=next.className;next.replaceWith(old);}}
 el.replaceChildren(template.content);el._html=html;el.scrollTop=top;
 el.querySelectorAll('.history').forEach((node,index)=>node.scrollTop=scrolls[index]||0);
 if(key)el.querySelector(`[data-focus="${CSS.escape(key)}"]`)?.focus({preventScroll:true});
}
function passengerShell(){return `<div class="page-heading"><div><div class="eyebrow">ВАШЕ ПУТЕШЕСТВИЕ</div><h1>Багаж под наблюдением<span class="title-dot">.</span></h1><p>От стойки регистрации до борта — всё известное о вашем багаже.</p></div><button class="primary" data-action="register">${icon('plus')} Добавить багаж</button></div><div id="bag-tabs" class="bag-tabs"></div><div id="passenger-data"></div>`;}
function passenger(){
 setHTML('#bag-tabs',state.bags.map(b=>`<button class="bag-tab ${selectedBag===b.id?'selected':''}" data-bag="${b.id}" data-focus="tab-${b.id}" aria-pressed="${selectedBag===b.id}">${icon('bag')}<span>${esc(b.name)}<small>${esc(b.id)}</small></span>${activeAlerts(b).length?'<span class="warning-dot" aria-label="Есть предупреждение"></span>':''}</button>`).join(''));
 const b=state.bags.find(x=>x.id===selectedBag);
 if(!b){setHTML('#passenger-data',`<div class="empty card">${icon('bag')}<h2>Начнём с вашего багажа</h2><p>Добавьте фотографии и выберите демонстрационный рейс.</p><button class="primary" data-action="register">Добавить багаж</button></div>`);return;}
 const f=flight(b), alerts=activeAlerts(b), problem=alerts.length>0;
 const observations=state.observations.filter(o=>o.bag_id===b.id);
 const last=b.last;
 let status=b.status_label,desc=last?`Последнее наблюдение: ${zone(last.zone)}.`:'Фотографии сохранены. Приём багажа ещё не подтверждён.';
 if(problem){status=alerts.some(a=>a.kind==='route')?(alerts.some(a=>a.kind==='route'&&a.state==='working')?'Сотрудник проверяет маршрут':'Отклонение маршрута'):'Нужна проверка';desc=alerts[0].reason;}
 if(problem&&alerts.every(a=>a.restored)){status=b.status_label;desc='Результат проверки зафиксирован. Предупреждение ожидает закрытия.';}
 if(b.stale&&!problem){status='Ожидаем новое наблюдение';desc=`Последнее известное место — ${zone(last.zone)}. Данные не обновлялись ${age(b.age_seconds).replace(' назад','')}.`;}
 setHTML('#passenger-data',`
 <div class="flight-ribbon">${icon('plane')}<span><strong>${esc(f.number)}</strong> Москва <span class="muted">→</span> ${esc(f.destination)}</span><span class="flight-time">Вылет <strong>${esc(f.departure)}</strong><small>демонстрационный рейс</small></span></div>
 <section class="bag-hero card"><div class="bag-photo">${img(b.photos[0],b.name)}<span class="photo-caption">${b.demo?'Иллюстрация · демо-багаж':'Ваше эталонное фото'}</span></div><div class="bag-overview">
 <div class="overline">${b.demo?'ДЕМОНСТРАЦИОННЫЙ БАГАЖ':'ЗАРЕГИСТРИРОВАННЫЙ БАГАЖ'}<span class="tag-number">${esc(b.id)}</span></div><h2>${esc(b.name)}</h2>
 <div class="hero-status ${problem||b.stale?'attention':''}"><span class="status-symbol">${icon(problem?'alert':b.status==='loaded'?'check':'bag')}</span><div><span class="label">ТЕКУЩИЙ СТАТУС</span><h3>${esc(status)}</h3><p>${esc(desc)}</p></div></div>
 <div class="last-known"><div>${icon('pin')}<span>Последняя подтверждённая зона<strong>${esc(last?zone(last.zone):'Пока нет наблюдений')}</strong></span></div><div>${icon('clock')}<span>Обновлено<strong>${last?`${time(last.ts)} · ${age(b.age_seconds)}`:'Ожидаем первое событие'}</strong></span></div></div>
 <div class="source-line">${icon('shield')} ${last?esc(sourceNames[last.source]):'Только регистрация фотографий'} ${b.demo?'· время симуляции':''}<span>Местоположение между точками неизвестно</span></div>
 </div></section>
 ${problem?`<section class="passenger-notice ${alerts.every(a=>a.restored)?'resolved':''}">${icon('alert')}<div><strong>${alerts.every(a=>a.restored)?'Результат проверки зафиксирован':'Сотруднику доступно предупреждение'}</strong><p>${alerts.some(a=>a.state==='working')?'Сотрудник взял проверку в работу. ':''}${alerts.every(a=>a.restored)?'Остаётся закрыть предупреждение.': 'Следующее подтверждённое наблюдение поможет уточнить состояние багажа.'}</p></div></section>`:''}
 <section class="card journey"><div class="section-heading"><div><span class="eyebrow">ЭТАПЫ ПЕРЕВОЗКИ</span><h2>Путь вашего багажа</h2></div>${badge(b.status==='loaded'?'Погрузка подтверждена':'По наблюдениям',b.status==='loaded'?'good':'neutral')}</div>${timeline(b,observations)}</section>
 <div class="passenger-lower"><section class="card map-card"><div class="section-heading"><div><span class="eyebrow">СХЕМА КОНТРОЛЬНЫХ ЗОН</span><h2>Где видели багаж</h2></div>${icon('pin')}</div>${map(b)}<div class="map-legend"><span><i class="legend-dot observed"></i>Есть наблюдение</span><span><i class="legend-dot"></i>Нет наблюдения</span></div><p class="card-note">Схема показывает контрольные точки, а не точное положение чемодана.</p></section>
 <section class="card history-card"><div class="section-heading"><div><span class="eyebrow">ЛЕНТА СОБЫТИЙ</span><h2>История багажа</h2></div>${badge(`${observations.length} наблюд.`)}</div>${history(b)}</section></div>
 ${b.demo?`<div class="demo-note">${icon('play')}<span><strong>Это воспроизводимая демонстрация.</strong> События симуляции не проверяют качество распознавания фотографий.</span><button class="text-button" data-profile="staff">Управлять показом ${icon('arrow')}</button></div>`:''}`);
}
function timeline(b,obs){
 const f=flight(b),stages=[['checkin','Принят'],['sort','Сортировка'],[f.zone,'Зона погрузки'],[f.aircraft,'Погружен']];
 return `<ol class="timeline">${stages.map(([id,name],i)=>{const o=obs.find(x=>x.zone===id);return `<li class="${o?'done':''} ${b.last?.zone===id?'current':''}"><div class="step-dot">${o?icon('check'):i+1}</div><strong>${name}</strong><span>${o?time(o.ts):'Нет подтверждения'}</span></li>`;}).join('')}</ol>`;
}
function map(b=null){
 const seen=new Set(b?state.observations.filter(o=>o.bag_id===b.id).map(o=>o.zone):state.observations.filter(o=>o.bag_id).map(o=>o.zone));
 const positions={checkin:[76,145],sort:[236,145],a:[410,69],b:[410,221],aircraft_a:[588,69],aircraft_b:[588,221]};
 const current=b?.last?.zone;
 const nodes=state.zones.map(z=>{const [x,y]=positions[z.id],observed=seen.has(z.id),selected=z.id===current;return `<g class="map-node ${observed?'observed':''} ${selected?'current':''}"><rect x="${x-46}" y="${y-30}" width="92" height="60" rx="16"/><text x="${x}" y="${y+5}" text-anchor="middle">${esc(z.short)}</text>${selected?`<circle cx="${x+38}" cy="${y-25}" r="6"/>`:''}${observed?`<text class="map-sub" x="${x}" y="${y+51}" text-anchor="middle">наблюдался</text>`:''}</g>`;}).join('');
 return `<svg class="zone-map" viewBox="0 0 666 295" role="img" aria-label="Схема: приём, сортировка, зоны A и B, борта рейсов. ${b?`Последняя зона: ${esc(zone(current))}`:'Наблюдавшиеся зоны отмечены.'}"><defs><marker id="arrow-map${b?'bag':'all'}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 10 5 0 10" fill="currentColor"/></marker></defs><g class="map-links" marker-end="url(#arrow-map${b?'bag':'all'})"><path d="M125 145H185"/><path d="M285 145H309Q325 145 325 129V85Q325 69 344 69H359"/><path d="M285 145H309Q325 145 325 161V205Q325 221 344 221H359"/><path d="M459 69H537"/><path d="M459 221H537"/></g>${nodes}<text x="410" y="17" class="map-flight" text-anchor="middle">BV 101 · Санкт-Петербург</text><text x="410" y="286" class="map-flight" text-anchor="middle">BV 202 · Казань</text></svg>`;
}
function history(b){
 const obs=state.observations.filter(o=>o.bag_id===b.id).map(o=>({ts:o.ts,title:zone(o.zone),desc:sourceNames[o.source]+(o.source==='simulation'?' · сценарное событие':''),type:'observation'}));
 const actions=state.actions.filter(a=>a.bag_id===b.id).map(a=>({ts:a.ts,title:a.note,desc:'Действие '+(a.kind==='registered'?'пассажира':'сотрудника'),type:'action'}));
 const alerts=state.alerts.filter(a=>a.bag_id===b.id).map(a=>({ts:a.created,title:kinds[a.kind],desc:a.reason,type:'alert'}));
 const events=[...obs,...actions,...alerts].sort((a,b)=>b.ts-a.ts);
 return events.length?`<ol class="history">${events.map(e=>`<li class="${e.type}"><span class="event-dot">${icon(e.type==='alert'?'alert':e.type==='action'?'shield':'pin')}</span><div><strong>${esc(e.title)}</strong><p>${esc(e.desc)}</p></div><time>${time(e.ts)}</time></li>`).join('')}</ol>`:'<div class="empty small">Событий пока нет. Ожидаем первое наблюдение.</div>';
}
function staffShell(){return `<div class="page-heading"><div><div class="eyebrow">ОПЕРАЦИОННЫЙ КОНТРОЛЬ</div><h1>Багаж на маршруте<span class="title-dot">.</span></h1><p>Наблюдения, отклонения и результаты проверки в одном месте.</p></div><div class="heading-actions"><button data-action="settings">Настройки</button><button class="primary" data-action="observe">${icon('upload')} Новое наблюдение</button></div></div>
 <div id="demo-controls"></div><div id="matching-engine"></div><div id="staff-stats" class="stats"></div>
 <div class="operations"><section class="card"><div class="section-heading"><div><span class="eyebrow">КОНТРОЛЬНЫЕ ТОЧКИ</span><h2>Схема маршрутов</h2></div>${badge('Два рейса')}</div><div id="staff-map"></div><div id="sources" class="sources"></div></section><section class="card alerts-card"><div class="section-heading"><div><span class="eyebrow">ТРЕБУЮТ ВНИМАНИЯ</span><h2>Предупреждения</h2></div><span id="alert-count"></span></div><div id="alerts-list"></div></section></div>
 <div id="alert-detail"></div>
 <section class="card fleet"><div class="section-heading"><div><span class="eyebrow">ЗАРЕГИСТРИРОВАННЫЙ БАГАЖ</span><h2>Все сумки</h2></div><span id="bag-count"></span></div>
 <div class="filters"><label class="search-field">${icon('search')}<input id="search" placeholder="Название или номер багажа" aria-label="Поиск багажа"></label><label>Рейс<select id="filter-flight"><option value="">Все рейсы</option><option value="BV101">BV 101</option><option value="BV202">BV 202</option></select></label><label>Статус<select id="filter-status"><option value="">Все статусы</option><option value="registered">Ожидает приёма</option><option value="accepted">Принят</option><option value="sorting">На сортировке</option><option value="loading">В зоне погрузки</option><option value="loaded">Погружен</option></select></label><label class="checkbox"><input id="filter-problem" type="checkbox"> Только с проблемой</label></div><div id="bag-table"></div></section><div id="staff-bag-detail"></div>`;}
function staff(){
 const active=activeAlerts();
 const matching=state.matching||{name:'Базовое сравнение цвета и контуров',neural:false,automatic_matching:true};
 setHTML('#matching-engine',`<section class="card matching-engine"><div class="section-heading"><div><span class="eyebrow">СОПОСТАВЛЕНИЕ ФОТОГРАФИЙ</span><h2>${esc(matching.name)}</h2></div>${badge(matching.neural?'НЕЙРОСЕТЬ':'БАЗОВЫЙ АЛГОРИТМ',matching.neural?'good':'neutral')}</div><p>${matching.neural?(matching.automatic_matching?'Экспериментальное автоматическое назначение включено. Результаты требуют проверки на независимых фотографиях.':'Нейросеть предлагает кандидатов; личность подтверждает сотрудник.'):'Фотографии сравниваются по цвету и контурам.'}</p><p class="card-note">${matching.neural?`${matching.detector==='none'?'Анализ полного кадра':'Обнаружение сумки и анализ её изображения'} · ${esc(matching.device)} · `:''}Сходство не является вероятностью или процентом точности. События симуляции проверяют маршрут отдельно от распознавания.</p></section>`);
 setHTML('#demo-controls',`<section class="demo-controls"><div><span class="badge neutral">СИМУЛЯЦИЯ</span><strong>${state.demo.running?'Показ идёт':'Показ на паузе'}</strong><small>${time(state.demo.clock)} · отдельное время</small></div><div class="demo-buttons"><button data-demo="start" data-focus="demo-start" ${state.demo.running?'disabled':''}>${icon('play')} Старт</button><button data-demo="pause" data-focus="demo-pause" ${!state.demo.running?'disabled':''}>Пауза</button><button data-demo="wrong" data-focus="demo-wrong">Ошибка зоны</button><button data-demo="correct" data-focus="demo-correct">Верная зона</button><button data-demo="delay" data-focus="demo-delay">Задержка +${state.settings.wait_seconds} с</button><button data-demo="recover_delay" data-focus="demo-recover_delay">Продолжить задержанный</button><button data-demo="ambiguous" data-focus="demo-ambiguous">Похожие сумки</button><button class="reset-button" data-demo="reset" data-focus="demo-reset">Сброс демо</button></div></section>`);
 setHTML('#staff-stats',`<div><span>Багаж в системе</span><strong>${state.bags.length}<small>сумок</small></strong></div><div><span>Активные предупреждения</span><strong class="${active.length?'amber-text':''}">${active.length}<small>на проверку</small></strong></div><div><span>Погрузка подтверждена</span><strong>${state.bags.filter(b=>b.status==='loaded').length}<small>сумок</small></strong></div><div><span>Источники доступны</span><strong>2 <small>из 3 · камера не подключена</small></strong></div>`);
 setHTML('#staff-map',map());setHTML('#sources',state.sources.map(s=>`<div><span class="live-dot ${s.available?'':'offline'}"></span><span>${esc(s.name)}<small>${esc(s.detail)}</small></span></div>`).join(''));
 setHTML('#alert-count',badge(String(active.length),active.length?'warning':'good'));
 setHTML('#alerts-list',active.length?active.map(a=>`<button class="alert-row ${selectedAlert===a.id?'selected':''}" data-alert="${a.id}" data-focus="alert-${a.id}"><span class="alert-icon">${icon('alert')}</span><span><strong>${esc(kinds[a.kind])}</strong><small>${esc(a.bag_id||'Личность не установлена')} · ${time(a.created)}${a.demo?' · симуляция':''}</small><span class="alert-reason">${esc(a.reason)}</span></span><span class="badge ${a.state==='working'?'neutral':'warning'}">${a.state==='working'?'В работе':'Новое'}</span></button>`).join(''):`<div class="empty small">${icon('check')}<strong>Активных предупреждений нет</strong><p>Новые отклонения появятся здесь.</p></div>`);
 if(selectedAlert&&!active.some(a=>a.id===selectedAlert))selectedAlert=null;
 setHTML('#alert-detail',alertDetail());table();setHTML('#staff-bag-detail',bagDetail());
}
function table(){
 const search=filters.search.toLocaleLowerCase('ru');const bags=state.bags.filter(b=>(!search||`${b.id} ${b.name}`.toLocaleLowerCase('ru').includes(search))&&(!filters.flight||b.flight===filters.flight)&&(!filters.status||b.status===filters.status)&&(!filters.problem||activeAlerts(b).length));
 setHTML('#bag-count',badge(`${bags.length} из ${state.bags.length}`));
 setHTML('#bag-table',bags.length?`<div class="table-wrap"><table><thead><tr><th>Багаж</th><th>Рейс</th><th>Последняя зона</th><th>Статус</th><th>Данные</th><th><span class="sr-only">Карточка</span></th></tr></thead><tbody>${bags.map(b=>`<tr class="${selectedBag===b.id?'selected':''}"><td><div class="table-bag">${img(b.photos[0],b.name)}<span><strong>${esc(b.name)}</strong><small>${esc(b.id)} ${b.demo?'· демо':''}</small></span></div></td><td>${esc(flight(b).number)}</td><td>${esc(b.last?zone(b.last.zone):'Нет наблюдений')}</td><td>${badge(b.status_label,b.status==='loaded'?'good':'neutral')}${activeAlerts(b).length?badge('Проверка','warning'):''}</td><td>${b.last?age(b.age_seconds):'Только регистрация'}${b.stale?'<small class="amber-text">Данные устарели</small>':''}</td><td><button class="text-button" data-bag="${b.id}" data-focus="bag-${b.id}">Открыть ${icon('arrow')}</button></td></tr>`).join('')}</tbody></table></div>`:`<div class="empty small">Ничего не найдено. Измените поиск или фильтры.</div>`);
}
function alertDetail(){
 const a=state.alerts.find(x=>x.id===selectedAlert);if(!a)return '';
 const o=state.observations.find(x=>x.id===a.observation_id),b=state.bags.find(x=>x.id===a.bag_id);
 const obsPhoto=o?.photo_id;
 const draft=reviewDraft(a.id);
 let content='';
 if(a.kind==='identity'){
 content=`<div class="identity-review"><div class="observation-photo">${img(obsPhoto,'Фото проверяемого наблюдения')}<small>${esc(zone(o.zone))} · ${esc(sourceNames[o.source])} · ${time(o.ts)}</small></div><div><h3>${esc(results[o.result])}</h3><p>Оценка сходства — число от 0 до 1, не вероятность. ${o.demo?'Кандидаты заданы сценарием симуляции.':'Проверьте форму, детали и цвет на фотографиях.'}</p><div class="candidate-list">${o.candidates.map(c=>{const bag=state.bags.find(b=>b.id===c.bag_id);return `<div class="candidate">${img(bag?.photos[0],bag?.name||c.bag_id)}<span><strong>${esc(bag?.name||c.bag_id)}</strong><small>${esc(c.bag_id)}</small></span><strong>${c.score.toFixed(3)}</strong></div>`;}).join('')||'<p>В базе нет эталонных фотографий для сравнения.</p>'}</div>${!o.bag_id&&o.result!=='rejected'?`<label>Проверенная сумка<select id="candidate-select"><option value="">Выберите проверенную сумку</option>${state.bags.filter(b=>Boolean(b.demo)===Boolean(o.demo)).map(b=>`<option value="${b.id}" ${draft.bagId===b.id?'selected':''}>${esc(b.id)} · ${esc(b.name)}</option>`).join('')}</select></label><div class="button-row"><button class="primary" data-employee="confirm" data-focus="employee-confirm" ${draft.bagId?'':'disabled'}>Подтвердить личность</button><button data-employee="unknown" data-focus="employee-unknown">Неизвестный объект</button></div>`:badge(o.bag_id?`Личность: ${o.bag_id}`:'Неизвестный объект','good')}</div></div>`;
 }else{
 const latest=b?.last;content=`<div class="evidence-grid"><div><span class="label">НАЗНАЧЕННАЯ ЗОНА</span><strong>${esc(b?zone(flight(b).zone):'—')}</strong><p>Маршрут: приём → сортировка → ${b?esc(zone(flight(b).zone)):'—'} → борт</p></div><div><span class="label">НАБЛЮДЕНИЕ ПРИ ПРЕДУПРЕЖДЕНИИ</span><strong>${esc(o?zone(o.zone):'—')}</strong><p>${o?`${time(o.ts)} · ${esc(sourceNames[o.source])}`:'—'}</p></div><div><span class="label">ПОСЛЕДНЕЕ ПОДТВЕРЖДЕНИЕ</span><strong>${esc(latest?zone(latest.zone):'Нет')}</strong><p>${latest?`${time(latest.ts)} · ${age(b.age_seconds)}`:'Ожидаем наблюдение'}</p></div></div>`;
 if(a.kind==='missing')content+=`<label>Результат проверки<textarea id="resolution-note" maxlength="500" placeholder="Почему этап не наблюдался и что проверил сотрудник">${esc(draft.note)}</textarea></label>`;
 }
 const canRestore=['route','delay'].includes(a.kind)&&!a.restored;
 return `<section class="card alert-detail"><div class="section-heading"><div><span class="eyebrow">ПРОВЕРКА ПРЕДУПРЕЖДЕНИЯ ${a.demo?'· СИМУЛЯЦИЯ':''}</span><h2>${esc(kinds[a.kind])} ${a.bag_id?`· ${esc(a.bag_id)}`:''}</h2></div><button class="icon-button" data-action="close-alert-panel" aria-label="Закрыть панель">${icon('close')}</button></div><p>${esc(a.reason)}</p>${content}<div class="alert-actions"><div class="button-row">${a.state==='open'?'<button data-employee="claim" data-focus="employee-claim">Взять в работу</button>':badge('Сотрудник проверяет','neutral')}${canRestore?'<button class="primary" data-employee="restore" data-focus="employee-restore">Подтвердить восстановление</button>':''}<button data-employee="close" data-focus="employee-close" ${a.restored||a.kind==='missing'?'':'disabled'}>Закрыть предупреждение</button></div><span>${a.restored?'Результат зафиксирован отдельным действием.':'Нажатие кнопки не перемещает багаж.'}</span></div></section>`;
}
function bagDetail(){
 const b=state.bags.find(x=>x.id===selectedBag);if(!b)return '';
 const obs=state.observations.filter(x=>x.bag_id===b.id),f=flight(b),latest=obs[0];
 return `<section class="card staff-detail"><div class="section-heading"><div><span class="eyebrow">КАРТОЧКА БАГАЖА ${b.demo?'· ДЕМО':''}</span><h2>${esc(b.name)} <span class="muted">${esc(b.id)}</span></h2></div>${badge(b.status_label,b.status==='loaded'?'good':'neutral')}</div><div class="detail-grid"><div><h3>Эталонные фотографии</h3><div class="reference-photos">${b.photos.map(id=>img(id,b.name)).join('')}</div><h3>Последнее наблюдаемое фото</h3><div class="last-photo">${img(latest?.photo_id,'Последнее наблюдение')}</div><p class="card-note">${latest?`${esc(zone(latest.zone))} · ${time(latest.ts)} · ${esc(sourceNames[latest.source])}`:'Багаж ещё не наблюдался.'}</p>${latest?`<div class="matching-summary">${badge(latest.demo?'Сценарное совпадение':results[latest.result])}<p>${latest.candidates.map(c=>`${esc(c.bag_id)}: ${c.score.toFixed(3)}`).join(' · ')}</p></div>`:''}</div><div><h3>Назначенный маршрут · ${esc(f.number)}</h3><p>Приём → сортировка → ${esc(zone(f.zone))} → ${esc(zone(f.aircraft))}</p>${timeline(b,obs)}<h3>История наблюдений и решений</h3>${history(b)}</div></div></section>`;
}
function update(){if(!state)return;session.role==='staff'?staff():passenger();}
function modal(title,body){$('#modal-content').innerHTML=`<div class="modal-head"><div><span class="eyebrow">BAGVISION</span><h2 id="modal-title">${title}</h2></div><button class="icon-button" data-action="close-modal" aria-label="Закрыть">${icon('close')}</button></div>${body}`;$('#modal').showModal();}
function registerDialog(){modal('Добавить багаж',`<p>Сфотографируйте чемодан целиком при хорошем освещении. Несколько ракурсов помогут сопоставлению.</p><form id="register-form"><label>Название багажа<input name="name" required minlength="2" maxlength="80" placeholder="Например, синий чемодан"></label><label>Демонстрационный рейс<select name="flight">${state.flights.map(f=>`<option value="${f.id}">${esc(f.number)} · ${esc(f.destination)} · ${esc(f.departure)}</option>`).join('')}</select></label><label class="upload-zone">${icon('upload')}<strong>Выберите от 1 до 4 фотографий</strong><span>JPEG, PNG, WebP · до 5 МБ каждая · до 16 Мп</span><input id="register-files" name="images" type="file" accept="image/jpeg,image/png,image/webp" multiple required></label><div class="file-previews" id="file-previews"></div><p class="card-note">Регистрация сохраняет эталоны. Физический приём подтверждается отдельным наблюдением. Тестовый профиль не является настоящей авторизацией.</p><p class="form-error" role="alert"></p><button type="submit" class="primary">Зарегистрировать багаж</button></form>`);}
function observeDialog(){modal('Новое наблюдение',`<p>Загрузите фотографию из контрольной зоны. Поиск похожих сумок начнётся автоматически, без отдельной кнопки.</p><form id="observe-form"><label>Контрольная зона<select name="zone">${state.zones.map(z=>`<option value="${z.id}">${esc(z.name)}</option>`).join('')}</select></label><label class="upload-zone">${icon('upload')}<strong>Фото наблюдаемого багажа</strong><span>JPEG, PNG, WebP · до 5 МБ · до 16 Мп</span><input name="image" type="file" accept="image/jpeg,image/png,image/webp" required></label><div class="file-previews" id="file-previews"></div><p class="card-note">Источник: загруженное изображение. Сравниваются только реальные эталоны; демо-иллюстрации исключены. Камера не подключена.</p><p class="form-error" role="alert"></p><button type="submit" class="primary">${icon('upload')} Загрузить и сопоставить</button></form>`);}
function settingsDialog(){modal('Настройки проверки',`<form id="settings-form"><label>Минимальное сходство<input name="threshold" type="number" min="0.5" max="1" step="0.01" value="${state.settings.threshold}" required></label><label>Минимальная разница между первым и вторым кандидатом<input name="margin" type="number" min="0.01" max="0.5" step="0.01" value="${state.settings.margin}" required></label><label>Ожидание следующего наблюдения, секунды<input name="wait_seconds" type="number" min="10" max="86400" value="${state.settings.wait_seconds}" required></label><p class="card-note">Сходство не является вероятностью. Проверяйте пороги на отдельных фотографиях: разные ракурсы одной сумки, похожие сумки и неизвестные объекты. Изменения применяются к новым сопоставлениям. Подробный протокол — docs/REID.md.</p><p class="form-error" role="alert"></p><button class="primary" type="submit">Сохранить настройки</button></form>`);}
async function readFiles(files){
 if(!files.length||files.length>4)throw new Error('Выберите от одной до четырёх фотографий.');
 return Promise.all([...files].map(file=>new Promise((resolve,reject)=>{if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024){reject(new Error('Допустимы JPEG, PNG, WebP до 5 МБ.'));return;}const reader=new FileReader();reader.onerror=()=>reject(new Error('Не удалось прочитать файл.'));reader.onload=()=>resolve({type:file.type,data:reader.result.split(',')[1]});reader.readAsDataURL(file);})));
}
let previewURLs=[];
function clearPreviews(){previewURLs.forEach(URL.revokeObjectURL);previewURLs=[];}
$('#modal').addEventListener('close',clearPreviews);
document.addEventListener('error',e=>{if(e.target.tagName==='IMG'){const el=document.createElement('div');el.className='photo-placeholder';el.innerHTML=`${icon('bag')}<span>Фото недоступно</span>`;e.target.replaceWith(el);}},true);
document.addEventListener('change',async e=>{
 if(e.target.id==='profile-select'){await login(e.target.value);return;}
 if(e.target.id==='candidate-select'&&selectedAlert){reviewDraft(selectedAlert).bagId=e.target.value;const confirm=$('#alert-detail [data-employee="confirm"]');if(confirm)confirm.disabled=!e.target.value;return;}
 if(e.target.id==='filter-flight')filters.flight=e.target.value;
 if(e.target.id==='filter-status')filters.status=e.target.value;
 if(e.target.id==='filter-problem')filters.problem=e.target.checked;
 if(e.target.id.startsWith('filter-'))table();
 if(e.target.type==='file'){
 clearPreviews();const target=$('#file-previews');target.replaceChildren();
 try{const files=[...e.target.files];if(files.length>4)throw new Error('Можно добавить не больше четырёх фотографий.');for(const f of files){if(!['image/jpeg','image/png','image/webp'].includes(f.type)||f.size>5*1024*1024)throw new Error('Допустимы JPEG, PNG, WebP до 5 МБ.');const url=URL.createObjectURL(f);previewURLs.push(url);const el=document.createElement('img');el.src=url;el.alt=f.name;target.append(el);}$('.form-error').textContent='';}
 catch(err){$('.form-error').textContent=err.message;}
 }
});
document.addEventListener('input',e=>{if(e.target.id==='search'){filters.search=e.target.value;table();}if(e.target.id==='resolution-note'&&selectedAlert)reviewDraft(selectedAlert).note=e.target.value;});
document.addEventListener('click',async e=>{
 const button=e.target.closest('button');if(!button)return;
 if(button.dataset.profile){$('#modal').open&&$('#modal').close();await login(button.dataset.profile);return;}
 if(button.dataset.bag){selectedBag=button.dataset.bag;update();if(session.role==='staff')$('#staff-bag-detail').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});return;}
 if(button.dataset.alert){selectedAlert=button.dataset.alert;const alert=state.alerts.find(a=>a.id===selectedAlert);if(alert?.bag_id)selectedBag=alert.bag_id;update();$('#alert-detail').scrollIntoView({block:'nearest'});return;}
 const action=button.dataset.action;
 if(action==='close-modal'){$('#modal').close();return;}
 if(action==='retry'){await login(session?.profile||'passenger');return;}
 if(action==='register'){registerDialog();return;}
 if(action==='observe'){observeDialog();return;}
 if(action==='settings'){settingsDialog();return;}
 if(action==='close-alert-panel'){selectedAlert=null;update();return;}
 if(busy)return;
 if(button.dataset.demo||button.dataset.employee){
 if(disconnected){toast('Нет соединения. Дождитесь подключения к серверу.',true);return;}
 if(button.dataset.demo==='reset'){modal('Сброс демонстрации',`<p>Будут заново созданы только демонстрационные сумки, наблюдения и предупреждения. Загруженные вами фотографии и история настоящих загрузок сохранятся.</p><div class="button-row"><button class="primary" data-action="confirm-reset">Сбросить демо</button><button data-action="close-modal">Отмена</button></div>`);return;}
 busy=true;button.disabled=true;
 try{
 if(button.dataset.demo)await api('/api/demo',{command:button.dataset.demo});
 else{const kind=button.dataset.employee;const payload={event_id:crypto.randomUUID(),kind,alert_id:selectedAlert};if(kind==='confirm'){payload.bag_id=$('#candidate-select')?.value;if(!payload.bag_id)throw new Error('Выберите сумку после проверки фотографий.');}if(kind==='close')payload.note=$('#resolution-note')?.value||'';await api('/api/actions',payload);}
 toast('Состояние сохранено.');await refresh();
 }catch(err){toast(err.message,true);}finally{busy=false;button.disabled=false;}
 }
 if(action==='confirm-reset'){button.disabled=true;try{await api('/api/demo',{command:'reset'});selectedAlert=null;reviewDrafts.clear();$('#modal').close();toast('Демонстрационные данные восстановлены.');await refresh();}catch(err){toast(err.message,true);}finally{button.disabled=false;}}
});
document.addEventListener('submit',async e=>{
 if(!['register-form','observe-form','settings-form'].includes(e.target.id))return;e.preventDefault();const form=e.target,button=form.querySelector('[type="submit"]'),error=form.querySelector('.form-error');button.disabled=true;const original=button.innerHTML;button.textContent=(form.id==='observe-form'||form.id==='register-form')?'Анализируем фото…':'Сохраняем…';error.textContent='';
 try{
 const fields=new FormData(form);let response;form.dataset.eventId ||= crypto.randomUUID();
 if(form.id==='register-form'){response=await api('/api/bags',{event_id:form.dataset.eventId,name:fields.get('name'),flight:fields.get('flight'),images:await readFiles(form.elements.images.files)});selectedBag=response.bag_id;toast('Багаж зарегистрирован. Ожидаем первое наблюдение.');}
 else if(form.id==='observe-form'){response=await api('/api/observations',{event_id:form.dataset.eventId,zone:fields.get('zone'),source:'upload',image:(await readFiles(form.elements.image.files))[0]});toast(results[response.result]);}
 else{await api('/api/settings',Object.fromEntries(fields));toast('Настройки сохранены.');}
 $('#modal').close();await refresh();
 if(form.id==='observe-form'){const alert=state.alerts.find(a=>a.observation_id===response.observation_id&&a.state!=='closed');if(alert){selectedAlert=alert.id;update();$('#alert-detail').scrollIntoView({block:'nearest'});}}
 }catch(err){error.textContent=err.message;}finally{button.disabled=false;button.innerHTML=original;}
});
async function init(){if(session){renderShell();await refresh();if(!state)await login(session.profile||'passenger');}else await login('passenger');setInterval(refresh,2000);}
init();
