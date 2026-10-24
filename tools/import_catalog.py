"""Explicit idempotent import. Never called on startup or deployment; never deletes data."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import time
import zipfile
import getpass
from PIL import Image, ImageOps

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.engines import NeuralEngine
from backend.store import Store,DomainError


def image_payload(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image=ImageOps.exif_transpose(image).convert('RGB');image.thumbnail((1000,1000));stream=io.BytesIO();image.save(stream,'JPEG',quality=85)
    return {'type':'image/jpeg','data':base64.b64encode(stream.getvalue()).decode()}


def sources(archive,personal):
    result=[];missing=[]
    if personal.is_file():
        data=json.loads(personal.read_text());groups={}
        for row in data['references']+data['queries']:
            # The three previously unknown photos were visually inspected: one red backpack.
            identity=row.get('bag_id') or 'bag_5'
            groups.setdefault(identity,[]).append(personal.parent/row['path'])
        names={'bag_1':'Чёрный кожаный рюкзак','bag_2':'Чёрный рюкзак с рисунком','bag_3':'Чёрный прямоугольный рюкзак','bag_4':'Серый рюкзак','bag_5':'Красный рюкзак'}
        for group,files in groups.items():
            absent=[str(p.relative_to(ROOT)) for p in files if not p.is_file()];missing.extend(absent)
            if absent:continue
            raw=[p.read_bytes() for p in files]
            result.append({'source_id':'personal-local:'+group,'name':names[group],'origin':'personal-local',
                'identity_group':group,'files':[p.name for p in files],
                'grouping':'manifest' if group!='bag_5' else 'visual inspection of IMG_4357/4358/4359; original query label unknown',
                'content_hash':hashlib.sha256(b''.join(hashlib.sha256(v).digest() for v in raw)).hexdigest(),
                'images':[image_payload(v) for v in raw]})
    else:missing.append(str(personal))
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            manifest=json.loads(z.read('bagvision-gallery/manifest.json'))
            if manifest['schema']!='bagvision-gallery-transfer-v1' or len(manifest['items'])!=10:raise ValueError('Expected exactly 10 transfer objects.')
            if len({i['source_id'] for i in manifest['items']})!=10:raise ValueError('Duplicate source_id in archive.')
            for item in manifest['items']:
                raw=[]
                for filename in item['photos']:
                    if Path(filename).is_absolute() or '..' in Path(filename).parts:raise ValueError('Unsafe archive path.')
                    value=z.read('bagvision-gallery/'+filename)
                    if hashlib.sha256(value).hexdigest()!=item['sha256']:raise ValueError('Checksum mismatch: '+item['source_id'])
                    raw.append(value)
                result.append({**{k:v for k,v in item.items() if k not in ('verified_in_bagvision','route_observations')},
                    'content_hash':hashlib.sha256(b''.join(hashlib.sha256(v).digest() for v in raw)).hexdigest(),
                    'images':[{'type':'image/jpeg','data':base64.b64encode(v).decode()} for v in raw]})
    else:missing.append(str(archive))
    return result,missing


def backup_cloud_state(remote, backup_root=None, reindex=False):
    """Save and verify a private snapshot before any cloud catalogue write."""
    root=backup_root or ROOT/'data/backups'
    backup=root/('before-cloud-'+('reindex-' if reindex else 'import-')+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3))
    backup.mkdir(parents=True,mode=0o700)
    saved=remote.rpc('bagvision_load_v1')
    target=backup/'state.json'
    target.write_text(json.dumps(saved,ensure_ascii=False,allow_nan=False))
    target.chmod(0o600)
    if json.loads(target.read_text())!=saved:
        raise ValueError('Cloud backup verification failed.')
    return backup


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=ROOT/'data/neural.sqlite3')
    parser.add_argument('--cloud',action='store_true')
    parser.add_argument('--reindex',nargs='+',metavar='SOURCE_ID',help='Explicitly recompute only existing source IDs; preserve photo IDs and bytes')
    parser.add_argument('--holdout',action='store_true',help='Evaluate original four references versus 11 distinct held-out photos before import')
    parser.add_argument('--archive',type=Path,default=ROOT/'bagvision-gallery.zip')
    parser.add_argument('--personal',type=Path,default=ROOT/'experiments/five-bags/manifest.json')
    parser.add_argument('--report',type=Path,default=ROOT/'data/catalog-import.json')
    args=parser.parse_args();items,missing=sources(args.archive,args.personal)
    if args.reindex:
        if not args.cloud and not args.db.is_file():raise ValueError('Existing database is required for reindexing.')
        unknown=set(args.reindex)-{item['source_id'] for item in items}
        if unknown:raise ValueError('Source materials missing: '+', '.join(sorted(unknown)))
        items=[item for item in items if item['source_id'] in args.reindex]
    engine=NeuralEngine(model='small',detector='mobile',device='cpu',allow_auto=False,allow_download=False)
    started=time.monotonic()
    if args.holdout:
        from backend.evaluate import run
        report=run(args.personal,engine=engine)
        path=ROOT/'data/catalog-holdout.json';path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');os.chmod(path,0o600)
        print('Independent holdout saved:',path,flush=True)
    if args.cloud:
        sys.path.insert(0,str(ROOT/'deploy/vercel-probe'))
        from supabase_store import Supabase,SharedStore
        values={name:os.environ.get(name) for name in ('SUPABASE_URL','SUPABASE_SECRET_KEY')}
        if not all(values.values()) and not sys.stdin.isatty():raise ValueError('Use interactive terminal for hidden preview Supabase credentials.')
        for name,value in values.items():
            if not value:values[name]=getpass.getpass(name+' (preview Production; hidden): ')
        remote=Supabase(values['SUPABASE_URL'],values['SUPABASE_SECRET_KEY'],os.environ.get('SUPABASE_STORAGE_BUCKET','bag-photos'))
        remote.check_setup();store=SharedStore(engine,remote)
        backup=backup_cloud_state(remote,reindex=bool(args.reindex))
        # Contains private object paths and the complete authoritative state;
        # photographs remain untouched in the private Storage bucket.
        print('Private cloud state backup:',backup,flush=True)
        def apply(item):return store.execute('offline_catalog_reindex' if args.reindex else 'offline_catalog_import',payload=item)
    else:
        # Full private backup before the explicit import. No deletion/restore is performed.
        if args.db.is_file():
            backup=ROOT/'data/backups'/('before-catalog-'+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3))
            backup.mkdir(parents=True,mode=0o700)
            with sqlite3.connect(args.db) as live,sqlite3.connect(backup/'state.sqlite3') as saved:live.backup(saved)
            (backup/'state.sqlite3').chmod(0o600)
            with sqlite3.connect(backup/'state.sqlite3') as saved:
                if saved.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Backup integrity failure.')
            print('Private SQLite backup:',backup,flush=True)
        store=Store(args.db,engine=engine)
        def apply(item):return (store.catalog_reindex if args.reindex else store.catalog_import)(item,{'role':'staff','owner':'admin:offline-import'})
    results=[]
    for item in items:
        row=apply(item);results.append({'source_id':item['source_id'],'views':len(item['images']),**row})
        print(item['source_id'],row['status'],'duplicate='+str(row['duplicate']),flush=True)
    report={'cloud':args.cloud,'engine':engine.status(),'items':results,'missing':missing,'wall_seconds':round(time.monotonic()-started,2)}
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');os.chmod(args.report,0o600)
    print('Report:',args.report,'Objects:',len(results),'ready:',sum(r['status']=='ready' for r in results),'missing:',len(missing))


if __name__=='__main__':
    try:main()
    except Exception as exc:
        # Do not print third-party response bodies or credential-bearing network errors.
        print('Import failed:',exc.message if isinstance(exc,DomainError) else str(exc) if isinstance(exc,ValueError) else type(exc).__name__,file=sys.stderr)
        raise SystemExit(1) from None
