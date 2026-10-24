"""Opt-in real-weight test of the browser demo backend, without HTTP or a browser."""
import importlib.util
import io
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location('demo_' + name, ROOT / 'deploy/vercel-probe' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def image(color, angle=0):
    result = Image.new('RGB', (640, 700), '#eef0e9')
    draw = ImageDraw.Draw(result)
    draw.rounded_rectangle((255, 75, 385, 175), radius=20, outline='#36414a', width=9)
    draw.rounded_rectangle((160, 150, 480, 610), radius=38, fill=color, outline='#36414a', width=9)
    for x in range(205, 440, 38):
        draw.rounded_rectangle((x, 195, x+10, 550), radius=4, fill='#b5c1b6')
    if angle:
        result = result.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor='#dfd8ce')
    output = io.BytesIO()
    result.save(output, 'JPEG')
    return output.getvalue()


def main():
    inference, gallery = load('inference'), load('gallery')
    inference.ROOT = ROOT  # Read existing local weights; never copy them to publication.
    references, timings = [], []
    for identity, name, color in [('blue', 'Синий чемодан', '#347594'),
                                  ('sand', 'Песочный чемодан', '#c9a06b'),
                                  ('graphite', 'Графитовый чемодан', '#515d67')]:
        response = inference.process_jpeg(image(color), include_features=True)
        assert response['engine']['neural'] and response['engine']['detector'] == 'mobile'
        references.append({'id': identity, 'name': name, 'features': response['features']})
        timings.append(response['request_seconds'])
    query = inference.process_jpeg(image('#347594', 4), include_features=True)
    result = gallery.rank_gallery({'query': query['features'], 'references': references})
    assert len(result['candidates']) == 3 and not result['automatic_matching']
    assert all(0 <= row['score'] <= 1 for row in result['candidates'])
    assert query['feature_dimensions'] == 768
    assert inference.process_jpeg(image('#347594'))['feature_dimensions'] == 768  # Legacy probe remains usable.
    report = {'ok': True, 'scope': 'Actual local DINOv2 and detector; synthetic JPEGs only. No HTTP or browser.',
              'engine': query['engine'], 'reference_request_seconds': timings,
              'query_processing_seconds': query['processing_seconds'], 'result': result}
    target = ROOT / 'data/browser-gallery-smoke.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
