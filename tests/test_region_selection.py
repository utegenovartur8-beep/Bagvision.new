"""Selection safety on SQLite and a simulated CAS/Storage transport; no weights/browser."""
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from backend.engines import region_bounds
from backend.service import LocalGateway
from backend.store import Store,DomainError
from tests.test_neural_engine import TestEngine
from tests.test_product import Client
from tests.test_shared_store import cloud,Remote
from tests.test_bagvision import photo


class RegionEngine(TestEngine):
    def __init__(self):self.calls=[]
    def extract(self,image):
        f=super().extract(image)
        if image.size==(240,160):
            f.update(multiple_objects=True,regions=[{'box':[0,0,.5,1],'score':.9},{'box':[.5,0,1,1],'score':.8}])
        return f
    def extract_region(self,raw,region):
        image=Image.open(io.BytesIO(raw)).convert('RGB');bounds=region_bounds(region,image.size)
        self.calls.append(bounds)
        f=super().extract(image.crop(bounds));f.update(embedding=[1,0] if bounds[0]==0 else [0,1],manual_region=True,object_found=False,crop_method='user-region')
        return f


def multiple_photo():
    image=Image.new('RGB',(240,160),'red');image.paste('blue',(120,0,240,160));buf=io.BytesIO();image.save(buf,'JPEG')
    return {'type':'image/jpeg','data':base64.b64encode(buf.getvalue()).decode()}


class RegionTests(unittest.TestCase):
    def test_detector_boxes_from_four_rotations_map_to_the_displayed_image(self):
        import numpy as np
        from backend.engines import NeuralEngine
        engine=object.__new__(NeuralEngine);engine.categories=['backpack']
        engine.detector_transform=lambda image:np.zeros((3,image.height,image.width))
        boxes=[[10,40,40,120],[40,60,120,90],[60,80,90,160],[80,10,160,40]]
        predictions=[{'boxes':np.array([box]),'labels':[0],'scores':[.9]} for box in boxes]
        engine.detector=lambda tensors:predictions
        _,info=engine.crop(Image.new('RGB',(100,200)))
        self.assertFalse(info['multiple_objects']);self.assertEqual(len(info['regions']),1)
        for actual,expected in zip(info['regions'][0]['box'],[.08,.18,.42,.62]):self.assertAlmostEqual(actual,expected,delta=.011)
        predictions[0]={'boxes':np.array([boxes[0],[70,150,95,195]]),'labels':[0,0],'scores':[.9,.99]}
        _,info=engine.crop(Image.new('RGB',(100,200)))
        self.assertTrue(info['multiple_objects']);self.assertEqual(len(info['regions']),2)
        self.assertGreater(info['regions'][0]['box'][0],.65)

    def test_committed_upload_retry_does_not_require_working_model(self):
        for shared in (False,True):
            with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
                engine=RegionEngine()
                gateway=cloud.SharedStore(engine,Remote()) if shared else LocalGateway(Store(Path(folder)/'test.db',engine=engine))
                a,admin=Client(gateway),Client(gateway);a.boot();admin.boot();admin.login()
                saved_event=a.event(name='Retry control',images=[photo()])
                saved=a.request('/api/user/bags',saved_event)
                cat_event=admin.event(name='Retry catalog',images=[photo()])
                cat_saved=admin.request('/api/admin/catalog',cat_event,'admin')
                with patch.object(engine,'decode',side_effect=RuntimeError('Model unavailable after commit')):
                    self.assertEqual(a.request('/api/user/bags',saved_event),saved)
                    self.assertEqual(admin.request('/api/admin/catalog',cat_event,'admin'),cat_saved)

    def test_invalid_and_tiny_regions(self):
        for box in (None,[],[False,0,1,1],[0,0,float('nan'),1],[-.1,0,1,1],[0,0,2,1],[0,0,.01,1],[1,0,0,1]):
            with self.subTest(box=box),self.assertRaises(ValueError):region_bounds(box,(200,200))
        self.assertEqual(region_bounds([.1,.2,.7,.8],(200,100)),(20,20,140,80))

    def test_explicit_region_recomputes_same_query_isolates_owner_and_preserves_data(self):
        for shared in (False,True):
            with self.subTest(shared=shared),tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
                engine=RegionEngine()
                gateway=cloud.SharedStore(engine,Remote()) if shared else LocalGateway(Store(Path(folder)/'test.db',engine=engine))
                a,b,admin=[Client(gateway) for _ in range(3)]
                for client in (a,b,admin):client.boot()
                admin.login()
                catalog=admin.request('/api/admin/catalog',admin.event(name='Reference',images=[photo(),photo()]),'admin')['bag_id']
                own=a.request('/api/user/bags',a.event(name='Two bags',images=[multiple_photo()]))['bag_id']
                pid=a.request('/api/user/bags/'+own)['photos'][0];original=a.request('/api/photos/'+pid)
                qid=a.request('/api/user/search',a.event(bag_id=own))['query_id']
                q=a.request('/api/user/queries/'+qid);self.assertTrue(q['selection_required']);self.assertEqual(q['candidates'],[])
                with self.assertRaises(DomainError):a.request('/api/user/select',a.event(query_id=qid,catalog_id=catalog))
                with self.assertRaises(DomainError):b.request('/api/user/search',b.event(bag_id=own,query_id=qid,region=[0,0,.5,1]))
                event=a.event(bag_id=own,query_id=qid,photo_id=pid,region=[0,0,.5,1])
                for _ in range(2):self.assertEqual(a.request('/api/user/search',event)['query_id'],qid)
                self.assertEqual(len(engine.calls),1)
                first=a.request('/api/user/queries/'+qid);self.assertFalse(first['selection_required']);self.assertEqual(first['candidates'][0]['score'],1)
                a.request('/api/user/search',a.event(bag_id=own,query_id=qid,photo_id=pid,region=[.5,0,1,1]))
                second=a.request('/api/user/queries/'+qid);self.assertEqual(second['candidates'][0]['score'],0)
                self.assertNotEqual(first['source']['feature_sha256'],second['source']['feature_sha256'])
                self.assertEqual(len(a.request('/api/state')['queries']),1);self.assertEqual(len(a.request('/api/state')['bags']),1)
                self.assertEqual(a.request('/api/photos/'+pid),original)
                ticket=a.request('/api/user/tickets',a.event(query_id=qid,description='No suitable bag'))
                repeated=a.request('/api/user/tickets',a.event(query_id=qid,description='No suitable bag'))
                self.assertEqual(ticket,repeated)
                # Multi-object observations are not persisted before selection.
                observation=admin.event(zone='checkin',source='upload',image=multiple_photo())
                response=admin.request('/api/admin/observations',observation,'admin')
                self.assertTrue(response['selection_required'])
                self.assertEqual(admin.request('/api/state',mode='admin')['observations'],[])
                response=admin.request('/api/admin/observations',{**observation,'region':[0,0,.5,1]},'admin')
                self.assertIn('observation_id',response)
                self.assertIsNone(admin.request('/api/state',mode='admin')['observations'][0]['bag_id'])
                # Model error cannot replace the last good search or its photo.
                with patch.object(engine,'extract_region',side_effect=RuntimeError('Model failed')):
                    with self.assertRaises(RuntimeError):a.request('/api/user/search',a.event(bag_id=own,query_id=qid,region=[0,0,1,1]))
                self.assertEqual(a.request('/api/user/queries/'+qid)['source'],second['source'])
                # A different payload must not reuse a previous idempotency key.
                event['region']=[0,0,1,1]
                with self.assertRaises(DomainError):a.request('/api/user/search',event)
                a.request('/api/user/select',a.event(query_id=qid,catalog_id=catalog))
                with self.assertRaises(DomainError):a.request('/api/user/search',a.event(bag_id=own,query_id=qid,region=[0,0,1,1]))
