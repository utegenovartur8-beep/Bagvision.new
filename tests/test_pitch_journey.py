"""Full journey on the real Store/SharedStore rules; cloud RPC/Storage simulated.

Opt-in --manifest uses existing LOCAL real models/photos, without any network.
"""
import argparse
import base64
import io
import json
from pathlib import Path
import time
import unittest

from backend.store import DomainError
from tests.test_bagvision import photo
from tests.test_neural_engine import TestEngine
from tests.test_shared_store import cloud, Remote


def journey(engine, reference=None, query=None, unknown=None):
    remote = Remote()
    store = cloud.SharedStore(engine, remote)
    passenger = store.execute('workspace_login')['token']
    staff = store.execute('workspace_login')['token']
    payload = {'event_id': 'pitch-registration', 'name': 'Чемодан для питча', 'flight': 'BV101', 'images': [reference or photo()]}
    result = store.execute('register', passenger, payload)
    bag_id = result['bag_id']
    assert store.execute('register', passenger, payload)['bag_id'] == bag_id
    snapshots = {}

    def snapshot(label):
        # A new function instance re-reads persisted state, as after reloading tabs.
        worker = cloud.SharedStore(engine, remote)
        state = worker.execute('snapshot', passenger)
        snapshots[label] = state
        return next(b for b in state['bags'] if b['id'] == bag_id)

    def action(kind, alert_id, event, **extra):
        payload = {'kind': kind, 'alert_id': alert_id, 'event_id': event, **extra}
        first = store.execute('perform', staff, payload)
        repeated = store.execute('perform', staff, payload)
        assert first['action_id'] == repeated['action_id'] and repeated['duplicate']

    def observe(zone):
        payload = {'event_id': 'pitch-observe-' + zone, 'source': 'upload', 'zone': zone, 'image': query or photo()}
        first = store.execute('observe', staff, payload)
        repeated = store.execute('observe', staff, payload)
        assert first['observation_id'] == repeated['observation_id'] and repeated['duplicate']
        assert first['result'] != 'matched', 'Manual confirmation is mandatory'
        assert any(c['bag_id'] == bag_id for c in first['candidates'])
        state = store.execute('snapshot', staff)
        alert = next(a for a in state['alerts'] if a['observation_id'] == first['observation_id'] and a['kind'] == 'identity')
        return alert

    def confirm(zone, alert):
        action('confirm', alert['id'], 'pitch-confirm-' + zone, bag_id=bag_id)

    assert snapshot('registered')['last'] is None
    for zone, label in [('checkin', 'accepted'), ('sort', 'sorted'), ('b', 'wrong_zone')]:
        alert = observe(zone)
        before = snapshot('pending-' + zone)
        assert before['last'] is None or before['last']['zone'] != zone
        confirm(zone, alert)
        assert snapshot(label)['last']['zone'] == zone
    state = store.execute('snapshot', staff)
    route = next(a for a in state['alerts'] if a['kind'] == 'route' and a['bag_id'] == bag_id)

    def reject_premature_restore():
        revision = remote.revision
        try:
            store.execute('perform', staff, {'event_id': 'pitch-premature-restore', 'kind': 'restore', 'alert_id': route['id']})
        except DomainError as error:
            assert error.status == 409
        else:
            raise AssertionError('Restore accepted without a new confirmed observation')
        assert remote.revision == revision

    reject_premature_restore()
    correct = observe('a')
    assert snapshot('awaiting_correct_confirmation')['last']['zone'] == 'b'
    reject_premature_restore()
    confirm('a', correct)
    action('restore', route['id'], 'pitch-restore-route')
    assert snapshot('route_restored')['last']['zone'] == 'a'
    assert not any(a['kind'] == 'route' and a['state'] != 'closed' for a in snapshots['route_restored']['alerts'])
    boarded = observe('aircraft_a')
    assert snapshot('awaiting_board_confirmation')['status'] != 'loaded'
    confirm('aircraft_a', boarded)
    assert snapshot('loaded')['status'] == 'loaded'
    assert len([o for o in snapshots['loaded']['observations'] if o['bag_id'] == bag_id]) == 5
    assert len([a for a in snapshots['loaded']['actions'] if a['bag_id'] == bag_id]) == 7
    if unknown is not None:
        unrelated=store.execute('observe',staff,{'event_id':'pitch-unrelated','source':'upload','zone':'sort','image':unknown})
        state=store.execute('snapshot',staff)
        task=next(a for a in state['alerts'] if a['observation_id']==unrelated['observation_id'])
        action('unknown',task['id'],'pitch-unrelated-rejected')
        final=snapshot('unrelated_rejected')
        assert final['status']=='loaded' and final['last']['zone']=='aircraft_a'
        rejected=next(o for o in snapshots['unrelated_rejected']['observations'] if o['id']==unrelated['observation_id'])
        assert rejected['bag_id'] is None and rejected['result']=='rejected'
    assert len({o['event_key'] for o in remote.payload['tables']['observations']}) == len(remote.payload['tables']['observations'])
    assert set(remote.objects) == {p['data'] for p in remote.payload['tables']['photos']}
    return {'ok': True, 'scope': 'Real domain rules; simulated PostgreSQL RPC/Storage, no browser or network',
            'engine': engine.status(), 'bag_id': bag_id, 'confirmed_observations': 5,
            'checks': ['registration', 'checkin', 'sort', 'wrong zone', 'unconfirmed recovery denied',
                       'confirmed correct zone', 'manual restoration', 'board', 'fresh instance persistence',
                       'idempotent registration/observations/actions'], 'snapshots': snapshots}


class PitchJourneyTests(unittest.TestCase):
    def test_full_journey_manual_recovery_reload_and_duplicate_delivery(self):
        report = journey(TestEngine())
        self.assertTrue(report['ok'])
        self.assertEqual(report['confirmed_observations'], 5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', required=True, help='Explicit opt-in to local photos; never uploaded to production')
    parser.add_argument('--output', default='data/pitch-neural-journey.json')
    args = parser.parse_args()
    manifest = Path(args.manifest).resolve()
    data = json.loads(manifest.read_text())
    reference = data['references'][0]
    query = next(q for q in data['queries'] if q['bag_id'] == reference['bag_id'])
    from PIL import Image, ImageOps
    def image(item):
        with Image.open(manifest.parent / item['path']) as source:
            value = ImageOps.exif_transpose(source).convert('RGB')
            value.thumbnail((1000, 1000))
            out = io.BytesIO()
            value.save(out, 'JPEG', quality=85)
        return {'type': 'image/jpeg', 'data': base64.b64encode(out.getvalue()).decode()}
    from backend.engines import NeuralEngine
    started = time.monotonic()
    engine = NeuralEngine(model='small', detector='mobile', device='cpu', allow_auto=False, allow_download=False)
    unknown = next(q for q in data['queries'] if q.get('bag_id') is None)
    report = journey(engine, image(reference), image(query), image(unknown))
    report['checks'].append('unrelated real photo: neural processing and explicit rejection without route mutation')
    report['wall_seconds'] = round(time.monotonic() - started, 2)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print('OK: actual local DINOv2/mobile/CPU, all 5 confirmed stages, manual recovery, duplicate events. Cloud simulated; no browser/network. Report:', output)


if __name__ == '__main__':
    main()
