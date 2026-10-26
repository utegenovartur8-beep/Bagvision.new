"""Separate, free-plan landing publication. Never deploy the technical project."""
import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diagnostics as diag

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SOURCE = ROOT / 'data/landing-publication/source'
STATE = ROOT / 'data/landing-publication/project.json'
NAME = 'bagvision-landing'
PROTOTYPE = 'https://bagvision-neural-preview.vercel.app/'
PUBLIC_ORIGIN = 'https://bagvision-landing.vercel.app'
DEPENDENCIES = ('fastapi==0.117.1', 'numpy==2.2.6', 'Pillow==11.3.0')
ENVIRONMENT_KEYS = {'SUPABASE_URL', 'SUPABASE_SECRET_KEY', 'SUPABASE_STORAGE_BUCKET', 'BAGVISION_ADMIN_PASSWORD'}


def prepare():
    SOURCE.mkdir(parents=True, exist_ok=True)
    # This directory is generated solely by this script, never the working tree.
    for item in SOURCE.iterdir():
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    front = SOURCE / 'frontend'
    (front / 'assets').mkdir(parents=True)
    for name in ('landing.html', 'concept.html', 'pilot-requests.html'):
        content = (ROOT / 'frontend' / name).read_text()
        content = content.replace('href="/prototype"', f'href="{PROTOTYPE}"')
        if name == 'pilot-requests.html':
            content = content.replace('Список доступен после входа администратора в прототипе.', 'Вход для просмотра заявок выполняется на этом сайте.')
            content = content.replace('<div class="cta-row">', '<form id="landing-admin-login"><label>Пароль администратора<input name="password" type="password" autocomplete="current-password" required minlength="12"></label><button type="submit">Войти</button></form><p id="login-message" class="form-message" role="status"></p><div class="cta-row">', 1)
            content = content.replace('</head>', '<script defer src="/public/admin-login.js"></script></head>')
            content = content.replace(f'<a class="text-link" href="{PROTOTYPE}">Открыть прототип для входа →</a>', '')
        (front / name).write_text(content)
    shutil.copy2(ROOT / 'frontend/favicon.svg', front / 'favicon.svg')
    for name in ('site.css', 'site.js', 'economics.js', 'concept.js', 'pilot-requests.js'):
        content = (ROOT / 'frontend' / name).read_text()
        if name == 'pilot-requests.js':
            content = content.replace('Откройте прототип, войдите и вернитесь на эту страницу.', 'Введите пароль в форме на этой странице.')
        (front / 'assets' / name).write_text(content)
    for name in ('backpack.jpg', 'example-query.jpg', 'example-reference.jpg'):
        shutil.copy2(ROOT / 'frontend/public-assets' / name, front / 'assets' / name)
    shutil.copy2(HERE / 'admin-login.js', front / 'assets/admin-login.js')
    shutil.copy2(HERE / 'app.py', SOURCE / 'app.py')
    shutil.copy2(ROOT / 'deploy/vercel-probe/supabase_store.py', SOURCE / 'supabase_store.py')
    (SOURCE / 'backend').mkdir()
    for name in ('__init__.py', 'engines.py', 'product.py', 'service.py', 'store.py', 'vision.py'):
        shutil.copy2(ROOT / 'backend' / name, SOURCE / 'backend' / name)
    (SOURCE / 'requirements.txt').write_text('\n'.join(DEPENDENCIES) + '\n')
    # Vercel may select pyproject/uv ahead of requirements.txt. Never publish an
    # empty project dependency list alongside the requirements-file fallback.
    (SOURCE / 'pyproject.toml').write_text(
        '[project]\nname="bagvision-landing"\nversion="0.1.0"\nrequires-python=">=3.12,<3.13"\n'
        + 'dependencies = ' + json.dumps(DEPENDENCIES) + '\n\n[tool.uv]\npackage = false\n')
    config = {'$schema': 'https://openapi.vercel.sh/vercel.json', 'framework': 'fastapi',
              'functions': {'app.py': {'maxDuration': 60, 'includeFiles': 'frontend/**'}}}
    (SOURCE / 'vercel.json').write_text(json.dumps(config, indent=2) + '\n')
    files = [p for p in SOURCE.rglob('*') if p.is_file()]
    print(f'Prepared {len(files)} allowlisted files in {SOURCE}. No database, weights or secrets included.')
    return files


class API:
    def __init__(self, token, team):
        self.token, self.team = token, team

    def call(self, method, path, payload=None, *, stage_name='vercel.request'):
        with diag.stage(stage_name):
            url = 'https://api.vercel.com' + path
            if self.team:
                url += ('&' if '?' in url else '?') + urllib.parse.urlencode({'teamId': self.team})
            body = json.dumps(payload).encode() if payload is not None else None
            request = urllib.request.Request(url, body, {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'}, method=method)
            return diag.request_json(request)


def hidden(name):
    value = os.environ.get(name)
    if not value:
        if not sys.stdin.isatty():
            raise diag.Failure(f'{name} не задана. Запустите команду в локальном терминале для скрытого ввода.')
        # getpass otherwise falls back to visible input on unsupported terminals.
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            try:
                value = getpass.getpass(name + ' (hidden, not saved locally): ').strip()
            except getpass.GetPassWarning:
                raise diag.Failure('Терминал не поддерживает скрытый ввод. Ввод секретов остановлен; используйте интерактивный локальный терминал.') from None
    if not value:
        raise diag.Failure(name + ' не задана.')
    return value


def hobby(api):
    team = api.call('GET', '/v2/teams/' + api.team, stage_name='vercel.team_access')
    with diag.stage('vercel.free_plan'):
        billing = team.get('team', team).get('billing') or {}
        if billing.get('plan') != 'hobby' or billing.get('trial') or billing.get('status') == 'trialing':
            raise diag.Failure('Требуется существующая команда Hobby без trial. Платный тариф не подключался.')


def inspect_vercel(api):
    api.call('GET', '/v2/user', stage_name='vercel.authorization')
    hobby(api)
    with diag.stage('landing.ownership'):
        technical = json.loads((ROOT / 'data/vercel-probe-state.json').read_text())
        saved = json.loads(STATE.read_text()) if STATE.exists() else None
        if saved and (saved.get('team_id') != api.team or saved.get('project_id') == technical.get('project_id')):
            raise diag.Failure('Локальное состояние не подтверждает отдельный проект лендинга. Ничего не изменено.')
    try:
        project = api.call('GET', '/v9/projects/' + (saved['project_id'] if saved else NAME), stage_name='landing.project_lookup')
    except diag.Failure as exc:
        if exc.status != 404 or saved:
            raise
        print('[landing.inventory] Проект с выбранным именем не обнаружен. Создание не выполнялось.', flush=True)
        return None, None
    with diag.stage('landing.project_identity'):
        if project.get('name') != NAME or (saved and project.get('id') != saved['project_id']):
            raise diag.Failure('ID/имя не соответствует отдельному проекту лендинга. Ничего не изменено.')
        print('[landing.inventory] Отдельный проект уже существует. Дубликат не создаётся.', flush=True)
    listing = api.call('GET', '/v6/deployments?' + urllib.parse.urlencode({'projectId': project['id'], 'limit': 5}), stage_name='landing.deployments_lookup')
    deployments = listing.get('deployments', [])
    latest = deployments[0] if deployments else None
    with diag.stage('landing.deployment_inventory'):
        print('[landing.inventory] Найдено deployment в последней странице: ' + str(len(deployments)), flush=True)
        if latest:
            state = latest.get('readyState') or latest.get('state')
            safe_state = state if state in ('READY', 'ERROR', 'CANCELED', 'BUILDING', 'QUEUED', 'INITIALIZING') else 'UNKNOWN'
            print('[landing.inventory] Последний deployment: ' + safe_state, flush=True)
            if saved:
                save_deployment(project['id'], latest.get('uid') or latest.get('id'), safe_state)
        if not saved:
            raise diag.Failure('Проект существует без локальной записи владения. Автоматическое присвоение и создание дубликата запрещены.')
    envs = api.call('GET', '/v10/projects/' + project['id'] + '/env?decrypt=false', stage_name='landing.environment_metadata')
    names = {entry.get('key') for entry in envs.get('envs', []) if 'production' in entry.get('target', [])}
    for key in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY', 'SUPABASE_STORAGE_BUCKET', 'BAGVISION_ADMIN_PASSWORD'):
        print('[landing.environment] ' + key + ': ' + ('задана для production (значение скрыто)' if key in names else 'отсутствует'), flush=True)
    project['_landing_environment_ready'] = ENVIRONMENT_KEYS.issubset(names)
    return project, latest


def save_deployment(project_id, deployment_id, state, bundle_hash=None):
    # IDs and controlled status only. Never save API responses, environment values or logs.
    path = STATE.parent / 'deployment.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    if bundle_hash is None and previous.get('deployment_id') == deployment_id:
        bundle_hash = previous.get('bundle_sha256')
    result = {'project_id': project_id, 'deployment_id': deployment_id, 'state': state}
    if previous.get('deployment_id') == deployment_id:
        for key in ('deployment_url', 'target'):
            if key in previous:
                result[key] = previous[key]
    if bundle_hash:
        result['bundle_sha256'] = bundle_hash
    path.write_text(json.dumps(result, indent=2) + '\n')


def bundle_digest(files):
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(str(path.relative_to(SOURCE)).encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def same_bundle(latest, bundle_hash):
    remote_hash = (latest.get('meta') or {}).get('bagvisionLandingBundle')
    if remote_hash == bundle_hash:
        return True
    path = STATE.parent / 'deployment.json'
    saved = json.loads(path.read_text()) if path.exists() else {}
    return (saved.get('deployment_id') == (latest.get('uid') or latest.get('id'))
            and saved.get('bundle_sha256') == bundle_hash)


def check_supabase(values):
    with diag.stage('supabase.configuration'):
        sys.path.insert(0, str(SOURCE))
        from supabase_store import Supabase
        parsed = urllib.parse.urlsplit(values['SUPABASE_URL'].rstrip('/'))
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or not values['SUPABASE_SECRET_KEY']):
            raise diag.Failure('Проверьте формат SUPABASE_URL (корневой HTTPS-адрес) и наличие серверного ключа. Значения скрыты.')

        class DiagnosticSupabase(Supabase):
            def request(self, method, path, value=None, raw=None):
                allowed = {('POST', '/rest/v1/rpc/bagvision_status_v1'),
                           ('POST', '/rest/v1/rpc/bagvision_load_v1'),
                           ('GET', '/storage/v1/bucket/bag-photos')}
                if (method, path) not in allowed or raw is not None:
                    raise diag.Failure('Диагностика Supabase допускает только чтение состояния и метаданных.')
                headers = {'apikey': self.key, 'Content-Type': 'application/json'}
                if self.key.startswith('eyJ'):
                    headers['Authorization'] = 'Bearer ' + self.key
                body = json.dumps(value).encode() if value is not None else None
                return diag.request_json(urllib.request.Request(self.url + path, body, headers, method=method), timeout=30)

        remote = DiagnosticSupabase(values['SUPABASE_URL'], values['SUPABASE_SECRET_KEY'], 'bag-photos')
    with diag.stage('supabase.authorization_and_migration'):
        status = remote.rpc('bagvision_status_v1')
        if not isinstance(status, dict) or status.get('migration') != 'bagvision-shared-v1':
            raise diag.Failure('Не подтверждена структура bagvision-shared-v1. Миграции автоматически не выполнялись.')
    with diag.stage('supabase.private_bucket'):
        bucket = remote.request('GET', '/storage/v1/bucket/bag-photos')
        if not isinstance(bucket, dict) or bucket.get('public') is not False:
            raise diag.Failure('Не подтверждено закрытое хранилище bag-photos. Настройки не изменялись.')
    with diag.stage('supabase.lead_structure'):
        loaded = remote.rpc('bagvision_load_v1')
        payload = loaded.get('payload') or {}
        tables = payload.get('tables') or {}
        required = {'meta', 'sessions', 'flights', 'zones', 'bags', 'photos', 'observations', 'alerts', 'actions'}
        if (loaded.get('schema_version') != 1 or payload.get('format') != 'bagvision-store-v1'
                or not required.issubset(tables) or any(not isinstance(tables[name], list) for name in required)):
            raise diag.Failure('Не подтверждён существующий агрегат с meta/sessions для заявок и авторизации. Инициализация не выполнялась.')
        print('[supabase.lead_structure] Заявки используют существующую meta; отдельная таблица заявок не требуется. Проверка только чтением.', flush=True)


def probe_public():
    ok = True
    # Read-only runtime probe; unlike verify(), never creates a lead or session.
    for path, name in (('/api/health', 'https.health'), ('/', 'https.landing'), ('/concept', 'https.concept')):
        try:
            with diag.stage(name):
                with urllib.request.urlopen('https://' + NAME + '.vercel.app' + path, timeout=30) as response:
                    response.read(1024)
                    print(f'[{name}] HTTP {response.status}', flush=True)
        except diag.Failure:
            ok = False
    return ok


def credentials():
    with diag.stage('credentials.vercel'):
        token = hidden('VERCEL_TOKEN')
    with diag.stage('local.team_record'):
        team = json.loads((ROOT / 'data/vercel-probe-state.json').read_text())['team_id']
    return API(token, team)


def diagnose():
    # No project/env/deployment mutation and no lead/session writes.
    failures = False
    api = None
    try:
        api = credentials()
        inspect_vercel(api)
    except diag.Failure:
        failures = True
    try:
        with diag.stage('credentials.supabase'):
            values = {key: hidden(key) for key in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY')}
        check_supabase(values)
    except diag.Failure:
        failures = True
    if not probe_public():
        failures = True
    with diag.stage('diagnosis.summary'):
        if failures:
            raise diag.Failure('Часть проверок не завершилась; причины и HTTP-статусы указаны выше по этапам. Изменения облачных ресурсов и данных не выполнялись.')


def verify(url, password=None):
    import http.cookiejar
    import uuid
    jar = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def request(path, payload=None, label='https.verify'):
        with diag.stage(label):
            body = json.dumps(payload).encode() if payload is not None else None
            headers = {'Content-Type': 'application/json', 'Origin': url}
            with client.open(urllib.request.Request(url + path, body, headers), timeout=60) as response:
                print(f'[{label}] HTTP {response.status}', flush=True)
                return json.load(response)

    health = request('/api/health', label='https.verify.health')
    with diag.stage('https.verify.health_result'):
        assert health['ok'] is True
    for path, marker, label in [('/', 'Сотрудник находит сумку', 'https.verify.landing'), ('/concept', 'демонстрационные данные', 'https.verify.concept')]:
        with diag.stage(label):
            with client.open(url + path, timeout=60) as response:
                text = response.read().decode()
                assert marker in text and PROTOTYPE in text
    for path in ('/public/site.css', '/public/site.js', '/public/example-query.jpg', '/public/example-reference.jpg', '/public/backpack.jpg'):
        with diag.stage('https.verify.asset.' + path.rsplit('/', 1)[-1]):
            with client.open(url + path, timeout=60) as response:
                assert len(response.read()) > 100
    for path in ('/api/admin/pilot-requests', '/backend/store.py'):
        with diag.stage('https.verify.private_access'):
            try:
                client.open(url + path, timeout=60)
            except urllib.error.HTTPError as exc:
                if exc.code not in (401, 403, 404):
                    raise
            else:
                raise diag.Failure('Закрытый ресурс неожиданно доступен без авторизации.')
    with diag.stage('local.verification_event'):
        event_file = STATE.parent / 'verification.json'
        event = json.loads(event_file.read_text()) if event_file.exists() else {}
        if event.get('deployment_url') != url:
            event = {'deployment_url': url, 'event_id': str(uuid.uuid4())}
            event_file.write_text(json.dumps(event, indent=2) + '\n')
    payload = {'event_id': event['event_id'], 'name': 'Проверка публикации',
               'contact': 'deployment-check@example.invalid', 'organization': 'BagVision · техническая проверка',
               'comment': 'Автоматическая проверка сохранения формы. Не связываться.'}
    saved = request('/api/pilot-requests', payload, label='https.verify.lead_save')
    repeated = request('/api/pilot-requests', payload, label='https.verify.lead_repeat')
    with diag.stage('https.verify.lead_idempotency'):
        assert saved['saved'] and repeated == saved
    if password is None:
        print('Публичные страницы, файлы, закрытый доступ и повторное сохранение одной заявки проверены. Административный вход не выполнялся.', flush=True)
        return
    request('/api/session', {}, label='https.verify.admin_session')
    logged_in = request('/api/admin/login', {'password': password}, label='https.verify.admin_login')
    with diag.stage('https.verify.admin_login_result'):
        assert logged_in['admin']
    records = request('/api/admin/pilot-requests', label='https.verify.lead_readback')['requests']
    with diag.stage('https.verify.lead_persistence'):
        assert sum(item['id'] == saved['request_id'] for item in records) == 1
    request('/api/admin/logout', {}, label='https.verify.admin_logout')
    print('HTTPS pages, assets, protected access and one durable, idempotent verification lead checked.')


def publish(files, redeploy=False):
    api = credentials()
    project, latest = inspect_vercel(api)
    with diag.stage('landing.publication_mode'):
        if redeploy and project is None:
            raise diag.Failure('--redeploy требует уже существующий подтверждённый проект bagvision-landing. Новый проект не создаётся.')
        if project and project.get('name') != NAME:
            raise diag.Failure('Изменение технического или другого проекта запрещено.')
    values = {}
    new_project = project is None
    if new_project:
        with diag.stage('credentials.supabase'):
            values = {key: hidden(key) for key in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY')}
        values['SUPABASE_STORAGE_BUCKET'] = 'bag-photos'
        check_supabase(values)
    else:
        with diag.stage('landing.existing_environment'):
            if not project.get('_landing_environment_ready'):
                raise diag.Failure('В существующем проекте не хватает production-переменных. См. landing.environment; значения и настройки не изменялись.')
            print('[landing.existing_environment] Используются существующие серверные переменные лендинга; ключи Supabase не запрашиваются и не перезаписываются.', flush=True)
    with diag.stage('credentials.admin'):
        password = hidden('BAGVISION_ADMIN_PASSWORD')
        if len(password) < 12:
            raise diag.Failure('Пароль администратора должен содержать не менее 12 символов.')
    if new_project:
        values['BAGVISION_ADMIN_PASSWORD'] = password
        project = api.call('POST', '/v10/projects', {'name': NAME, 'framework': 'fastapi'}, stage_name='landing.project_create')
        with diag.stage('landing.ownership_save'):
            STATE.write_text(json.dumps({'team_id': api.team, 'project_id': project['id']}, indent=2) + '\n')
        for key, value in values.items():
            api.call('POST', f'/v10/projects/{project["id"]}/env?upsert=true',
                     {'key': key, 'value': value, 'type': 'encrypted', 'target': ['production']},
                     stage_name='landing.environment_set.' + key)
    with diag.stage('local.bundle_digest'):
        bundle_hash = bundle_digest(files)
        unchanged = latest is not None and same_bundle(latest, bundle_hash)
    if latest and (not redeploy or unchanged):
        print('[landing.resume] Проверяется существующий deployment. Нового развёртывания нет; для изменённых исходников используйте --publish --redeploy.', flush=True)
        deployment_id = latest.get('uid') or latest.get('id')
        if unchanged:
            save_deployment(project['id'], deployment_id, 'INITIALIZING', bundle_hash)
    else:
        hobby(api)
        deployment = api.call('POST', '/v13/deployments', {
            'name': NAME, 'project': project['id'], 'target': 'production',
            'projectSettings': {'framework': 'fastapi'},
            'meta': {'bagvisionLandingBundle': bundle_hash},
            'files': [{'file': str(path.relative_to(SOURCE)), 'data': base64.b64encode(path.read_bytes()).decode(), 'encoding': 'base64'} for path in files],
        }, stage_name='landing.deployment_create')
        deployment_id = deployment['id']
        with diag.stage('landing.deployment_save'):
            save_deployment(project['id'], deployment_id, 'INITIALIZING', bundle_hash)
    for _ in range(120):
        state = api.call('GET', '/v13/deployments/' + deployment_id, stage_name='landing.deployment_status')
        status = state.get('readyState') or state.get('status')
        with diag.stage('landing.deployment_result'):
            safe_status = status if status in ('READY', 'ERROR', 'CANCELED', 'BUILDING', 'QUEUED', 'INITIALIZING') else 'UNKNOWN'
            save_deployment(project['id'], deployment_id, safe_status)
            if status in ('ERROR', 'CANCELED'):
                raise diag.Failure('Сборка deployment завершилась ошибкой или отменена. Проверьте Build Logs проекта bagvision-landing; повторное создание не выполнялось.')
        if status == 'READY':
            break
        time.sleep(5)
    else:
        raise diag.Failure('Deployment ещё не завершён. Повторный запуск продолжит проверку существующего deployment.')
    with diag.stage('landing.deployment_address'):
        host = state.get('url', '')
        if not isinstance(host, str) or not host.endswith('.vercel.app') or any(c in host for c in '/:@?#'):
            raise diag.Failure('Не подтверждён HTTPS-адрес deployment. Адрес из ответа не выводится.')
        url = 'https://' + host
        record_file = STATE.parent / 'deployment.json'
        record = json.loads(record_file.read_text())
        record.update(deployment_url=url, target=state.get('target'))
        record_file.write_text(json.dumps(record, indent=2) + '\n')
    domains = api.call('GET', '/v9/projects/' + project['id'] + '/domains', stage_name='landing.domains')['domains']
    with diag.stage('landing.canonical_address'):
        domain = next((item['name'] for item in domains if item['name'] == NAME + '.vercel.app'), None)
        if not domain:
            raise diag.Failure('Основной домен лендинга не назначен. Новая сборка для исправления назначения не требуется.')
        canonical = 'https://' + domain
        if canonical != PUBLIC_ORIGIN:
            raise diag.Failure('Не подтверждён публичный домен отдельного лендинга.')
    alias = api.call('GET', '/v4/aliases/' + domain, stage_name='landing.production_alias')
    with diag.stage('landing.production_assignment'):
        assigned = (alias.get('deployment') or {}).get('id') or alias.get('deploymentId')
        if assigned != deployment_id:
            raise diag.Failure('Публичный домен ещё не указывает на проверяемый deployment. Назначьте существующую сборку production; повторная сборка не требуется.')
        if state.get('target') != 'production':
            raise diag.Failure('Не подтверждено production-назначение проверяемой сборки. Новая сборка автоматически не создаётся.')
    # Generated deployment URLs may require Vercel login even for production.
    # Public verification must never use that protected URL or bypass headers.
    verify(canonical, password)
    print('Published landing: ' + canonical)
    print('Concept: ' + canonical + '/concept')
    print('Admin inbox: ' + canonical + '/pilot-requests')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--publish', action='store_true', help='Create a separate landing or resume checks of its existing deployment.')
    parser.add_argument('--redeploy', action='store_true', help='With --publish: deploy changed sources to the existing landing project. Identical bundles resume their existing deployment.')
    mode.add_argument('--verify-public', action='store_true', help='Verify production-domain pages/assets and save one idempotent test lead; no Vercel credentials or deployment changes.')
    mode.add_argument('--diagnose', action='store_true', help='Read-only checks: Vercel/team/project/deployments, Supabase and public HTTPS. No cloud/data writes.')
    args = parser.parse_args()
    if args.redeploy and not args.publish:
        parser.error('--redeploy requires --publish')
    diag.JOURNAL = ROOT / 'data/landing-publication/status.json'
    try:
        with diag.stage('local.prepare'):
            files = prepare()
        if args.verify_public:
            verify(PUBLIC_ORIGIN)
        elif args.diagnose:
            diagnose()
        elif args.publish:
            publish(files, redeploy=args.redeploy)
    except KeyboardInterrupt:
        print('Проверка прервана пользователем. Перед повтором используйте --diagnose.', flush=True)
        return 130
    except Exception as exc:
        diag.report(exc)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
