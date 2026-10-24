"""In-process ASGI bridge for Playwright, over stdio. NEVER talks to live Supabase.
Only tests import it; it is excluded from the deployment allowlist.
"""
import argparse
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'deploy/vercel-probe'))


def fixtures(manifest=None):
    if manifest:
        from PIL import Image, ImageOps
        path = Path(manifest).resolve()
        source = json.loads(path.read_text())
        reference = source['references'][0]
        query = next(q for q in source['queries'] if q['bag_id'] == reference['bag_id'])
        def jpeg(item):
            with Image.open(path.parent / item['path']) as image:
                image = ImageOps.exif_transpose(image).convert('RGB')
                image.thumbnail((1000, 1000))
                stream = io.BytesIO()
                image.save(stream, 'JPEG', quality=85)
                return base64.b64encode(stream.getvalue()).decode()
        files={'reference': jpeg(reference), 'query': jpeg(query), 'unknown': jpeg(next(q for q in source['queries'] if q.get('bag_id') is None)), 'real_models': True}
        multiple=ROOT/'data/search-investigation/20261021-multi-bag/far-screen-crop.jpg'
        if multiple.exists():files['multiple']=jpeg({'path':str(multiple)})
        return files
    from tests.browser_gallery_smoke import image
    return {'reference': base64.b64encode(image('#347594')).decode(),
            'query': base64.b64encode(image('#347594', 4)).decode(), 'real_models': False}


async def serve(manifest):
    import httpx
    import app
    import pitch_api
    import inference
    from tests.test_shared_store import Remote
    from tests.test_neural_engine import TestEngine
    class FixtureEngine(TestEngine):
        def extract_region(self, raw, region):
            from backend.engines import region_bounds
            from PIL import Image
            image=Image.open(io.BytesIO(raw)).convert('RGB')
            bounds=region_bounds(region,image.size)
            return {**self.extract(image.crop(bounds)), 'manual_region':True,'object_found':False,'crop_method':'user-region'}
        def status(self):
            return {**super().status(), 'name': 'Тест интерфейса · нейросеть заменена фикстурой', 'detector': 'mobile'}
    engine_factory = pitch_api.NeuralOnlyEngine if manifest else FixtureEngine
    inference.ROOT = ROOT  # Existing local weights only; no downloads.
    remote = Remote()
    remote.key = 'isolated-ui-test-key'
    remote.check_setup = lambda: {'ok': True, 'storage': 'supabase', 'migration': 'bagvision-shared-v1'}
    counts = {'register': 0, 'observe': 0, 'actions': 0}
    files = fixtures(manifest)
    files['admin_password']='browser-test-administrator'
    async def heartbeat():
        # Also supports restricted environments where cross-thread wakeups fail.
        while True:
            await asyncio.sleep(.01)
    timer = asyncio.create_task(heartbeat())
    try:
        with patch.object(pitch_api, 'Supabase', return_value=remote), \
                patch.object(pitch_api, 'NeuralOnlyEngine', engine_factory), \
                patch.object(pitch_api, 'FRONTEND', ROOT / 'frontend'), \
                patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':files['admin_password']}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url='https://bagvision-pitch.test') as client:
                for line in sys.stdin:
                    message = json.loads(line)
                    try:
                        if message.get('op') == 'fixtures':
                            result = files
                        elif message.get('op') == 'stats':
                            result = {'requests': dict(counts), 'revision': remote.revision,
                                      'real_models': files['real_models'], 'cloud': 'simulated'}
                        else:
                            path, method = message['path'], message['method']
                            names={'/api/user/bags':'personal','/api/admin/catalog':'catalog','/api/admin/observations':'observe','/api/admin/actions':'actions','/api/user/tickets':'tickets','/api/user/search':'search'}
                            if method=='POST' and path in names:counts[names[path]]=counts.get(names[path],0)+1
                            client.cookies.clear()  # Browser contexts own their cookies, never the shared stdio bridge.
                            response = await client.request(method, path, headers=message.get('headers', {}),
                                content=base64.b64decode(message.get('body', '')))
                            result = {'status': response.status_code,
                                      'headers': dict(response.headers),
                                      'body': base64.b64encode(response.content).decode()}
                        print(json.dumps({'id': message['id'], 'result': result}), flush=True)
                    except Exception as error:
                        print(json.dumps({'id': message['id'], 'error': type(error).__name__}), flush=True)
    finally:
        timer.cancel()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', help='Opt-in to existing local photos and actual DINOv2; no uploads to production')
    arguments = parser.parse_args()
    asyncio.run(serve(arguments.manifest))
