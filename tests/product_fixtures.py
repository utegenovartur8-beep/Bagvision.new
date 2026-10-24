"""Sanitized snapshots for template checks, not a browser or cloud validation."""
import json
import os
from unittest.mock import patch
from tests.test_product import Client
from tests.test_shared_store import cloud,Remote
from tests.test_neural_engine import TestEngine
from tests.test_bagvision import photo


def main():
    remote=Remote();gateway=cloud.SharedStore(TestEngine(),remote);fixtures=[]
    with patch.dict(os.environ,{'BAGVISION_ADMIN_PASSWORD':'test-administrator-secret'}):
        a,b,admin=[Client(gateway) for _ in range(3)]
        for client in (a,b,admin):client.boot()
        admin.login()
        def capture(label):
            for mode,client in (('user',a),('admin',admin)):
                fixtures.append({'name':label+'-'+mode,'mode':mode,'state':client.request('/api/state',mode=mode)})
        capture('empty')
        bag=admin.request('/api/admin/catalog',admin.event(name='Сумка каталога <script>',flight='BV101',images=[photo(),photo()]),'admin')['bag_id']
        own=a.request('/api/user/bags',a.event(name='ДлинноеНазвание'*5,images=[photo()]))['bag_id'];capture('saved')
        query=a.request('/api/user/search',a.event(bag_id=own))['query_id'];capture('ranked')
        ticket=a.request('/api/user/tickets',a.event(query_id=query,description='Please inspect'))['ticket_id'];capture('ticket-open')
        admin.request('/api/admin/tickets',admin.event(ticket_id=ticket,kind='claim'),'admin');capture('working')
        admin.request('/api/admin/tickets',admin.event(ticket_id=ticket,kind='propose',catalog_id=bag),'admin');capture('proposed')
        a.request('/api/user/select',a.event(query_id=query,catalog_id=bag));capture('selected')
        for zone in ('checkin','sort','b','a','aircraft_a'):
            obs=admin.request('/api/admin/observations',admin.event(zone=zone,source='upload',image=photo()),'admin')
            task=next(t for t in admin.request('/api/state',mode='admin')['alerts'] if t['observation_id']==obs['observation_id'])
            admin.request('/api/admin/actions',admin.event(kind='confirm',alert_id=task['id'],bag_id=bag),'admin')
            capture(zone)
            if zone=='a':
                route=next(t for t in admin.request('/api/state',mode='admin')['alerts'] if t['kind']=='route')
                admin.request('/api/admin/actions',admin.event(kind='restore',alert_id=route['id']),'admin');capture('restored')
    print(json.dumps(fixtures,ensure_ascii=False))


if __name__=='__main__':main()
