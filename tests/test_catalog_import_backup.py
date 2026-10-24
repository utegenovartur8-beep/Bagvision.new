import json
import tempfile
import unittest
from pathlib import Path

from tools.import_catalog import backup_cloud_state


class CatalogImportBackupTests(unittest.TestCase):
    def test_cloud_import_backup_is_private_verified_and_read_only(self):
        state={'schema_version':1,'tables':{'bags':[],'photos':[]}}
        class Remote:
            calls=0
            def rpc(self, name):
                self.calls+=1
                assert name=='bagvision_load_v1'
                return state
        remote=Remote()
        with tempfile.TemporaryDirectory() as directory:
            backup=backup_cloud_state(remote,Path(directory))
            saved=backup/'state.json'
            self.assertEqual(remote.calls,1)
            self.assertEqual(json.loads(saved.read_text()),state)
            self.assertEqual(saved.stat().st_mode & 0o777,0o600)
            self.assertEqual(backup.stat().st_mode & 0o777,0o700)


if __name__=='__main__': unittest.main()
