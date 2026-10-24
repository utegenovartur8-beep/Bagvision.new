"""Stateless neural candidate search boundaries, including low-confidence detection."""
import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('gallery_demo', Path(__file__).resolve().parents[1] / 'deploy/vercel-probe/gallery.py')
gallery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gallery)


def features(index=0, found=True):
    return {'signature': gallery.SIGNATURE, 'embedding': [1.0 if i == index else 0.0 for i in range(768)],
            'object_found': found, 'multiple_objects': False}


class GalleryTests(unittest.TestCase):
    def payload(self):
        return {'query': features(), 'references': [
            {'id': 'other', 'name': 'Другая сумка', 'features': features(1)},
            {'id': 'same', 'name': 'Синий чемодан', 'features': features()}]}

    def test_candidates_rank_by_neural_cosine_and_never_confirm(self):
        result = gallery.rank_gallery(self.payload())
        self.assertEqual([(r['id'], r['score']) for r in result['candidates']], [('same', 1.0), ('other', 0.0)])
        self.assertFalse(result['automatic_matching'])
        self.assertNotIn('matched', result)

    def test_synthetic_detection_failure_remains_explicit_manual_suggestion(self):
        payload = self.payload()
        payload['query']['object_found'] = False
        payload['references'][1]['features']['object_found'] = False
        result = gallery.rank_gallery(payload)
        self.assertEqual(len(result['candidates']), 2)
        self.assertIn('всему изображению', result['query_warning'])
        self.assertIn('всему изображению', result['candidates'][0]['warning'])
        self.assertFalse(result['automatic_matching'])

    def test_multiple_objects_and_mismatched_model(self):
        payload = self.payload()
        payload['query']['multiple_objects'] = True
        self.assertIn('несколько', gallery.rank_gallery(payload)['query_warning'])
        payload['references'][0]['features']['signature'] = 'basic-v1'
        with self.assertRaises(gallery.InvalidGallery):
            gallery.rank_gallery(payload)

    def test_invalid_vectors_are_rejected(self):
        for vector in ([], [0.0]*768, [float('nan')]*768, [float('inf')]*768, [True]*768, [2.0]*768):
            payload = self.payload()
            payload['query']['embedding'] = vector
            with self.subTest(vector_length=len(vector)), self.assertRaises(gallery.InvalidGallery):
                gallery.rank_gallery(payload)

    def test_gallery_limits_duplicates_and_bad_names(self):
        for change in ('empty', 'oversize', 'duplicate', 'name'):
            payload = self.payload()
            if change == 'empty': payload['references'] = []
            if change == 'oversize': payload['references'] *= 7
            if change == 'duplicate': payload['references'].append(copy.deepcopy(payload['references'][0]))
            if change == 'name': payload['references'][0]['name'] = ' ' * 10
            with self.subTest(change=change), self.assertRaises(gallery.InvalidGallery):
                gallery.rank_gallery(payload)
