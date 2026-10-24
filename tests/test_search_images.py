import base64
import hashlib
import io
import unittest
from PIL import Image
from backend.vision import decode_photo


class SearchImageTests(unittest.TestCase):
    def test_exif_orientation_and_server_byte_hashes(self):
        source=Image.new('RGB',(32,16),'red');exif=source.getexif();exif[274]=6
        out=io.BytesIO();source.save(out,'JPEG',exif=exif);raw=out.getvalue();seen=[]
        def extract(im):seen.append(im.size);return {'embedding':[1,0]}
        stored,features=decode_photo({'type':'image/jpeg','data':base64.b64encode(raw).decode()},extract)
        self.assertEqual(seen,[(16,32)])
        self.assertEqual(features['image']['original_size'],[32,16]);self.assertEqual(features['image']['processed_size'],[16,32])
        self.assertEqual(features['image']['exif_orientation'],6)
        self.assertEqual(features['image']['input_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(features['image']['stored_sha256'],hashlib.sha256(stored).hexdigest())

    def test_all_exif_orientations_transform_pixels_once_and_strip_tag(self):
        # Asymmetric coloured quadrants expose both rotation and reflection.
        source=Image.new('RGB',(48,32),'red')
        source.paste('green',(24,0,48,16));source.paste('blue',(0,16,24,32));source.paste('yellow',(24,16,48,32))
        transforms={1:None,2:Image.Transpose.FLIP_LEFT_RIGHT,3:Image.Transpose.ROTATE_180,
                    4:Image.Transpose.FLIP_TOP_BOTTOM,5:Image.Transpose.TRANSPOSE,
                    6:Image.Transpose.ROTATE_270,7:Image.Transpose.TRANSVERSE,8:Image.Transpose.ROTATE_90}
        for orientation,operation in transforms.items():
            with self.subTest(orientation=orientation):
                exif=source.getexif();exif[274]=orientation
                stream=io.BytesIO();source.save(stream,'JPEG',quality=98,exif=exif)
                raw=stream.getvalue();decoded=Image.open(io.BytesIO(raw)).convert('RGB')
                expected=decoded if operation is None else decoded.transpose(operation)
                seen=[]
                def extract(im):seen.append(im.copy());return {'embedding':[1,0]}
                stored,_=decode_photo({'type':'image/jpeg','data':base64.b64encode(raw).decode()},extract)
                self.assertEqual(seen[0].size,expected.size)
                self.assertEqual(seen[0].tobytes(),expected.tobytes())
                saved=Image.open(io.BytesIO(stored))
                self.assertEqual(saved.getexif().get(274,1),1)
                repeated=[]
                decode_photo({'type':'image/jpeg','data':base64.b64encode(stored).decode()},
                             lambda im:repeated.append(im.copy()) or {'embedding':[1,0]})
                self.assertEqual(repeated[0].size,saved.size)
                self.assertEqual(repeated[0].tobytes(),saved.convert('RGB').tobytes())
