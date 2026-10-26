"""Landing-only deployment. Existing lead rules/storage, no recognition endpoints."""
import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from backend.engines import MODEL_REVISIONS
from backend.service import handle
from backend.store import DomainError
from supabase_store import SharedStore, Supabase

ROOT = Path(__file__).resolve().parent
PROTOTYPE = 'https://bagvision-neural-preview.vercel.app/'
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class MetadataEngine:
    """Store bootstrap metadata only; no model loaded and no search exposed."""
    neural = True
    signature = f'dinov2-small:{MODEL_REVISIONS["small"][1]}:mobile:letterbox-cls-patch-v2:336'
    default_threshold = .8
    default_margin = .06

    def status(self):
        return {'automatic_matching': False}


class Gateway:
    def execute(self, operation, token=None, payload=None):
        allowed = {'product_pilot_create', 'product_admin_pilots', 'product_guest',
                   'product_admin_login', 'product_admin_logout'}
        if operation not in allowed:
            raise DomainError('Метод не найден.', 404)
        return SharedStore(MetadataEngine(), Supabase()).execute(operation, token, payload)


@app.middleware('http')
async def security(request, call_next):
    response = await call_next(request)
    response.headers.update({
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
        'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    })
    return response


@app.exception_handler(DomainError)
async def domain_error(request, exc):
    return JSONResponse({'error': exc.message}, status_code=exc.status)


@app.get('/api/health')
async def health():
    try:
        result = await run_in_threadpool(lambda: Supabase().check_setup())
        return {'ok': result['ok'], 'service': 'bagvision-landing'}
    except Exception:
        return JSONResponse({'error': 'Хранилище заявок недоступно.'}, status_code=503)


@app.api_route('/api/{rest:path}', methods=['GET', 'POST'])
async def api(request: Request, rest: str):
    method, path = request.method, request.url.path
    allowed = {('POST', '/api/pilot-requests'), ('GET', '/api/admin/pilot-requests'),
               ('POST', '/api/session'), ('POST', '/api/admin/login'), ('POST', '/api/admin/logout')}
    if (method, path) not in allowed:
        raise DomainError('Метод не найден.', 404)
    payload = None
    if method == 'POST':
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            raise DomainError('Нужен запрос application/json.', 415)
        raw = await request.body()
        if not raw or len(raw) > 16384:
            raise DomainError('Запрос слишком большой или пустой.', 413)
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            raise DomainError('Некорректный JSON.') from None
        if not isinstance(payload, dict):
            raise DomainError('Ожидается объект JSON.')
    try:
        result, headers = await run_in_threadpool(
            handle, Gateway(), method, path, dict(request.headers), payload,
            request.url.scheme == 'https' or os.environ.get('VERCEL') == '1')
        return JSONResponse(result, headers=headers)
    except DomainError:
        raise
    except Exception:
        return JSONResponse({'error': 'Не удалось сохранить или загрузить заявку. Повторите отправку.'}, status_code=503)


@app.get('/prototype')
@app.get('/prototype/')
async def prototype():
    return RedirectResponse(PROTOTYPE, status_code=307)


PAGES = {'': 'landing.html', 'about': 'landing.html', 'concept': 'concept.html',
         'pilot-requests': 'pilot-requests.html', 'favicon.svg': 'favicon.svg'}
ASSETS = {'site.css', 'site.js', 'economics.js', 'concept.js', 'pilot-requests.js',
          'admin-login.js', 'backpack.jpg', 'example-query.jpg', 'example-reference.jpg'}


@app.get('/{path:path}')
async def page(path: str):
    if path.rstrip('/') in PAGES:
        return FileResponse(ROOT / 'frontend' / PAGES[path.rstrip('/')])
    if path.startswith('public/') and path[7:] in ASSETS:
        return FileResponse(ROOT / 'frontend' / 'assets' / path[7:])
    return JSONResponse({'error': 'Страница не найдена.'}, status_code=404)
