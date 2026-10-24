"""Check the NEW preview URL, page and an actual neural photo upload over HTTPS."""
import argparse
import base64
import io
import json
import urllib.request
from urllib.parse import urlsplit
import uuid

from PIL import Image, ImageDraw


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('url')
    args = parser.parse_args()
    root = args.url.rstrip('/')
    parsed = urlsplit(root)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.hostname.lower() == 'bagvision.onrender.com'):
        raise SystemExit('Supply only the NEW preview HTTPS URL; the existing service is excluded.')

    def request(path, payload=None, token=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        data = json.dumps(payload).encode() if payload is not None else None
        with urllib.request.urlopen(urllib.request.Request(root + path, data=data, headers=headers), timeout=180) as response:
            return json.load(response)

    with urllib.request.urlopen(root + '/', timeout=180) as response:
        assert response.status == 200 and b'BagVision' in response.read()
    assert request('/api/health')['ok']
    token = request('/api/demo/login', {'profile': 'staff'})['token']
    matching = request('/api/state', token=token)['matching']
    assert matching['neural'] and matching['device'] == 'cpu'
    assert matching['detector'] == 'mobile' and not matching['automatic_matching']
    assert matching['signature'].startswith('dinov2-small:')
    image = Image.new('RGB', (640, 700), '#e8ecec')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((150, 150, 490, 600), radius=40, fill='#387994')
    draw.rounded_rectangle((250, 70, 390, 180), radius=20, outline='#333e48', width=15)
    out = io.BytesIO()
    image.save(out, 'JPEG')
    result = request('/api/observations', {
        'event_id': 'preview-probe-' + uuid.uuid4().hex, 'zone': 'b', 'source': 'upload',
        'image': {'type': 'image/jpeg', 'data': base64.b64encode(out.getvalue()).decode()}}, token)
    assert result['observation_id'] and result['result'] != 'matched'
    print(json.dumps({'ok': True, 'url': root, 'matching': matching, 'observation': result,
                      'checks': ['HTTPS page', 'database health', 'neural small CPU mobile detector',
                                 'synthetic JPEG processed by neural engine', 'no automatic match'],
                      'limitation': 'Synthetic image checks the inference path, not retrieval accuracy or browser rendering.'},
                     indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
