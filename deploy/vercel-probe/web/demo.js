'use strict';
(function () {
  const MAX_REFERENCES = 12;
  function makeResult(queryImage, extraction, ranking, gallery) {
    if (!extraction.engine?.neural || ranking.automatic_matching !== false) throw new Error('Сервер не подтвердил нейросетевой режим с ручной проверкой.');
    const candidates = ranking.candidates.map(candidate => {
      const reference = gallery.find(item => item.id === candidate.id);
      if (!reference || !Number.isFinite(candidate.score) || candidate.score < 0 || candidate.score > 1) throw new Error('Ответ сервера не соответствует галерее. Повторите поиск.');
      return {...candidate, image: reference.image};
    });
    return {id: crypto.randomUUID(), at: Date.now(), queryImage, candidates,
      engine: extraction.engine, processingSeconds: extraction.processing_seconds,
      initializationSeconds: extraction.model_initialization_seconds, queryWarning: ranking.query_warning,
      decision: null};
  }
  function decide(result, candidateId) {
    if (!result || result.decision) throw new Error('Запустите новый поиск, прежде чем принимать новое решение.');
    const candidate = result.candidates.find(item => item.id === candidateId);
    if (candidateId !== null && !candidate) throw new Error('Сначала выберите фотографию кандидата.');
    return {...result, decision: {kind: candidateId === null ? 'unknown' : 'confirmed',
      candidateId, name: candidate?.name || null, at: Date.now()}};
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {makeResult, decide};
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  let state = {gallery: [], results: []}, database, busy = false, queryImage = null, referenceImage = null;
  let currentId = null, selectedId = null, persistent = true;
  const current = () => state.results.find(result => result.id === currentId);
  const element = (tag, text, className) => {
    const node = document.createElement(tag); if (text !== undefined) node.textContent = text;
    if (className) node.className = className; return node;
  };
  function showError(error) { $('error').textContent = error.message || 'Не удалось выполнить действие.'; $('error').hidden = false; }
  function storageWarning() {
    persistent = false;
    $('storage-message').textContent = 'Хранилище браузера недоступно или заполнено. Данные доступны только до закрытия страницы. Освободите место или разрешите IndexedDB.';
  }
  async function openStore() {
    try {
      database = await new Promise((resolve, reject) => {
        const request = indexedDB.open('bagvision-browser-demo', 1);
        request.onupgradeneeded = () => request.result.createObjectStore('state');
        request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
        request.onblocked = () => reject(new Error('Хранилище занято другой вкладкой.'));
      });
      const saved = await new Promise((resolve, reject) => {
        const request = database.transaction('state').objectStore('state').get('gallery-v1');
        request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
      });
      if (saved && Array.isArray(saved.gallery) && Array.isArray(saved.results)) state = saved;
    } catch (_) { storageWarning(); }
  }
  async function save() {
    if (!persistent) return;
    try {
      await new Promise((resolve, reject) => {
        const transaction = database.transaction('state', 'readwrite');
        transaction.objectStore('state').put(state, 'gallery-v1');
        transaction.oncomplete = resolve; transaction.onerror = () => reject(transaction.error);
        transaction.onabort = () => reject(transaction.error);
      });
    } catch (_) { storageWarning(); }
  }
  function setProgress(message) { $('progress-text').textContent = message; }
  function updateButtons() {
    $('search').disabled = busy || !queryImage || !state.gallery.length;
    $('confirm-match').disabled = busy || !selectedId || !current() || Boolean(current().decision);
    $('mark-unknown').disabled = busy || !current() || Boolean(current().decision);
    for (const id of ['load-examples', 'add-reference', 'clear-local', 'sample-known', 'sample-unknown', 'query-file', 'reference-file', 'reference-name']) $(id).disabled = busy;
    document.querySelectorAll('[data-remove], [data-history], .candidate input').forEach(node => { node.disabled = busy || (node.matches('.candidate input') && Boolean(current()?.decision)); });
  }
  async function work(message, task) {
    if (busy) return;
    busy = true; $('error').hidden = true; $('progress').hidden = false;
    setProgress(message); updateButtons();
    try { await task(); } catch (error) { showError(error); }
    finally { busy = false; $('progress').hidden = true; render(); }
  }
  async function api(path, options) {
    const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 310000);
    try {
      const response = await fetch(path, {...options, signal: controller.signal, cache: 'no-store'});
      let data; try { data = await response.json(); } catch (_) { throw new Error(`Сервер вернул неожиданный ответ (${response.status}). Проверьте доступность сервиса и повторите запрос.`); }
      if (!response.ok || !data.ok) {
        const messages = {invalid_jpeg: 'Не удалось прочитать JPEG. Выберите другой снимок.', neural_inference_failed: 'Нейросеть не смогла обработать снимок. Подождите и повторите запрос; базовый алгоритм не включался.', neural_ranking_failed: 'Не удалось сравнить нейросетевые признаки. Повторите поиск.', jpeg_size_limit_4_mib: 'Снимок слишком большой после подготовки. Выберите меньший файл.'};
        throw new Error(data.message || messages[data.error] || `Ошибка сервера (${response.status}). Повторите запрос позже.`);
      }
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('Сервер не ответил за пять минут. Попробуйте ещё раз: первый запуск может быть медленнее.');
      if (error instanceof TypeError) throw new Error('Нет соединения с сервером. Проверьте интернет и повторите запрос.');
      throw error;
    } finally { clearTimeout(timer); }
  }
  async function extract(image) {
    const binary = atob(image.split(',')[1]);
    const raw = new Blob([Uint8Array.from(binary, char => char.charCodeAt(0))], {type: 'image/jpeg'});
    const result = await api('/api/features', {method: 'POST', headers: {'Content-Type': 'image/jpeg'}, body: raw});
    if (!result.engine?.neural || !Array.isArray(result.features?.embedding) || result.features.embedding.length !== 768) throw new Error('Сервер не вернул нейросетевые признаки. Обновите страницу и повторите запрос.');
    return result;
  }
  async function prepareFile(file) {
    if (!file || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) throw new Error('Выберите JPEG, PNG или WebP.');
    if (file.size > 10 * 1024 * 1024) throw new Error('Выберите файл размером до 10 МБ.');
    let bitmap;
    try { bitmap = await createImageBitmap(file); } catch (_) { throw new Error('Изображение повреждено или не поддерживается браузером.'); }
    try {
      if (bitmap.width * bitmap.height > 16000000) throw new Error('Разрешение снимка должно быть не больше 16 мегапикселей.');
      const scale = Math.min(1, 1000 / Math.max(bitmap.width, bitmap.height));
      const canvas = document.createElement('canvas'); canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
      const context = canvas.getContext('2d'); context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/jpeg', .86);
    } finally { bitmap.close(); }
  }
  function synthetic(kind, alternate = false) {
    const canvas = document.createElement('canvas'); canvas.width = 640; canvas.height = 700;
    const c = canvas.getContext('2d');
    c.fillStyle = alternate ? '#dfd8ce' : '#eef0e9'; c.fillRect(0, 0, 640, 700);
    c.fillStyle = '#c8cbbf'; c.beginPath(); c.ellipse(320, 635, 200, 22, 0, 0, Math.PI * 2); c.fill();
    c.save(); c.translate(alternate ? 335 : 320, 360); c.rotate(alternate ? -.075 : 0);
    const round = (x, y, w, h, radius, fill, stroke) => { c.beginPath(); c.roundRect(x, y, w, h, radius); if (fill) { c.fillStyle = fill; c.fill(); } if (stroke) { c.strokeStyle = stroke; c.lineWidth = 9; c.stroke(); } };
    if (kind === 'unknown') {
      round(-125, -220, 250, 430, 85, '#b3403e', '#623c39'); round(-80, 40, 160, 130, 20, '#842d32');
      round(-50, -265, 100, 75, 20, null, '#623c39');
      c.strokeStyle = '#e9c4a6'; c.lineWidth = 7; c.strokeRect(-80, 40, 160, 130);
    } else {
      const color = {blue: '#347594', sand: '#c9a06b', graphite: '#515d67'}[kind];
      round(-65, -285, 130, 100, 20, null, '#36414a');
      round(-160, -210, 320, 460, 38, color, '#36414a');
      for (let x = -115; x <= 115; x += 38) round(x, -165, 10, 355, 4, kind === 'sand' ? '#ad8358' : '#ffffff40');
      round(105, -150, 38, 90, 4, '#f8e6bf');
      round(-125, 240, 30, 42, 6, '#36414a'); round(95, 240, 30, 42, 6, '#36414a');
      if (kind === 'blue') round(-115, -165, 48, 50, 3, '#dc895b');
    }
    c.restore(); return canvas.toDataURL('image/jpeg', .9);
  }
  function setQuery(image, resetResult = true) {
    queryImage = image; $('query-preview').src = image; $('query-preview').hidden = false;
    if (resetResult) { currentId = selectedId = null; renderResults(); }
    updateButtons();
  }
  async function addReference(name, image, sampleKey = null) {
    if (state.gallery.length >= MAX_REFERENCES) throw new Error('В галерее уже 12 эталонов. Удалите ненужный эталон.');
    const response = await extract(image);
    if (!response.engine?.neural || response.feature_dimensions !== 768) throw new Error('Сервер не подтвердил нейросетевые признаки.');
    state.gallery.push({id: crypto.randomUUID(), name, image, features: response.features, sampleKey});
    await save(); renderGallery(); updateButtons();
  }
  function renderGallery() {
    $('gallery-count').textContent = `${state.gallery.length} / 12`; $('gallery').replaceChildren();
    if (!state.gallery.length) $('gallery').append(element('p', 'Пока нет эталонов. Добавьте фото или встроенные примеры.', 'hint'));
    for (const reference of state.gallery) {
      const card = element('article', undefined, 'gallery-item'), image = element('img'); image.src = reference.image; image.alt = reference.name;
      const details = element('div', undefined, 'details'); details.append(element('h3', reference.name));
      details.append(element('small', reference.sampleKey ? 'Синтетический пример' : 'Ваш эталон'));
      if (!reference.features.object_found) details.append(element('p', 'Детектор не выделил сумку. Для сравнения используется весь кадр.', 'warning'));
      const remove = element('button', 'Удалить', 'text-button'); remove.dataset.remove = reference.id;
      remove.addEventListener('click', () => work('Обновляем галерею…', async () => { state.gallery = state.gallery.filter(row => row.id !== reference.id); await save(); }));
      details.append(document.createElement('br'), remove); card.append(image, details); $('gallery').append(card);
    }
  }
  function decisionText(result) {
    return !result.decision ? 'Ожидает ручного решения' : result.decision.kind === 'unknown' ? 'Решение: неизвестная сумка' : `Совпадение подтверждено сотрудником: ${result.decision.name}`;
  }
  function renderResults() {
    const result = current(); $('results').hidden = !result; $('candidates').replaceChildren();
    if (!result) return;
    $('result-query').src = result.queryImage;
    $('engine-info').textContent = `${result.engine.name} · CPU · детектор MobileNet · ручное подтверждение`;
    $('timing').textContent = `Обработка нейросетью: ${Number(result.processingSeconds).toFixed(2)} с. Загрузка модели: ${Number(result.initializationSeconds).toFixed(2)} с. Полный поиск: ${Number(result.wallSeconds || 0).toFixed(2)} с.`;
    $('query-warning').hidden = !result.queryWarning; $('query-warning').textContent = result.queryWarning || '';
    for (const candidate of result.candidates) {
      const card = element('label', undefined, 'candidate'), image = element('img'); image.src = candidate.image; image.alt = `Эталон: ${candidate.name}`;
      const details = element('div', undefined, 'details'), name = element('span', undefined, 'name');
      const radio = element('input'); radio.type = 'radio'; radio.name = 'candidate'; radio.value = candidate.id;
      radio.checked = selectedId === candidate.id; radio.disabled = Boolean(result.decision);
      radio.addEventListener('change', () => { selectedId = candidate.id; updateButtons(); });
      name.append(radio, document.createTextNode(candidate.name));
      const score = element('span', undefined, 'score'); score.append(element('small', 'Сходство'), document.createTextNode(candidate.score.toFixed(4)));
      details.append(name, score); if (candidate.warning) details.append(element('p', candidate.warning, 'warning'));
      card.append(image, details); $('candidates').append(card);
    }
    if (!result.candidates.length) $('candidates').append(element('p', 'Кандидатов нет. Можно отметить сумку как неизвестную.'));
    $('decision').textContent = decisionText(result);
  }
  function renderHistory() {
    $('history').replaceChildren();
    if (!state.results.length) $('history').append(element('p', 'Здесь появятся результаты поиска.', 'hint'));
    for (const result of state.results) {
      const row = element('div', undefined, 'history-row'), text = element('span', decisionText(result));
      text.append(element('small', new Date(result.at).toLocaleString('ru-RU')));
      const button = element('button', 'Показать', 'text-button'); button.dataset.history = result.id;
      button.addEventListener('click', () => { if (busy) return; currentId = result.id; selectedId = result.decision?.candidateId || null; render(); $('results').scrollIntoView({block: 'start'}); });
      row.append(text, button); $('history').append(row);
    }
  }
  function render() { renderGallery(); renderResults(); renderHistory(); updateButtons(); }
  $('reference-file').addEventListener('change', () => work('Готовим эталонное фото…', async () => {
    referenceImage = null; $('reference-preview').hidden = true;
    referenceImage = await prepareFile($('reference-file').files[0]);
    $('reference-preview').src = referenceImage; $('reference-preview').hidden = false;
  }));
  $('reference-form').addEventListener('submit', event => {
    event.preventDefault(); work('Нейросеть вычисляет признаки эталона. Первый запуск может занять больше времени…', async () => {
      const name = $('reference-name').value.trim();
      if (!name || name.length > 80) throw new Error('Введите название сумки от 1 до 80 символов.');
      if (!referenceImage) throw new Error('Сначала выберите фотографию эталона.');
      await addReference(name, referenceImage); $('reference-form').reset(); referenceImage = null; $('reference-preview').hidden = true;
    });
  });
  $('load-examples').addEventListener('click', () => work('Вычисляем нейросетевые признаки примеров…', async () => {
    const examples = [['blue', 'Синий чемодан с оранжевой наклейкой'], ['sand', 'Песочный чемодан'], ['graphite', 'Графитовый чемодан']];
    const missing = examples.filter(([key]) => !state.gallery.some(row => row.sampleKey === key));
    if (state.gallery.length + missing.length > MAX_REFERENCES) throw new Error('Для примеров нужно три свободных места в галерее. Удалите ненужные эталоны.');
    for (const [index, [key, name]] of missing.entries()) { setProgress(`Пример ${index+1} из ${missing.length}: ${name}. Вычисляем признаки…`); await addReference(name, synthetic(key), key); }
    setQuery(synthetic('blue', true));
  }));
  $('query-file').addEventListener('change', () => work('Готовим новый снимок…', async () => {
    queryImage = currentId = selectedId = null; $('query-preview').hidden = true; setQuery(await prepareFile($('query-file').files[0]));
  }));
  $('sample-known').addEventListener('click', () => { if (!busy) setQuery(synthetic('blue', true)); });
  $('sample-unknown').addEventListener('click', () => { if (!busy) setQuery(synthetic('unknown', true)); });
  $('search').addEventListener('click', () => work('Нейросеть обрабатывает новый снимок…', async () => {
    if (!queryImage || !state.gallery.length) throw new Error('Добавьте эталоны и выберите новый снимок.');
    const started = performance.now(), image = queryImage, gallery = state.gallery.slice();
    const extraction = await extract(image); setProgress('Сравниваем нейросетевые признаки с галереей…');
    const ranking = await api('/api/search', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({query: extraction.features, references: gallery.map(({id, name, features}) => ({id, name, features}))})});
    const result = makeResult(image, extraction, ranking, gallery); result.wallSeconds = (performance.now() - started) / 1000;
    state.results = [result, ...state.results].slice(0, 5); currentId = result.id; selectedId = null; await save();
  }));
  async function recordDecision(id) {
    await work('Сохраняем решение в этом браузере…', async () => {
      const updated = decide(current(), id); selectedId = id; state.results = state.results.map(row => row.id === updated.id ? updated : row); await save();
    });
  }
  $('confirm-match').addEventListener('click', () => { if (selectedId) recordDecision(selectedId); });
  $('mark-unknown').addEventListener('click', () => recordDecision(null));
  $('clear-local').addEventListener('click', () => {
    if (busy || !confirm('Удалить галерею и результаты только из этого браузера?')) return;
    work('Очищаем локальные данные…', async () => {
      if (database) await new Promise((resolve, reject) => {
        const transaction = database.transaction('state', 'readwrite'); transaction.objectStore('state').delete('gallery-v1');
        transaction.oncomplete = resolve; transaction.onerror = transaction.onabort = () => reject(new Error('Не удалось удалить сохранённые данные. Очистите хранилище сайта в настройках браузера.'));
      });
      state = {gallery: [], results: []}; currentId = selectedId = queryImage = referenceImage = null;
      $('query-preview').hidden = $('reference-preview').hidden = true; $('reference-form').reset(); $('query-file').value = '';
    });
  });
  busy = true; updateButtons();
  openStore().then(() => { currentId = state.results[0]?.id || null; selectedId = current()?.decision?.candidateId || null; if (current()) setQuery(current().queryImage, false); })
    .catch(showError).finally(() => { busy = false; render(); });
})();
