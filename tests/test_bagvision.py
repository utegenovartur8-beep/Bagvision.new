import base64
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw

from backend.main import Handler
from backend.store import Store, DomainError
from backend.vision import descriptor, retrieve, decode_photo


def photo(color='#bd4540', variant=0):
    im = Image.new('RGB', (160, 200), '#dddddd')
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((25+variant, 25, 135, 180), radius=12, fill=color)
    for x in range(45, 125, 18):
        d.line((x, 40, x, 160), fill='#292a30', width=2)
    out = io.BytesIO()
    im.save(out, 'PNG')
    return {'type': 'image/png', 'data': base64.b64encode(out.getvalue()).decode()}


class FakeSocket:
    def __init__(self, request):
        self.request = io.BytesIO(request)
        self.output = bytearray()
    def makefile(self, *args):
        return self.request
    def sendall(self, data):
        self.output.extend(data)


def http(store, method, path, token=None, payload=None, cookie=None, mode="user"):
    body = json.dumps(payload).encode() if payload is not None else b''
    headers = [f'{method} {path} HTTP/1.0', 'Host: 127.0.0.1:8000', 'Content-Type: application/json', f'Content-Length: {len(body)}']
    headers.append('X-BagVision-Mode: '+mode)
    if cookie:headers.append('Cookie: '+cookie)
    if token:
        headers.append('Authorization: Bearer ' + token)
    socket = FakeSocket(('\r\n'.join(headers)+'\r\n\r\n').encode()+body)
    Handler(socket, ('127.0.0.1', 0), SimpleNamespace(store=store))
    head, raw = bytes(socket.output).split(b'\r\n\r\n', 1)
    code = int(head.split(b' ')[1])
    data = json.loads(raw) if b'application/json' in head else raw
    return code, data, head


class BagVisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'state.sqlite3'
        self.store = Store(self.path, seed_demo=True)
        self.p = self.store.session(self.store.login('passenger')['token'])
        self.q = self.store.session(self.store.login('other')['token'])
        self.staff = self.store.session(self.store.login('staff')['token'])
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def key(self):
        self.n += 1
        return f'test-event-{self.n:05}'

    def register(self, color='#bd4540', name='Мой чемодан'):
        payload = {'event_id': self.key(), 'name': name, 'flight': 'BV101', 'images': [photo(color)]}
        return self.store.register(payload, self.p)['bag_id']

    def observation(self, zone='sort', image=None):
        return self.store.observe({'event_id': self.key(), 'source': 'upload', 'zone': zone, 'image': image or photo()}, self.staff)

    def act(self, alert_id, kind, **kwargs):
        return self.store.perform({'event_id': self.key(), 'alert_id': alert_id, 'kind': kind, **kwargs}, self.staff)

    def test_seed_and_shared_state(self):
        self.assertEqual(len(self.store.snapshot(self.staff)['bags']), 5)
        self.assertEqual(len(self.store.snapshot(self.p)['bags']), 2)
        self.assertFalse(self.store.snapshot(self.staff)['alerts'])
        self.store.demo_control({'command': 'start'}, self.staff)
        self.store.tick(4)
        pbag = self.store.snapshot(self.p)['bags'][0]
        sbag = self.store.snapshot(self.staff)['bags'][0]
        self.assertEqual(pbag['last'], sbag['last'])
        self.assertEqual(pbag['status'], 'sorting')

    def test_passenger_cannot_see_other_bag_or_photo(self):
        other = self.store.snapshot(self.q)['bags'][0]
        with self.assertRaises(DomainError):
            with self.store.db() as db:
                self.store.allowed_bag(db, other['id'], self.p)
        with self.assertRaises(DomainError):
            self.store.photo(other['photos'][0], self.p)
        self.assertTrue(self.store.photo(other['photos'][0], self.q))
        self.assertTrue(all(o['bag_id'] in {'DEMO-001', 'DEMO-002'} for o in self.store.snapshot(self.p)['observations']))

    def test_employee_actions_forbidden_to_passenger(self):
        for function, payload in [(self.store.observe, {}), (self.store.perform, {}), (self.store.demo_control, {'command': 'reset'}), (self.store.settings, {})]:
            with self.assertRaises(DomainError) as exc:
                function(payload, self.p)
            self.assertEqual(exc.exception.status, 403)

    def test_registration_is_not_acceptance_and_keeps_multiple_photos(self):
        result = self.store.register({'event_id': self.key(), 'name': 'Красный чемодан', 'flight': 'BV101', 'images': [photo(), photo(variant=3)]}, self.p)
        bag = next(b for b in self.store.snapshot(self.p)['bags'] if b['id']==result['bag_id'])
        self.assertEqual(len(bag['photos']), 2)
        self.assertEqual(bag['status'], 'registered')
        self.assertIsNone(bag['last'])

    def test_registration_idempotency_and_conflict(self):
        payload = {'event_id': self.key(), 'name': 'Красный чемодан', 'flight': 'BV101', 'images': [photo()]}
        one = self.store.register(payload, self.p)
        self.assertEqual(one, self.store.register(payload, self.p))
        payload['name'] = 'Другой чемодан'
        with self.assertRaises(DomainError):
            self.store.register(payload, self.p)

    def test_route_recovery_is_three_distinct_actions(self):
        self.store.demo_control({'command':'start'},self.staff)
        self.store.tick(4)
        self.store.demo_control({'command':'wrong'},self.staff)
        state=self.store.snapshot(self.staff)
        a=next(a for a in state['alerts'] if a['kind']=='route')
        self.act(a['id'],'claim')
        with self.assertRaises(DomainError): self.act(a['id'],'restore')
        with self.assertRaises(DomainError): self.act(a['id'],'close')
        self.assertEqual(self.store.snapshot(self.p)['bags'][0]['last']['zone'],'b')
        self.store.demo_control({'command':'correct'},self.staff)
        self.assertTrue(any(x['id']==a['id'] and x['state']!='closed' for x in self.store.snapshot(self.staff)['alerts']))
        self.act(a['id'],'restore')
        self.assertNotEqual(next(x for x in self.store.snapshot(self.staff)['alerts'] if x['id']==a['id'])['state'],'closed')
        self.act(a['id'],'close')
        state=self.store.snapshot(self.p)
        self.assertEqual(state['bags'][0]['last']['zone'],'a')
        self.assertEqual(state['bags'][0]['status'],'loading')
        self.assertFalse(any(x['kind']=='route' and x['state']!='closed' for x in state['alerts']))
        actions=[x['kind'] for x in state['actions']]
        self.assertIn('claim',actions);self.assertIn('restore',actions);self.assertIn('close',actions)

    def test_duplicate_warnings_do_not_repeat_each_frame(self):
        self.store.demo_control({'command':'wrong'},self.staff)
        self.store.demo_control({'command':'wrong'},self.staff)
        for _ in range(3): self.store.tick(1)
        alerts=[a for a in self.store.snapshot(self.staff)['alerts'] if a['kind']=='route']
        self.assertEqual(len(alerts),1)

    def test_loaded_only_after_actual_event(self):
        self.store.demo_control({'command':'start'},self.staff)
        self.store.tick(4);self.store.tick(9)
        self.assertEqual(self.store.snapshot(self.p)['bags'][0]['status'],'loading')
        self.store.tick(9)
        self.assertEqual(self.store.snapshot(self.p)['bags'][0]['status'],'loaded')
        self.store.tick(1000)
        self.assertFalse(any(a['kind']=='delay' and a['bag_id']=='DEMO-001' for a in self.store.snapshot(self.staff)['alerts']))

    def test_delay_keeps_last_place_and_pause_freezes_simulation(self):
        self.store.demo_control({'command':'delay'},self.staff)
        state=self.store.snapshot(self.staff)
        bag=next(b for b in state['bags'] if b['id']=='DEMO-003')
        self.assertEqual(bag['last']['zone'],'sort');self.assertTrue(bag['stale'])
        self.assertTrue(any(a['kind']=='delay' and a['bag_id']==bag['id'] for a in state['alerts']))
        self.store.tick(20)
        self.assertEqual(state['demo']['clock'],self.store.snapshot(self.staff)['demo']['clock'])
        self.assertEqual(len(state['alerts']),len(self.store.snapshot(self.staff)['alerts']))

    def test_ambiguous_identity_then_close(self):
        self.store.demo_control({'command':'ambiguous'},self.staff)
        state=self.store.snapshot(self.staff)
        a=next(a for a in state['alerts'] if a['kind']=='identity')
        o=next(o for o in state['observations'] if o['id']==a['observation_id'])
        self.assertIsNone(o['bag_id']);self.assertEqual(len(o['candidates']),2)
        self.act(a['id'],'confirm',bag_id='DEMO-004')
        o=next(x for x in self.store.snapshot(self.staff)['observations'] if x['id']==o['id'])
        self.assertEqual(o['bag_id'],'DEMO-004');self.assertEqual(o['result'],'confirmed')
        with self.assertRaises(DomainError): self.act(a['id'],'confirm',bag_id='DEMO-005')
        self.act(a['id'],'close')
        self.assertTrue(any(a['state']=='closed' for a in self.store.snapshot(self.staff)['alerts']))

    def test_real_upload_auto_matching_and_duplicate_delivery(self):
        bag_id=self.register()
        payload={'event_id':self.key(),'source':'upload','zone':'b','image':photo()}
        result=self.store.observe(payload,self.staff)
        self.assertEqual(result['result'],'matched')
        self.assertEqual(self.store.observe(payload,self.staff)['observation_id'],result['observation_id'])
        state=self.store.snapshot(self.staff)
        self.assertEqual(len([o for o in state['observations'] if o['id']==result['observation_id']]),1)
        self.assertTrue(any(a['kind']=='route' and a['bag_id']==bag_id for a in state['alerts']))
        payload['zone']='a'
        with self.assertRaises(DomainError): self.store.observe(payload,self.staff)

    def test_unknown_object_never_assigned_to_nearest(self):
        self.register('#bd4540')
        result=self.observation(image=photo('#287ab9'))
        self.assertEqual(result['result'],'unknown')
        state=self.store.snapshot(self.staff)
        o=next(o for o in state['observations'] if o['id']==result['observation_id'])
        self.assertIsNone(o['bag_id']);self.assertTrue(o['candidates'])
        a=next(a for a in state['alerts'] if a['observation_id']==o['id'])
        self.act(a['id'],'unknown');self.act(a['id'],'close')
        self.assertIsNone(next(o for o in self.store.snapshot(self.staff)['observations'] if o['id']==result['observation_id'])['bag_id'])

    def test_identical_references_require_manual_review(self):
        self.register();self.register(name='Похожий чемодан')
        result=self.observation()
        self.assertEqual(result['result'],'ambiguous')

    def test_restart_preserves_history_and_session(self):
        bag_id=self.register()
        self.observation()
        state=self.store.snapshot(self.staff)
        restarted=Store(self.path)
        self.assertEqual(state['observations'],restarted.snapshot(self.staff)['observations'])
        self.assertEqual(state['actions'],restarted.snapshot(self.staff)['actions'])
        self.assertEqual(restarted.session(self.p['token'])['owner'],'p1')
        self.assertTrue(any(b['id']==bag_id for b in restarted.snapshot(self.p)['bags']))

    def test_reset_only_demo_data(self):
        bag_id=self.register();self.observation()
        before=[o for o in self.store.snapshot(self.staff)['observations'] if not o['demo']]
        self.store.demo_control({'command':'wrong'},self.staff)
        self.store.demo_control({'command':'reset'},self.staff)
        after=self.store.snapshot(self.staff)
        self.assertEqual(before,[o for o in after['observations'] if not o['demo']])
        self.assertEqual(len([b for b in after['bags'] if b['demo']]),5)
        self.assertTrue(any(b['id']==bag_id for b in after['bags']))
        self.assertTrue(self.store.photo(next(b for b in after['bags'] if b['id']==bag_id)['photos'][0],self.p))

    def test_missing_stage_is_explicit(self):
        self.store.demo_control({'command':'correct'},self.staff)
        state=self.store.snapshot(self.staff)
        self.assertTrue(any(a['kind']=='missing' for a in state['alerts']))
        b=state['bags'][0]
        self.assertEqual(b['status'],'loading')
        self.assertFalse(any(o['bag_id']==b['id'] and o['zone']=='sort' for o in state['observations']))

    def test_action_idempotency(self):
        self.store.demo_control({'command':'wrong'},self.staff)
        a=self.store.snapshot(self.staff)['alerts'][0]
        payload={'event_id':self.key(),'alert_id':a['id'],'kind':'claim'}
        one=self.store.perform(payload,self.staff)
        two=self.store.perform(payload,self.staff)
        self.assertEqual(one['action_id'],two['action_id'])
        self.assertEqual(len(self.store.snapshot(self.staff)['actions']),1)

    def test_photos_limits_and_invalid_settings(self):
        for image in [{'type':'image/svg+xml','data':'AAA='},{'type':'image/jpeg','data':'bad data'}, {'type':'image/png','data':base64.b64encode(b'not image').decode()}]:
            with self.assertRaises(ValueError): decode_photo(image)
        for values in [{'threshold':2,'margin':.06,'wait_seconds':180},{'threshold':.92,'margin':0,'wait_seconds':180},{'threshold':.92,'margin':.06,'wait_seconds':1}]:
            with self.assertRaises(DomainError): self.store.settings(values,self.staff)

    def test_http_access_and_static_dispatch_without_network(self):
        code,data,_=http(self.store,'GET','/api/state')
        self.assertEqual(code,401)
        code,data,_=http(self.store,'GET','/api/state',self.store.login('workspace')['token'])
        self.assertEqual(code,401)
        self.assertEqual(http(self.store,'GET','/api/bags/DEMO-003',self.p['token'])[0],404)
        self.assertEqual(http(self.store,'POST','/api/demo',self.p['token'],{'command':'reset'})[0],404)
        code,data,headers=http(self.store,'GET','/')
        self.assertEqual(code,200);self.assertIn(b'BagVision',data);self.assertIn(b'Content-Security-Policy',headers)
        self.assertEqual(http(self.store,'GET','/../../backend/store.py')[0],404)

    def test_low_information_image_is_unknown(self):
        query=descriptor(Image.new('RGB',(100,100),'#bbbbbb'))
        result,candidates=retrieve(query,[('one',query)])
        self.assertEqual(result,'unknown')


    def test_new_deviation_invalidates_unclosed_restoration(self):
        self.store.demo_control({'command':'start'},self.staff);self.store.tick(4)
        self.store.demo_control({'command':'wrong'},self.staff)
        alert=next(a for a in self.store.snapshot(self.staff)['alerts'] if a['kind']=='route')
        self.store.demo_control({'command':'correct'},self.staff)
        self.act(alert['id'],'restore')
        self.store.demo_control({'command':'wrong'},self.staff)
        alert=next(a for a in self.store.snapshot(self.staff)['alerts'] if a['id']==alert['id'])
        self.assertIsNone(alert['restored'])
        with self.assertRaises(DomainError): self.act(alert['id'],'close')

    def test_delayed_bag_can_recover_with_new_simulated_observation(self):
        self.store.demo_control({'command':'delay'},self.staff)
        alert=next(a for a in self.store.snapshot(self.staff)['alerts'] if a['kind']=='delay')
        self.store.demo_control({'command':'recover_delay'},self.staff)
        self.act(alert['id'],'restore');self.act(alert['id'],'close')
        self.store.tick(30)
        state=self.store.snapshot(self.staff)
        bag=next(b for b in state['bags'] if b['id']=='DEMO-003')
        self.assertEqual(bag['last']['zone'],'b')
        self.assertFalse(any(a['bag_id']==bag['id'] and a['state']!='closed' for a in state['alerts']))

    def test_stale_restoration_cannot_be_closed(self):
        self.store.demo_control({'command':'start'},self.staff);self.store.tick(4)
        self.store.demo_control({'command':'wrong'},self.staff)
        alert=next(a for a in self.store.snapshot(self.staff)['alerts'] if a['kind']=='route')
        self.store.demo_control({'command':'correct'},self.staff);self.act(alert['id'],'restore')
        self.store.demo_control({'command':'delay'},self.staff)
        with self.assertRaises(DomainError): self.act(alert['id'],'close')

    def test_http_mutations_photos_and_malformed_requests(self):
        from http.cookies import SimpleCookie
        code,login,headers=http(self.store,'POST','/api/session',payload={})
        self.assertEqual((code,login),(200,{'guest':True}))
        line=next(h.decode().split(': ',1)[1] for h in headers.split(b'\r\n') if h.lower().startswith(b'set-cookie:'))
        parsed=SimpleCookie(line);cookie='bv_guest='+parsed['bv_guest'].value
        self.assertIn('HttpOnly',line)
        self.assertEqual(http(self.store,'POST','/api/demo/login',payload={'profile':'staff'})[0],404)
        self.assertEqual(http(self.store,'POST','/api/user/bags',payload={'images':[]},cookie=cookie)[0],400)
        code,created,_=http(self.store,'POST','/api/user/bags',payload={'event_id':self.key(),'name':'Private','images':[photo()]},cookie=cookie)
        self.assertEqual(code,200)
        code,bag,_=http(self.store,'GET','/api/user/bags/'+created['bag_id'],cookie=cookie)
        self.assertEqual(code,200)
        self.assertEqual(http(self.store,'GET','/api/photos/'+bag['photos'][0],cookie=cookie)[0],200)
        self.assertEqual(http(self.store,'GET','/api/photos/'+bag['photos'][0],self.p['token'])[0],401)
        self.assertEqual(http(self.store,'POST','/api/admin/actions',payload={},cookie=cookie)[0],401)

    def test_database_integrity_after_mixed_events_and_reset(self):
        self.register();self.observation();self.store.demo_control({'command':'ambiguous'},self.staff)
        a=next(a for a in self.store.snapshot(self.staff)['alerts'] if a['demo'] and a['kind']=='identity')
        self.act(a['id'],'confirm',bag_id='DEMO-004');self.act(a['id'],'close')
        self.store.demo_control({'command':'reset'},self.staff)
        with self.store.db() as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM flights').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM zones').fetchone()[0],6)

    def test_evaluation_rejects_reference_copy_in_query_set(self):
        from backend.evaluate import run
        folder=Path(self.tmp.name)
        image=photo();(folder/'reference.png').write_bytes(base64.b64decode(image['data']))
        manifest={'references':[{'bag_id':'one','path':'reference.png'}],'queries':[{'bag_id':'one','path':'reference.png'}]}
        (folder/'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError,'совпадает с эталоном'): run(folder/'manifest.json')

    def test_evaluation_uses_separate_queries_and_unknown_objects(self):
        from backend.evaluate import run
        folder=Path(self.tmp.name)
        for filename,image in [('reference.png',photo()),('query.png',photo(variant=3)),('unknown.png',photo('#287ab9'))]:
            (folder/filename).write_bytes(base64.b64decode(image['data']))
        manifest={'references':[{'bag_id':'one','path':'reference.png'}],'queries':[{'bag_id':'one','path':'query.png'},{'bag_id':None,'path':'unknown.png'}]}
        (folder/'manifest.json').write_text(json.dumps(manifest))
        result=run(folder/'manifest.json')
        self.assertEqual(result['queries'],2);self.assertEqual(result['wrong_assignments'],0)
        self.assertEqual(result['unknown_rejected'],1)


if __name__=='__main__':
    unittest.main()
