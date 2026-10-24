"""Presentation workspace and reversible cleanup; never touches actual cloud/data."""
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from backend.store import Store, DomainError
from tests.test_bagvision import http, photo
from tests.test_neural_engine import TestEngine
from tests.test_shared_store import cloud, Remote
from tools.workspace_data import clear_sqlite, restore_sqlite, clear_cloud, restore_cloud, verify


class WorkspaceTests(unittest.TestCase):
    def test_empty_start_restart_and_single_server_created_session(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fresh.sqlite3'
            from tests.test_product import Client
            from backend.service import LocalGateway
            for _ in range(3):
                store=Store(path,engine=TestEngine());client=Client(LocalGateway(store));client.boot()
                self.assertEqual(client.request('/api/state')['bags'],[])
                with store.db() as db:self.assertFalse(store.get_meta(db,'demo')['running'])
                for endpoint in ['/api/demo','/api/demo/login','/api/reset']:
                    with self.assertRaises(DomainError):client.request(endpoint,{'command':'reset'})

    def test_publication_gate_rejects_old_catalog_without_modifying_it(self):
        import importlib.util
        root=Path(__file__).resolve().parents[1]
        spec=importlib.util.spec_from_file_location('workspace_deploy',root/'deploy/vercel-probe/deploy.py')
        deploy=importlib.util.module_from_spec(spec);spec.loader.exec_module(deploy)
        loaded={'schema_version':1,'payload':{'tables':{'bags':[{'owner':'p1','demo':0}]}}}
        before=copy.deepcopy(loaded)
        deploy.ensure_workspace_ready(loaded)
        self.assertEqual(loaded,before)
        deploy.ensure_workspace_ready({'schema_version':1,'payload':None})
        deploy.ensure_workspace_ready({'schema_version':1,'payload':{'tables':{'bags':[{'owner':'presentation','demo':0}]}}})

    def test_even_explicit_basic_mode_cannot_skip_workspace_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'basic.sqlite3')
            session=store.session(store.login('workspace')['token'])
            bag=store.register({'event_id':'basic-register','name':'Test','flight':'BV101','images':[photo()]},session)['bag_id']
            result=store.observe({'event_id':'basic-observe','zone':'checkin','source':'upload','image':photo()},session)
            self.assertEqual(result['result'],'ambiguous')
            self.assertEqual(result['candidates'][0]['bag_id'],bag)
            self.assertIsNone(store.snapshot(session)['bags'][0]['last'])

    def test_cloud_bootstrap_empty_and_no_pending_synthetic_uploads(self):
        remote=Remote()
        store=cloud.SharedStore(TestEngine(),remote,workspace_only=True)
        token=store.execute('workspace_login')['token']
        for restart in range(3):
            state=cloud.SharedStore(TestEngine(),remote).execute('snapshot',token)
            self.assertEqual(state['bags'],[])
            self.assertEqual(state['observations'],[])
            self.assertEqual(remote.objects,{})
        legacy=cloud.SharedStore(TestEngine(),remote).execute('login',payload={'profile':'staff'})['token']
        with self.assertRaises(DomainError): store.execute('snapshot',legacy)

    def test_confirm_unknown_complete_own_tasks_route_stays_open_and_no_clock_alert(self):
        remote=Remote();store=cloud.SharedStore(TestEngine(),remote)
        token=store.execute('workspace_login')['token']
        bag=store.execute('register',token,{'event_id':'workspace-register','flight':'BV101','name':'Real test','images':[photo()]})['bag_id']
        pending=store.execute('observe',token,{'event_id':'workspace-wrong-zone','zone':'b','source':'upload','image':photo()})
        state=store.execute('snapshot',token)
        self.assertIsNone(state['bags'][0]['last'])
        identity=next(a for a in state['alerts'] if a['observation_id']==pending['observation_id'])
        decision={'event_id':'workspace-confirm','kind':'confirm','alert_id':identity['id'],'bag_id':bag}
        first=store.execute('perform',token,decision)
        self.assertEqual(store.execute('perform',token,decision)['action_id'],first['action_id'])
        state=store.execute('snapshot',token)
        self.assertEqual(next(a for a in state['alerts'] if a['id']==identity['id'])['state'],'closed')
        route=next(a for a in state['alerts'] if a['kind']=='route')
        self.assertEqual(route['state'],'open')
        with self.assertRaises(DomainError):
            store.execute('perform',token,{'event_id':'workspace-early-restore','kind':'restore','alert_id':route['id']})
        unknown=store.execute('observe',token,{'event_id':'workspace-unknown','zone':'checkin','source':'upload','image':photo()})
        identity=next(a for a in store.execute('snapshot',token)['alerts'] if a['observation_id']==unknown['observation_id'])
        store.execute('perform',token,{'event_id':'workspace-reject','kind':'unknown','alert_id':identity['id']})
        state=store.execute('snapshot',token)
        rejected=next(o for o in state['observations'] if o['id']==unknown['observation_id'])
        self.assertEqual((rejected['result'],rejected['bag_id']),('rejected',None))
        self.assertEqual(state['bags'][0]['last']['zone'],'b')
        self.assertEqual(next(a for a in state['alerts'] if a['id']==identity['id'])['state'],'closed')
        with patch('backend.store.time.time',return_value=state['server_time']+500):
            self.assertFalse(any(a['kind']=='delay' for a in store.execute('snapshot',token)['alerts']))


class CleanupTests(unittest.TestCase):
    def setUp(self):
        # Keep backups under ignored project data, exactly as the administrative tool requires.
        from backend.main import ROOT
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'data',prefix='cleanup-test-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def test_sqlite_verified_full_photos_backup_clear_restart_restore(self):
        path=self.root/'test.sqlite3'
        store=Store(path,engine=TestEngine(),seed_demo=True)
        before=store.snapshot(store.session(store.login('workspace')['token']))
        folder,counts=clear_sqlite(path,self.root/'backups')
        self.assertEqual(counts['bags'],5)
        verify(folder,'sqlite')
        for _ in range(2):
            fresh=Store(path,engine=TestEngine())
            self.assertEqual(fresh.snapshot(fresh.session(fresh.login('workspace')['token']))['bags'],[])
        restore_sqlite(path,folder,self.root/'backups')
        restored=Store(path,engine=TestEngine())
        state=restored.snapshot(restored.session(restored.login('workspace')['token']))
        self.assertEqual([b['id'] for b in state['bags']],[b['id'] for b in before['bags']])
        self.assertTrue(restored.photo(state['bags'][0]['photos'][0],restored.session(restored.login('workspace')['token'])).startswith(b'\xff\xd8'))
        with (folder/'state.sqlite3').open('ab') as file:file.write(b'changed')
        with self.assertRaises(ValueError):verify(folder,'sqlite')

    def populated_cloud(self):
        remote=Remote();remote.url='https://test.invalid';remote.bucket='bag-photos'
        store=cloud.SharedStore(TestEngine(),remote)
        token=store.execute('workspace_login')['token']
        store.execute('register',token,{'event_id':'cleanup-register','name':'Test','flight':'BV101','images':[photo()]})
        return remote

    def test_cloud_backup_photos_clear_retain_objects_restore_and_empty_restart(self):
        remote=self.populated_cloud();original=copy.deepcopy(remote.payload);objects=dict(remote.objects)
        folder,counts=clear_cloud(remote,self.root/'backups')
        self.assertEqual(counts['bags'],1)
        self.assertEqual(remote.objects,objects)
        self.assertEqual(remote.payload['tables']['bags'],[])
        worker=cloud.SharedStore(TestEngine(),remote)
        token=worker.execute('workspace_login')['token']
        self.assertEqual(worker.execute('snapshot',token)['bags'],[])
        manifest=verify(folder,'cloud')
        self.assertTrue(manifest['photos'])
        restore_cloud(remote,folder,self.root/'backups')
        self.assertEqual(remote.payload,original)
        self.assertEqual(remote.objects,objects)

    def test_cloud_missing_photo_or_cas_conflict_never_clears(self):
        remote=self.populated_cloud();original=copy.deepcopy(remote.payload)
        with patch.object(remote,'download',side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError):clear_cloud(remote,self.root/'backups')
        self.assertEqual(remote.payload,original)
        rpc=remote.rpc
        def conflict(name,payload=None):
            if name=='bagvision_commit_v1':raise cloud.Conflict()
            return rpc(name,payload)
        with patch.object(remote,'rpc',side_effect=conflict):
            with self.assertRaises(cloud.Conflict):clear_cloud(remote,self.root/'backups')
        self.assertEqual(remote.payload,original)
