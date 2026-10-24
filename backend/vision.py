"""Offline visual retrieval. No trained network and no accuracy claims."""
import base64
import binascii
import io
import hashlib
import warnings

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def decode_photo(item, extractor=None):
    if not isinstance(item, dict) or item.get("type") not in ("image/jpeg", "image/png", "image/webp"):
        raise ValueError("Допустимы JPEG, PNG и WebP размером до 5 МБ.")
    try:
        raw = base64.b64decode(item.get("data", ""), validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise ValueError("Не удалось прочитать изображение.") from None
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Размер каждого изображения должен быть от 1 байта до 5 МБ.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in ("JPEG", "PNG", "WEBP") or source.width * source.height > MAX_PIXELS:
                    raise ValueError("Недопустимый формат или разрешение: максимум 16 мегапикселей.")
                im = ImageOps.exif_transpose(source).convert("RGB")
                original_size=[source.width,source.height]
                orientation=source.getexif().get(274,1)
                im.thumbnail((1280, 1280))
                im.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("Повреждённое или слишком большое изображение.") from None
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88)
    data=out.getvalue();features=dict((extractor or descriptor)(im))
    features['image']={'input_sha256':hashlib.sha256(raw).hexdigest(),'stored_sha256':hashlib.sha256(data).hexdigest(),
                       'original_size':original_size,'processed_size':[im.width,im.height],
                       'exif_orientation':orientation if isinstance(orientation,int) else None}
    return data,features


def descriptor(im):
    # Border backgrounds are downweighted. This is NOT reliable object detection.
    im = im.resize((96, 128))
    rgb = np.asarray(im, dtype=np.float32) / 255
    center = rgb[16:112, 12:84]
    hsv = np.asarray(Image.fromarray((center * 255).astype(np.uint8)).convert("HSV"), dtype=np.float32) / 255
    hist, _ = np.histogramdd(hsv.reshape(-1, 3), bins=(12, 4, 4), range=((0, 1), (0, 1), (0, 1)))
    hist = np.sqrt(hist.flatten() / max(hist.sum(), 1))
    # Spatial colours and edge distributions supply complementary appearance cues.
    spatial = center.reshape(4, 24, 3, 24, 3).mean(axis=(1, 3)).flatten()
    gray = center.mean(axis=2)
    gy, gx = np.gradient(gray)
    magnitude = np.sqrt(gx * gx + gy * gy)
    edge = magnitude.reshape(4, 24, 3, 24).mean(axis=(1, 3)).flatten()
    return {"hist": hist.tolist(), "spatial": spatial.tolist(), "edge": edge.tolist(), "contrast": float(gray.std())}


def similarity(a, b):
    hist = float(np.dot(a["hist"], b["hist"]))
    spatial = max(0, 1 - float(np.mean(np.abs(np.array(a["spatial"]) - b["spatial"]))) * 2)
    edge = max(0, 1 - float(np.mean(np.abs(np.array(a["edge"]) - b["edge"]))) * 8)
    return round(max(0, min(1, .65 * hist + .25 * spatial + .10 * edge)), 4)


def retrieve(query, references, threshold=.92, margin=.06):
    grouped = {}
    for bag_id, features in references:
        grouped[bag_id] = max(grouped.get(bag_id, 0), similarity(query, features))
    candidates = [{"bag_id": key, "score": score} for key, score in sorted(grouped.items(), key=lambda x: (-x[1], x[0]))[:5]]
    if not candidates or query.get("contrast", 0) < .025 or candidates[0]["score"] < threshold:
        return "unknown", candidates
    if len(candidates) > 1 and candidates[0]["score"] - candidates[1]["score"] < margin:
        return "ambiguous", candidates
    return "matched", candidates
