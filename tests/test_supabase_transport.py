"""Network contract with stub HTTP responses; no real credentials/cloud access."""
import io
import json
import unittest
from unittest.mock import patch
import urllib.error

from tests.test_shared_store import cloud
from backend.store import DomainError


class SupabaseTransportTests(unittest.TestCase):
    def test_modern_secret_is_apikey_only_and_private_photo_uses_authenticated_route(self):
        client = cloud.Supabase('https://project.invalid', 'sb_secret_dummy', 'bag-photos')
        with patch.object(cloud.urllib.request, 'urlopen', return_value=io.BytesIO(b'jpeg')) as send:
            self.assertEqual(client.download('bagvision/example.jpg'), b'jpeg')
        request = send.call_args.args[0]
        self.assertEqual(request.get_header('Apikey'), 'sb_secret_dummy')
        self.assertIsNone(request.get_header('Authorization'))
        self.assertEqual(request.full_url, 'https://project.invalid/storage/v1/object/authenticated/bag-photos/bagvision/example.jpg')

    def test_legacy_key_has_bearer_and_rpc_revision_contract(self):
        client = cloud.Supabase('https://project.invalid', 'eyJdummy', 'bag-photos')
        with patch.object(cloud.urllib.request, 'urlopen', return_value=io.BytesIO(b'{"revision":2}')) as send:
            result = client.rpc('bagvision_commit_v1', {'expected_revision': 1, 'new_payload': {}})
        request = send.call_args.args[0]
        self.assertEqual(request.get_header('Authorization'), 'Bearer eyJdummy')
        self.assertEqual(json.loads(request.data)['expected_revision'], 1)
        self.assertEqual(result, {'revision': 2})

    def test_error_response_never_discloses_server_secret_or_body(self):
        client = cloud.Supabase('https://project.invalid', 'sb_secret_dummy', 'bag-photos')
        for status, code, expected in [(409, 'PT409', cloud.Conflict), (404, 'PGRST202', DomainError),
                                       (403, '42501', DomainError), (500, 'unknown', DomainError)]:
            body = json.dumps({'code': code, 'message': 'private sb_secret_dummy body'}).encode()
            failure = urllib.error.HTTPError('https://project.invalid', status, '', {}, io.BytesIO(body))
            with patch.object(cloud.urllib.request, 'urlopen', side_effect=failure), self.assertRaises(expected) as caught:
                client.rpc('bagvision_load_v1')
            self.assertNotIn('sb_secret_dummy', str(caught.exception))
            self.assertNotIn('private', str(caught.exception))

    def test_public_bucket_or_wrong_migration_blocks_publication_preflight(self):
        client = cloud.Supabase('https://project.invalid', 'sb_secret_dummy', 'bag-photos')
        for status, bucket in [({'migration': 'old'}, {'public': False}),
                                ({'migration': 'bagvision-shared-v1'}, {'public': True})]:
            with patch.object(client, 'rpc', return_value=status), patch.object(client, 'request', return_value=bucket), self.assertRaises(DomainError):
                client.check_setup()
