"""Explicit real-model workflow on a COPY of the local catalogue; no cloud writes."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from unittest.mock import patch
from backend.engines import NeuralEngine
from backend.store import Store,DomainError
from backend.service import LocalGateway
from tests.test_product import Client
from tools.import_catalog import image_payload,sources


def main():
    root=Path(__file__).resolve().parents[1]
    engine=NeuralEngine(model='small',detector='mobile',device='cpu',allow_auto=False,allow_download=False)
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'test.sqlite3'
        with sqlite3.connect(root/'data/neural.sqlite3') as original,sqlite3.connect(path) as working:original.backup(working)
        store=Store(path,engine=engine);gateway=LocalGateway(store)
        with patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
            a,b,admin=[Client(gateway) for _ in range(3)]
            for client in (a,b,admin):client.boot()
            admin.login()
            rows=admin.request('/api/state',mode='admin')['bags']
            catalog=next(row for row in rows if row['catalog'] and row['catalog']['source_id']=='personal-local:bag_1')
            query_image=image_payload((root/'experiments/five-bags/images/IMG_4349.jpeg').read_bytes())
            unknown_image=image_payload((root/'experiments/five-bags/images/IMG_4357.jpeg').read_bytes())
            started=time.monotonic()
            personal=a.request('/api/user/bags',a.event(name='Private test A',images=[query_image]))['bag_id']
            other=b.request('/api/user/bags',b.event(name='Private test B',images=[unknown_image]))['bag_id']
            query_id=a.request('/api/user/search',a.event(bag_id=personal))['query_id']
            query=a.request('/api/user/queries/'+query_id)
            assert query['candidates'][0]['bag_id']==catalog['id']
            assert all(c['bag_id'] not in (personal,other) for c in query['candidates'])
            assert query['selected'] is None
            a.request('/api/user/select',a.event(query_id=query_id,catalog_id=catalog['id']))
            assert not a.request('/api/user/queries/'+query_id)['route']['observations']
            admin.request('/api/admin/plan',admin.event(bag_id=catalog['id'],flight='BV101'),'admin')
            route_id=None
            for zone in ('checkin','sort','b','a','aircraft_a'):
                observed=admin.request('/api/admin/observations',admin.event(zone=zone,source='upload',image=query_image),'admin')
                state=admin.request('/api/state',mode='admin');task=next(t for t in state['alerts'] if t['kind']=='identity' and t['observation_id']==observed['observation_id'])
                assert not any(o['id']==observed['observation_id'] for o in a.request('/api/user/queries/'+query_id)['route']['observations'])
                if zone=='a':
                    try:admin.request('/api/admin/actions',admin.event(kind='restore',alert_id=route_id),'admin')
                    except DomainError as exc:assert exc.status==409
                    else:raise AssertionError('Premature restore accepted')
                admin.request('/api/admin/actions',admin.event(kind='confirm',alert_id=task['id'],bag_id=catalog['id']),'admin')
                if zone=='b':
                    route_id=next(t['id'] for t in admin.request('/api/state',mode='admin')['alerts'] if t['kind']=='route' and t['bag_id']==catalog['id'] and t['state']!='closed')
                    try:admin.request('/api/admin/actions',admin.event(kind='restore',alert_id=route_id),'admin')
                    except DomainError as exc:assert exc.status==409
                    else:raise AssertionError('Restore without new observation')
                if zone=='a':admin.request('/api/admin/actions',admin.event(kind='restore',alert_id=route_id),'admin')
            result=a.request('/api/user/queries/'+query_id)
            assert result['route']['observations'][0]['zone']=='aircraft_a'
            other_query=b.request('/api/user/search',b.event(bag_id=other))['query_id']
            unknown=b.request('/api/user/queries/'+other_query);assert unknown['selected'] is None
            payload=b.event(query_id=other_query,description='Red backpack, no candidate accepted')
            ticket=b.request('/api/user/tickets',payload);assert b.request('/api/user/tickets',payload)==ticket
            before_a=a.request('/api/state')['tickets']
            admin.request('/api/admin/tickets',admin.event(ticket_id=ticket['ticket_id'],kind='claim'),'admin')
            assert b.request('/api/user/tickets/'+ticket['ticket_id'])['state']=='working'
            assert before_a==a.request('/api/state')['tickets']
            b.gateway=LocalGateway(Store(path,engine=engine));assert b.request('/api/state')['tickets'][0]['id']==ticket['ticket_id']
            items,missing=sources(root/'bagvision-gallery.zip',root/'experiments/five-bags/manifest.json')
            with store.db() as db:before={t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('bags','photos','actions')}
            duplicates=[store.catalog_import(item,{'role':'staff','owner':'admin:offline-import'}) for item in items]
            with store.db() as db:after={t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in before}
            assert before==after and all(item['duplicate'] for item in duplicates)
            # Contest flow: later searches/views must not replace the one-time binding.
            extra=a.event(bag_id=personal,images=[query_image])
            for _ in range(2):assert a.request('/api/user/bags',extra)['bag_id']==personal
            bound=next(bag for bag in a.request('/api/state')['bags'] if bag['id']==personal)
            assert len(bound['photos'])==2 and bound['link']['catalog_id']==catalog['id']
            a.request('/api/user/search',a.event(bag_id=personal,photo_id=bound['photos'][1]))
            bound=next(bag for bag in a.request('/api/state')['bags'] if bag['id']==personal)
            assert bound['route']['observations'][0]['zone']=='aircraft_a'
            original_photo=bound['photos'][0]
            correction=admin.event(observation_id=bound['route']['observations'][0]['id'],note='Isolated wrong boarding confirmation')
            for _ in range(2):admin.request('/api/admin/corrections',correction,'admin')
            assert a.request('/api/state')['bags'][0]['route']['observations'][0]['zone']=='a'
            raw_before=admin.request('/api/photos/'+original_photo+'?mode=admin')
            deletion=a.event(bag_id=personal)
            for _ in range(2):a.request('/api/user/delete',deletion)
            assert a.request('/api/state')['bags']==[]
            assert admin.request('/api/photos/'+original_photo+'?mode=admin')==raw_before
            assert b.request('/api/state')['bags'][0]['id']==other
            report={'ok':True,'engine':engine.status(),'scope':'Actual model/photos; copied SQLite catalogue; service clients with separate cookie jars; no browser or live Supabase',
                    'seconds':round(time.monotonic()-started,2),'functional_query_in_catalog':True,
                    'accuracy_note':'Functional workflow photo also present in the all-views catalogue. Independent accuracy is ONLY catalog-holdout.json, created before import.',
                    'first_candidate_correct':True,'unknown_decision':unknown['result'],'unknown_assigned':False,
                    'import_replay_objects':len(duplicates),'import_replay_counts_unchanged':before==after,
                    'confirmed_zones':[o['zone'] for o in reversed(result['route']['observations'])],
                    'checks':['cookie A/B isolation','no self index','manual user selection','no invented route','manual staff observations','wrong zone','premature recovery denied','fresh confirmed recovery','board','explicit no-match ticket','idempotent ticket','admin claim and owner-only update','reload persisted','repeat import no duplicates','stable binding after a new search','extra view without a new bag','retracted boarding rolls back last sighting','private soft delete preserves catalogue/photos/other user']}
            out=root/'data/product-neural-journey.json';out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
