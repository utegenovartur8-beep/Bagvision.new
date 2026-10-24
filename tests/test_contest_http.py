"""Real local HTTP parser/handler, byte transport; no listening socket or model."""
import json
from http.cookies import SimpleCookie
from types import SimpleNamespace
from backend.main import Handler
from backend.store import DomainError
from tests.test_bagvision import FakeSocket
from tests.test_product import Client
from tests import test_contest as scenarios


class HTTPClient(Client):
    def request(self,path,payload=None,mode='user',origin='http://localhost:8001'):
        raw=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else b''
        headers=[('POST' if payload is not None else 'GET')+' '+path+' HTTP/1.1','Host: localhost:8001','Origin: '+origin,'Content-Type: application/json','Content-Length: '+str(len(raw)),'X-BagVision-Mode: '+mode,'Cookie: '+'; '.join(k+'='+v for k,v in self.jar.items())]
        socket=FakeSocket(('\r\n'.join(headers)+'\r\n\r\n').encode()+raw)
        Handler(socket,('127.0.0.1',0),SimpleNamespace(store=self.gateway.store))
        head,body=bytes(socket.output).split(b'\r\n\r\n',1);status=int(head.split(b' ')[1])
        for line in head.decode().split('\r\n'):
            if line.lower().startswith('set-cookie:'):
                for k,v in SimpleCookie(line.split(':',1)[1]).items():self.jar[k]=v.value
        if status>=400:raise DomainError(json.loads(body)['error'],status)
        return body if b'Content-Type: image/jpeg' in head else json.loads(body)


class HTTPContestTests(scenarios.ContestTests):
    def setUp(self):
        super().setUp()
        self.a,self.b,self.admin=[HTTPClient(self.gateway) for _ in range(3)]
        for c in (self.a,self.b,self.admin):c.boot()
        self.admin.login()
