"""Integration boundaries and failure cases, without downloading model weights."""
import json
import tempfile
import unittest
from pathlib import Path

from backend.engines import BasicEngine, cosine, neural_retrieve
from backend.store import Store
from backend.vision import decode_photo
from tests.test_bagvision import photo, http


class TestEngine(BasicEngine):
    signature = 'test-neural-v1'
    neural = True
    default_threshold = .8

    def extract(self, image):
        return {'signature': self.signature, 'embedding': [1, 0], 'object_found': True, 'multiple_objects': False}

    def decode(self, item):
        return decode_photo(item, self.extract)

    def compatible(self, features):
        return features.get('signature') == self.signature

    def retrieve(self, query, references, threshold, margin):
        return neural_retrieve(query, references, threshold, margin, self.signature, allow_auto=False)

    def status(self):
        return {'name': 'Test neural engine', 'neural': True, 'signature': self.signature,
                'device': 'cpu', 'automatic_matching': False}


class NeuralBoundaryTests(unittest.TestCase):
    def features(self, vector, **extra):
        return {'signature': 'test', 'embedding': vector, 'object_found': True,
                'multiple_objects': False, **extra}

    def test_strong_single_candidate_still_requires_employee_in_manual_mode(self):
        query = self.features([1, 0])
        result, candidates = neural_retrieve(query, [('a', query)], .8, .06, 'test')
        self.assertEqual(result, 'ambiguous')
        self.assertEqual(candidates, [{'bag_id': 'a', 'score': 1.0}])

    def test_experimental_auto_requires_score_and_margin(self):
        query = self.features([1, 0])
        refs = [('a', query), ('b', self.features([.999, .01]))]
        self.assertEqual(neural_retrieve(query, refs, .8, .06, 'test', True)[0], 'ambiguous')
        self.assertEqual(neural_retrieve(query, [('a', query)], .8, .06, 'test', True)[0], 'matched')
        self.assertEqual(neural_retrieve(self.features([0, 1]), [('a', query)], .8, .06, 'test', True)[0], 'unknown')

    def test_missing_or_multiple_objects_cannot_be_auto_assigned(self):
        ref = self.features([1, 0])
        for extra in ({'object_found': False}, {'multiple_objects': True}):
            query = self.features([1, 0], **extra)
            self.assertEqual(neural_retrieve(query, [('a', ref)], .8, .06, 'test', True)[0], 'unknown')

    def test_other_model_and_invalid_references_do_not_mix(self):
        q = self.features([1, 0])
        refs = [('other', self.features([1, 0], signature='different')),
                ('empty', self.features([1, 0], object_found=False)),
                ('multiple', self.features([1, 0], multiple_objects=True))]
        self.assertEqual(neural_retrieve(q, refs, .8, .06, 'test', True), ('unknown', []))
        with self.assertRaises(ValueError):
            neural_retrieve(self.features([1, 0], signature='other'), [], .8, .06, 'test')

    def test_multiple_reference_photos_are_grouped_by_bag(self):
        q = self.features([1, 0])
        refs = [('a', self.features([0, 1])), ('a', q), ('b', self.features([0, 1]))]
        result, candidates = neural_retrieve(q, refs, .8, .06, 'test', True)
        self.assertEqual(result, 'matched')
        self.assertEqual(len(candidates), 2)

    def test_corrupt_vectors_are_rejected_and_zero_vector_is_not_match(self):
        self.assertEqual(cosine([0, 0], [1, 0]), 0)
        for a, b in [([1], [1, 0]), ([float('nan')], [1]), ([[1]], [[1]])]:
            with self.assertRaises(ValueError):
                cosine(a, b)

    def test_neural_candidate_does_not_move_bag_before_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder)/'state.sqlite3', engine=TestEngine())
            passenger = store.session(store.login('passenger')['token'])
            staff_token = store.login('workspace')['token']
            staff = store.session(staff_token)
            bag = store.register({'event_id': 'register-neural-1', 'name': 'Test bag',
                                  'flight': 'BV101', 'images': [photo()]}, passenger)['bag_id']
            observation = store.observe({'event_id': 'observe-neural-1', 'zone': 'b',
                                         'source': 'upload', 'image': photo(variant=2)}, staff)
            self.assertEqual(observation['result'], 'ambiguous')
            state = store.snapshot(staff)
            self.assertIsNone(next(b for b in state['bags'] if b['id']==bag)['last'])
            alert = next(a for a in state['alerts'] if a['kind']=='identity')
            store.perform({'event_id': 'confirm-neural-1', 'kind': 'confirm',
                           'bag_id': bag, 'alert_id': alert['id']}, staff)
            self.assertTrue(any(a['kind']=='route' for a in store.snapshot(staff)['alerts']))
            code, state, _ = http(store, 'GET', '/api/state', staff_token)
            self.assertEqual(code, 401)
            state=store.snapshot(staff)
            self.assertTrue(state['matching']['neural'])
            self.assertFalse(state['matching']['automatic_matching'])

    def test_reference_migration_keeps_history_and_settings_for_each_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'state.sqlite3'
            store = Store(path)
            passenger = store.session(store.login('passenger')['token'])
            staff = store.session(store.login('staff')['token'])
            bag = store.register({'event_id': 'register-migrate-1', 'name': 'Test bag',
                                  'flight': 'BV101', 'images': [photo()]}, passenger)['bag_id']
            store.settings({'threshold': .95, 'margin': .1, 'wait_seconds': 240}, staff)
            store.observe({'event_id': 'observe-migrate-1', 'zone': 'checkin',
                           'source': 'upload', 'image': photo()}, staff)
            before = store.snapshot(staff)
            switched = Store(path, engine=TestEngine())
            after = switched.snapshot(staff)
            self.assertEqual(after['settings']['threshold'], .8)
            self.assertEqual(before['observations'], after['observations'])
            self.assertEqual(before['actions'], after['actions'])
            with switched.db() as db:
                features = json.loads(db.execute('SELECT features FROM photos WHERE bag_id=?', (bag,)).fetchone()[0])
                self.assertEqual(features['signature'], TestEngine.signature)
            restored = Store(path).snapshot(staff)
            self.assertEqual(restored['settings']['threshold'], .95)
            self.assertEqual(restored['settings']['wait_seconds'], 240)
