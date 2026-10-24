"""BagVision shared-state pitch interface and the original neural probe."""
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from starlette.concurrency import run_in_threadpool

import inference
from gallery import InvalidGallery, rank_gallery

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get('/api/probe')
def status():
    return {'probe': 'bagvision-neural-preview', 'method': 'POST',
            'content_type': 'image/jpeg', 'models_loaded': inference._engine is not None}


@app.post('/api/probe')
@app.post('/api/features')
async def probe(request: Request):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'image/jpeg':
        return JSONResponse({'ok': False, 'error': 'expected_image_jpeg'}, status_code=415)
    raw = await request.body()
    if not 0 < len(raw) <= inference.MAX_JPEG_BYTES:
        return JSONResponse({'ok': False, 'error': 'jpeg_size_limit_4_mib'}, status_code=413)
    try:
        result = await run_in_threadpool(inference.process_jpeg, raw, request.url.path == '/api/features')
    except inference.InvalidJPEG:
        return JSONResponse({'ok': False, 'error': 'invalid_jpeg'}, status_code=400)
    except Exception as exc:
        # Explicit failure, no exception text (which could contain private platform details).
        return JSONResponse({'ok': False, 'error': 'neural_inference_failed',
                             'error_type': type(exc).__name__}, status_code=500)
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@app.post('/api/search')
async def search(request: Request):
    raw = await request.body()
    if len(raw) > 512 * 1024:
        return JSONResponse({'ok': False, 'error': 'gallery_too_large'}, status_code=413)
    try:
        payload = json.loads(raw)
        result = await run_in_threadpool(rank_gallery, payload)
    except (ValueError, InvalidGallery) as exc:
        message = str(exc) if isinstance(exc, InvalidGallery) else 'Некорректный JSON запроса.'
        return JSONResponse({'ok': False, 'error': 'invalid_gallery', 'message': message}, status_code=400)
    except Exception:
        return JSONResponse({'ok': False, 'error': 'neural_ranking_failed'}, status_code=500)
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


WEB = Path(__file__).resolve().parent / 'web'


@app.get('/browser-demo', response_class=HTMLResponse)
def browser_demo():
    return HTMLResponse((WEB / 'index.html').read_text(), headers={'Cache-Control': 'no-store',
        'Content-Security-Policy': "default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'})


@app.get('/assets/demo.js')
def javascript():
    return FileResponse(WEB / 'demo.js', media_type='text/javascript', headers={'Cache-Control': 'no-store'})


@app.get('/assets/style.css')
def stylesheet():
    return FileResponse(WEB / 'style.css', media_type='text/css', headers={'Cache-Control': 'no-store'})


# Explicit probe/search routes above retain compatibility; shared-state routes follow.
import pitch_api
pitch_api.install(app)


@app.get('/', response_class=HTMLResponse)
@app.get('/about', response_class=HTMLResponse)
@app.get('/about/', response_class=HTMLResponse)
def home():
    return pitch_api.home('landing.html')


@app.get('/prototype', response_class=HTMLResponse)
@app.get('/prototype/', response_class=HTMLResponse)
@app.get('/index.html', response_class=HTMLResponse)
def prototype():
    return pitch_api.home()


@app.get('/concept', response_class=HTMLResponse)
@app.get('/concept/', response_class=HTMLResponse)
def concept():
    return pitch_api.home('concept.html')


@app.get('/pilot-requests', response_class=HTMLResponse)
def pilot_requests():
    return pitch_api.home('pilot-requests.html')


@app.get('/public/{asset:path}')
def public_asset(asset: str):
    from backend.public_site import PUBLIC_FILES
    from backend.store import DomainError
    name=PUBLIC_FILES.get('/public/'+asset)
    if not name:raise DomainError('Файл не найден.',404)
    return FileResponse(pitch_api.FRONTEND / name, headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


@app.get('/app.js')
def original_javascript():
    return FileResponse(pitch_api.FRONTEND / 'app.js', media_type='text/javascript', headers={'Cache-Control': 'no-store'})


@app.get('/camera.js')
def capture_javascript():
    return FileResponse(pitch_api.FRONTEND / 'camera.js', media_type='text/javascript', headers={'Cache-Control': 'no-store'})


@app.get('/region.js')
def region_javascript():
    return FileResponse(pitch_api.FRONTEND / 'region.js', media_type='text/javascript', headers={'Cache-Control':'no-store'})


@app.get('/style.css')
def original_stylesheet():
    return FileResponse(pitch_api.FRONTEND / 'style.css', media_type='text/css',headers={'Cache-Control':'no-store'})


@app.get('/favicon.svg')
def original_icon():
    return FileResponse(pitch_api.FRONTEND / 'favicon.svg', media_type='image/svg+xml')
