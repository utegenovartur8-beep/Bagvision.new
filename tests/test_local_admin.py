"""Real local HTTP parser/handler over a byte transport, no listening socket/model."""
from http.cookies import SimpleCookie
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from backend.main import Handler,create_server
from backend.store import Store
from tests.test_bagvision import FakeSocket
from tests.test_neural_engine import TestEngine


class LocalAdminTests(unittest.TestCase):
    def test_login_utf8_password_logout_and_guest_cannot_escalate(self):
        for password in ('test-ascii-password-123','Тестовый-пароль-с-кириллицей-123'):
            with self.subTest(alphabet='unicode' if not password.isascii() else 'ascii'),tempfile.TemporaryDirectory() as folder,patch.dict('os.environ',{'BAGVISION_ADMIN_PASSWORD':password}),patch('backend.main.logging.info') as logs:
                store=Store(Path(folder)/'state.sqlite3',engine=TestEngine());jar={}
                def request(path,payload=None,admin=False,override=None):
                    # ensure_ascii=False verifies the exact UTF-8 bytes sent by fetch(JSON.stringify).
                    raw=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else b''
                    headers=[f"{'POST' if payload is not None else 'GET'} {path} HTTP/1.1",'Host: localhost:8001','Origin: http://localhost:8001',
                             'Content-Type: application/json',f'Content-Length: {len(raw)}','X-BagVision-Mode: '+('admin' if admin else 'user'),
                             'Cookie: '+(override if override is not None else '; '.join(k+'='+v for k,v in jar.items()))]
                    socket=FakeSocket(('\r\n'.join(headers)+'\r\n\r\n').encode()+raw)
                    Handler(socket,('127.0.0.1',0),SimpleNamespace(store=store))
                    head,body=bytes(socket.output).split(b'\r\n\r\n',1)
                    for line in head.decode().split('\r\n'):
                        if line.lower().startswith('set-cookie:'):
                            cookie=SimpleCookie(line.split(':',1)[1])
                            for key,value in cookie.items():jar[key]=value.value
                    self.assertIn(b'X-BagVision-API: bagvision-guest-admin-v1',head)
                    self.assertIn(b'Cache-Control: no-store',head)
                    return int(head.split(b' ')[1]),json.loads(body),head
                self.assertEqual(request('/api/session',{})[0],200)
                guest_cookie='bv_guest='+jar['bv_guest']
                self.assertEqual(request('/api/state',admin=True)[0],401)
                self.assertEqual(request('/api/admin/login',{'password':'incorrect'},True)[0:2],(401,{'error':'Неверный пароль.'}))
                code,body,head=request('/api/admin/login',{'password':password},True)
                self.assertEqual((code,body),(200,{'admin':True}));self.assertIn(b'HttpOnly',head);self.assertIn(b'SameSite=Strict',head)
                self.assertNotIn(b'; Secure',head)  # localhost HTTP remains usable.
                self.assertEqual(request('/api/state',admin=True)[1]['mode'],'admin')
                self.assertEqual(request('/api/state',admin=True,override=guest_cookie)[0],401)
                self.assertEqual(request('/api/state',admin=True,override='bv_admin='+jar['bv_guest'])[0],403)
                old_cookie='; '.join(k+'='+v for k,v in jar.items())
                self.assertEqual(request('/api/admin/logout',{},True)[0],200)
                self.assertEqual(request('/api/state',admin=True,override=old_cookie)[0],401)
                self.assertEqual(request('/api/state')[0],200)
                with store.db() as db:
                    for table in ('bags','photos','observations','alerts'):self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
                self.assertNotIn(password,repr(logs.call_args_list))

    def test_busy_or_blocked_port_does_not_open_application_database(self):
        with patch('backend.main.ThreadingHTTPServer',side_effect=PermissionError('blocked')),patch('backend.main.Store') as store:
            with self.assertRaises(PermissionError):create_server('unused.sqlite3',port=8001)
            store.assert_not_called()
