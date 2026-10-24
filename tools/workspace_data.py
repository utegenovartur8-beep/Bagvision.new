"""Offline administrator tool. Never imported by HTTP handlers; never deletes Storage objects."""
import argparse
import copy
import datetime
import getpass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TABLES = ('actions', 'alerts', 'observations', 'photos', 'bags', 'sessions')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def directory(root, kind):
    root = Path(root).resolve()
    # Refuse a backup location outside ignored local data, or beside publication sources.
    if not root.is_relative_to(ROOT / 'data'):
        raise ValueError('Backup directory must be inside this project data/.')
    target = root / (datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + kind)
    target.mkdir(parents=True, mode=0o700)
    target.chmod(0o700)
    return target


def write_private(path, raw):
    with path.open('xb') as stream:
        os.chmod(path, 0o600)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def sqlite_signature(conn):
    return digest('\n'.join(conn.iterdump()).encode())


def sqlite_backup(path, root):
    folder = directory(root, 'sqlite')
    with sqlite3.connect(path) as live, sqlite3.connect(folder / 'state.sqlite3') as saved:
        live.backup(saved)
        if saved.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Backup integrity check failed; nothing cleared.')
        signature = sqlite_signature(saved)
        counts = {t: saved.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in TABLES}
        photos = [{'id': row[0], 'sha256': digest(row[1]), 'bytes': len(row[1])}
                  for row in saved.execute('SELECT id,data FROM photos')]
    (folder / 'state.sqlite3').chmod(0o600)
    manifest = {'format': 'bagvision-sqlite-backup-v1', 'source': str(Path(path).resolve()),
                'sha256': digest((folder / 'state.sqlite3').read_bytes()), 'logical_sha256': signature,
                'counts': counts, 'photos': photos, 'photo_recovery': 'JPEG bytes are embedded in state.sqlite3'}
    write_private(folder / 'manifest.json', encode(manifest))
    return folder, manifest


def verify(folder, kind):
    folder = Path(folder)
    manifest = json.loads((folder / 'manifest.json').read_bytes())
    if manifest['format'] != 'bagvision-' + kind + '-backup-v1':
        raise ValueError('Wrong backup type.')
    file = folder / ('state.sqlite3' if kind == 'sqlite' else 'state.json')
    if digest(file.read_bytes()) != manifest['sha256']:
        raise ValueError('Backup checksum mismatch.')
    if kind == 'cloud':
        for photo in manifest['photos']:
            if digest((folder / 'objects' / photo['file']).read_bytes()) != photo['sha256']:
                raise ValueError('Photo checksum mismatch.')
    return manifest


def clear_sqlite(path, root=ROOT / 'data/backups'):
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT / 'data') or not path.is_file():
        raise ValueError('Use an existing SQLite file within this project data/.')
    folder, manifest = sqlite_backup(path, root)
    verify(folder, 'sqlite')
    with sqlite3.connect(path) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN IMMEDIATE')
        if sqlite_signature(conn) != manifest['logical_sha256']:
            raise ValueError('Database changed during backup. Stop the server and retry; nothing cleared.')
        for table in TABLES:
            conn.execute('DELETE FROM ' + table)
        conn.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',
                     ('demo', json.dumps({'clock': time.time(), 'running': False, 'next_step': 0})))
        conn.execute("DELETE FROM meta WHERE key='cloud_last_tick'")
        if conn.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Integrity failure; cleanup rolled back.')
        assert all(conn.execute('SELECT count(*) FROM ' + t).fetchone()[0] == 0 for t in TABLES)
    return folder, manifest['counts']


def restore_sqlite(path, folder, root=ROOT / 'data/backups'):
    manifest = verify(folder, 'sqlite')
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT / 'data') or str(path) != manifest['source']:
        raise ValueError('Restore must target the original database path.')
    safety, _ = sqlite_backup(path, root)
    with sqlite3.connect(Path(folder) / 'state.sqlite3') as saved, sqlite3.connect(path) as live:
        saved.backup(live)
        assert live.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    return safety


def empty_payload(payload):
    result = copy.deepcopy(payload)
    if result is None:
        return None  # First normal request initializes an empty state, never demo fixtures.
    if result.get('format') != 'bagvision-store-v1':
        raise ValueError('Unknown cloud format; nothing cleared.')
    for table in TABLES:
        result['tables'][table] = []
    meta = [r for r in result['tables']['meta'] if r['key'] not in ('demo', 'cloud_last_tick')]
    meta.append({'key': 'demo', 'value': json.dumps({'clock': time.time(), 'running': False, 'next_step': 0})})
    result['tables']['meta'] = meta
    return result


def cloud_backup(remote, loaded, root):
    folder = directory(root, 'supabase')
    raw = encode(loaded)
    write_private(folder / 'state.json', raw)
    (folder / 'objects').mkdir(mode=0o700)
    photos = []
    for photo in (loaded['payload'] or {}).get('tables', {}).get('photos', []):
        path = photo['data']
        data = remote.download(path)  # A missing/inaccessible photo aborts cleanup.
        filename = digest(path.encode()) + '.jpg'
        if not (folder / 'objects' / filename).exists():
            write_private(folder / 'objects' / filename, data)
        photos.append({'id': photo['id'], 'path': path, 'file': filename, 'sha256': digest(data)})
    manifest = {'format': 'bagvision-cloud-backup-v1', 'sha256': digest(raw),
                'project_sha256': digest(remote.url.encode()), 'bucket': remote.bucket,
                'revision': loaded['revision'], 'photos': photos,
                'counts': {t: len((loaded['payload'] or {}).get('tables', {}).get(t, [])) for t in TABLES}}
    write_private(folder / 'manifest.json', encode(manifest))
    verify(folder, 'cloud')
    return folder, manifest


def clear_cloud(remote, root=ROOT / 'data/backups'):
    loaded = remote.rpc('bagvision_load_v1')
    folder, manifest = cloud_backup(remote, loaded, root)
    fresh = empty_payload(loaded['payload'])
    if fresh is not None:
        remote.rpc('bagvision_commit_v1', {'expected_revision': loaded['revision'], 'new_payload': fresh})
    # No Storage DELETE, ever. CAS protects writes arriving during backup.
    after = remote.rpc('bagvision_load_v1')
    if any((after['payload'] or {}).get('tables', {}).get(t) for t in TABLES):
        raise ValueError('Data arrived concurrently or cleanup was not confirmed. Backup retained; stop other writes and inspect.')
    return folder, manifest['counts']


def restore_cloud(remote, folder, root=ROOT / 'data/backups'):
    manifest = verify(folder, 'cloud')
    if manifest['project_sha256'] != digest(remote.url.encode()) or manifest['bucket'] != remote.bucket:
        raise ValueError('Backup belongs to another project/bucket.')
    saved = json.loads((Path(folder) / 'state.json').read_bytes())
    if saved['payload'] is None:
        raise ValueError('This backup predates initial state; no data to restore.')
    current = remote.rpc('bagvision_load_v1')
    safety, _ = cloud_backup(remote, current, root)
    for photo in manifest['photos']:
        # Cleanup retains every object. Refuse unexpected replacement/missing object.
        if digest(remote.download(photo['path'])) != photo['sha256']:
            raise ValueError('Storage object changed. Restore its JPEG from objects/ before restoring state.')
    remote.rpc('bagvision_commit_v1', {'expected_revision': current['revision'], 'new_payload': saved['payload']})
    return safety


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('clear', 'restore'))
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--sqlite', type=Path)
    target.add_argument('--cloud', action='store_true')
    parser.add_argument('--backup', type=Path, help='Verified backup folder for restore')
    args = parser.parse_args()
    try:
        if args.action == 'restore' and args.backup is None:
            parser.error('restore requires --backup')
        if args.cloud:
            sys.path.insert(0, str(ROOT / 'deploy/vercel-probe'))
            from supabase_store import Supabase
            # Hidden terminal entry; secrets never printed or written into backups.
            if not sys.stdin.isatty() and not all(os.environ.get(k) for k in ('SUPABASE_URL','SUPABASE_SECRET_KEY')):
                raise ValueError('Use an interactive terminal or existing environment variables. No credentials read.')
            url = os.environ.get('SUPABASE_URL') or getpass.getpass('Supabase URL (hidden): ')
            key = os.environ.get('SUPABASE_SECRET_KEY') or getpass.getpass('Supabase secret key (hidden): ')
            remote = Supabase(url, key, os.environ.get('SUPABASE_STORAGE_BUCKET', 'bag-photos'))
            remote.check_setup()
            result = clear_cloud(remote) if args.action == 'clear' else restore_cloud(remote, args.backup)
        else:
            result = clear_sqlite(args.sqlite) if args.action == 'clear' else restore_sqlite(args.sqlite, args.backup)
        print('Completed:', args.action, '— private verified backup:', result)
    except Exception as exc:
        # Never stringify third-party/network exceptions that might contain credentials.
        print('Not confirmed:', str(exc) if isinstance(exc, (ValueError,)) else type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
