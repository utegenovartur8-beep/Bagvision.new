"""Opt-in actual FastAPI + DINOv2 ROI check; simulated Supabase, no live data writes."""
import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch
from PIL import Image,ImageOps

ROOT=Path(__file__).resolve().parents[1]


def payload_image(path):
    with Image.open(path) as source:
        image=ImageOps.exif_transpose(source).convert('RGB');image.thumbnail((1000,1000))
        stream=io.BytesIO();image.save(stream,'JPEG',quality=85)
        return {'type':'image/jpeg','data':base64.b64encode(stream.getvalue()).decode()}


async def run():
    import httpx
    sys.path.insert(0,str(ROOT/'deploy/vercel-probe'))
    import app,pitch_api,inference
    from tests.test_shared_store import Remote
    remote=Remote();inference.ROOT=ROOT
    password=secrets.token_urlsafe(24)
    def event(**fields):return {'event_id':secrets.token_hex(16),**fields}
    async def heartbeat():
        while True:await asyncio.sleep(.01)
    task=asyncio.create_task(heartbeat())
    try:
        with patch.object(pitch_api,'Supabase',return_value=remote),patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':password}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as user,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as admin:
                async def post(client,path,payload):
                    response=await client.post(path,json=payload)
                    if response.status_code!=200:raise AssertionError((path,response.status_code,response.json()))
                    return response.json()
                for client in (user,admin):await post(client,'/api/session',{})
                await post(admin,'/api/admin/login',{'password':password});admin.headers['X-BagVision-Mode']='admin'
                await post(admin,'/api/admin/catalog',event(name='Isolated real reference',images=[payload_image(ROOT/'experiments/five-bags/images/IMG_4345.jpeg')]))
                own=(await post(user,'/api/user/bags',event(name='Isolated multi-object frame',images=[payload_image(ROOT/'data/search-investigation/20261021-multi-bag/far-screen-crop.jpg')])) )['bag_id']
                pid=(await user.get('/api/user/bags/'+own)).json()['photos'][0]
                original=(await user.get('/api/photos/'+pid)).content
                qid=(await post(user,'/api/user/search',event(bag_id=own)))['query_id']
                query=(await user.get('/api/user/queries/'+qid)).json()
                assert query['selection_required'] and len(query['regions'])==2 and not query['candidates']
                roi=[85/485,130/652,350/485,465/652]
                request=event(bag_id=own,photo_id=pid,query_id=qid,region=roi)
                await post(user,'/api/user/search',request)
                after=(await user.get('/api/user/queries/'+qid)).json()
                direct=pitch_api.NeuralOnlyEngine().extract_region(original,roi)
                expected=hashlib.sha256(json.dumps(direct['embedding']).encode()).hexdigest()
                assert after['source']['feature_sha256']==expected
                assert after['source']['crop_method']=='user-region' and not after['selection_required'] and len(after['candidates'])==1
                await post(user,'/api/user/search',request)
                assert len((await user.get('/api/state')).json()['queries'])==1
                assert (await user.get('/api/photos/'+pid)).content==original
                await post(user,'/api/user/search',event(bag_id=own,photo_id=pid,query_id=qid,region=[.79,.60,1,.96]))
                other=(await user.get('/api/user/queries/'+qid)).json()
                assert other['source']['feature_sha256']!=expected
                previous=other['source']
                with patch.object(inference._engine,'extract_region',side_effect=RuntimeError('isolated model fault')):
                    failed=await user.post('/api/user/search',json=event(bag_id=own,photo_id=pid,query_id=qid,region=[0,0,1,1]))
                assert failed.status_code==503
                assert (await user.get('/api/user/queries/'+qid)).json()['source']==previous
                report={'ok':True,'scope':'Actual FastAPI routes and DINOv2/detector. Supabase RPC/Storage simulated; no browser, physical camera, listening socket or live cloud.',
                        'model':inference._engine.status(),'source':'Screenshot-derived far frame, target absent in the isolated reference catalogue; NOT an accuracy test.',
                        'regions':query['regions'],'feature_dimensions':after['source']['dimension'],'selected_region':roi,
                        'api_features_equal_direct_selected_pixels':True,'different_regions_change_features':True,
                        'query_count':1,'original_photo_preserved':True,'model_error_status':failed.status_code,
                        'last_success_preserved_after_model_error':True,'automatic_assignment':False}
                out=ROOT/'data/audit-20261021/asgi-neural.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,ensure_ascii=False,indent=2));out.chmod(0o600)
                print(json.dumps(report,ensure_ascii=False,indent=2))
    finally:
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass


if __name__=='__main__':asyncio.run(run())
