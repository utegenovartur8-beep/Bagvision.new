"""Landing deployment isolation and existing durable lead contract, no live writes."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tomllib
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LandingPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.publisher = load('landing_publish', ROOT / 'deploy/landing/publish.py')
        cls.files = cls.publisher.prepare()
        sys.path.insert(0, str(cls.publisher.SOURCE))
        cls.site = load('landing_app_test', cls.publisher.SOURCE / 'app.py')

    def test_bundle_is_separate_and_allowlisted(self):
        paths = {str(p.relative_to(self.publisher.SOURCE)) for p in self.files}
        self.assertNotIn('frontend/index.html', paths)
        self.assertFalse(any(p.endswith(('.sqlite3', '.env')) or p.startswith('models/') for p in paths))
        self.assertFalse(any('torch' in line for line in (self.publisher.SOURCE / 'requirements.txt').read_text().splitlines()))
        for name in ('landing.html', 'concept.html', 'pilot-requests.html'):
            html = (self.publisher.SOURCE / 'frontend' / name).read_text()
            self.assertIn(self.publisher.PROTOTYPE, html)
            self.assertNotIn('href="/prototype"', html)
        self.assertIn('landing-admin-login', (self.publisher.SOURCE / 'frontend/pilot-requests.html').read_text())
        self.assertNotEqual(self.publisher.NAME, 'bagvision-neural-preview')

    def test_vercel_project_declares_all_runtime_dependencies(self):
        source = self.publisher.SOURCE
        project = tomllib.loads((source / 'pyproject.toml').read_text())
        requirements = (source / 'requirements.txt').read_text().splitlines()
        self.assertEqual(project['project']['dependencies'], requirements)
        self.assertEqual(requirements, ['fastapi==0.117.1', 'numpy==2.2.6', 'Pillow==11.3.0'])
        self.assertFalse(project['tool']['uv']['package'])
        files = {p.name for p in self.files}
        self.assertTrue({'pyproject.toml', 'requirements.txt', 'app.py', 'vercel.json'}.issubset(files))
        config = json.loads((source / 'vercel.json').read_text())
        self.assertEqual(config['functions']['app.py']['includeFiles'], 'frontend/**')
        for name in ('site.css', 'site.js', 'economics.js', 'backpack.jpg', 'example-query.jpg', 'example-reference.jpg'):
            self.assertTrue((source / 'frontend/assets' / name).is_file())
        self.assertFalse((source / 'frontend/public').exists())

    def test_pages_and_existing_lead_contract_with_isolated_remote(self):
        from fastapi.testclient import TestClient
        from supabase_store import Unit
        unit = Unit(self.site.MetadataEngine())
        initial = unit.dump()
        unit.connection.close()

        class Remote:
            def __init__(self):
                self.payload, self.revision = copy.deepcopy(initial), 1
                self.down = False

            def rpc(self, operation, payload=None):
                if self.down:
                    raise RuntimeError('private diagnostic must never be exposed')
                if operation == 'bagvision_load_v1':
                    return {'schema_version': 1, 'revision': self.revision, 'payload': copy.deepcopy(self.payload)}
                if operation == 'bagvision_commit_v1':
                    assert payload['expected_revision'] == self.revision
                    self.payload = copy.deepcopy(payload['new_payload'])
                    self.revision += 1
                    return {}
                raise AssertionError(operation)

        remote = Remote()
        client = TestClient(self.site.app, base_url='https://landing.test')
        with patch.object(self.site, 'Supabase', return_value=remote), patch.dict(os.environ, BAGVISION_ADMIN_PASSWORD='test-only-secret-123456'):
            for path in ('/', '/about/', '/concept', '/concept/', '/public/example-query.jpg', '/public/site.css'):
                self.assertEqual(client.get(path).status_code, 200, path)
            self.assertEqual(client.get('/prototype', follow_redirects=False).headers['location'], self.publisher.PROTOTYPE)
            for path in ('/backend/store.py', '/frontend/landing.html', '/api/user/search', '/api/admin/catalog'):
                self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.get('/api/admin/pilot-requests').status_code, 401)
            payload = {'event_id': str(uuid.uuid4()), 'name': 'Тестовая организация', 'contact': 'test@example.invalid'}
            self.assertEqual(client.post('/api/pilot-requests', json=payload, headers={'origin': 'https://other.test'}).status_code, 403)
            self.assertEqual(client.post('/api/pilot-requests', json={}).status_code, 400)
            first = client.post('/api/pilot-requests', json=payload)
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.json()['saved'])
            self.assertEqual(client.post('/api/pilot-requests', json=payload).json(), first.json())
            self.assertEqual(client.post('/api/pilot-requests', json={**payload, 'name': 'Другое имя'}).status_code, 409)
            for table in initial['tables']:
                if table != 'meta':
                    self.assertEqual(remote.payload['tables'][table], initial['tables'][table], table)
            before_meta = {r['key']: r['value'] for r in initial['tables']['meta']}
            after_meta = {r['key']: r['value'] for r in remote.payload['tables']['meta']}
            self.assertTrue(all(after_meta[key] == value for key, value in before_meta.items()))
            self.assertTrue(all(key.startswith('pilot-') for key in after_meta.keys() - before_meta.keys()))
            self.assertEqual(client.post('/api/session', json={}).status_code, 200)
            self.assertEqual(client.post('/api/admin/login', json={'password': 'wrong'}).status_code, 401)
            self.assertEqual(client.post('/api/admin/login', json={'password': 'test-only-secret-123456'}).status_code, 200)
            records = client.get('/api/admin/pilot-requests').json()['requests']
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['contact'], payload['contact'])
            client.post('/api/admin/logout', json={})
            self.assertEqual(client.get('/api/admin/pilot-requests').status_code, 401)
            remote.down = True
            failed = client.post('/api/pilot-requests', json=payload)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn('saved', failed.json())
            self.assertNotIn('private diagnostic', failed.text)


if __name__ == '__main__':
    unittest.main()
