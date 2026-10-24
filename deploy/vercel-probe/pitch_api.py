"""Existing BagVision HTTP contract on FastAPI, with shared Postgres/Storage."""
import json
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse, Response, HTMLResponse
from starlette.concurrency import run_in_threadpool

from backend.engines import neural_retrieve
from backend.service import API_CONTRACT
from backend.store import DomainError
from gallery import SIGNATURE
import inference
from supabase_store import SharedStore, Supabase

FRONTEND = Path(__file__).resolve().parent / 'frontend'


class NeuralOnlyEngine:
    neural = True
    signature = SIGNATURE
    default_threshold = .8
    default_margin = .06

    def actual(self):
        with inference._lock:
            if inference._engine is None:
                from backend.engines import NeuralEngine
                inference._engine = NeuralEngine(model='small', detector='mobile', device='cpu',
                    model_dir=inference.ROOT / 'models', allow_auto=False, allow_download=False)
            return inference._engine

    def decode(self, image):
        # Bound decoder memory across concurrent Fluid requests as in the probe.
        with inference._lock:
            return self.actual().decode(image)

    def extract_region(self, raw, region):
        with inference._lock:
            return self.actual().extract_region(raw, region)

    def compatible(self, features):
        return features.get('signature') == self.signature

    def validate_reference(self, features):
        from backend.engines import NeuralEngine
        NeuralEngine.validate_reference(self, features)

    def retrieve(self, query, references, threshold, margin):
        return neural_retrieve(query, references, threshold, margin, self.signature, allow_auto=False)

    def status(self):
        return {'name': 'DINOv2 small · нейросетевое сопоставление', 'neural': True,
                'signature': self.signature, 'device': 'cpu', 'detector': 'mobile',
                'automatic_matching': False, 'resolution': 336,
                'detail': 'Сходство не является вероятностью. Личность подтверждает сотрудник.'}


class Gateway:
    def execute(self,operation,token=None,payload=None):
        return SharedStore(NeuralOnlyEngine(),Supabase()).execute(operation,token,payload)


async def json_body(request):
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        raise DomainError('Нужен запрос application/json.', 415)
    raw = await request.body()
    if not raw or len(raw) > 4 * 1024 * 1024:
        raise DomainError('Запрос слишком большой. Уменьшите фотографии и повторите отправку.', 413)
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise DomainError('Некорректный JSON.') from None
    if not isinstance(payload, dict):
        raise DomainError('Ожидается объект JSON.')
    return payload


def install(app):
    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({'error': exc.message}, status_code=exc.status, headers={'Cache-Control': 'no-store','X-BagVision-API':API_CONTRACT})

    @app.exception_handler(Exception)
    async def unavailable(request, exc):
        return JSONResponse({'error': 'Сервис временно недоступен. Данные не заменены локальной базой; базовый поиск не включался. Повторите запрос с прежним event_id.'},
                            status_code=503, headers={'Cache-Control': 'no-store'})

    @app.get('/api/health')
    async def health():
        result = await run_in_threadpool(lambda: Supabase().check_setup())
        return JSONResponse({**result, 'mode': 'demo', 'engine': NeuralOnlyEngine().status()}, headers={'Cache-Control': 'no-store'})

    @app.api_route('/api/state',methods=['GET'])
    @app.api_route('/api/photos/{rest:path}',methods=['GET'])
    @app.api_route('/api/user/{rest:path}',methods=['GET','POST'])
    @app.api_route('/api/admin/{rest:path}',methods=['GET','POST'])
    @app.api_route('/api/session',methods=['POST'])
    @app.api_route('/api/pilot-requests',methods=['POST'])
    @app.api_route('/api/bags',methods=['POST'])
    @app.api_route('/api/observations',methods=['POST'])
    @app.api_route('/api/actions',methods=['POST'])
    @app.api_route('/api/demo/{rest:path}',methods=['POST'])
    async def product(request:Request):
        from backend.service import handle
        import os
        payload=await json_body(request) if request.method=='POST' else None
        secure=request.url.scheme=='https' or os.environ.get('VERCEL')=='1'
        try:
            data,extra=await run_in_threadpool(handle,Gateway(),request.method,str(request.url.path)+('?' + request.url.query if request.url.query else ''),dict(request.headers),payload,secure)
        except DomainError:raise
        except Exception:
            return JSONResponse({'error':'Не удалось выполнить операцию. Базовый алгоритм не включался; повторите запрос с прежним идентификатором события.'},status_code=503,headers={'Cache-Control':'no-store'})
        headers={'Cache-Control':'private, no-store',**extra,'X-Content-Type-Options':'nosniff'}
        if isinstance(data,bytes):return Response(data,media_type='image/jpeg',headers=headers)
        return JSONResponse(data,headers=headers)


def home(page='index.html'):
    return HTMLResponse((FRONTEND / page).read_text(), headers={
        'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
        'Permissions-Policy': 'camera=(self), microphone=()',
        'Content-Security-Policy': "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
