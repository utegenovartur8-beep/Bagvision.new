"""Regression checks discovered during the BagVision audit; no live database access."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import os

from backend.store import Store
from tests.test_bagvision import http, photo


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'audit.sqlite3'
        self.store = Store(self.path)
        self.env=patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'});self.env.start();self.addCleanup(self.env.stop)
        guest=self.store.product_execute('product_guest')['cookie']
        admin=self.store.product_execute('product_admin_login',guest,{'password':'test-administrator-secret'})['cookie']
        self.staff={'token':admin,'cookie':'bv_guest='+guest+'; bv_admin='+admin};self.passenger=self.staff
        self.employee=self.store.identity(admin,True)
        self.now = time.time()
        self.sequence = 0

    def post(self, endpoint, payload, profile=None):
        self.sequence += 1
        self.now += 1
        body = {'event_id': f'audit-request-{self.sequence}', **payload}
        with patch('backend.store.time.time', return_value=self.now):
            endpoint={'/api/bags':'/api/admin/catalog','/api/observations':'/api/admin/observations','/api/actions':'/api/admin/actions'}.get(endpoint,endpoint)
            status,result,_=http(self.store,'POST',endpoint,payload=body,cookie=(profile or self.staff)['cookie'],mode='admin')
        self.assertEqual(status, 200, result)
        return result

    def state(self, profile):
        with patch('backend.store.time.time', return_value=self.now):
            code, state, _ = http(self.store, 'GET', '/api/state', cookie=profile['cookie'],mode='admin')
        self.assertEqual(code, 200)
        return state

    def register(self, name='Чемодан аудита'):
        return self.post('/api/bags', {'name': name, 'flight': 'BV101', 'images': [photo()]}, self.passenger)['bag_id']

    def observe(self, zone, variant=3):
        result=self.post('/api/observations', {'source': 'upload', 'zone': zone, 'image': photo(variant=variant)})
        if len(result['candidates'])==1:
            alert=next(a for a in self.state(self.staff)['alerts'] if a['observation_id']==result['observation_id'])
            self.post('/api/actions',{'kind':'confirm','alert_id':alert['id'],'bag_id':result['candidates'][0]['bag_id']})
        return result

    def test_upload_workflow_route_recovery_shared_state_and_restart(self):
        bag_id = self.register()
        for stage in ['checkin', 'sort']:
            self.assertEqual(self.observe(stage)['result'], 'ambiguous')
        self.observe('b')
        state = self.state(self.staff)
        alert = next(a for a in state['alerts'] if a['bag_id'] == bag_id and a['kind'] == 'route')
        self.post('/api/actions', {'kind': 'claim', 'alert_id': alert['id']})
        code, _, _ = http(self.store, 'POST', '/api/admin/actions', payload={'event_id':'restore-before-observation','kind':'restore','alert_id':alert['id']},cookie=self.staff['cookie'],mode='admin')
        self.assertEqual(code, 409)
        self.observe('a')
        self.post('/api/actions', {'kind': 'restore', 'alert_id': alert['id']})
        self.observe('aircraft_a')
        passenger, employee = self.state(self.passenger), self.state(self.staff)
        pbag = next(b for b in passenger['bags'] if b['id'] == bag_id)
        sbag = next(b for b in employee['bags'] if b['id'] == bag_id)
        self.assertEqual(pbag, sbag)
        self.assertEqual(pbag['status'], 'loaded')
        self.assertEqual(len([o for o in employee['observations'] if o['bag_id'] == bag_id]), 5)
        self.assertTrue(all(a['state'] == 'closed' for a in employee['alerts'] if a['bag_id'] == bag_id))
        self.store = Store(self.path)
        restored = self.state(self.passenger)
        self.assertEqual(passenger['observations'], restored['observations'])
        self.assertEqual(passenger['actions'], restored['actions'])
        photo_id = pbag['photos'][0]
        self.assertEqual(http(self.store, 'GET', '/api/photos/'+photo_id+'?mode=admin',cookie=self.staff['cookie'])[0], 200)

    def test_retry_observation_returns_complete_decision(self):
        self.register()
        payload = {'event_id': 'delivery-retried-001', 'source': 'upload', 'zone': 'checkin', 'image': photo(variant=3)}
        first = self.post('/api/observations', payload)
        second = self.post('/api/observations', payload)
        self.assertEqual(first['observation_id'], second['observation_id'])
        self.assertEqual(first['result'], second.get('result'))
        self.assertEqual(first['candidates'], second.get('candidates'))
        self.assertTrue(second['duplicate'])

    def test_board_observation_remains_valid_evidence_after_wait_interval(self):
        bag_id = self.register()
        self.observe('checkin'); self.observe('sort'); self.observe('b')
        alert = next(a for a in self.state(self.staff)['alerts'] if a['bag_id'] == bag_id and a['kind'] == 'route')
        self.observe('a'); self.observe('aircraft_a')
        self.now += 200
        self.post('/api/actions', {'kind': 'restore', 'alert_id': alert['id']})
        self.assertEqual(next(b for b in self.state(self.passenger)['bags'] if b['id'] == bag_id)['status'], 'loaded')

    def test_unidentified_object_never_leaks_to_passenger(self):
        self.register()
        unknown = self.post('/api/observations', {'source': 'upload', 'zone': 'checkin', 'image': photo('#287ab9')})
        self.assertEqual(unknown['result'], 'unknown')
        self.assertIsNone(next(o for o in self.state(self.passenger)['observations'] if o['id']==unknown['observation_id'])['bag_id'])
        self.register(name='Похожая сумка')
        ambiguous = self.observe('sort')
        self.assertEqual(ambiguous['result'], 'ambiguous')
        alert = next(a for a in self.state(self.staff)['alerts'] if a['observation_id'] == ambiguous['observation_id'])
        bag_id = ambiguous['candidates'][1]['bag_id']
        self.post('/api/actions', {'kind': 'confirm', 'alert_id': alert['id'], 'bag_id': bag_id})
        observed = next(o for o in self.state(self.passenger)['observations'] if o['id'] == ambiguous['observation_id'])
        self.assertEqual(observed['bag_id'], bag_id)
        self.assertEqual(observed['result'], 'confirmed')


if __name__ == '__main__':
    unittest.main()
