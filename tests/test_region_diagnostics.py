"""Diagnostic geometry/labels and restoration; no real-model accuracy claim."""
import unittest
from PIL import Image
from tools.diagnose_regions import validate_box,manual_features,metrics


class RegionDiagnosticTests(unittest.TestCase):
    def test_rectangles_are_explicit_and_bounded(self):
        self.assertEqual(validate_box([2,3,9,10],(20,20)),(2,3,9,10))
        for box in ([0,0,21,10],[1,1,1,3],[-1,0,10,10],[True,0,10,10],[0.,0,10,10],None):
            with self.subTest(box=box),self.assertRaises(ValueError):validate_box(box,(20,20))

    def test_manual_region_is_not_an_automatic_detection_and_original_survives(self):
        class Engine:
            def crop(self,image):raise AssertionError('Detector must not be used for an explicit diagnostic ROI.')
            def extract(self,image):
                selected,info=self.crop(image);return {**info,'size':selected.size}
        engine=Engine();original=engine.crop;image=Image.new('RGB',(20,30),'red');raw=image.tobytes()
        features=manual_features(engine,image,[2,3,12,23])
        self.assertEqual(features['size'],(10,20));self.assertFalse(features['object_found']);self.assertTrue(features['manual_region'])
        self.assertEqual(engine.crop,original);self.assertEqual(image.tobytes(),raw)
        def fail(image):raise RuntimeError('model failed')
        engine.extract=fail
        with self.assertRaises(RuntimeError):manual_features(engine,image,[2,3,12,23])
        self.assertEqual(engine.crop,original)

    def test_unconfirmed_identity_stays_unconfirmed_and_foreign_gap_can_be_negative(self):
        ranking=[{'bag_id':'foreign','score':.9,'rank':1},{'bag_id':'correct','score':.7,'rank':2}]
        self.assertEqual(metrics(ranking,None)['label'],'unconfirmed')
        self.assertAlmostEqual(metrics(ranking,'correct')['gap'],-.2)
        self.assertIsNone(metrics(ranking,'absent')['correct'])
