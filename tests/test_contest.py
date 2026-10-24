"""Contest workflow on SQLite and simulated Supabase aggregate/Storage, no live writes."""
from pathlib import Path
import os,tempfile,unittest
from unittest.mock import patch
from backend.store import Store,DomainError
from backend.service import LocalGateway
from tests.test_product import Client
from tests.test_neural_engine import TestEngine
from tests.test_bagvision import photo
from tests.test_shared_store import cloud,Remote


class ContestTests(unittest.TestCase):
    shared=False
    def setUp(self):
        self.env=patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'});self.env.start();self.addCleanup(self.env.stop)
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'test.db';self.engine=TestEngine()
        if self.shared:self.remote=Remote();self.gateway=cloud.SharedStore(self.engine,self.remote)
        else:self.gateway=LocalGateway(Store(self.path,engine=self.engine))
        self.a,self.b,self.admin=[Client(self.gateway) for _ in range(3)]
        for c in (self.a,self.b,self.admin):c.boot()
        self.admin.login()
        self.catalog=self.admin.request('/api/admin/catalog',self.admin.event(name='Catalogue',flight='BV101',images=[photo()]),'admin')['bag_id']
    def save(self,c):return c.request('/api/user/bags',c.event(name='Personal',images=[photo()]))['bag_id']
    def query(self,c,b):return c.request('/api/user/search',c.event(bag_id=b))['query_id']
    def bind(self,c,b):
        q=self.query(c,b);c.request('/api/user/select',c.event(query_id=q,catalog_id=self.catalog));return q
    def state(self,c):return c.request('/api/state')
    def confirm(self,zone,bag=None):
        response=self.admin.request('/api/admin/observations',self.admin.event(zone=zone,source='upload',image=photo()),'admin')
        a=next(a for a in self.admin.request('/api/state',mode='admin')['alerts'] if a['observation_id']==response['observation_id'])
        self.admin.request('/api/admin/actions',self.admin.event(kind='confirm',alert_id=a['id'],bag_id=bag or self.catalog),'admin')
        return response['observation_id']
    def correction(self,oid,**kwargs):return self.admin.request('/api/admin/corrections',self.admin.event(observation_id=oid,note='Incorrect confirmation',**kwargs),'admin')
    def test_binding_survives_views_search_reload_and_live_observations(self):
        own=self.save(self.a);other=self.save(self.b);self.bind(self.a,own)
        self.assertEqual(self.state(self.a)['bags'][0]['link']['catalog_id'],self.catalog)
        self.assertEqual(self.state(self.a)['bags'][0]['flight'],'BV101')
        event=self.a.event(bag_id=own,images=[photo(variant=2)])
        for _ in range(2):self.assertEqual(self.a.request('/api/user/bags',event)['bag_id'],own)
        bag=self.state(self.a)['bags'][0];self.assertEqual(len(bag['photos']),2);self.assertEqual(len(self.state(self.a)['bags']),1)
        q=self.a.request('/api/user/search',self.a.event(bag_id=own,photo_id=bag['photos'][1]))['query_id']
        self.assertEqual(self.a.request('/api/user/queries/'+q)['index']['objects'],1)
        self.assertIsNone(self.a.request('/api/user/queries/'+q)['selected']);self.assertEqual(self.state(self.a)['bags'][0]['link']['catalog_id'],self.catalog)
        for zone in ('checkin','sort','a'):
            oid=self.confirm(zone);self.assertEqual(self.state(self.a)['bags'][0]['route']['observations'][0]['id'],oid)
            self.assertIsNone(self.state(self.b)['bags'][0]['link'])
        if not self.shared:self.a.gateway=LocalGateway(Store(self.path,engine=self.engine))
        else:self.a.gateway=cloud.SharedStore(self.engine,self.remote)
        self.assertEqual(self.state(self.a)['bags'][0]['route']['observations'][0]['zone'],'a')
    def test_delete_checks_owner_preserves_catalog_history_storage_and_blocks_replays(self):
        own=self.save(self.a);self.bind(self.a,own);pid=self.state(self.a)['bags'][0]['photos'][0];oid=self.confirm('checkin')
        before=self.admin.request('/api/state',mode='admin');original=self.admin.request('/api/photos/'+pid+'?mode=admin')
        with self.assertRaises(DomainError):self.b.request('/api/user/delete',self.b.event(bag_id=own))
        q=self.query(self.a,own);ticket=self.a.request('/api/user/tickets',self.a.event(query_id=q,description='Test request'))
        event=self.a.event(bag_id=own)
        for _ in range(2):self.assertTrue(self.a.request('/api/user/delete',event)['ok'])
        self.assertEqual(self.state(self.a)['bags'],[]);self.assertEqual(self.state(self.a)['queries'],[]);self.assertEqual(self.state(self.a)['tickets'],[])
        for path in ('/api/user/bags/'+own,'/api/user/queries/'+q,'/api/user/tickets/'+ticket['ticket_id'],'/api/photos/'+pid):
            with self.subTest(path=path),self.assertRaises(DomainError):self.a.request(path)
        for path,payload in (('/api/user/search',self.a.event(bag_id=own)),('/api/user/bags',self.a.event(bag_id=own,images=[photo()]))):
            with self.assertRaises(DomainError):self.a.request(path,payload)
        after=self.admin.request('/api/state',mode='admin');self.assertEqual([{k:v for k,v in b.items() if k!='age_seconds'} for b in before['bags']],[{k:v for k,v in b.items() if k!='age_seconds'} for b in after['bags']]);self.assertEqual(before['observations'],after['observations'])
        self.assertEqual(self.admin.request('/api/photos/'+pid+'?mode=admin'),original)
        self.assertEqual(after['tickets'][0]['state'],'closed')
    def test_retract_rolls_back_latest_and_retains_auditable_history(self):
        own=self.save(self.a);self.bind(self.a,own);first=self.confirm('checkin');second=self.confirm('sort')
        event=self.admin.event(observation_id=second,note='Wrong photo confirmation')
        for _ in range(2):self.admin.request('/api/admin/corrections',event,'admin')
        route=self.state(self.a)['bags'][0]['route'];self.assertEqual(route['observations'][0]['id'],first)
        self.assertTrue(next(x for x in route['history'] if x['id']==second)['corrected'])
        self.correction(first);self.assertEqual(self.state(self.a)['bags'][0]['route']['observations'],[])
        with self.assertRaises(DomainError):self.a.request('/api/admin/corrections',self.a.event(observation_id=second,note='Not permitted'))
    def test_correction_reassigns_photo_keeps_time_and_reconciles_incident(self):
        own=self.save(self.a);self.bind(self.a,own);first=self.confirm('checkin');wrong=self.confirm('b')
        route=self.state(self.a)['bags'][0]['route'];oldtime=route['observations'][0]['ts'];incident=next(a for a in route['alerts'] if a['kind']=='route' and a['state']!='closed')
        with self.assertRaises(DomainError):self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=incident['id']),'admin')
        with self.assertRaises(DomainError):self.correction(wrong,catalog_id=self.catalog,zone='invalid-zone')
        self.assertEqual(self.state(self.a)['bags'][0]['route']['observations'][0]['id'],wrong)
        replacement=self.correction(wrong,catalog_id=self.catalog,zone='sort')['replacement_id']
        route=self.state(self.a)['bags'][0]['route'];self.assertEqual(route['observations'][0]['id'],replacement);self.assertEqual(route['observations'][0]['ts'],oldtime)
        self.assertFalse(any(a['kind']=='route' and a['state']!='closed' for a in route['alerts']))
        self.assertTrue(any(h['id']==wrong and h['corrected'] for h in route['history']))
        other=self.admin.request('/api/admin/catalog',self.admin.event(name='Other',flight='BV202',images=[photo()]),'admin')['bag_id']
        self.correction(replacement,catalog_id=other,zone='checkin')
        self.assertEqual(self.state(self.a)['bags'][0]['route']['observations'][0]['id'],first)
    def test_retracting_restore_anchor_reopens_unresolved_route(self):
        own=self.save(self.a);self.bind(self.a,own);self.confirm('b');good=self.confirm('a')
        incident=next(a for a in self.admin.request('/api/state',mode='admin')['alerts'] if a['kind']=='route' and a['state']!='closed')
        self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=incident['id']),'admin')
        self.correction(good)
        alerts=self.admin.request('/api/state',mode='admin')['alerts'];active=next(a for a in alerts if a['kind']=='route' and a['state']!='closed')
        with self.assertRaises(DomainError):self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=active['id']),'admin')

class SharedContestTests(ContestTests):shared=True
