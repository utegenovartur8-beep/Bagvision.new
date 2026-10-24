# BagVision preview: два режима и личные cookie-сессии

Актуальная инструкция: [INVESTOR_DEMO.md](../../docs/INVESTOR_DEMO.md).
Факты для питча: [PITCH_FACTS.md](../../docs/PITCH_FACTS.md). Камера: [CAMERA.md](../../docs/CAMERA.md).

**Повторно очищать базу не нужно.** Старые записи сохраняются для администратора.
Публикация этого изменения не выполнялась. Единственная цель — существующий
`bagvision-neural-preview` на Hobby; другие проекты и старый Render не изменяются.

Production-переменные: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`,
`SUPABASE_STORAGE_BUCKET=bag-photos`, новый серверный `BAGVISION_ADMIN_PASSWORD`
(от 12 символов). Никаких публичных ключей/паролей в frontend. Без пароля админвход закрыт.
Используется существующая миграция `migrations/001_shared_state.sql` с RLS/явными grants;
новая SQL-миграция для поисковых запросов/заявок не нужна.

Явный импорт с локальной машины (скрытые запросы только серверных ключей preview):

```bash
cd /home/artur/Projects/bagvision && HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m tools.import_catalog --cloud --report data/catalog-cloud-import.json
```

После локального просмотра и настройки облака, только по отдельному решению о публикации:

```bash
cd /home/artur/Projects/bagvision && bash deploy/vercel-probe/deploy.sh
```

Скрипт проверяет project ID/домен, Hobby и текущую миграцию, не очищает состояние,
не переносит локальную БД и не меняет настройки других проектов. Авторизуйтесь в
обычном терминале; секреты не передавайте в чат. Камера входит в разрешённый набор
исходников, zip/фото/веса с диска/базы/backup не входят. Закреплённые веса для функции
по-прежнему загружаются при сборке из прежних официальных источников.
