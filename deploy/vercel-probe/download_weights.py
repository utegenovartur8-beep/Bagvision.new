"""Build-time downloads, official URLs and full SHA-256 checks; no local imports."""
import hashlib
import json
import site
import urllib.request
from pathlib import Path

REVISION = 'ed25f3a31f01632728cabb09d1542f84ab7b0056'
BASE = f'https://huggingface.co/facebook/dinov2-small/resolve/{REVISION}'
FILES = {
    'dinov2-small/config.json': (f'{BASE}/config.json', '1809f83e3bdb1609a501a610ad4a742f4fd8ae44d72ca4aa0df52d1f2ac8628d'),
    'dinov2-small/preprocessor_config.json': (f'{BASE}/preprocessor_config.json', '14e780d86fa1861f8751f868d7f45425b5feb55c38ca26f152ca5097ab30f828'),
    'dinov2-small/model.safetensors': (f'{BASE}/model.safetensors', 'ae1e99fcefd534ed978cdeb8326f08030c96e28b7a81ffcbc98a857c84d14be1'),
    'mobile-detector.pth': ('https://download.pytorch.org/models/fasterrcnn_mobilenet_v3_large_320_fpn-907ea3f9.pth', '907ea3f91ff92242bc1baea8049276a3e76bca48ce7560bd268cc029f37977b5'),
}


def download(root=Path('models')):
    for name, (url, expected) in FILES.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + '.part')
        digest = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=180) as response, partial.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != expected:
            partial.unlink()
            raise RuntimeError(f'SHA-256 mismatch: {name}')
        partial.replace(target)
        print(f'Verified: {name}', flush=True)


if __name__ == '__main__':
    download()
    package_bytes = sum(path.stat().st_size for folder in set(site.getsitepackages())
                        for path in Path(folder).rglob('*') if path.is_file())
    weights_bytes = sum(path.stat().st_size for path in Path('models').rglob('*') if path.is_file())
    report = {'installed_packages_bytes': package_bytes, 'weights_bytes': weights_bytes,
              'note': 'Build environment footprint; final packaged function size is reported by Vercel.'}
    Path('build-metrics.json').write_text(json.dumps(report) + '\n')
    print('BUILD_SIZE_REPORT:', json.dumps(report), flush=True)
