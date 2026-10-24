"""Actual ASGI/cookies/routes; model and Supabase RPC/Storage are simulated."""
import importlib.util
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
from tests.test_bagvision import photo
from tests.test_neural_engine import TestEngine
from tests.test_shared_store import Remote

HAS_ASGI=all(importlib.util.find_spec(name) for name in ('fastapi','httpx'))


@unittest.skipUnless(HAS_ASGI,'FastAPI/httpx unavailable in the local SQLite environment')
class PitchApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Timers also wake the loop in restricted environments whose threadpool
        # completion cannot wake the selector. No application call is mocked here.
        async def heartbeat():
            while True:await asyncio.sleep(.01)
        task=asyncio.create_task(heartbeat())
        self.addAsyncCleanup(self.stop_heartbeat,task)

    async def stop_heartbeat(self,task):
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass

    async def test_cookie_isolation_admin_search_tickets_and_private_media(self):
        import httpx
        root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'deploy/vercel-probe'))
        import app,pitch_api,deploy
        remote=Remote();remote.check_setup=lambda:{'ok':True,'storage':'supabase','migration':'bagvision-shared-v1'}
        with tempfile.TemporaryDirectory() as folder:
            deploy.prepare_sources(Path(folder)/'source')
            with patch.object(pitch_api,'Supabase',return_value=remote),patch.object(pitch_api,'NeuralOnlyEngine',TestEngine),patch.object(pitch_api,'FRONTEND',Path(folder)/'source/frontend'),patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'Тестовый-серверный-пароль-123'}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as a,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as b,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as admin:
                    for client in (a,b,admin):
                        response=await client.post('/api/session',json={})
                        self.assertEqual(response.json(),{'guest':True})
                        for marker in ('HttpOnly','Secure','SameSite=Strict'):self.assertIn(marker,response.headers['set-cookie'])
                    self.assertNotEqual(a.cookies['bv_guest'],b.cookies['bv_guest'])
                    self.assertEqual((await a.get('/api/state',headers={'X-BagVision-Mode':'admin'})).status_code,401)
                    denied=await a.post('/api/admin/login',json={'password':'wrong'})
                    self.assertEqual(denied.status_code,401)
                    login=await admin.post('/api/admin/login',json={'password':'Тестовый-серверный-пароль-123'})
                    self.assertEqual(login.json(),{'admin':True});self.assertIn('HttpOnly',login.headers['set-cookie'])
                    admin.headers['X-BagVision-Mode']='admin'
                    html=await a.get('/prototype');self.assertIn('/camera.js',html.text);self.assertIn('camera=(self), microphone=()',html.headers['permissions-policy'])
                    self.assertIn("media-src 'self' blob:",html.headers['content-security-policy'])
                    for asset in ('app.js','camera.js','region.js','style.css'):self.assertEqual((await a.get('/'+asset)).status_code,200)
                    def event(**fields):return {'event_id':uuid.uuid4().hex,**fields}
                    bag_a=(await a.post('/api/user/bags',json=event(name='A bag',images=[photo()],owner_id='B',role='staff'))).json()['bag_id']
                    bag_b=(await b.post('/api/user/bags',json=event(name='B bag',images=[photo()]))).json()['bag_id']
                    self.assertEqual([bag['id'] for bag in (await a.get('/api/state')).json()['bags']],[bag_a])
                    self.assertEqual([bag['id'] for bag in (await b.get('/api/state')).json()['bags']],[bag_b])
                    personal=(await a.get('/api/user/bags/'+bag_a)).json();pid=personal['photos'][0]
                    self.assertEqual((await b.get('/api/user/bags/'+bag_a)).status_code,404)
                    self.assertEqual((await b.get('/api/photos/'+pid+'?s=forged&a=forged&e=9999999999')).status_code,404)
                    self.assertEqual((await a.get('/api/photos/'+pid)).status_code,200)
                    catalog=(await admin.post('/api/admin/catalog',json=event(name='Catalogue',flight='BV101',images=[photo(),photo()]))).json()['bag_id']
                    for client,bag in ((a,bag_a),(b,bag_b)):
                        query=(await client.post('/api/user/search',json=event(bag_id=bag))).json()['query_id']
                        state=(await client.get('/api/user/queries/'+query)).json()
                        self.assertEqual([c['bag_id'] for c in state['candidates']],[catalog])
                        self.assertIsNone(state['selected'])
                        ticket=(await client.post('/api/user/tickets',json=event(query_id=query,description='Please inspect'))).json()
                        if client is a:ticket_a=ticket['ticket_id'];query_a=query
                    admin_state=(await admin.get('/api/state')).json();self.assertEqual(len(admin_state['tickets']),2)
                    self.assertEqual((await b.get('/api/user/tickets/'+ticket_a)).status_code,404)
                    self.assertEqual((await admin.post('/api/admin/tickets',json=event(ticket_id=ticket_a,kind='claim'))).status_code,200)
                    self.assertEqual((await a.get('/api/user/tickets/'+ticket_a)).json()['state'],'working')
                    self.assertEqual((await b.get('/api/state')).json()['tickets'][0]['state'],'open')
                    self.assertEqual((await a.post('/api/user/select',json=event(query_id=query_a,catalog_id=catalog))).status_code,200)
                    self.assertEqual((await a.get('/api/user/queries/'+query_a)).json()['route']['observations'],[])
                    before=remote.revision
                    with patch.object(TestEngine,'decode',side_effect=RuntimeError('model unavailable')):
                        failed=await a.post('/api/user/bags',json=event(name='Fail',images=[photo()]))
                    self.assertEqual(failed.status_code,503);self.assertEqual(remote.revision,before)
                    self.assertEqual((await a.post('/api/demo/login',json={'profile':'staff'})).status_code,404)
                    self.assertEqual((await a.post('/api/session',json={},headers={'Origin':'https://evil.test'})).status_code,403)
                    self.assertEqual((await admin.post('/api/admin/logout',json={})).status_code,200)
                    self.assertEqual((await admin.get('/api/state')).status_code,401)
                    # Logging out of administration does not remove the guest cookie/identity.
                    admin.headers['X-BagVision-Mode']='user';self.assertEqual((await admin.get('/api/state')).status_code,200)

    async def test_region_flow_uses_private_storage_bytes_and_real_http_contract(self):
        import httpx
        from tests.test_region_selection import RegionEngine,multiple_photo
        root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'deploy/vercel-probe'))
        import app,pitch_api
        remote=Remote();engine=RegionEngine()
        def event(**fields):return {'event_id':uuid.uuid4().hex,**fields}
        with patch.object(pitch_api,'Supabase',return_value=remote),patch.object(pitch_api,'NeuralOnlyEngine',return_value=engine),patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as a,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as b,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as admin:
                for client in (a,b,admin):self.assertEqual((await client.post('/api/session',json={})).status_code,200)
                self.assertEqual((await admin.post('/api/admin/login',json={'password':'test-administrator-secret'})).status_code,200)
                admin.headers['X-BagVision-Mode']='admin'
                catalog=(await admin.post('/api/admin/catalog',json=event(name='Catalogue',images=[photo()]))).json()['bag_id']
                own=(await a.post('/api/user/bags',json=event(name='Two bags',images=[multiple_photo()]))).json()['bag_id']
                pid=(await a.get('/api/user/bags/'+own)).json()['photos'][0]
                qid=(await a.post('/api/user/search',json=event(bag_id=own))).json()['query_id']
                query=(await a.get('/api/user/queries/'+qid)).json()
                self.assertTrue(query['selection_required']);self.assertEqual(len(query['regions']),2)
                self.assertEqual(query['candidates'],[])
                self.assertEqual((await a.post('/api/user/select',json=event(query_id=qid,catalog_id=catalog))).status_code,404)
                before=remote.downloads
                self.assertEqual((await b.post('/api/user/search',json=event(bag_id=own,query_id=qid,photo_id=pid,region=[0,0,.5,1]))).status_code,404)
                self.assertEqual(remote.downloads,before,'Owner check precedes Storage download')
                payload=event(bag_id=own,query_id=qid,photo_id=pid,region=[0,0,.5,1])
                for _ in range(2):self.assertEqual((await a.post('/api/user/search',json=payload)).json(),{'query_id':qid})
                query=(await a.get('/api/user/queries/'+qid)).json()
                self.assertEqual(query['source']['region'],[0,0,.5,1]);self.assertFalse(query['selection_required'])
                self.assertEqual(query['candidates'][0]['score'],1);self.assertEqual(len(engine.calls),1)
                bad=await a.post('/api/user/search',json=event(bag_id=own,query_id=qid,photo_id=pid,region=[0,0,.001,1]))
                self.assertEqual(bad.status_code,400)
                self.assertEqual((await a.get('/api/user/queries/'+qid)).json()['source'],query['source'])
                self.assertEqual((await a.post('/api/user/select',json=event(query_id=qid,catalog_id=catalog))).status_code,200)

    async def test_contest_binding_views_correction_and_private_deletion(self):
        import httpx
        root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'deploy/vercel-probe'))
        import app,pitch_api
        remote=Remote()
        def event(**fields):return {'event_id':uuid.uuid4().hex,**fields}
        with patch.object(pitch_api,'Supabase',return_value=remote),patch.object(pitch_api,'NeuralOnlyEngine',TestEngine),patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as user,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as other,httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='https://bagvision.test') as admin:
                for c in (user,other,admin):await c.post('/api/session',json={})
                await admin.post('/api/admin/login',json={'password':'test-administrator-secret'});admin.headers['X-BagVision-Mode']='admin'
                cat=(await admin.post('/api/admin/catalog',json=event(name='Flight bag',flight='BV101',images=[photo()]))).json()['bag_id']
                own=(await user.post('/api/user/bags',json=event(name='My bag',images=[photo()]))).json()['bag_id']
                q=(await user.post('/api/user/search',json=event(bag_id=own))).json()['query_id']
                self.assertEqual((await user.post('/api/user/select',json=event(query_id=q,catalog_id=cat))).status_code,200)
                view=event(bag_id=own,images=[photo(variant=2)])
                for _ in range(2):self.assertEqual((await user.post('/api/user/bags',json=view)).json()['bag_id'],own)
                bag=(await user.get('/api/state')).json()['bags'][0];pid=bag['photos'][0]
                self.assertEqual(len(bag['photos']),2)
                await user.post('/api/user/search',json=event(bag_id=own,photo_id=bag['photos'][1]))
                self.assertEqual((await user.get('/api/state')).json()['bags'][0]['link']['catalog_id'],cat)
                obs=(await admin.post('/api/admin/observations',json=event(zone='sort',source='upload',image=photo()))).json()['observation_id']
                alert=next(a for a in (await admin.get('/api/state')).json()['alerts'] if a['observation_id']==obs)
                await admin.post('/api/admin/actions',json=event(kind='confirm',alert_id=alert['id'],bag_id=cat))
                self.assertEqual((await user.get('/api/state')).json()['bags'][0]['route']['observations'][0]['id'],obs)
                correction=event(observation_id=obs,note='Wrong confirmation')
                for _ in range(2):self.assertEqual((await admin.post('/api/admin/corrections',json=correction)).status_code,200)
                self.assertEqual((await user.get('/api/state')).json()['bags'][0]['route']['observations'],[])
                self.assertEqual((await other.post('/api/user/delete',json=event(bag_id=own))).status_code,404)
                delete=event(bag_id=own)
                for _ in range(2):self.assertEqual((await user.post('/api/user/delete',json=delete)).status_code,200)
                self.assertEqual((await user.get('/api/state')).json()['bags'],[])
                self.assertEqual((await user.get('/api/photos/'+pid)).status_code,404)
                self.assertEqual((await admin.get('/api/photos/'+pid+'?mode=admin')).status_code,200)
                final=(await admin.get('/api/state')).json()
                self.assertEqual(len(final['bags']),1);self.assertEqual(final['observations'][0]['result'],'retracted')
