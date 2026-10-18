# Работа с BagVision

## Устройство проекта

- `backend/` — HTTP-сервер Python, SQLite, базовый и нейросетевой поиск.
- `frontend/` — интерфейс без сборки: HTML, CSS и JavaScript.
- `tests/` — unittest, проверки интерфейса Node.js и отдельный нейросетевой smoke-тест.
- `experiments/five-bags/` — описание набора фотографий и отчёты экспериментов.
- `docs/` — архитектура, ограничения и инструкции демонстрации.

## Окружение и запуск

Используйте Python 3.12 и локальный `.venv`. Вызывайте pip через
`.venv/bin/python -m pip`. После переноса проекта проверьте абсолютные пути
в `.venv/bin/activate` и скриптах `.venv/bin/`; виртуальные окружения непереносимы.
Зависимости базового режима — `requirements.txt`, нейросетевого —
`requirements-neural.txt`. Для новой установки с загрузкой весов:
`bash setup-neural.command`.

Локальный нейросетевой запуск на порту 8001:

```bash
BAGVISION_PORT=8001 bash start-neural.command
```

Скрипт работает с локальными весами без сети, использует `data/neural.sqlite3`
и слушает `127.0.0.1`. Базовый режим запускается отдельно:
`.venv/bin/python -m backend.main --port 8000`.
`/api/health` проверяет сервер и базу; тип алгоритма смотрите в
`matching` ответа `/api/state` после входа через `/api/demo/login`.

## Сохранность данных и Git

Сохраняйте на диске `.venv/`, `models/`, `bagvision-models-offline/`,
`data/` и фотографии `experiments/five-bags/images/`. Они исключены из Git.
Не добавляйте веса, фотографии, базы, секреты и локальные настройки в коммиты,
включая добавление через `git add -f`. JSON-манифесты и отчёты могут ссылаться
на локальные фотографии, которых нет в репозитории.

Не удаляйте и не сбрасывайте существующую базу для проверки запуска.
Проверки с изменением данных выполняйте во временной базе; нейросетевой
smoke-тест создаёт её сам. Не запускайте загрузку весов, повторный импорт
фотографий или изменение эталонов без необходимости.

## Проверки изменений

```bash
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q backend tests
node --check frontend/app.js
.venv/bin/python -m tests.render_fixtures | node tests/test_ui_render.cjs
.venv/bin/python -m tests.render_fixtures | node tests/test_ui_audit.cjs
```

Если изменён нейросетевой поиск и доступны локальные веса и фотографии:

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m tests.neural_smoke --manifest experiments/five-bags/manifest.json --output /tmp/bagvision-neural-smoke.json
```

Не включайте автоматическое назначение личности по сходству без явной задачи.
Общие демопрофили не являются настоящей авторизацией. Не меняйте базовый режим
в `render.yaml` на нейросетевой без подготовки окружения хостинга.
