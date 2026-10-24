"""Publish only an isolated new project, only to a verified Hobby team, via REST."""
import base64
import getpass
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'deploy/vercel-probe'
NAME = 'bagvision-neural-preview'
PRODUCTION_URL = 'https://bagvision-neural-preview.vercel.app'
STATE = ROOT / 'data/vercel-probe-state.json'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SOURCE))


class ApiError(RuntimeError):
    def __init__(self, status, stage='api', code=None, message=None, secret=None):
        self.status = status
        self.stage = stage
        self.error_code = safe_error_field(code, secret)
        self.error_message = safe_error_field(message, secret)
        # Only these four diagnostic fields are ever printed; never the response.
        super().__init__(json.dumps({'stage': stage, 'http_status': status,
                                     'error': {'code': self.error_code, 'message': self.error_message}},
                                    ensure_ascii=False))


def safe_error_field(value, secret=None):
    if not isinstance(value, str):
        return None
    if secret:
        for variant in (secret, urllib.parse.quote(secret, safe=''), urllib.parse.quote_plus(secret)):
            value = value.replace(variant, '[REDACTED]')
    value = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [REDACTED]', value)
    value = re.sub(r'''(?ix)\b(authorization|access_token|token|password|secret|api_key)
                      \s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)''', r'\1=[REDACTED]', value)
    return ''.join(c if c.isprintable() else ' ' for c in value)[:1500]


def credential():
    token = os.environ.get('VERCEL_TOKEN')
    for path in (Path.home() / '.local/share/com.vercel.cli/auth.json',
                 Path.home() / '.config/vercel/auth.json'):
        if token:
            break
        if path.is_file():
            token = json.loads(path.read_text()).get('token')
    if not token:
        if not sys.stdin.isatty():
            raise RuntimeError('No Vercel authorization. Run this command in an interactive Ubuntu terminal.')
        print('Create a token scoped to your Hobby team at https://vercel.com/account/settings/tokens')
        token = getpass.getpass('Vercel token (hidden, not saved): ').strip()
    if not token:
        raise RuntimeError('Vercel authorization is required.')
    return token


class API:
    def __init__(self, token):
        self.token = token
        self.team_id = None

    def call(self, method, path, payload=None, *, stage=None):
        stage = stage or method + ' ' + path.split('?', 1)[0]
        print(f'[{stage}] {method} {path.split("?", 1)[0]}', flush=True)
        url = 'https://api.vercel.com' + path
        if self.team_id:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode({'teamId': self.team_id})
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(url, data=data, method=method,
                                         headers={'Authorization': 'Bearer ' + self.token,
                                                  'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            # Bounded read and an allowlist: discard all fields except error.code/message.
            try:
                body = json.loads(exc.read(64 * 1024))
                error = body.get('error', {}) if isinstance(body, dict) else {}
                if not isinstance(error, dict):
                    error = {}
            except (ValueError, OSError):
                error = {}
            raise ApiError(exc.code, stage, error.get('code'), error.get('message'), self.token) from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f'stage={stage}; transport={type(exc).__name__}; no HTTP response') from None


def require_hobby(team):
    billing = team.get('billing') or {}
    if (billing.get('plan') != 'hobby' or billing.get('trial') or billing.get('trialEnd')
            or billing.get('status') in ('trial', 'trialing')):
        raise RuntimeError('Refusing any unknown, Pro, Enterprise or trial plan. Hobby only.')


def select_team(api):
    teams = api.call('GET', '/v2/teams?limit=100', stage='hobby.list_teams')['teams']
    hobby = [t for t in teams if (t.get('billing') or {}).get('plan') == 'hobby']
    if not hobby:
        raise RuntimeError('No verified Hobby team is visible to this token. No project created.')
    if len(hobby) == 1:
        selected = hobby[0]
    else:
        for i, team in enumerate(hobby, 1):
            print(f'{i}. {team.get("slug", team["id"])} (Hobby)')
        selected = hobby[int(input('Hobby team number: ')) - 1]
    detail = api.call('GET', '/v2/teams/' + selected['id'], stage='hobby.verify_team')
    detail = detail.get('team', detail)
    require_hobby(detail)
    api.team_id = selected['id']
    return detail


def prepare_sources(destination):
    # No source .vercel directory, old project config, database or personal photos.
    destination.mkdir(parents=True, exist_ok=False)
    for name in ('vercel.json', 'requirements.txt', '.python-version', 'app.py', 'inference.py', 'gallery.py', 'download_weights.py', 'pitch_api.py', 'supabase_store.py', 'media_access.py'):
        shutil.copy2(SOURCE / name, destination / name)
    (destination / 'backend').mkdir()
    for name in ('__init__.py', 'engines.py', 'vision.py', 'store.py', 'product.py', 'service.py', 'public_site.py'):
        shutil.copy2(ROOT / 'backend' / name, destination / 'backend' / name)
    (destination / 'web').mkdir()
    for name in ('index.html', 'style.css', 'demo.js'):
        shutil.copy2(SOURCE / 'web' / name, destination / 'web' / name)
    (destination / 'frontend').mkdir()
    for name in ('index.html', 'camera.js', 'region.js', 'app.js', 'style.css', 'favicon.svg'):
        shutil.copy2(ROOT / 'frontend' / name, destination / 'frontend' / name)
    from backend.public_site import PUBLIC_FILES
    for name in sorted(set(PUBLIC_FILES.values())):
        target=destination / 'frontend' / name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT / 'frontend' / name,target)
    return [{'file': str(path.relative_to(destination)),
             'data': base64.b64encode(path.read_bytes()).decode(), 'encoding': 'base64'}
            for path in sorted(destination.rglob('*')) if path.is_file()]


def ensure_project(api):
    previous = json.loads(STATE.read_text()) if STATE.exists() else {}
    try:
        project = api.call('GET', '/v9/projects/' + NAME, stage='project.lookup')
    except ApiError as exc:
        if exc.status != 404:
            raise
        raise RuntimeError('The existing bagvision-neural-preview project was not found. No new project will be created.') from None
    if (project.get('name') != NAME or previous.get('project_id') != project.get('id')
            or previous.get('team_id') != api.team_id):
        raise RuntimeError('An existing project is not owned by this probe state. Refusing to alter it.')
    domains = api.call('GET', '/v9/projects/' + project['id'] + '/domains', stage='project.verify_domain')['domains']
    if not any(domain['name'] == urllib.parse.urlsplit(PRODUCTION_URL).hostname for domain in domains):
        raise RuntimeError('The verified project does not own bagvision-neural-preview.vercel.app. Refusing deployment.')
    # No project creation, protection changes, plan changes or domain mutations.
    return project


def require_production_admin_password(api, project_id):
    # Read environment metadata only. Never request decrypted values or print
    # the response; we only need to know whether this server secret is scoped
    # to Production before shipping an application with admin authentication.
    result = api.call('GET', '/v10/projects/' + project_id + '/env?decrypt=false',
                      stage='project.production_env_check')
    entries = result.get('envs', []) if isinstance(result, dict) else []
    configured = any(
        entry.get('key') == 'BAGVISION_ADMIN_PASSWORD'
        and 'production' in (entry.get('target') or [])
        and entry.get('type') in ('encrypted', 'sensitive', 'secret')
        and not entry.get('gitBranch')
        and not entry.get('customEnvironmentIds')
        for entry in entries if isinstance(entry, dict)
    )
    if not configured:
        raise RuntimeError('BAGVISION_ADMIN_PASSWORD is not configured for Production. Add it as a sensitive server variable (at least 12 characters) in this project, then rerun. Nothing deployed.')
    print('[project.production_env_check] BAGVISION_ADMIN_PASSWORD is configured for Production (value hidden).', flush=True)


def prompt_admin_password():
    if not sys.stdin.isatty():
        raise RuntimeError('Post-deploy administrator verification needs hidden interactive input. Run from an Ubuntu terminal.')
    password=getpass.getpass('Production administrator password for hidden post-deploy verification: ')
    if len(password)<12:
        raise RuntimeError('Administrator password must be at least 12 characters. Nothing deployed.')
    return password


def jpeg_payload(alternate=False):
    # Generate an artificial suitcase; no local photographs are uploaded.
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (640, 700), '#e8ecec')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((150, 150, 490, 600), radius=40, fill='#387994')
    draw.rounded_rectangle((250, 70, 390, 180), radius=20, outline='#333e48', width=15)
    if alternate:
        image = image.rotate(4, resample=Image.Resampling.BICUBIC, fillcolor='#e8ecec')
    out = io.BytesIO()
    image.save(out, 'JPEG')
    return out.getvalue()


def verify(url, admin_password=None):
    if url.rstrip('/') != PRODUCTION_URL:
        raise RuntimeError('Refusing verification outside the new Vercel deployment.')
    if not isinstance(admin_password,str) or len(admin_password)<12:
        raise RuntimeError('Administrator password is required for post-deploy verification.')
    with urllib.request.urlopen(url + '/', timeout=310) as response:
        html = response.read()
        assert response.status == 200 and b'pilot-form' in html and b'/prototype' in html
    with urllib.request.urlopen(url + '/prototype', timeout=90) as response:
        html = response.read()
        assert response.status == 200 and b'/app.js' in html and b'photo-modal' in html
    with urllib.request.urlopen(url + '/concept', timeout=90) as response:
        assert response.status == 200 and b'concept-stage' in response.read()
    for asset in ('app.js', 'camera.js', 'region.js', 'style.css', 'favicon.svg'):
        with urllib.request.urlopen(url + '/' + asset, timeout=90) as response:
            assert response.status == 200 and len(response.read()) > 100
    with urllib.request.urlopen(url + '/api/health', timeout=90) as response:
        health = json.load(response)
    assert health['ok'] and health['storage'] == 'supabase'
    assert health['migration'] == 'bagvision-shared-v1'
    import http.cookiejar
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    request = urllib.request.Request(url + '/api/session', data=b'{}',
                                     headers={'Content-Type': 'application/json'})
    with opener.open(request, timeout=90) as response:
        login = json.load(response)
    request = urllib.request.Request(url + '/api/state')
    with opener.open(request, timeout=90) as response:
        shared = json.load(response)
    assert shared['mode']=='user' and shared['zones'] and 'bags' in shared
    admin_opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with admin_opener.open(urllib.request.Request(url+'/api/session',data=b'{}',
            headers={'Content-Type':'application/json'}),timeout=90):
        pass
    login_request=urllib.request.Request(url+'/api/admin/login',data=json.dumps({'password':admin_password}).encode(),
        headers={'Content-Type':'application/json'})
    try:
        with admin_opener.open(login_request,timeout=90) as response:
            admin_login=json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'Post-deploy administrator login failed (HTTP {exc.code}); check the Production secret value.') from None
    assert admin_login.get('admin') is True
    admin_state_request=urllib.request.Request(url+'/api/state',headers={'X-BagVision-Mode':'admin'})
    with admin_opener.open(admin_state_request,timeout=90) as response:
        admin_state=json.load(response)
    assert admin_state.get('mode')=='admin' and 'bags' in admin_state and 'tickets' in admin_state
    print(f'Administrator login: ok; shared catalogue objects={len(admin_state["bags"])}.',flush=True)
    reports, features = [{'shared_storage': 'ok', 'migration': health['migration']}], []
    for index in range(2):
        request = urllib.request.Request(url + '/api/features', data=jpeg_payload(index == 1),
                                         headers={'Content-Type': 'image/jpeg'})
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=310) as response:
            result = json.load(response)
        assert result['ok'] and result['feature_dimensions'] == 768
        assert result['engine']['neural'] and result['engine']['device'] == 'cpu'
        assert result['engine']['detector'] == 'mobile' and not result['engine']['automatic_matching']
        assert result['engine']['signature'].startswith('dinov2-small:')
        features.append(result.pop('features'))
        assert len(features[-1]['embedding']) == 768
        result['network_wall_seconds'] = round(time.monotonic() - started, 4)
        reports.append(result)
        print(f'JPEG request {index+1}: {result["feature_dimensions"]} features, '
              f'{result["network_wall_seconds"]} s, cold={result["cold_start"]}', flush=True)
    request = urllib.request.Request(url + '/api/search', data=json.dumps({'query': features[1], 'references':
        [{'id': 'synthetic-reference', 'name': 'Синтетический чемодан', 'features': features[0]}]}).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=90) as response:
        ranking = json.load(response)
    assert ranking['ok'] and ranking['automatic_matching'] is False
    assert ranking['candidates'][0]['id'] == 'synthetic-reference'
    assert 0 <= ranking['candidates'][0]['score'] <= 1
    reports.append({'search': ranking, 'page_and_assets': 'ok', 'pitch_photo_dialog': 'present', 'browser_decisions': 'require browser verification'})
    return reports


def ensure_workspace_ready(loaded):
    # Legacy rows are retained for administrators; NEVER require deletion to deploy.
    if not isinstance(loaded,dict) or loaded.get('schema_version')!=1:
        raise RuntimeError('Invalid Supabase state format. Nothing deployed.')


def migration_preflight():
    """Read-only gate before deployment; credentials never stored or printed."""
    from supabase_store import Supabase
    values = {}
    for name in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY'):
        value = os.environ.get(name, '')
        if not value:
            if not sys.stdin.isatty():
                raise RuntimeError('Migration preflight needs Supabase credentials in an interactive terminal. Nothing deployed.')
            value = getpass.getpass(name + ' (hidden, same as Vercel Production; not saved): ').strip()
        values[name] = value
    try:
        remote = Supabase(values['SUPABASE_URL'], values['SUPABASE_SECRET_KEY'],
                 os.environ.get('SUPABASE_STORAGE_BUCKET', 'bag-photos'))
        remote.check_setup()
    except Exception:
        raise RuntimeError('Supabase preflight failed. Apply migrations/001_shared_state.sql in the NEW project, check its private bag-photos bucket and credentials. Nothing deployed.') from None
    ensure_workspace_ready(remote.rpc('bagvision_load_v1'))
    print('[supabase.preflight] Migration bagvision-shared-v1 and private bucket verified.', flush=True)


def main():
    # Check network before asking for credentials or performing any mutation.
    print('[connectivity.check] GET /v2/user (without credentials)', flush=True)
    try:
        urllib.request.urlopen('https://api.vercel.com/v2/user', timeout=10).close()
    except urllib.error.HTTPError:
        pass  # 401 is expected without authorization; connectivity is working.
    except urllib.error.URLError as exc:
        raise RuntimeError(f'stage=connectivity.check; transport={type(exc).__name__}; no HTTP response') from None
    migration_preflight()
    api = API(credential())
    select_team(api)
    print('Verified Hobby account. Updating only the existing neural preview project.', flush=True)
    import tempfile
    with tempfile.TemporaryDirectory(prefix='bagvision-vercel-probe-') as folder:
        files = prepare_sources(Path(folder) / 'source')
        print(f'Isolated source: {len(files)} files; no local weights, databases or photographs.', flush=True)
        project = ensure_project(api)
        require_production_admin_password(api, project['id'])
        admin_password=prompt_admin_password()
        # Recheck billing immediately before the only deployment operation.
        team = api.call('GET', '/v2/teams/' + api.team_id, stage='hobby.recheck_before_deploy')
        require_hobby(team.get('team', team))
        deployment = api.call('POST', '/v13/deployments', {
            'name': NAME, 'project': project['id'], 'target': 'production', 'files': files,
            'projectSettings': {'framework': 'fastapi'},
        }, stage='deployment.create')
    deployment_id = deployment['id']
    result_file = ROOT / 'data/vercel-probe-result.json'
    record = {'project_id': project['id'], 'deployment_id': deployment_id,
              'status': 'building', 'verified': False}
    result_file.write_text(json.dumps(record, indent=2) + '\n')
    print('Build started for the NEW project only.', flush=True)
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        deployment = api.call('GET', '/v13/deployments/' + deployment_id, stage='deployment.poll')
        status = deployment.get('readyState') or deployment.get('status')
        if status == 'READY':
            break
        if status in ('ERROR', 'CANCELED'):
            record['status'] = status
            record['error_code'] = deployment.get('errorCode')
            result_file.write_text(json.dumps(record, indent=2) + '\n')
            raise RuntimeError(f'Build failed ({record["error_code"]}). Inspect this new project build log; do not upgrade plans.')
        print('Build:', status, flush=True)
        time.sleep(10)
    else:
        raise RuntimeError('Build polling timed out. No successful publication claimed; check the new project dashboard.')
    domains = api.call('GET', '/v9/projects/' + project['id'] + '/domains', stage='deployment.domains')['domains']
    if not any(d['name'] == urllib.parse.urlsplit(PRODUCTION_URL).hostname for d in domains):
        raise RuntimeError('Expected production domain is missing; refusing a different site.')
    url = PRODUCTION_URL
    record.update(status='READY', url=url)
    result_file.write_text(json.dumps(record, indent=2) + '\n')
    print('Build READY; testing actual neural inference at', url, flush=True)
    record['requests'] = verify(url,admin_password)
    record['verified'] = True
    result_file.write_text(json.dumps(record, indent=2) + '\n')
    print('VERIFIED HTTPS URL:', url)
    print('Result:', result_file)


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        # Do not print API response bodies, environment variables, credentials or tracebacks.
        detail = str(exc) if isinstance(exc, (RuntimeError, AssertionError)) else type(exc).__name__
        print('NOT VERIFIED:', detail, file=sys.stderr)
        raise SystemExit(1) from None
