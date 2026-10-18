import json
import tempfile
import unittest
from pathlib import Path

from backend.evaluate import run, summarize


def row(expected, assigned, decision):
    return {'expected': expected, 'assigned': assigned, 'decision': decision}


class EvaluationMetricsTest(unittest.TestCase):
    def test_distinguishes_wrong_identity_and_unknown_false_assignment(self):
        report = summarize([
            row('a', 'a', 'matched'), row('a', 'b', 'matched'),
            row('a', None, 'unknown'), row('b', None, 'ambiguous'),
            row(None, 'a', 'matched'), row(None, None, 'unknown'),
        ])
        self.assertEqual(report['wrong_assignments'], 2)
        self.assertEqual(report['wrong_known_assignments'], 1)
        self.assertEqual(report['unknown_false_assignments'], 1)
        self.assertAlmostEqual(report['automatic_precision'], 1 / 3)
        self.assertEqual(report['automatic_coverage'], .5)
        self.assertEqual(report['known_correct_match_rate'], .25)
        self.assertEqual(report['unknown_false_assignment_rate'], .5)
        self.assertEqual(report['manual_review'], 1)
        self.assertEqual(report['no_automatic_assignment'], 3)

    def test_refusing_everything_does_not_report_perfect_precision(self):
        report = summarize([row('a', None, 'unknown')])
        self.assertIsNone(report['automatic_precision'])
        self.assertIsNone(report['unknown_false_assignment_rate'])
        self.assertEqual(report['known_correct_match_rate'], 0)
        self.assertEqual(report['no_automatic_assignment_rate'], 1)

    def test_unknown_only_set_has_no_known_match_rate(self):
        report = summarize([row(None, None, 'ambiguous')])
        self.assertIsNone(report['known_correct_match_rate'])
        self.assertEqual(report['unknown_rejected'], 0)
        self.assertEqual(report['no_automatic_assignment'], 1)

    def check_invalid(self, manifest, message):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'manifest.json'
            path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, message):
                run(path)

    def test_empty_set_rejected(self):
        self.check_invalid({'references': [], 'queries': []}, 'непустой')

    def test_missing_label_is_not_silently_unknown(self):
        self.check_invalid({'references': [{'path': 'r.png', 'bag_id': 'a'}],
                            'queries': [{'path': 'q.png'}]}, 'укажите bag_id')

    def test_known_query_requires_reference(self):
        self.check_invalid({'references': [{'path': 'r.png', 'bag_id': 'a'}],
                            'queries': [{'path': 'q.png', 'bag_id': 'b'}]}, 'нет эталонов')

    def test_nonfinite_threshold_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Порог'):
            run('unused.json', threshold=float('nan'))

    def test_duplicate_queries_cannot_inflate_dataset(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (20, 20), 'red').save(root / 'r.png')
            Image.new('RGB', (20, 20), 'blue').save(root / 'q.png')
            (root / 'manifest.json').write_text(json.dumps({
                'references': [{'path': 'r.png', 'bag_id': 'a'}],
                'queries': [{'path': 'q.png', 'bag_id': None},
                            {'path': 'q.png', 'bag_id': None}],
            }))
            with self.assertRaisesRegex(ValueError, 'повторяет'):
                run(root / 'manifest.json')
