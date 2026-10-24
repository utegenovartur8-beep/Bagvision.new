"""Postgres is authoritative; short-lived SQLite units reuse the tested domain rules.

No file database, global Store, persistent process state or JPEG-in-Postgres.
Each request loads a fresh revision and atomically compares-and-swaps the result.
"""
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager

from backend.store import Store, DomainError

TABLES = ('flights', 'zones', 'bags', 'photos', 'observations', 'alerts', 'actions', 'meta', 'sessions')


class Conflict(Exception):
    pass


class Supabase:
    def __init__(self, url=None, key=None, bucket=None):
        self.url = (url if url is not None else os.environ.get('SUPABASE_URL', '')).rstrip('/')
        self.key = key if key is not None else os.environ.get('SUPABASE_SECRET_KEY', '')
        self.bucket = bucket if bucket is not None else os.environ.get('SUPABASE_STORAGE_BUCKET', '')
        parsed = urllib.parse.urlsplit(self.url)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or not self.key or self.bucket != 'bag-photos'):
            raise DomainError('Не настроен Supabase: проверьте серверные переменные проекта.', 503)

    def request(self, method, path, value=None, raw=None):
        headers = {'apikey': self.key}
        # Legacy JWT keys require Bearer; modern sb_secret keys use the API gateway.
        if self.key.startswith('eyJ'):
            headers['Authorization'] = 'Bearer ' + self.key
        if raw is not None:
            data = raw
            headers['Content-Type'] = 'image/jpeg'
            headers['x-upsert'] = 'false'
        else:
            data = json.dumps(value, allow_nan=False).encode() if value is not None else None
            headers['Content-Type'] = 'application/json'
        try:
            request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
            with urllib.request.urlopen(request, timeout=30) as response:
                result = response.read()
                return result if method == 'GET' and '/object/' in path else json.loads(result) if result else None
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read(16384))
                code = body.get('code') if isinstance(body, dict) else None
            except (ValueError, OSError):
                code = None
            if exc.code == 409 and code == 'PT409':
                raise Conflict() from None
            if code in ('PGRST202', '42883', '42P01'):
                raise DomainError('Миграция Supabase не применена. Выполните 001_shared_state.sql.', 503) from None
            if code == '42501':
                raise DomainError('Нет прав Supabase: повторно примените миграцию с явными GRANT.', 503) from None
            raise DomainError('Ошибка Supabase. Проверьте миграцию, закрытый bucket и доступность сервиса.', 503) from None
        except (urllib.error.URLError, OSError, ValueError):
            # Do not expose credentials, response bodies or URLs in errors/logs.
            raise DomainError('Supabase временно недоступен. Повторите запрос с прежним event_id.', 503) from None

    def rpc(self, name, payload=None):
        return self.request('POST', '/rest/v1/rpc/' + name, payload or {})

    def check_setup(self):
        status = self.rpc('bagvision_status_v1')
        if not isinstance(status, dict) or status.get('migration') != 'bagvision-shared-v1':
            raise DomainError('Версия миграции Supabase не соответствует приложению.', 503)
        bucket = self.request('GET', '/storage/v1/bucket/' + urllib.parse.quote(self.bucket, safe=''))
        if not isinstance(bucket, dict) or bucket.get('public') is not False:
            raise DomainError('Хранилище bag-photos должно быть закрытым.', 503)
        return {'ok': True, 'storage': 'supabase', 'migration': status['migration']}

    def upload(self, path, data):
        self.request('POST', '/storage/v1/object/' + self.bucket + '/' + urllib.parse.quote(path, safe='/'), raw=data)

    def download(self, path):
        return self.request('GET', '/storage/v1/object/authenticated/' + self.bucket + '/' + urllib.parse.quote(path, safe='/'))

    def remove(self, paths):
        if paths:
            self.request('DELETE', '/storage/v1/object/' + self.bucket, {'prefixes': paths})


class Unit(Store):
    """Disposable transaction workspace, reconstructed from Postgres every request."""
    def __init__(self, engine, payload=None):
        self.connection = sqlite3.connect(':memory:')
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys=ON')
        self.pending = {}
        try:
            super().__init__(':memory:', engine=engine)
            if payload is not None:
                self.restore(payload)
                self.pending.clear()  # The temporary bootstrap was never uploaded.
        except Exception:
            self.connection.close()
            raise

    @contextmanager
    def db(self):
        with self.connection:
            yield self.connection

    def add_photo(self, db, bag_id, data, features, demo):
        photo_id = self.uid('ph_')
        path = 'bagvision/' + uuid.uuid4().hex + '.jpg'
        self.pending[path] = data
        db.execute('INSERT INTO photos VALUES(?,?,?,?,?)',
                   (photo_id, bag_id, path.encode(), json.dumps(features), int(demo)))
        return photo_id

    def login(self, profile):
        result = super().login(profile)
        with self.db() as db:
            db.execute('UPDATE sessions SET token=? WHERE token=?',
                       (hashlib.sha256(result['token'].encode()).hexdigest(), result['token']))
        return result

    def session(self, token):
        if not isinstance(token, str) or not 16 <= len(token) <= 256:
            raise DomainError('Откройте рабочее пространство заново.', 401)
        return super().session(hashlib.sha256(token.encode()).hexdigest())

    def dump(self):
        tables = {}
        for table in TABLES:
            rows = []
            for row in self.connection.execute(f'SELECT * FROM {table} ORDER BY rowid'):
                item = dict(row)
                if table == 'photos':
                    item['data'] = bytes(item['data']).decode()
                rows.append(item)
            tables[table] = rows
        return {'format': 'bagvision-store-v1', 'tables': tables}

    def restore(self, payload):
        if payload.get('format') != 'bagvision-store-v1':
            raise DomainError('Несовместимый формат общей базы. Данные не изменены.', 503)
        db = self.connection
        db.commit()
        db.execute('PRAGMA foreign_keys=OFF')
        try:
            with db:
                for table in reversed(TABLES):
                    db.execute(f'DELETE FROM {table}')
                for table in TABLES:
                    columns = [row[1] for row in db.execute(f'PRAGMA table_info({table})')]
                    for source in payload['tables'][table]:
                        row = dict(source)
                        if table == 'photos':
                            row['data'] = row['data'].encode()
                        db.execute(f'INSERT INTO {table} ({",".join(columns)}) VALUES ({",".join("?" for _ in columns)})',
                                   [row[name] for name in columns])
        finally:
            db.execute('PRAGMA foreign_keys=ON')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise DomainError('Нарушена целостность общей базы. Данные не изменены.', 503)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


class SharedStore:
    def __init__(self, engine, remote=None, workspace_only=False):
        if not engine.neural or engine.status().get('automatic_matching'):
            raise RuntimeError('Shared deployment requires a manual-confirmation neural engine.')
        self.engine, self.remote = engine, remote if remote is not None else Supabase()
        self.workspace_only = workspace_only

    def execute(self, operation, token=None, payload=None):
        for attempt in range(6):
            loaded = self.remote.rpc('bagvision_load_v1')
            if not isinstance(loaded, dict) or loaded.get('schema_version') != 1:
                raise DomainError('Сначала примените миграцию Supabase.', 503)
            unit = Unit(self.engine, loaded['payload'])
            before = canonical(loaded['payload'])
            uploaded, commit_started = [], False
            try:
                if operation=='offline_catalog_import':
                    result=unit.catalog_import(payload,{'role':'staff','owner':'admin:offline-import'})
                elif operation=='offline_catalog_reindex':
                    unit.catalog_photo_bytes=lambda row:self.remote.download(bytes(row['data']).decode())
                    result=unit.catalog_reindex(payload,{'role':'staff','owner':'admin:offline-import'})
                elif operation.startswith('product_'):
                    unit.catalog_photo_bytes=lambda row:self.remote.download(bytes(row['data']).decode())
                    result=unit.product_execute(operation,token,payload)
                    if operation in ('product_user_photo','product_admin_photo'):
                        return self.remote.download(bytes(result).decode())
                elif operation in ('login', 'workspace_login'):
                    result = unit.login('workspace' if operation == 'workspace_login' else (payload or {}).get('profile'))
                else:
                    # A photo capability is verified by pitch_api before this internal call.
                    session = Store.session(unit, token) if operation == 'photo_cap' else unit.session(token)
                    if self.workspace_only and session['owner'] != 'presentation':
                        raise DomainError('Откройте рабочее пространство заново.', 401)
                    if operation in ('register', 'observe'):
                        rows = unit.connection.execute('SELECT features FROM photos WHERE demo=0 AND bag_id IS NOT NULL')
                        if any(not self.engine.compatible(json.loads(row[0])) for row in rows):
                            raise DomainError('Модель эталонов отличается от текущей. Требуется явное обновление признаков.', 503)
                    if operation in ('photo', 'photo_cap'):
                        # Existing photo() checks the owner, including confirmed observations.
                        path = unit.photo(payload['photo_id'], session).decode()
                        return self.remote.download(path)
                    if operation == 'snapshot':
                        with unit.db() as db:
                            demo = unit.get_meta(db, 'demo')
                            previous = unit.get_meta(db, 'cloud_last_tick') or time.time()
                            if demo['running'] and session['owner'] != 'presentation':
                                unit.set_meta(db, 'cloud_last_tick', time.time())
                        if demo['running'] and session['owner'] != 'presentation':
                            unit.tick(max(0, min(5, time.time() - previous)))
                        result = unit.snapshot(session)
                    elif operation in ('register', 'observe', 'perform', 'settings', 'demo_control'):
                        # No role/owner/image features supplied by the browser are trusted.
                        result = getattr(unit, operation)(payload, session)
                        if operation == 'demo_control':
                            with unit.db() as db:
                                unit.set_meta(db, 'cloud_last_tick', time.time())
                    else:
                        raise DomainError('Метод не найден.', 404)
                after = unit.dump()
                if canonical(after) == before:
                    return result
                active_paths = {row['data'] for row in after['tables']['photos']}
                for path, data in unit.pending.items():
                    if path in active_paths:
                        self.remote.upload(path, data)
                        uploaded.append(path)
                commit_started = True
                self.remote.rpc('bagvision_commit_v1', {'expected_revision': loaded['revision'], 'new_payload': after})
                # Old synthetic objects removed by an explicit demo reset can be reclaimed.
                old_paths = {r['data'] for r in (loaded['payload'] or {}).get('tables', {}).get('photos', [])}
                # Historical Storage objects are retained; no automatic deletion.
                return result
            except Conflict:
                if not (operation.startswith('product_') or operation in ('offline_catalog_import','offline_catalog_reindex')):
                    self.cleanup(uploaded)  # Legacy transaction regression path only.
                if attempt == 5:
                    raise DomainError('Состояние изменилось одновременно. Повторите запрос с тем же event_id.', 409) from None
            except Exception:
                # After a timeout the commit may have succeeded: never delete possibly referenced files.
                if not commit_started and not (operation.startswith('product_') or operation in ('offline_catalog_import','offline_catalog_reindex')):
                    self.cleanup(uploaded)
                raise
            finally:
                unit.connection.close()
        raise DomainError('Не удалось сохранить общее состояние.', 409)

    def cleanup(self, paths):
        try:
            self.remote.remove(list(paths))
        except Exception:
            pass  # Cleanup failure must never undo committed domain state or leak credentials.
