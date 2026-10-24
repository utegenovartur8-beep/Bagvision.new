"""Linux process peak RSS, including imports, model load and real photo decoding."""
import argparse
import base64
import importlib.metadata
import io
import json
from pathlib import Path
import platform
import resource
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def peak_mib():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--images', type=Path, help='Local-only photos, never copied into publication')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    baseline = peak_mib()
    from backend.engines import NeuralEngine
    from backend.store import Store
    from PIL import Image
    started = time.monotonic()
    engine = NeuralEngine(model='small', detector='mobile', device='cpu')
    loaded = peak_mib()
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / 'demo.sqlite3', engine=engine)
        seeded = peak_mib()
        count = 0
        if args.images:
            for photo in sorted(args.images.iterdir()):
                if photo.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp'):
                    continue
                engine.decode({'type': 'image/jpeg', 'data': base64.b64encode(photo.read_bytes()).decode()})
                count += 1
        real_photos = peak_mib()
        # Exercise the maximum accepted pixel count without publishing personal photos.
        image = Image.new('RGB', (4000, 4000), '#a0b0c0')
        output = io.BytesIO()
        image.save(output, 'JPEG')
        image.close()
        engine.decode({'type': 'image/jpeg', 'data': base64.b64encode(output.getvalue()).decode()})
        report = {'platform': platform.platform(), 'python': platform.python_version(),
                  'dependencies': {name: importlib.metadata.version(name) for name in
                                   ('torch', 'torchvision', 'transformers', 'numpy', 'Pillow')},
                  'engine': engine.status(), 'baseline_peak_mib': baseline,
                  'model_load_peak_mib': loaded, 'demo_seed_peak_mib': seeded,
                  'real_photos': count, 'real_photos_peak_mib': real_photos,
                  'max_16mp_photo_peak_mib': peak_mib(),
                  'elapsed_seconds': round(time.monotonic() - started, 2),
                  'scope': 'One process, sequential inference; peak RSS, not container cgroup memory. HTTP not included.'}
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
