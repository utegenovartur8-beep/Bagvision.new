"""Same cookie-only HTTP contract for SQLite and Vercel. No browser-supplied owners."""
from http.cookies import SimpleCookie
from urllib.parse import urlsplit, parse_qs
from .store import DomainError

GUEST='bv_guest'
ADMIN='bv_admin'
API_CONTRACT='bagvision-guest-admin-v1'


def cookies(raw):
    parsed=SimpleCookie()
    try:parsed.load(raw or '')
    except Exception:return {}
    return {key:value.value for key,value in parsed.items()}


def cookie_header(name,value,secure=False,age=365*86400):
    item=SimpleCookie();item[name]=value
    item[name]['httponly']=True;item[name]['samesite']='Strict';item[name]['path']='/'
    item[name]['max-age']=age
    if secure:item[name]['secure']=True
    return item.output(header='').strip()


class LocalGateway:
    def __init__(self,store):self.store=store
    def execute(self,operation,token=None,payload=None):return self.store.product_execute(operation,token,payload)


def handle(gateway,method,path,headers,payload=None,secure=False):
    parsed=urlsplit(path);parts=parsed.path.strip('/').split('/');query=parse_qs(parsed.query)
    jar=cookies(headers.get('cookie',''));guest=jar.get(GUEST);admin=jar.get(ADMIN)
    extra={'X-BagVision-API':API_CONTRACT};payload=payload or {}
    if method=='POST':
        origin=headers.get('origin')
        if origin:
            source=urlsplit(origin)
            if source.netloc!=headers.get('host') or source.scheme!=('https' if secure else 'http'):
                raise DomainError('Запрос с другого сайта запрещён.',403)
    if method=='POST' and parsed.path=='/api/session':
        result=gateway.execute('product_guest',guest)
        if result.get('cookie'):extra['Set-Cookie']=cookie_header(GUEST,result['cookie'],secure)
        return {'guest':True},extra
    if method=='POST' and parsed.path=='/api/pilot-requests':
        return gateway.execute('product_pilot_create',None,payload),extra
    if method=='GET' and parsed.path=='/api/admin/pilot-requests':
        return gateway.execute('product_admin_pilots',admin),extra
    if method=='POST' and parsed.path=='/api/admin/login':
        result=gateway.execute('product_admin_login',guest,payload)
        if result.get('denied'):raise DomainError('Неверный пароль.' if result['denied']==401 else 'Слишком много попыток. Повторите через минуту.',result['denied'])
        extra['Set-Cookie']=cookie_header(ADMIN,result['cookie'],secure,8*3600)
        return {'admin':True},extra
    if method=='POST' and parsed.path=='/api/admin/logout':
        result=gateway.execute('product_admin_logout',admin)
        return result,{**extra,'Set-Cookie':cookie_header(ADMIN,'',secure,0)}
    if method=='GET' and parsed.path=='/api/state':
        is_admin=headers.get('x-bagvision-mode')=='admin'
        return gateway.execute('product_admin_state' if is_admin else 'product_user_state',admin if is_admin else guest),extra
    if method=='GET' and len(parts)==3 and parts[:2]==['api','photos']:
        is_admin=query.get('mode',['user'])[0]=='admin'
        return gateway.execute('product_admin_photo' if is_admin else 'product_user_photo',admin if is_admin else guest,{'id':parts[2]}),extra
    if len(parts)>=3 and parts[0]=='api' and parts[1] in ('user','admin'):
        is_admin=parts[1]=='admin';token=admin if is_admin else guest
        if method=='GET' and len(parts)==4 and parts[2] in ('bags','queries','tickets'):
            return gateway.execute('product_admin_get' if is_admin else 'product_user_get',token,{'kind':parts[2],'id':parts[3]}),extra
        methods={
            '/api/user/delete':'product_user_delete','/api/admin/corrections':'product_admin_correct',
            '/api/user/bags':'product_user_save','/api/user/search':'product_user_search',
            '/api/user/select':'product_user_select','/api/user/tickets':'product_user_ticket',
            '/api/admin/catalog':'product_admin_catalog','/api/admin/plan':'product_admin_plan',
            '/api/admin/observations':'product_admin_observe','/api/admin/actions':'product_admin_action',
            '/api/admin/settings':'product_admin_settings','/api/admin/tickets':'product_admin_ticket',
        }
        if method=='POST' and parsed.path in methods:return gateway.execute(methods[parsed.path],token,payload),extra
    raise DomainError('Метод не найден.',404)
