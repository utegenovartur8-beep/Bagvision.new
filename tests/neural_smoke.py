"""Opt-in real weights + real socket smoke test; does not download weights."""
import argparse
import base64
import importlib.metadata
import json
import platform
import tempfile
import threading
import urllib.request
from pathlib import Path

from backend.engines import MODEL_ROOT, NeuralEngine
from backend.main import create_server


def run(manifest_path, model_dir, model='small'):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    engine = NeuralEngine(model=model, model_dir=model_dir, device='cpu')
    with tempfile.TemporaryDirectory() as folder:
        server = create_server(Path(folder)/'smoke.sqlite3', port=0, engine=engine)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        root = f'http://127.0.0.1:{server.server_port}'

        def request(path, payload=None, token=None):
            headers = {'Content-Type': 'application/json'}
            if token:
                headers['Authorization'] = 'Bearer ' + token
            req = urllib.request.Request(root+path, headers=headers,
                                         data=json.dumps(payload).encode() if payload is not None else None)
            with urllib.request.urlopen(req, timeout=120) as response:
                assert response.status == 200 or response.status == 201
                return json.load(response)

        def image(path):
            return {'type': 'image/jpeg', 'data': base64.b64encode((manifest_path.parent/path).read_bytes()).decode()}

        try:
            health = request('/api/health')
            passenger = request('/api/demo/login', {'profile': 'passenger'})['token']
            staff_session = request('/api/demo/login', {'profile': 'staff'})
            staff = staff_session['token']
            ids = {}
            for index, ref in enumerate(manifest['references']):
                result = request('/api/bags', {'event_id': f'smoke-reference-{index}',
                    'name': ref['bag_id'], 'flight': 'BV101', 'images': [image(ref['path'])]}, passenger)
                ids[ref['bag_id']] = result['bag_id']
            rows = []
            for index, query in enumerate(manifest['queries']):
                payload = {'event_id': f'smoke-query-{index}', 'zone': 'b', 'source': 'upload',
                           'image': image(query['path'])}
                result = request('/api/observations', payload, staff)
                assert result['result'] != 'matched', 'Manual mode must never assign identity.'
                if index == 0:
                    repeated = request('/api/observations', payload, staff)
                    assert repeated['duplicate'] and repeated['observation_id'] == result['observation_id']
                expected = ids.get(query['bag_id'])
                top = result['candidates'][0]['bag_id'] if result['candidates'] else None
                rows.append({'path': query['path'], 'expected': query['bag_id'],
                             'first_candidate_correct': top == expected if expected else None, **result})
            state = request('/api/state', token=staff)
            assert state['matching']['neural'] and not state['matching']['automatic_matching']
            assert all(b['last'] is None for b in state['bags'] if not b['demo'])
            first = rows[0]
            alert = next(a for a in state['alerts'] if a['observation_id']==first['observation_id'])
            request('/api/actions', {'event_id': 'smoke-confirm-identity', 'kind': 'confirm',
                                    'bag_id': ids[manifest['queries'][0]['bag_id']], 'alert_id': alert['id']}, staff)
            state = request('/api/state', token=staff)
            assert any(a['kind']=='route' and a['bag_id']==ids[manifest['queries'][0]['bag_id']] for a in state['alerts'])
            unknown = next(row for row in rows if row['expected'] is None)
            alert = next(a for a in state['alerts'] if a['observation_id']==unknown['observation_id'])
            request('/api/actions', {'event_id': 'smoke-confirm-unknown', 'kind': 'unknown', 'alert_id': alert['id']}, staff)
            # API snapshots also feed the same frontend render harness used by basic-mode tests.
            snapshot = request('/api/state', token=staff)
            return {'ok': True, 'engine': engine.status(), 'platform': platform.platform(),
                    'python': platform.python_version(), 'dependencies': {name: importlib.metadata.version(name)
                        for name in ('torch', 'torchvision', 'transformers', 'numpy', 'Pillow')},
                    'health': health, 'known_first_candidate_correct': sum(row['first_candidate_correct'] is True for row in rows),
                    'checks': ['real HTTP registration and inference', 'idempotent observation retry',
                               'manual mode never assigns identity', 'confirmation triggers route warning',
                               'unknown object can be rejected'],
                    'rows': rows, 'ui_fixture': {'name': 'real-neural',
                        'session': {**staff_session, 'token': 'render-test-token'}, 'state': snapshot}}
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--model-dir', default=str(MODEL_ROOT))
    parser.add_argument('--model', choices=['small', 'base'], default='small')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = run(args.manifest, args.model_dir, args.model)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print('OK: real weights, real HTTP, manual confirmation and route warning. Report:', args.output)


if __name__ == '__main__':
    main()
