"""Cloud transaction tests with the REAL Store rules and a simulated atomic RPC.

No network, no personal data, no claims about execution on PostgreSQL.
"""
import copy
import importlib.util
import json
from pathlib import Path
import unittest
import hashlib
from unittest.mock import patch

from backend.store import DomainError
from tests.test_bagvision import photo
from tests.test_neural_engine import TestEngine

spec = importlib.util.spec_from_file_location('shared_store', Path(__file__).resolve().parents[1] / 'deploy/vercel-probe/supabase_store.py')
cloud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cloud)


class Remote:
    def __init__(self):
        self.payload = None
        self.revision = 0
        self.objects = {}
        self.conflicts = 0
        self.fail_upload_after = None
        self.commit_then_disconnect = False
        self.downloads = 0

    def rpc(self, name, payload=None):
        if name == 'bagvision_load_v1':
            return {'schema_version': 1, 'revision': self.revision, 'payload': copy.deepcopy(self.payload)}
        if name == 'bagvision_commit_v1':
            if self.conflicts:
                self.conflicts -= 1
                self.revision += 1
                raise cloud.Conflict()
            if payload['expected_revision'] != self.revision:
                raise cloud.Conflict()
            self.payload = copy.deepcopy(payload['new_payload'])
            self.revision += 1
            if self.commit_then_disconnect:
                self.commit_then_disconnect = False
                raise DomainError('Disconnected after commit', 503)
            return {'revision': self.revision}
        raise AssertionError(name)

    def upload(self, path, data):
        if self.fail_upload_after == 0:
            raise DomainError('Upload failed', 503)
        if self.fail_upload_after is not None:
            self.fail_upload_after -= 1
        assert path not in self.objects
        self.objects[path] = data

    def download(self, path):
        self.downloads += 1
        return self.objects[path]

    def remove(self, paths):
        for path in paths:
            self.objects.pop(path, None)


class SharedTests(unittest.TestCase):
    def setUp(self):
        self.remote = Remote()
        self.store = cloud.SharedStore(TestEngine(), self.remote)
        self.passenger = self.store.execute('login', payload={'profile': 'passenger'})['token']
        self.staff = self.store.execute('login', payload={'profile': 'staff'})['token']
        self.other = self.store.execute('login', payload={'profile': 'other'})['token']

    def register(self, event='cloud-register-one'):
        return self.store.execute('register', self.passenger,
            {'event_id': event, 'name': 'Test suitcase', 'flight': 'BV101', 'images': [photo()]})['bag_id']

    def test_pitch_flow_persists_across_instances_and_checks_photo_owner(self):
        bag_id = self.register()
        worker = cloud.SharedStore(TestEngine(), self.remote)
        observation = worker.execute('observe', self.staff, {'event_id': 'cloud-observation-one',
            'zone': 'b', 'source': 'upload', 'image': photo()})
        self.assertNotEqual(observation['result'], 'matched')
        self.assertEqual(observation['candidates'][0]['bag_id'], bag_id)
        before = worker.execute('snapshot', self.passenger)
        self.assertIsNone(next(b for b in before['bags'] if b['id'] == bag_id)['last'])
        state = worker.execute('snapshot', self.staff)
        alert = next(a for a in state['alerts'] if a['observation_id'] == observation['observation_id'])
        worker.execute('perform', self.staff, {'event_id': 'cloud-confirm-one', 'kind': 'confirm',
                                               'alert_id': alert['id'], 'bag_id': bag_id})
        fresh = cloud.SharedStore(TestEngine(), self.remote)
        state = fresh.execute('snapshot', self.passenger)
        bag = next(b for b in state['bags'] if b['id'] == bag_id)
        self.assertEqual(bag['last']['zone'], 'b')
        self.assertTrue(any(a['kind'] == 'route' and a['bag_id'] == bag_id for a in state['alerts']))
        observed_photo = bag['last']['photo_id']
        self.assertTrue(fresh.execute('photo', self.passenger, {'photo_id': observed_photo}).startswith(b'\xff\xd8'))
        downloads = self.remote.downloads
        with self.assertRaises(DomainError) as denied:
            fresh.execute('photo', self.other, {'photo_id': observed_photo})
        self.assertEqual(denied.exception.status, 404)
        self.assertEqual(self.remote.downloads, downloads, 'Owner check must precede Storage access')
        self.assertFalse(any(b['id'] == bag_id for b in fresh.execute('snapshot', self.other)['bags']))

    def test_idempotency_and_conflicting_event_payload(self):
        first = self.register()
        second = self.register()
        self.assertEqual(first, second)
        rows = self.remote.payload['tables']['bags']
        self.assertEqual(sum(not row['demo'] for row in rows), 1)
        with self.assertRaises(DomainError) as conflict:
            self.store.execute('register', self.passenger, {'event_id': 'cloud-register-one',
                'name': 'Changed', 'flight': 'BV101', 'images': [photo()]})
        self.assertEqual(conflict.exception.status, 409)

    def test_role_is_read_from_server_session(self):
        with self.assertRaises(DomainError) as denied:
            self.store.execute('observe', self.passenger, {'event_id': 'forged-role-test',
                'role': 'staff', 'owner': 'employee-demo', 'zone': 'b', 'source': 'upload', 'image': photo()})
        self.assertEqual(denied.exception.status, 403)

    def test_conflict_retries_without_duplicate_rows_or_orphan_uploads(self):
        self.remote.conflicts = 1
        bag_id = self.register()
        paths = {r['data'] for r in self.remote.payload['tables']['photos']}
        self.assertEqual(set(self.remote.objects), paths)
        self.assertEqual(sum(r['id'] == bag_id for r in self.remote.payload['tables']['bags']), 1)

    def test_upload_failure_does_not_commit_registration(self):
        before = copy.deepcopy(self.remote.payload)
        paths = set(self.remote.objects)
        self.remote.fail_upload_after = 1
        with self.assertRaises(DomainError):
            self.store.execute('register', self.passenger, {'event_id': 'upload-failure-test',
                'name': 'Two photos', 'flight': 'BV101', 'images': [photo(), photo()]})
        self.assertEqual(self.remote.payload, before)
        self.assertEqual(set(self.remote.objects), paths)

    def test_ambiguous_commit_keeps_photos_and_retry_is_idempotent(self):
        self.remote.commit_then_disconnect = True
        with self.assertRaises(DomainError):
            self.register()
        paths = {r['data'] for r in self.remote.payload['tables']['photos']}
        self.assertTrue(paths.issubset(self.remote.objects))
        self.register()
        self.assertEqual(sum(not r['demo'] for r in self.remote.payload['tables']['bags']), 1)

    def test_state_has_object_paths_and_hashed_tokens_not_image_bytes(self):
        self.register()
        raw = json.dumps(self.remote.payload)
        self.assertNotIn(self.passenger, raw)
        self.assertNotIn(self.staff, raw)
        self.assertTrue(all(p['data'].startswith('bagvision/') for p in self.remote.payload['tables']['photos']))
        self.assertTrue(all(len(s['token']) == 64 for s in self.remote.payload['tables']['sessions']))

    def test_concurrent_session_commit_survives_registration_retry(self):
        rpc = self.remote.rpc
        concurrent_token = []
        def interleave(name, payload=None):
            if name == 'bagvision_commit_v1' and not concurrent_token:
                other = cloud.Unit(TestEngine(), copy.deepcopy(self.remote.payload))
                concurrent_token.append(other.login('other')['token'])
                self.remote.payload = other.dump()
                self.remote.revision += 1
                other.connection.close()
            return rpc(name, payload)
        with patch.object(self.remote, 'rpc', side_effect=interleave):
            bag_id = self.register()
        state = self.store.execute('snapshot', concurrent_token[0])
        self.assertEqual(state['profile']['owner'], 'p2')
        self.assertNotIn(bag_id, [b['id'] for b in state['bags']])
        self.assertEqual(set(self.remote.objects), {p['data'] for p in self.remote.payload['tables']['photos']})

    def test_expired_session_and_digest_as_bearer_cannot_download(self):
        self.register()
        state = self.store.execute('snapshot', self.passenger)
        identity = next(b for b in state['bags'] if not b['demo'])['photos'][0]
        digest = hashlib.sha256(self.passenger.encode()).hexdigest()
        with self.assertRaises(DomainError):
            self.store.execute('photo', digest, {'photo_id': identity})
        for session in self.remote.payload['tables']['sessions']:
            if session['token'] == digest:
                session['expires'] = 0
        for operation, token in [('photo', self.passenger), ('photo_cap', digest)]:
            with self.assertRaises(DomainError) as error:
                self.store.execute(operation, token, {'photo_id': identity})
            self.assertEqual(error.exception.status, 401)
        self.assertEqual(self.remote.downloads, 0)

    def test_unknown_and_demo_reset_keep_real_bags(self):
        bag_id = self.register()
        result = self.store.execute('observe', self.staff, {'event_id': 'cloud-unknown-observation',
            'zone': 'sort', 'source': 'upload', 'image': photo()})
        state = self.store.execute('snapshot', self.staff)
        alert = next(a for a in state['alerts'] if a['observation_id'] == result['observation_id'])
        self.store.execute('perform', self.staff, {'event_id': 'cloud-unknown-action', 'kind': 'unknown', 'alert_id': alert['id']})
        self.store.execute('demo_control', self.staff, {'command': 'reset'})
        state = self.store.execute('snapshot', self.staff)
        self.assertIsNone(next(b for b in state['bags'] if b['id'] == bag_id)['last'])
        self.assertTrue(any(o['id'] == result['observation_id'] and o['result'] == 'rejected' for o in state['observations']))
