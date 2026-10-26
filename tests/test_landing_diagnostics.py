"""Safe diagnostics and publication retry isolation; no real cloud requests."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('landing_diagnostic_publisher', ROOT / 'deploy/landing/publish.py')
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
diag = publisher.diag


class LandingDiagnosticTests(unittest.TestCase):
    def test_errors_keep_stage_and_status_without_remote_secrets(self):
        secret = 'SECRET-that-must-never-be-logged'
        cases = [
            (urllib.error.HTTPError('https://example.invalid/' + secret, 403, secret, {}, io.BytesIO(json.dumps({'error': {'code': secret, 'message': secret}}).encode())), 'HTTP 403'),
            (urllib.error.HTTPError('https://example.invalid', 500, secret, {'x-vercel-error': 'FUNCTION_INVOCATION_FAILED'}, io.BytesIO(secret.encode())), 'FUNCTION_INVOCATION_FAILED'),
            (KeyError(secret), 'структура'),
            (RuntimeError(secret), 'Неожиданная ошибка'),
        ]
        with tempfile.TemporaryDirectory() as folder, patch.object(diag, 'JOURNAL', Path(folder) / 'status.json'):
            for exc, expected in cases:
                out = io.StringIO()
                with redirect_stdout(out), self.assertRaises(diag.Failure):
                    with diag.stage('test.safe_stage'):
                        raise exc
                combined = out.getvalue() + diag.JOURNAL.read_text()
                self.assertIn('test.safe_stage', combined)
                self.assertIn(expected, combined)
                self.assertNotIn(secret, combined)

    def test_supabase_preserves_http_status_and_missing_rpc_code(self):
        error = urllib.error.HTTPError('https://example.invalid', 404, 'PRIVATE', {}, io.BytesIO(b'{"code":"PGRST202","message":"PRIVATE"}'))
        out = io.StringIO()
        publisher.prepare()
        with patch.object(publisher.urllib.request, 'urlopen', side_effect=error), redirect_stdout(out), self.assertRaises(diag.Failure) as caught:
            publisher.check_supabase({'SUPABASE_URL': 'https://example.invalid', 'SUPABASE_SECRET_KEY': 'PRIVATE'})
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(caught.exception.code, 'PGRST202')
        self.assertIn('supabase.authorization_and_migration', out.getvalue())
        self.assertNotIn('PRIVATE', out.getvalue())

    def test_supabase_preflight_is_read_only_and_checks_existing_meta(self):
        publisher.prepare()
        calls = []
        tables = {name: [] for name in ('meta', 'sessions', 'bags', 'photos', 'flights', 'zones', 'observations', 'alerts', 'actions')}

        def respond(request, timeout=60):
            path = publisher.urllib.parse.urlsplit(request.full_url).path
            calls.append((request.method, path))
            if path.endswith('/bagvision_status_v1'):
                return {'migration': 'bagvision-shared-v1'}
            if path.endswith('/bucket/bag-photos'):
                return {'public': False}
            if path.endswith('/bagvision_load_v1'):
                return {'schema_version': 1, 'payload': {'format': 'bagvision-store-v1', 'tables': tables}}
            self.fail('Unexpected persistence operation')

        with patch.object(diag, 'request_json', side_effect=respond), redirect_stdout(io.StringIO()):
            publisher.check_supabase({'SUPABASE_URL': 'https://example.invalid', 'SUPABASE_SECRET_KEY': 'test-only-key'})
        self.assertEqual(calls, [('POST', '/rest/v1/rpc/bagvision_status_v1'), ('GET', '/storage/v1/bucket/bag-photos'), ('POST', '/rest/v1/rpc/bagvision_load_v1')])

    def test_existing_project_and_deployment_are_inventoried_without_writes(self):
        calls = []

        class API:
            team = 'test-team'

            def call(self, method, path, payload=None, **kwargs):
                calls.append((method, path))
                if path == '/v2/user':
                    return {'user': {'id': 'test-user'}}
                if path == '/v2/teams/test-team':
                    return {'billing': {'plan': 'hobby'}}
                if path.startswith('/v9/projects/'):
                    return {'id': 'landing-test-project', 'name': publisher.NAME}
                if path.startswith('/v6/deployments?'):
                    return {'deployments': [{'uid': 'landing-test-deployment', 'state': 'READY'}]}
                if path.endswith('/env?decrypt=false'):
                    return {'envs': []}
                raise AssertionError(path)

        with tempfile.TemporaryDirectory() as folder, patch.object(publisher, 'STATE', Path(folder) / 'project.json'), redirect_stdout(io.StringIO()):
            publisher.STATE.write_text(json.dumps({'project_id': 'landing-test-project', 'team_id': 'test-team'}))
            project, deployment = publisher.inspect_vercel(API())
            self.assertEqual(project['id'], 'landing-test-project')
            self.assertEqual(deployment['uid'], 'landing-test-deployment')
            self.assertTrue((Path(folder) / 'deployment.json').exists())
        self.assertTrue(all(method == 'GET' for method, _ in calls))

    def test_publish_resume_never_creates_project_deployment_or_updates_env(self):
        calls = []

        class API:
            def call(self, method, path, payload=None, **kwargs):
                calls.append(method)
                if path.endswith('/domains'):
                    return {'domains': [{'name': 'bagvision-landing.vercel.app'}]}
                if path.startswith('/v4/aliases/'):
                    return {'deployment': {'id': 'existing-deployment'}}
                return {'readyState': 'READY', 'target': 'production', 'url': 'test-landing.vercel.app'}

        with tempfile.TemporaryDirectory() as folder, patch.object(publisher, 'STATE', Path(folder) / 'project.json'), \
                patch.object(publisher, 'credentials', return_value=API()), \
                patch.object(publisher, 'inspect_vercel', return_value=({'id': 'landing', 'name': publisher.NAME, '_landing_environment_ready': True}, {'uid': 'existing-deployment'})), \
                patch.object(publisher, 'hidden', return_value='test-value-at-least-12'), \
                patch.object(publisher, 'check_supabase'), \
                patch.object(publisher, 'verify', side_effect=diag.Failure('Runtime failed', 500)), \
                redirect_stdout(io.StringIO()), self.assertRaises(diag.Failure):
            publisher.publish([])
        self.assertEqual(calls, ['GET', 'GET', 'GET'])

    def test_diagnose_continues_supabase_and_https_after_vercel_denial(self):
        with patch.object(publisher, 'credentials', side_effect=diag.Failure('Denied', 401)), \
                patch.object(publisher, 'hidden', return_value='test-only-value'), \
                patch.object(publisher, 'check_supabase') as storage, \
                patch.object(publisher, 'probe_public', return_value=False) as probe, \
                redirect_stdout(io.StringIO()), self.assertRaises(diag.Failure):
            publisher.diagnose()
        storage.assert_called_once()
        probe.assert_called_once()

    def test_redeploy_creates_one_deployment_in_existing_project_and_reuses_identical_bundle(self):
        calls = []

        class API:
            def call(self, method, path, payload=None, **kwargs):
                calls.append((method, path, payload))
                if path.startswith('/v2/teams/'):
                    return {'billing': {'plan': 'hobby'}}
                if method == 'POST' and path == '/v13/deployments':
                    self_payload = payload
                    assert self_payload['project'] == 'existing-landing'
                    assert self_payload['name'] == 'bagvision-landing'
                    assert self_payload['meta']['bagvisionLandingBundle']
                    return {'id': 'corrected-deployment'}
                if path == '/v13/deployments/corrected-deployment':
                    return {'readyState': 'READY', 'target': 'production', 'url': 'corrected-landing.vercel.app'}
                if path.endswith('/domains'):
                    return {'domains': [{'name': 'bagvision-landing.vercel.app'}]}
                if path.startswith('/v4/aliases/'):
                    return {'deployment': {'id': 'corrected-deployment'}}
                raise AssertionError('Unexpected cloud mutation or lookup')

        api = API()
        api.team = 'test-team'
        project = {'id': 'existing-landing', 'name': publisher.NAME, '_landing_environment_ready': True}
        with tempfile.TemporaryDirectory() as folder, patch.object(publisher, 'STATE', Path(folder) / 'project.json'), \
                patch.object(publisher, 'credentials', return_value=api), \
                patch.object(publisher, 'inspect_vercel', side_effect=[(project, {'uid': 'broken-deployment'}), (project, {'uid': 'corrected-deployment'})]), \
                patch.object(publisher, 'hidden', return_value='test-password-at-least-12'), \
                patch.object(publisher, 'check_supabase') as supabase, \
                patch.object(publisher, 'verify', side_effect=diag.Failure('Verification stop', 500)) as verifier, \
                redirect_stdout(io.StringIO()):
            for _ in range(2):
                with self.assertRaises(diag.Failure):
                    publisher.publish([], redeploy=True)
            recorded = json.loads((Path(folder) / 'deployment.json').read_text())
            self.assertEqual(recorded['deployment_id'], 'corrected-deployment')
            self.assertTrue(recorded['bundle_sha256'])
            supabase.assert_not_called()  # Existing server-side keys are retained.
            self.assertTrue(all(call.args[0] == 'https://bagvision-landing.vercel.app' for call in verifier.call_args_list))
        writes = [(method, path) for method, path, _ in calls if method != 'GET']
        self.assertEqual(writes, [('POST', '/v13/deployments')])

    def test_redeploy_cannot_create_another_project(self):
        with patch.object(publisher, 'credentials') as credentials, \
                patch.object(publisher, 'inspect_vercel', return_value=(None, None)), \
                redirect_stdout(io.StringIO()), self.assertRaises(diag.Failure):
            publisher.publish([], redeploy=True)
        credentials.return_value.call.assert_not_called()

    def test_vercel_login_html_is_protection_and_never_printed(self):
        raw = b'<title>Authentication Required</title>Vercel PRIVATE-TOKEN'
        error = urllib.error.HTTPError('https://generated.vercel.app/api/health', 401, 'Unauthorized', {'Content-Type': 'text/html'}, io.BytesIO(raw))
        result = diag.http_failure(error)
        self.assertEqual(result.status, 401)
        self.assertEqual(result.code, 'VERCEL_DEPLOYMENT_PROTECTION')
        self.assertNotIn('PRIVATE-TOKEN', result.reason)


if __name__ == '__main__':
    unittest.main()
