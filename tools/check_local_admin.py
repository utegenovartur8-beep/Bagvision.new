"""Real HTTP check of start-neural.command using an isolated temporary SQLite DB.

Never connects to an already running server. Uses its own random Cyrillic password;
does not read, print or change the user's administrative password or application DB.
"""
import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import queue
import secrets
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


class Client:
    def __init__(self,root):
        self.root=root;self.cookies=http.cookiejar.CookieJar()
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self,path,payload=None,admin=False,extra=None):
        raw=json.dumps(payload,ensure_ascii=False).encode('utf-8') if payload is not None else None
        headers={'Content-Type':'application/json','X-BagVision-Mode':'admin' if admin else 'user',
                 'Origin':self.root,**(extra or {})}
        req=urllib.request.Request(self.root+path,data=raw,headers=headers,method='POST' if payload is not None else 'GET')
        try:response=self.opener.open(req,timeout=15)
        except urllib.error.HTTPError as exc:response=exc
        with response:
            return response.status,json.load(response),response.headers


def verify(root,pid,password):
    a=Client(root);b=Client(root)
    def check(client,path,status,payload=None,admin=False,extra=None):
        actual,data,headers=client.request(path,payload,admin,extra)
        if actual!=status:raise RuntimeError(f'{path}: HTTP {actual}, expected {status}')
        print(('POST' if payload is not None else 'GET'),path,'HTTP',actual,flush=True)
        return data,headers
    health,_=check(a,'/api/health',200)
    if health.get('pid')!=pid or health.get('api_contract')!='bagvision-guest-admin-v1':raise RuntimeError('Unexpected server identity; refusing to test another process.')
    _,headers=check(a,'/api/session',200,{})
    if 'HttpOnly' not in headers.get('Set-Cookie',''):raise RuntimeError('Guest cookie must be HttpOnly.')
    check(a,'/api/state',200)
    check(a,'/api/state',401,admin=True)
    check(a,'/api/admin/login',401,{'password':'incorrect-'+secrets.token_hex(12)},admin=True)
    data,headers=check(a,'/api/admin/login',200,{'password':password},admin=True)
    if data!={'admin':True} or 'HttpOnly' not in headers.get('Set-Cookie',''):raise RuntimeError('Administrative session was not issued correctly.')
    data,_=check(a,'/api/state',200,admin=True)
    if data.get('mode')!='admin' or not isinstance(data.get('bags'),list):raise RuntimeError('Catalogue response is invalid.')
    check(b,'/api/session',200,{})
    check(b,'/api/state',401,admin=True)
    guest=next(c.value for c in b.cookies if c.name=='bv_guest')
    check(b,'/api/state',403,admin=True,extra={'Cookie':'bv_admin='+guest})
    original_cookie='; '.join(c.name+'='+c.value for c in a.cookies)
    check(a,'/api/admin/logout',200,{},admin=True)
    check(a,'/api/state',401,admin=True)
    check(a,'/api/state',401,admin=True,extra={'Cookie':original_cookie})
    check(a,'/api/state',200)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=8001);args=parser.parse_args()
    password='Проверка-кириллицы-'+secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix='bagvision-admin-http-') as folder:
        env={**os.environ,'BAGVISION_ADMIN_PASSWORD':password,'BAGVISION_PORT':str(args.port)}
        process=subprocess.Popen(['bash','start-neural.command','--device','cpu','--db',str(Path(folder)/'state.sqlite3')],
            cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
        lines=queue.Queue();output=[]
        def read():
            for line in process.stdout:
                output.append(line);lines.put(line)
        reader=threading.Thread(target=read,daemon=True);reader.start()
        try:
            deadline=time.monotonic()+120;ready=False
            while time.monotonic()<deadline:
                try:line=lines.get(timeout=.2)
                except queue.Empty:
                    if process.poll() is not None:break
                    continue
                if line.startswith('BagVision слушает '):
                    print(line.strip(),flush=True);ready=True;break
            if not ready:
                # Only a known sanitized startup error, never an arbitrary model traceback.
                error=next((s.strip() for s in output if s.startswith(('Не удалось запустить BagVision:','Порт '))),None)
                raise RuntimeError(error or 'Штатная команда не запустила HTTP-сервер за 120 секунд.')
            verify('http://127.0.0.1:'+str(args.port),process.pid,password)
            print('OK: real HTTP, real neural startup, Cyrillic password, logout, guest isolation. Temporary DB only.')
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            reader.join(timeout=2)
            if password in ''.join(output):raise RuntimeError('Secret appeared in server output; log withheld.')


if __name__=='__main__':
    try:main()
    except (RuntimeError,OSError,urllib.error.URLError) as exc:
        print('HTTP check not completed:',str(exc))
        raise SystemExit(1) from None
