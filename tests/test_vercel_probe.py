"""Paid-plan guards, project isolation and fail-closed neural execution."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location('vercel_probe_' + name, ROOT / 'deploy/vercel-probe' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class VercelProbeTests(unittest.TestCase):
    def test_production_admin_secret_presence_is_checked_without_decryption(self):
        deploy = load('deploy')
        class API:
            def __init__(self, entries): self.entries, self.call_args = entries, None
            def call(self, method, path, payload=None, **kwargs):
                self.call_args = (method, path, payload, kwargs)
                return {'envs': self.entries}
        secret={'key':'BAGVISION_ADMIN_PASSWORD','target':['production'],'type':'encrypted','value':'must-not-be-read'}
        api=API([secret])
        output=io.StringIO()
        with redirect_stdout(output): deploy.require_production_admin_password(api,'prj-test')
        self.assertIn('value hidden',output.getvalue())
        self.assertNotIn('must-not-be-read',output.getvalue())
        self.assertEqual(api.call_args[0:2],('GET','/v10/projects/prj-test/env?decrypt=false'))
        for entries in ([],[{'key':'BAGVISION_ADMIN_PASSWORD','target':['preview']}],
                        [{'key':'BAGVISION_ADMIN_PASSWORD','target':['production'],'gitBranch':'main'}]):
            with self.subTest(entries=entries), self.assertRaisesRegex(RuntimeError,'Nothing deployed'):
                deploy.require_production_admin_password(API(entries),'prj-test')

    def test_admin_verification_uses_hidden_input_and_rejects_short_password(self):
        deploy=load('deploy')
        class Terminal:
            def isatty(self): return True
        with patch.object(deploy.sys,'stdin',Terminal()),patch.object(deploy.getpass,'getpass',return_value='not-a-real-password'):
            self.assertEqual(deploy.prompt_admin_password(),'not-a-real-password')
        with patch.object(deploy.sys,'stdin',Terminal()),patch.object(deploy.getpass,'getpass',return_value='short'):
            with self.assertRaisesRegex(RuntimeError,'Nothing deployed'):
                deploy.prompt_admin_password()

    def test_only_verified_hobby_is_allowed(self):
        deploy = load('deploy')
        deploy.require_hobby({'billing': {'plan': 'hobby'}})
        for billing in ({}, {'plan': 'pro'}, {'plan': 'enterprise'},
                        {'plan': 'hobby', 'trial': True}, {'plan': 'pro', 'trial': True},
                        {'plan': 'hobby', 'status': 'trialing'}):
            with self.subTest(billing=billing), self.assertRaises(RuntimeError):
                deploy.require_hobby({'billing': billing})

    def test_existing_unowned_project_is_never_modified(self):
        deploy = load('deploy')
        class API:
            team_id = 'team-test'
            def __init__(self):
                self.calls = []
            def call(self, method, path, payload=None, **kwargs):
                self.calls.append(method)
                return {'name': deploy.NAME, 'id': 'existing-project'}
        api = API()
        with tempfile.TemporaryDirectory() as folder, patch.object(deploy, 'STATE', Path(folder) / 'absent.json'):
            with self.assertRaises(RuntimeError):
                deploy.ensure_project(api)
        self.assertEqual(api.calls, ['GET'])

    def test_existing_project_and_domain_are_verified_without_settings_changes(self):
        deploy = load('deploy')
        class API:
            team_id = 'team-test'
            def __init__(self):
                self.calls = []
            def call(self, method, path, payload=None, **kwargs):
                self.calls.append((method, path, payload, kwargs['stage']))
                if path.endswith('/domains'):
                    return {'domains': [{'name': 'bagvision-neural-preview.vercel.app'}]}
                return {'name': deploy.NAME, 'id': 'prj-new-probe'}
        api = API()
        with tempfile.TemporaryDirectory() as folder, patch.object(deploy, 'STATE', Path(folder) / 'state.json'):
            deploy.STATE.write_text(json.dumps({'team_id': 'team-test', 'project_id': 'prj-new-probe'}))
            deploy.ensure_project(api)
            self.assertEqual(json.loads(deploy.STATE.read_text()),
                             {'team_id': 'team-test', 'project_id': 'prj-new-probe'})
        self.assertEqual([call[0] for call in api.calls], ['GET', 'GET'])
        self.assertEqual(api.calls[1][1], '/v9/projects/prj-new-probe/domains')

    def test_missing_project_is_not_created(self):
        deploy = load('deploy')
        api = deploy.API('dummy')
        with tempfile.TemporaryDirectory() as folder, patch.object(deploy, 'STATE', Path(folder) / 'absent'), \
                patch.object(api, 'call', side_effect=deploy.ApiError(404)) as call:
            with self.assertRaisesRegex(RuntimeError, 'No new project'):
                deploy.ensure_project(api)
        self.assertEqual(call.call_count, 1)

    def test_lookup_http_error_exposes_only_safe_diagnostic_fields(self):
        deploy = load('deploy')
        token = 'test-only-sensitive-token'
        error = {'error': {'code': 'bad_request', 'message': f'Invalid resourceConfig; token={token}',
                           'authorization': 'Bearer should-not-be-printed'},
                 'request': {'headers': {'Authorization': 'Bearer another-hidden-value'}},
                 'unrelated': 'not-for-output'}
        failed = urllib.error.HTTPError('https://api.vercel.com', 400, '', {},
                                        io.BytesIO(json.dumps(error).encode()))
        api = deploy.API(token)
        api.team_id = 'team-test'
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, patch.object(deploy, 'STATE', Path(folder) / 'absent'), \
                patch.object(deploy.urllib.request, 'urlopen', side_effect=failed), redirect_stdout(output):
            with self.assertRaises(deploy.ApiError) as caught:
                deploy.ensure_project(api)
        diagnostic = json.loads(str(caught.exception))
        self.assertEqual(set(diagnostic), {'stage', 'http_status', 'error'})
        self.assertEqual(diagnostic['stage'], 'project.lookup')
        self.assertEqual(diagnostic['http_status'], 400)
        self.assertEqual(diagnostic['error']['code'], 'bad_request')
        self.assertIn('Invalid resourceConfig', diagnostic['error']['message'])
        combined = output.getvalue() + str(caught.exception)
        for secret in (token, 'should-not-be-printed', 'another-hidden-value', 'not-for-output', 'Authorization'):
            self.assertNotIn(secret, combined)

    def test_non_json_error_body_is_not_printed(self):
        deploy = load('deploy')
        failed = urllib.error.HTTPError('https://api.vercel.com', 502, '', {},
                                        io.BytesIO(b'<html>private response content</html>'))
        with patch.object(deploy.urllib.request, 'urlopen', side_effect=failed):
            with self.assertRaises(deploy.ApiError) as caught:
                deploy.API('dummy').call('GET', '/v9/projects/test', stage='project.lookup')
        diagnostic = json.loads(str(caught.exception))
        self.assertEqual(diagnostic['error'], {'code': None, 'message': None})
        self.assertNotIn('private response', str(caught.exception))

    def test_error_message_redacts_echoed_authorization(self):
        deploy = load('deploy')
        value = deploy.safe_error_field('Invalid token: secret-value; Authorization: Bearer hidden-value\nnext')
        self.assertNotIn('secret-value', value)
        self.assertNotIn('hidden-value', value)
        self.assertNotIn('\n', value)

    def test_upload_contains_only_allowlisted_probe_files(self):
        deploy = load('deploy')
        with tempfile.TemporaryDirectory() as folder:
            files = deploy.prepare_sources(Path(folder) / 'source')
        names = {item['file'] for item in files}
        self.assertEqual(names, {'vercel.json', 'requirements.txt', '.python-version', 'app.py',
                                 'inference.py', 'gallery.py', 'download_weights.py', 'backend/__init__.py',
                                 'backend/engines.py', 'backend/vision.py', 'backend/store.py', 'backend/product.py', 'backend/service.py', 'pitch_api.py', 'supabase_store.py', 'media_access.py',
                                 'frontend/index.html', 'frontend/camera.js', 'frontend/region.js', 'frontend/app.js', 'frontend/style.css', 'frontend/favicon.svg',
                                 'web/index.html', 'web/style.css', 'web/demo.js', 'backend/public_site.py'} | {'frontend/'+name for name in __import__('backend.public_site',fromlist=['PUBLIC_FILES']).PUBLIC_FILES.values()})
        self.assertFalse(any(name.startswith(('data/', 'models/', '.vercel/')) for name in names))
        config = json.loads((ROOT / 'deploy/vercel-probe/vercel.json').read_text())
        self.assertEqual(config['framework'], 'fastapi')
        self.assertEqual(config['functions']['app.py']['maxDuration'], 300)

    def test_failed_migration_gate_prevents_any_vercel_mutation(self):
        deploy = load('deploy')
        from unittest.mock import MagicMock
        response = MagicMock()
        with patch.object(deploy.urllib.request, 'urlopen', return_value=response), \
                patch.object(deploy, 'migration_preflight', side_effect=RuntimeError('migration missing')), \
                patch.object(deploy, 'API') as api:
            with self.assertRaisesRegex(RuntimeError, 'migration missing'):
                deploy.main()
        api.assert_not_called()

    def test_invalid_jpeg_does_not_load_model(self):
        inference = load('inference')
        for raw in (b'', b'not a jpeg'):
            with self.assertRaises(inference.InvalidJPEG):
                inference.process_jpeg(raw)
        self.assertIsNone(inference._engine)

    def test_png_cannot_be_disguised_as_jpeg(self):
        inference = load('inference')
        out = io.BytesIO()
        Image.new('RGB', (10, 10)).save(out, 'PNG')
        with self.assertRaises(inference.InvalidJPEG):
            inference.process_jpeg(out.getvalue())

    def test_neural_load_failure_does_not_fall_back_or_cache(self):
        inference = load('inference')
        out = io.BytesIO()
        Image.new('RGB', (10, 10)).save(out, 'JPEG')
        with patch('backend.engines.NeuralEngine', side_effect=RuntimeError('weights missing')):
            with self.assertRaisesRegex(RuntimeError, 'weights missing'):
                inference.process_jpeg(out.getvalue())
        self.assertIsNone(inference._engine)

    def test_remote_verification_refuses_existing_site(self):
        deploy = load('deploy')
        for url in ('https://asia-geography-trainer.vercel.app', 'https://bagvision.onrender.com',
                    'http://new.vercel.app'):
            with self.assertRaises(RuntimeError):
                deploy.verify(url)


if __name__ == '__main__':
    unittest.main()
