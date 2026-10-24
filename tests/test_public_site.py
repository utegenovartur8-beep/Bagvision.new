"""Pilot contacts use existing persistence/auth; all writes isolated from real data."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

from backend.main import Handler
from backend.service import LocalGateway
from backend.store import Store, DomainError
from tests.test_bagvision import FakeSocket
from tests.test_neural_engine import TestEngine
from tests.test_product import Client
from tests.test_shared_store import Remote, cloud


def lead(**changes):
    return {'event_id':str(uuid.uuid4()),'name':'Тестовый участник','contact':'test@example.org',
            'organization':'Тестовый оператор','comment':'Один участок, четыре недели',**changes}


class PublicSiteTests(unittest.TestCase):
    def test_contacts_persist_are_private_and_idempotent_in_both_stores(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
            path=Path(folder)/'test.sqlite3'
            remote=Remote()
            for shared in (False,True):
                with self.subTest(shared=shared):
                    gateway=cloud.SharedStore(TestEngine(),remote) if shared else LocalGateway(Store(path,engine=TestEngine()))
                    visitor,admin=Client(gateway),Client(gateway)
                    payload=lead()
                    result=visitor.request('/api/pilot-requests',payload)
                    self.assertTrue(result['saved'])
                    self.assertEqual(visitor.request('/api/pilot-requests',payload),result)
                    with self.assertRaises(DomainError) as conflict:visitor.request('/api/pilot-requests',{**payload,'name':'Другой контакт'})
                    self.assertEqual(conflict.exception.status,409)
                    with self.assertRaises(DomainError):visitor.request('/api/admin/pilot-requests')
                    visitor.boot()
                    with self.assertRaises(DomainError):visitor.request('/api/admin/pilot-requests',mode='admin')
                    self.assertNotIn('test@example.org',json.dumps(visitor.request('/api/state')))
                    admin.boot();admin.login()
                    saved=admin.request('/api/admin/pilot-requests')['requests']
                    self.assertEqual(len(saved),1);self.assertEqual(saved[0]['contact'],payload['contact'])
                    self.assertEqual(admin.request('/api/state',mode='admin')['bags'],[])
                    if shared:fresh=cloud.SharedStore(TestEngine(),remote)
                    else:fresh=LocalGateway(Store(path,engine=TestEngine()))
                    reader=Client(fresh);reader.boot();reader.login()
                    self.assertEqual(reader.request('/api/admin/pilot-requests')['requests'],saved)
                    admin.request('/api/admin/logout',{},'admin')
                    with self.assertRaises(DomainError):admin.request('/api/admin/pilot-requests')

    def test_validation_origin_and_storage_failure_never_report_success(self):
        with tempfile.TemporaryDirectory() as folder:
            gateway=LocalGateway(Store(Path(folder)/'test.sqlite3',engine=TestEngine()))
            client=Client(gateway)
            for fields in ({'name':' '},{'contact':'nobody'},{'contact':None},{'organization':'x'*161},
                           {'comment':'x'*1001},{'event_id':'bad'},{'name':['injection']}):
                with self.subTest(fields=fields),self.assertRaises(DomainError):client.request('/api/pilot-requests',lead(**fields))
            with self.assertRaises(DomainError) as origin:client.request('/api/pilot-requests',lead(),origin='https://another.test')
            self.assertEqual(origin.exception.status,403)
            remote=Remote();remote.commit_then_disconnect=True
            cloud_client=Client(cloud.SharedStore(TestEngine(),remote));payload=lead()
            with self.assertRaises(DomainError):cloud_client.request('/api/pilot-requests',payload)
            result=cloud_client.request('/api/pilot-requests',payload)
            self.assertTrue(result['saved'])
            records=[r for r in remote.payload['tables']['meta'] if r['key'].startswith('pilot-request:')]
            self.assertEqual(len(records),1,'Lost acknowledgement and retry must not duplicate contacts')

    def test_public_static_routes_and_concept_are_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.sqlite3',engine=TestEngine())
            with store.db() as db:before=[tuple(r) for r in db.execute('SELECT * FROM meta')]
            for path,marker in [('/',b'pilot-form'),('/about',b'pilot-form'),('/prototype',b'/camera.js'),('/index.html',b'/app.js'),('/concept',b'data-concept-stage'),('/pilot-requests',b'inbox-list')]:
                socket=FakeSocket(f'GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n'.encode())
                Handler(socket,('127.0.0.1',0),SimpleNamespace(store=store))
                headers,body=bytes(socket.output).split(b'\r\n\r\n',1)
                self.assertIn(b'200',headers.splitlines()[0]);self.assertIn(marker,body)
            with store.db() as db:self.assertEqual(before,[tuple(r) for r in db.execute('SELECT * FROM meta')])
            script=(Path(__file__).resolve().parents[1]/'frontend/concept.js').read_text()
            self.assertNotIn('fetch(',script)
