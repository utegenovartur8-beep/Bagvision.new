"""Minimal Vercel compatibility probe. No database and no basic-mode fallback."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import resource
import struct
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('MKL_NUM_THREADS', '1')
_engine = None
_lock = threading.RLock()
MAX_JPEG_BYTES = 4 * 1024 * 1024  # Below Vercel's 4.5 MB request limit.


class InvalidJPEG(ValueError):
    pass


def process_jpeg(raw, include_features=False):
    if not raw or len(raw) > MAX_JPEG_BYTES:
        raise InvalidJPEG('JPEG must contain 1 to 4194304 bytes.')
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'JPEG' or image.width * image.height > 16_000_000:
                raise InvalidJPEG('Expected JPEG with at most 16 megapixels.')
            image.verify()
    except (OSError, Image.DecompressionBombError) as exc:
        raise InvalidJPEG('Invalid JPEG.') from exc
    # Serialize decoding too: Fluid compute may reuse one process concurrently.
    global _engine
    with _lock:
        started = time.perf_counter()
        cold = _engine is None
        init_seconds = 0.0
        if cold:
            from backend.engines import NeuralEngine
            _engine = NeuralEngine(model='small', detector='mobile', device='cpu',
                                   model_dir=ROOT / 'models', allow_auto=False, allow_download=False)
            init_seconds = time.perf_counter() - started
        inference_started = time.perf_counter()
        _, features = _engine.decode({'type': 'image/jpeg', 'data': base64.b64encode(raw).decode()})
        embedding = features['embedding']
        if len(embedding) != 768 or features['signature'] != _engine.signature:
            raise RuntimeError('Unexpected neural feature dimensions or model signature.')
        metrics = ROOT / 'build-metrics.json'
        result = {'ok': True, 'engine': _engine.status(), 'feature_dimensions': len(embedding),
                'build_metrics': json.loads(metrics.read_text()) if metrics.exists() else None,
                'feature_sha256': hashlib.sha256(struct.pack(f'<{len(embedding)}f', *embedding)).hexdigest(),
                'object_found': features['object_found'], 'cold_start': cold,
                'model_initialization_seconds': round(init_seconds, 4),
                'processing_seconds': round(time.perf_counter() - inference_started, 4),
                'request_seconds': round(time.perf_counter() - started, 4),
                'peak_rss_mib': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)}
        if include_features:
            result['features'] = features
        return result
