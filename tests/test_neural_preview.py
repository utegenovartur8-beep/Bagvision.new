"""Deployment boundaries: no old service, private data or silent fallback."""
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location('preview_' + name, ROOT / 'deploy/neural-preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PreviewTests(unittest.TestCase):
    def test_entrypoint_forces_neural_cpu_detector_port_and_fresh_database(self):
        import backend.main as app
        from http.server import HTTPServer
        start = load('start')
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(start.tempfile, 'mkdtemp', return_value=folder), \
                patch.object(sys, 'argv', ['ignored', '--engine', 'basic']), \
                patch.dict('os.environ', {'PORT': '12345'}), \
                patch.object(app, 'ThreadingHTTPServer'), \
                patch.object(app, 'main') as serve:
            start.main()
            serve.assert_called_once()
            args = app.parse_args(sys.argv[1:])
            self.assertEqual((args.engine, args.model, args.detector, args.device), ('neural', 'small', 'mobile', 'cpu'))
            self.assertEqual((args.host, args.port), ('0.0.0.0', 12345))
            self.assertEqual(args.db, str(Path(folder) / 'demo.sqlite3'))
            self.assertFalse(args.allow_auto_match)
            self.assertIs(app.ThreadingHTTPServer, HTTPServer)

    def test_neural_startup_error_propagates(self):
        import backend.main as app
        start = load('start')
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(start.tempfile, 'mkdtemp', return_value=folder), \
                patch.object(sys, 'argv', []), patch.object(app, 'ThreadingHTTPServer'), \
                patch.object(app, 'main', side_effect=RuntimeError('missing weights')):
            with self.assertRaisesRegex(RuntimeError, 'missing weights'):
                start.main()

    def test_build_download_rejects_unexpected_weights(self):
        downloader = load('download_weights')
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(downloader, 'FILES', {'test.bin': ('https://example.invalid', '0' * 64)}), \
                patch.object(downloader.urllib.request, 'urlopen', return_value=io.BytesIO(b'wrong')):
            with self.assertRaisesRegex(RuntimeError, 'SHA-256 mismatch'):
                downloader.download(Path(folder))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_build_download_accepts_exact_hash(self):
        downloader = load('download_weights')
        raw = b'expected test weights'
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(downloader, 'FILES', {'test.bin': ('https://example.invalid', hashlib.sha256(raw).hexdigest())}), \
                patch.object(downloader.urllib.request, 'urlopen', return_value=io.BytesIO(raw)):
            downloader.download(Path(folder))
            self.assertEqual((Path(folder) / 'test.bin').read_bytes(), raw)

    def test_export_omits_old_blueprint_and_all_local_data(self):
        exporter = load('export_repository')
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'new'
            exporter.export(target)
            files = [p.relative_to(target) for p in target.rglob('*') if p.is_file()]
            self.assertFalse((target / 'render.yaml').exists())
            self.assertTrue((target / 'deploy/neural-preview/Dockerfile').is_file())
            self.assertTrue((target / 'backend/main.py').is_file())
            forbidden = {'.sqlite3', '.db', '.pth', '.safetensors', '.jpeg', '.jpg', '.png'}
            self.assertFalse([p for p in files if p.suffix.lower() in forbidden])
            self.assertFalse([p for p in files if p.parts[0] in ('data', 'models', '.venv', 'experiments')])
            with self.assertRaises(FileExistsError):
                exporter.export(target)


if __name__ == '__main__':
    unittest.main()
