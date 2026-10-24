"""Deployment contract checks, without network access or changes to the local database."""
import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.main import ROOT, create_server, parse_args, port_number
from backend.store import Store
from tests.test_bagvision import http


class DeploymentTests(unittest.TestCase):
    def test_default_local_address_and_port(self):
        with patch.dict(os.environ, {}, clear=True):
            args = parse_args([])
        self.assertEqual((args.host, args.port), ('127.0.0.1', 8000))

    def test_render_host_and_environment_port(self):
        with patch.dict(os.environ, {'PORT': '10000'}):
            args = parse_args(['--host', '0.0.0.0'])
        self.assertEqual((args.host, args.port), ('0.0.0.0', 10000))

    def test_explicit_port_overrides_environment(self):
        with patch.dict(os.environ, {'PORT': 'invalid'}):
            self.assertEqual(parse_args(['--port', '8123']).port, 8123)

    def test_invalid_port_is_rejected_before_startup(self):
        for value in ['no-port', '0', '-1', '65536']:
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                port_number(value)
        with patch.dict(os.environ, {'PORT': 'invalid'}), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                parse_args([])
        self.assertEqual(error.exception.code, 2)

    def test_new_service_initializes_schema_and_empty_state_before_serving(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'data' / 'fresh.sqlite3'
            with patch('backend.main.ThreadingHTTPServer') as server_type:
                server = create_server(path, port=10000, host='0.0.0.0')
            self.assertTrue(path.is_file())
            self.assertEqual(server_type.call_args.args[0], ('0.0.0.0', 10000))
            with server.store.db() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM bags').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT count(*) FROM flights').fetchone()[0], 2)
                self.assertEqual(db.execute('SELECT count(*) FROM zones').fetchone()[0], 6)
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            restarted = Store(path)
            with restarted.db() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM bags').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0], 0)

    def test_same_origin_static_assets_api_health_and_images(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'fresh.sqlite3')
            code, health, _ = http(store, 'GET', '/api/health')
            self.assertEqual(code,200)
            self.assertEqual(health,{'ok':True,'mode':'demo','api_contract':'bagvision-guest-admin-v1','pid':os.getpid()})
            for path in ['/', '/app.js', '/camera.js', '/style.css', '/favicon.svg']:
                with self.subTest(path=path):
                    code, body, headers = http(store, 'GET', path)
                    self.assertEqual(code, 200)
                    self.assertTrue(body)
                    self.assertIn(b"connect-src 'self'", headers)
                    self.assertIn(b"media-src 'self' blob:", headers)
                    self.assertIn(b"camera=(self), microphone=()", headers)
            code, login, headers = http(store, 'POST', '/api/session', payload={})
            self.assertEqual((code,login),(200,{'guest':True}))
            from http.cookies import SimpleCookie
            line=next(h.decode().split(': ',1)[1] for h in headers.split(b'\r\n') if h.lower().startswith(b'set-cookie:'))
            cookie='bv_guest='+SimpleCookie(line)['bv_guest'].value
            self.assertIn('HttpOnly',line);self.assertIn('SameSite=Strict',line);self.assertNotIn('Secure',line)
            code,state,_=http(store,'GET','/api/state',cookie=cookie)
            self.assertEqual((code,state['bags']),(200,[]))

    def test_frontend_has_no_fixed_api_host_and_marks_shared_demo(self):
        script = (ROOT / 'frontend/app.js').read_text()
        self.assertNotIn('http://127.0.0.1', script)
        self.assertNotIn('http://localhost', script)
        page = (ROOT / 'frontend/index.html').read_text()
        self.assertIn('Прототип', page)
        self.assertNotIn('profile-select', page)
        self.assertNotIn('data-profile=', page)
        self.assertNotIn('Данные остаются на этом устройстве', page)


if __name__ == '__main__':
    unittest.main()
