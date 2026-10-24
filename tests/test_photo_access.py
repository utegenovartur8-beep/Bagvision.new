import importlib.util
from pathlib import Path
import time
import unittest

from backend.store import DomainError

spec = importlib.util.spec_from_file_location('media_access_test', Path(__file__).resolve().parents[1] / 'deploy/vercel-probe/media_access.py')
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)


class PhotoAccessTests(unittest.TestCase):
    def test_capability_is_bound_to_photo_session_expiry_and_secret(self):
        expiry = str(int(time.time()) + 300)
        query = {'s': 'a' * 64, 'e': expiry,
                 'a': media.media_mac('test-secret', 'photo-one', 'a' * 64, expiry)}
        self.assertEqual(media.media_digest('test-secret', 'photo-one', query), 'a' * 64)
        for secret, photo, changed in [('wrong', 'photo-one', {}), ('test-secret', 'photo-two', {}),
                                      ('test-secret', 'photo-one', {'s': 'b' * 64}),
                                      ('test-secret', 'photo-one', {'e': str(int(time.time()) - 10)}),
                                      ('test-secret', 'photo-one', {'e': 'nan'})]:
            with self.subTest(changed=changed), self.assertRaises(DomainError):
                media.media_digest(secret, photo, {**query, **changed})

    def test_photo_urls_never_expose_raw_session_or_server_secret(self):
        urls = media.photo_urls({'bags': [{'photos': ['ref']}], 'observations': [{'photo_id': 'obs'}]},
                                'raw-session-token', 'test-secret')
        self.assertEqual(set(urls), {'ref', 'obs'})
        self.assertNotIn('raw-session-token', str(urls))
        self.assertNotIn('test-secret', str(urls))
