"""Cookie/session isolation, search/tickets, imports and routes; no live cloud/model."""
import copy
import base64
import hashlib
import json
from http.cookies import SimpleCookie
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from backend.store import Store,DomainError
from backend.service import LocalGateway,handle
from tests.test_neural_engine import TestEngine
from tests.test_bagvision import photo
from tests.test_shared_store import cloud,Remote


class Client:
    def __init__(self,gateway):self.gateway=gateway;self.jar={};self.sequence=0
    def request(self,path,payload=None,mode='user',origin='https://bagvision.test'):
        headers={'host':'bagvision.test','origin':origin,'cookie':'; '.join(k+'='+v for k,v in self.jar.items()),'x-bagvision-mode':mode}
        result,extra=handle(self.gateway,'POST' if payload is not None else 'GET',path,headers,payload,True)
        if 'Set-Cookie' in extra:
            parsed=SimpleCookie(extra['Set-Cookie'])
            for k,v in parsed.items():self.jar[k]=v.value
        return result
    def event(self,**body):self.sequence+=1;return {'event_id':'client-'+str(id(self))+'-'+str(self.sequence),**body}
    def boot(self):return self.request('/api/session',{})
    def login(self):return self.request('/api/admin/login',{'password':'test-administrator-secret'},mode='admin')


class ProductTests(unittest.TestCase):
    cloud_mode=False
    def setUp(self):
        self.env=patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'});self.env.start();self.addCleanup(self.env.stop)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        if self.cloud_mode:
            self.remote=Remote();self.gateway=cloud.SharedStore(TestEngine(),self.remote)
        else:
            self.path=Path(self.temp.name)/'state.sqlite3';self.store=Store(self.path,engine=TestEngine());self.gateway=LocalGateway(self.store)
        self.a=Client(self.gateway);self.b=Client(self.gateway);self.admin=Client(self.gateway)
        for client in (self.a,self.b,self.admin):client.boot()
        self.admin.login()
    def save(self,client):return client.request('/api/user/bags',client.event(name='Private bag',images=[photo()],owner_id='forged',role='staff'))['bag_id']
    def catalog(self,images=None,flight=''):
        return self.admin.request('/api/admin/catalog',self.admin.event(name='Catalogue',flight=flight,images=images or [photo()]),'admin')['bag_id']
    def search(self,client,bag):
        identity=client.request('/api/user/search',client.event(bag_id=bag))['query_id']
        return client.request('/api/user/queries/'+identity)
    def assert_denied(self,callback,status=404):
        with self.assertRaises(DomainError) as caught:callback()
        self.assertEqual(caught.exception.status,status)
    def test_wrong_aircraft_creates_route_incident_and_is_not_assigned_boarding(self):
        catalogue=self.catalog(flight='BV101');personal=self.save(self.a);q=self.search(self.a,personal)
        self.a.request('/api/user/select',self.a.event(query_id=q['id'],catalog_id=catalogue))
        response=self.admin.request('/api/admin/observations',self.admin.event(zone='aircraft_b',source='upload',image=photo()),'admin')
        state=self.admin.request('/api/state',mode='admin')
        alert=next(a for a in state['alerts'] if a['observation_id']==response['observation_id'])
        self.admin.request('/api/admin/actions',self.admin.event(kind='confirm',alert_id=alert['id'],bag_id=catalogue),'admin')
        route=self.a.request('/api/user/queries/'+q['id'])['route']
        self.assertEqual(route['observations'][0]['zone'],'aircraft_b')
        self.assertTrue(any(a['kind']=='route' and a['restored'] is None for a in route['alerts']))
        bag=next(b for b in self.admin.request('/api/state',mode='admin')['bags'] if b['id']==catalogue)
        self.assertNotEqual(bag['status'],'loaded')

    def test_cookie_secret_persists_and_legacy_workspace_is_not_authority(self):
        self.assertNotEqual(self.a.jar['bv_guest'],self.b.jar['bv_guest'])
        before=dict(self.a.jar);self.assertEqual(self.a.boot(),{'guest':True});self.assertEqual(before,self.a.jar)
        self.assert_denied(lambda:self.a.request('/api/state',mode='admin'),401)
        forged=Client(self.gateway);forged.jar['bv_admin']=self.a.jar['bv_guest']
        self.assert_denied(lambda:forged.request('/api/state',mode='admin'),403)
        self.assert_denied(lambda:self.a.request('/api/admin/catalog',self.a.event(images=[photo()]),mode='admin'),401)
        self.assert_denied(lambda:self.a.request('/api/demo/login',{'profile':'staff'}),404)
        self.assert_denied(lambda:self.a.request('/api/session',{},origin='https://evil.test'),403)
    def test_a_b_data_ids_and_private_photos_are_isolated_after_reload(self):
        a=self.save(self.a);b=self.save(self.b)
        for client,own,foreign in ((self.a,a,b),(self.b,b,a)):
            state=client.request('/api/state');self.assertEqual([v['id'] for v in state['bags']],[own])
            self.assert_denied(lambda:client.request('/api/user/bags/'+foreign))
            self.assert_denied(lambda:client.request('/api/user/search',client.event(bag_id=foreign)))
        a_photo=self.a.request('/api/user/bags/'+a)['photos'][0]
        self.assertTrue(self.a.request('/api/photos/'+a_photo).startswith(b'\xff\xd8'))
        self.assert_denied(lambda:self.b.request('/api/photos/'+a_photo))
        self.assert_denied(lambda:self.b.request('/api/photos/'+a_photo+'?mode=admin'),401)
        if not self.cloud_mode:self.gateway=LocalGateway(Store(self.path,engine=TestEngine()))
        else:self.gateway=cloud.SharedStore(TestEngine(),self.remote)
        self.a.gateway=self.gateway;self.b.gateway=self.gateway
        self.assertEqual([v['id'] for v in self.a.request('/api/state')['bags']],[a])
        self.assertEqual([v['id'] for v in self.b.request('/api/state')['bags']],[b])
    def test_query_never_indexes_itself_grouped_candidates_and_selection_does_not_transfer_owner(self):
        personal=self.save(self.a);empty=self.search(self.a,personal);self.assertEqual(empty['candidates'],[])
        catalogue=self.catalog([photo(),photo(),photo()])
        q=self.search(self.a,personal);self.assertEqual(len(q['candidates']),1);self.assertEqual(q['candidates'][0]['bag_id'],catalogue)
        before=copy.deepcopy(self.admin.request('/api/admin/bags/'+catalogue,mode='admin'))
        self.a.request('/api/user/select',self.a.event(query_id=q['id'],catalog_id=catalogue))
        after=self.admin.request('/api/admin/bags/'+catalogue,mode='admin');self.assertEqual(before,after)
        selected=self.a.request('/api/user/queries/'+q['id']);self.assertEqual(selected['selected'],catalogue);self.assertEqual(selected['route']['observations'],[])
        self.assert_denied(lambda:self.b.request('/api/user/queries/'+q['id']))
        self.assert_denied(lambda:self.b.request('/api/user/select',self.b.event(query_id=q['id'],catalog_id=catalogue)))
        self.assert_denied(lambda:self.a.request('/api/user/bags/'+catalogue))
    def test_real_ticket_once_shared_admin_updates_only_owner_and_closed_leaves_queue(self):
        bag_a=self.save(self.a);bag_b=self.save(self.b);qa=self.search(self.a,bag_a);qb=self.search(self.b,bag_b)
        request_a=self.a.event(query_id=qa['id'],description='Black bag')
        ticket=self.a.request('/api/user/tickets',request_a);self.assertEqual(self.a.request('/api/user/tickets',request_a),ticket)
        another=self.search(self.a,bag_a)
        self.assertEqual(self.a.request('/api/user/tickets',self.a.event(query_id=another['id'],description='Again')),ticket)
        self.b.request('/api/user/tickets',self.b.event(query_id=qb['id'],description='Another bag'))
        self.assertEqual(len(self.admin.request('/api/state',mode='admin')['tickets']),2)
        self.assert_denied(lambda:self.b.request('/api/user/tickets/'+ticket['ticket_id']))
        self.assert_denied(lambda:self.b.request('/api/user/tickets',self.b.event(query_id=qa['id'],description='Forged')))
        before_b=self.b.request('/api/state')
        self.admin.request('/api/admin/tickets',self.admin.event(ticket_id=ticket['ticket_id'],kind='claim'),'admin')
        self.assertEqual(self.a.request('/api/user/tickets/'+ticket['ticket_id'])['state'],'working')
        self.assertEqual(before_b['tickets'],self.b.request('/api/state')['tickets'])
        catalogue=self.catalog()
        self.admin.request('/api/admin/tickets',self.admin.event(ticket_id=ticket['ticket_id'],kind='propose',catalog_id=catalogue),'admin')
        proposal=self.a.request('/api/user/tickets/'+ticket['ticket_id']);self.assertEqual(proposal['proposal'],catalogue)
        self.a.request('/api/user/select',self.a.event(query_id=qa['id'],catalog_id=catalogue))
        self.assertEqual(self.a.request('/api/user/tickets/'+ticket['ticket_id'])['state'],'closed')
        active=[t for t in self.admin.request('/api/state',mode='admin')['tickets'] if t['state']!='closed'];self.assertEqual(len(active),1)
    def test_existing_unknown_owner_rows_are_preserved_for_admin_only(self):
        payload={'event_id':'legacy-preserved-one','name':'Existing bag','flight':'BV101','images':[photo()]}
        if self.cloud_mode:
            token=self.gateway.execute('login',payload={'profile':'passenger'})['token']
            bag=self.gateway.execute('register',token,payload)['bag_id']
        else:
            legacy=self.store.session(self.store.login('passenger')['token']);bag=self.store.register(payload,legacy)['bag_id']
        self.assertNotIn(bag,[row['id'] for row in self.a.request('/api/state')['bags']])
        self.assertIn(bag,[row['id'] for row in self.admin.request('/api/state',mode='admin')['bags']])
        self.a.boot()
        if self.cloud_mode:owner=next(row['owner'] for row in self.remote.payload['tables']['bags'] if row['id']==bag)
        else:
            with self.store.db() as db:owner=db.execute('SELECT owner FROM bags WHERE id=?',(bag,)).fetchone()[0]
        self.assertEqual(owner,'p1')
        query=self.search(self.a,self.save(self.a));self.assertNotIn(bag,[c['bag_id'] for c in query['candidates']])

    def test_admin_secret_missing_rotation_and_failed_login_rate_limit(self):
        with patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':''}):
            self.assert_denied(lambda:self.b.login(),503)
            self.assert_denied(lambda:self.admin.request('/api/state',mode='admin'),401)
        for i in range(5):self.assert_denied(lambda:self.b.request('/api/admin/login',{'password':'wrong'}),401)
        self.assert_denied(lambda:self.b.login(),429)
    def test_idempotent_import_and_error_object_is_not_a_candidate(self):
        payload={'source_id':'import-test','name':'Import','origin':'web-demo','content_hash':'hash','images':[photo(),photo()]}
        def apply(value):
            if self.cloud_mode:return self.gateway.execute('offline_catalog_import',payload=value)
            return self.store.catalog_import(value,{'role':'staff','owner':'admin:offline-import'})
        first=apply(payload);second=apply(payload);self.assertEqual(first['bag_id'],second['bag_id']);self.assertTrue(second['duplicate'])
        self.assertEqual(len(self.admin.request('/api/admin/bags/'+first['bag_id'],mode='admin')['photos']),2)
        bad_features=TestEngine().extract(None);bad_features['object_found']=False
        with patch.object(TestEngine,'extract',return_value=bad_features),patch.object(TestEngine,'validate_reference',side_effect=ValueError('not detected')):
            failed=apply({**payload,'source_id':'bad-import'})
        self.assertEqual(failed['status'],'error')
        q=self.search(self.a,self.save(self.a));self.assertEqual([c['bag_id'] for c in q['candidates']],[first['bag_id']])
        self.admin.request('/api/admin/catalog',self.admin.event(bag_id=failed['bag_id'],name='Extra view',images=[photo()]),'admin')
        fixed=self.admin.request('/api/admin/bags/'+failed['bag_id'],mode='admin')['catalog']
        self.assertEqual(fixed['status'],'ready');self.assertEqual(len(fixed['reference_audit']['accepted_photo_ids']),1)
        self.assertEqual(len(fixed['reference_audit']['excluded']),2)
        with patch.object(TestEngine,'validate_reference',side_effect=ValueError('unclassified indexing error')):
            other=apply({**payload,'source_id':'unclassified-error'})
        self.admin.request('/api/admin/catalog',self.admin.event(bag_id=other['bag_id'],name='Extra view',images=[photo()]),'admin')
        self.assertEqual(self.admin.request('/api/admin/bags/'+other['bag_id'],mode='admin')['catalog']['status'],'error')

    def test_reindex_quarantines_only_rejected_views_and_preserves_ids(self):
        payload={'source_id':'repair-test','name':'Repair','content_hash':'same-source','images':[photo(),photo(variant=2)],'files':['front.jpg','side.jpg']}
        engine=self.gateway.engine if self.cloud_mode else self.store.engine
        decoded=[engine.decode(p) for p in payload['images']]
        decoded[1][1]['multiple_objects']=True
        def validate(features):
            if features.get('multiple_objects'):raise ValueError('multiple detections')
        def apply(operation,value):
            if self.cloud_mode:return self.gateway.execute('offline_catalog_'+operation,payload=value)
            return getattr(self.store,'catalog_'+operation)(value,{'role':'staff','owner':'admin:offline-import'})
        unrelated=self.catalog();personal=self.save(self.a)
        before_personal=self.a.request('/api/state')
        with patch.object(TestEngine,'decode',side_effect=decoded),patch.object(TestEngine,'validate_reference',side_effect=validate):
            first=apply('import',payload)
        self.assertEqual(first['status'],'ready');self.assertEqual(len(first['reference_audit']['accepted_photo_ids']),1)
        self.assertEqual(first['reference_audit']['excluded'][0]['file'],'side.jpg')
        self.assertEqual(first['reference_audit']['excluded'][0]['code'],'multiple_objects')
        before=self.admin.request('/api/admin/bags/'+first['bag_id'],mode='admin')
        # Reproduce the old all-or-nothing metadata without changing photographs.
        if self.cloud_mode:
            row=next(r for r in self.remote.payload['tables']['meta'] if r['key']=='catalog:'+first['bag_id'])
            import json
            info=json.loads(row['value']);info.pop('reference_audit');info['status']='error';row['value']=json.dumps(info)
        else:
            with self.store.db() as db:
                info=self.store.get_meta(db,'catalog:'+first['bag_id']);info.pop('reference_audit');info['status']='error';self.store.set_meta(db,'catalog:'+first['bag_id'],info)
        with patch.object(TestEngine,'decode',side_effect=decoded*2),patch.object(TestEngine,'validate_reference',side_effect=validate):
            repaired=apply('reindex',payload);again=apply('reindex',payload)
        self.assertFalse(repaired['duplicate']);self.assertTrue(again['duplicate']);self.assertEqual(repaired['status'],'ready')
        after=self.admin.request('/api/admin/bags/'+first['bag_id'],mode='admin');self.assertEqual(before['photos'],after['photos'])
        after_personal=self.a.request('/api/state')
        before_personal.pop('server_time');after_personal.pop('server_time')
        self.assertEqual(before_personal,after_personal);self.assertTrue(personal)
        unit=cloud.Unit(engine,self.remote.payload) if self.cloud_mode else self.store
        try:
            with unit.db() as db:
                refs=unit.references(db)
                self.assertEqual(sum(b==first['bag_id'] for b,_ in refs),1)
                self.assertEqual(sum(b==unrelated for b,_ in refs),1)
                self.assertEqual(db.execute("SELECT count(*) FROM actions WHERE kind='catalog_reindexed'").fetchone()[0],1)
        finally:
            if self.cloud_mode:unit.connection.close()
        with patch.object(TestEngine,'decode',side_effect=list(reversed(decoded))):
            self.assert_denied(lambda:apply('reindex',{**payload,'images':list(reversed(payload['images']))}),409)

    def test_reindex_extraction_failure_is_atomic(self):
        payload={'source_id':'failed-repair','name':'Repair','content_hash':'same-source','images':[photo(),photo(variant=2)]}
        def apply(operation,value):
            if self.cloud_mode:return self.gateway.execute('offline_catalog_'+operation,payload=value)
            return getattr(self.store,'catalog_'+operation)(value,{'role':'staff','owner':'admin:offline-import'})
        first=apply('import',payload)
        before=self.admin.request('/api/admin/bags/'+first['bag_id'],mode='admin')
        engine=TestEngine();one=engine.decode(photo())
        with patch.object(TestEngine,'decode',side_effect=[one,ValueError('model failed')]):
            self.assert_denied(lambda:apply('reindex',payload),400)
        self.assertEqual(before,self.admin.request('/api/admin/bags/'+first['bag_id'],mode='admin'))
        self.assert_denied(lambda:apply('reindex',{**payload,'content_hash':'different'}),409)
    def test_search_offers_weak_and_full_frame_candidates_without_automatic_selection(self):
        catalogs=[self.catalog() for _ in range(5)]
        own=self.save(self.a)
        ranked=[{'bag_id':b,'score':.7-i*.02} for i,b in enumerate(catalogs)]
        ranked.insert(1,{'bag_id':catalogs[0],'score':.6})
        with patch.object(TestEngine,'retrieve',return_value=('unknown',ranked)):
            query=self.search(self.a,own)
        self.assertEqual([c['bag_id'] for c in query['candidates']],catalogs[:3]);self.assertEqual(query['reason'],'low_similarity')
        self.assertIsNone(query['selected']);self.assertIsNone(query['route'])
        self.assertEqual(query['index']['objects'],5)
        self.a.request('/api/user/select',self.a.event(query_id=query['id'],catalog_id=catalogs[0]))
        for flags,reason in (({'object_found':False},'object_not_found'),({'multiple_objects':True},'multiple_objects')):
            features={**TestEngine().extract(None),**flags}
            with patch.object(TestEngine,'extract',return_value=features):bad=self.save(self.a)
            with patch.object(TestEngine,'retrieve',return_value=('unknown',[{'bag_id':catalogs[0],'score':.99}])):
                query=self.search(self.a,bad)
            self.assertEqual([c['bag_id'] for c in query['candidates']],[] if reason=='multiple_objects' else [catalogs[0]]);self.assertEqual(query['reason'],reason)
            if reason=='multiple_objects':self.assertTrue(query['selection_required'])
            self.assertIsNone(query['selected']);self.assertIsNone(query['route'])

    def test_different_photos_have_server_hashes_and_different_feature_sources(self):
        self.catalog();queries=[]
        # Isolated deterministic test extractor; real DINOv2 is checked separately.
        base_extract=TestEngine().extract
        def extractor(im):
            rgb=im.getpixel((75,80));norm=sum(v*v for v in rgb)**.5
            return {**base_extract(None),'embedding':[v/norm for v in rgb]}
        for color in ('#ff0000','#00ff00','#0000ff'):
            image=photo(color=color)
            with patch.object(TestEngine,'extract',side_effect=extractor):
                bag=self.a.request('/api/user/bags',self.a.event(name='Colour sample',images=[image]))['bag_id']
            with patch.object(TestEngine,'retrieve',return_value=('unknown',[])):query=self.search(self.a,bag)
            self.assertEqual(query['source']['input_sha256'],hashlib.sha256(base64.b64decode(image['data'])).hexdigest())
            self.assertEqual(query['source']['dimension'],3);self.assertAlmostEqual(query['source']['norm'],1)
            self.assertEqual(query['index']['objects'],1);queries.append(query)
        for key in ('input_sha256','feature_sha256','photo_id'):self.assertEqual(len({q['source'][key] for q in queries}),3)
        # Explicit photo IDs cannot point into a different private bag.
        self.assert_denied(lambda:self.a.request('/api/user/search',self.a.event(bag_id=bag,photo_id=queries[0]['source']['photo_id'])),404)

    def test_legacy_real_unknown_candidates_can_be_manually_selected(self):
        catalogue=self.catalog();query=self.search(self.a,self.save(self.a))
        key='query:'+query['id']
        if self.cloud_mode:
            row=next(r for r in self.remote.payload['tables']['meta'] if r['key']==key)
            record=json.loads(row['value']);record['result']='unknown';record['candidates'][0]['score']=.4;row['value']=json.dumps(record)
        else:
            with self.store.db() as db:
                record=self.store.get_meta(db,key);record['result']='unknown';record['candidates'][0]['score']=.4;self.store.set_meta(db,key,record)
        self.assertEqual(self.a.request('/api/user/queries/'+query['id'])['candidates'][0]['score'],.4)
        self.a.request('/api/user/select',self.a.event(query_id=query['id'],catalog_id=catalogue))

    def test_manual_route_wrong_zone_and_fresh_confirmed_recovery(self):
        bag=self.catalog(flight='BV101');query=self.search(self.a,self.save(self.a));self.a.request('/api/user/select',self.a.event(query_id=query['id'],catalog_id=bag))
        route=None
        for zone in ('checkin','sort','b','a','aircraft_a'):
            obs=self.admin.request('/api/admin/observations',self.admin.event(zone=zone,source='upload',image=photo()),'admin')
            pending=self.a.request('/api/user/queries/'+query['id'])['route']['observations'];self.assertFalse(any(o['id']==obs['observation_id'] for o in pending))
            state=self.admin.request('/api/state',mode='admin');identity=next(a for a in state['alerts'] if a['kind']=='identity' and a['observation_id']==obs['observation_id'])
            if zone=='a':self.assert_denied(lambda:self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=route['id']),'admin'),409)
            decision=self.admin.event(kind='confirm',alert_id=identity['id'],bag_id=bag)
            first=self.admin.request('/api/admin/actions',decision,'admin');again=self.admin.request('/api/admin/actions',decision,'admin');self.assertEqual(first['action_id'],again['action_id'])
            state=self.admin.request('/api/state',mode='admin');self.assertEqual(next(a for a in state['alerts'] if a['id']==identity['id'])['state'],'closed')
            if zone=='b':
                route=next(a for a in state['alerts'] if a['kind']=='route');self.assert_denied(lambda:self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=route['id']),'admin'),409)
            if zone=='a':self.admin.request('/api/admin/actions',self.admin.event(kind='restore',alert_id=route['id']),'admin')
        final=self.a.request('/api/user/queries/'+query['id'])['route'];self.assertEqual(final['observations'][0]['zone'],'aircraft_a');self.assertEqual(len(final['observations']),5)
        self.assertTrue(all(a['state']=='closed' for a in final['alerts'] if a['kind']=='route'))


class SharedProductTests(ProductTests):cloud_mode=True
