"""Evaluate retrieval on a local holdout dataset, never on reference copies."""
import argparse
import base64
import hashlib
import json
import mimetypes
import math
import time
import statistics
from pathlib import Path

from .engines import BasicEngine, build_engine, MODEL_ROOT


def summarize(rows):
    """Counts and fractions; undefined fractions stay null, never perfect scores."""
    known = [r for r in rows if r['expected'] is not None]
    unknown = [r for r in rows if r['expected'] is None]
    assigned = [r for r in rows if r['assigned'] is not None]
    correct = sum(r['assigned'] == r['expected'] for r in assigned)
    wrong_known = sum(r['assigned'] is not None and r['assigned'] != r['expected'] for r in known)
    false_unknown = sum(r['assigned'] is not None for r in unknown)
    no_assignment = len(rows) - len(assigned)
    ranked_known = sum(bool(r.get('candidates')) and r['candidates'][0]['bag_id'] == r['expected'] for r in known)

    def ratio(numerator, denominator):
        return numerator / denominator if denominator else None

    return {
        'queries': len(rows),
        'known_queries': len(known),
        'unknown_queries': len(unknown),
        'automatic_assignments': len(assigned),
        'wrong_assignments': wrong_known + false_unknown,
        'wrong_known_assignments': wrong_known,
        'unknown_false_assignments': false_unknown,
        'manual_review': sum(r['decision'] == 'ambiguous' for r in rows),
        'no_automatic_assignment': no_assignment,
        'known_matched_correctly': correct,
        'unknown_rejected': sum(r['decision'] == 'unknown' for r in unknown),
        'automatic_precision': ratio(correct, len(assigned)),
        'automatic_coverage': ratio(len(assigned), len(rows)),
        'known_correct_match_rate': ratio(correct, len(known)),
        'unknown_false_assignment_rate': ratio(false_unknown, len(unknown)),
        'no_automatic_assignment_rate': ratio(no_assignment, len(rows)),
        'known_first_candidate_correct': ranked_known,
        'known_first_candidate_rate': ratio(ranked_known, len(known)),
    }


def run(manifest_path, threshold=None, margin=None, engine=None):
    engine = engine or BasicEngine()
    threshold = engine.default_threshold if threshold is None else threshold
    margin = engine.default_margin if margin is None else margin
    if not (math.isfinite(threshold) and .5 <= threshold <= 1 and
            math.isfinite(margin) and .01 <= margin <= .5):
        raise ValueError('Порог должен быть 0,5–1, разница — 0,01–0,5.')
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    for name in ('references', 'queries'):
        if not isinstance(manifest.get(name), list) or not manifest[name]:
            raise ValueError(f'{name}: нужен непустой список фотографий.')
    for name in ('references', 'queries'):
        for item in manifest[name]:
            if not isinstance(item, dict) or not isinstance(item.get('path'), str) or not item['path']:
                raise ValueError(f'{name}: у каждой фотографии должен быть путь path.')
            if 'bag_id' not in item:
                raise ValueError(f"У {item['path']} укажите bag_id; для неизвестной сумки — null.")
            if not (isinstance(item['bag_id'], str) and item['bag_id'].strip()):
                if name == 'references' or item['bag_id'] is not None:
                    raise ValueError('bag_id должен быть непустой строкой; null допустим только для неизвестного запроса.')
    reference_ids = {item['bag_id'] for item in manifest['references']}
    for item in manifest['queries']:
        if item['bag_id'] is not None and item['bag_id'] not in reference_ids:
            raise ValueError(f"Для известной сумки {item['bag_id']} нет эталонов; отсутствующий в базе объект обозначьте null.")
    root = manifest_path.parent
    references, hashes = [], set()

    def load(filename):
        path = (root / filename).resolve()
        raw = path.read_bytes()
        _, features = engine.decode({'type': mimetypes.guess_type(path.name)[0], 'data': base64.b64encode(raw).decode()})
        return features, hashlib.sha256(raw).hexdigest()

    for item in manifest['references']:
        features, digest = load(item['path'])
        engine.validate_reference(features)
        references.append((item['bag_id'], features))
        hashes.add(digest)
    rows = []
    query_hashes = set()
    for item in manifest['queries']:
        started = time.perf_counter()
        features, digest = load(item['path'])
        if digest in hashes:
            raise ValueError(f"Запрос {item['path']} совпадает с эталоном. Нужна отдельная фотография.")
        if digest in query_hashes:
            raise ValueError(f"Запрос {item['path']} повторяет уже проверенную фотографию.")
        query_hashes.add(digest)
        result, candidates = engine.retrieve(features, references, threshold, margin)
        assigned = candidates[0]['bag_id'] if result == 'matched' else None
        expected = item.get('bag_id')
        rows.append({'path': item['path'], 'expected': expected, 'assigned': assigned, 'decision': result,
                     'candidates': candidates, 'wrong_assignment': assigned is not None and assigned != expected,
                     'elapsed_seconds': round(time.perf_counter()-started, 4),
                     'object': {key: value for key, value in features.items() if key not in ('embedding', 'hist', 'spatial', 'edge')}})
    return {'threshold': threshold, 'margin': margin, 'engine': engine.status(), **summarize(rows),
            'median_query_seconds': statistics.median(r['elapsed_seconds'] for r in rows), 'rows': rows}


def main():
    parser = argparse.ArgumentParser(description='Проверка Re-ID на отдельных реальных фотографиях')
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--threshold', type=float)
    parser.add_argument('--margin', type=float)
    parser.add_argument('--engine', choices=['basic', 'neural'], default='basic')
    parser.add_argument('--model', choices=['small', 'base'], default='small')
    parser.add_argument('--detector', choices=['mobile', 'resnet', 'none'], default='mobile')
    parser.add_argument('--device', choices=['auto', 'cpu', 'mps', 'cuda'], default='auto')
    parser.add_argument('--model-dir', default=str(MODEL_ROOT))
    parser.add_argument('--resolution', type=int, choices=[224, 336], default=336)
    parser.add_argument('--allow-auto-match', action='store_true', help='Экспериментальные автоматические назначения, без гарантии правильности')
    parser.add_argument('--output', help='Сохранить отчёт JSON в этот файл')
    args = parser.parse_args()
    engine = build_engine(args.engine, model=args.model, detector=args.detector, device=args.device,
                          model_dir=args.model_dir, allow_auto=args.allow_auto_match, resolution=args.resolution)
    report = json.dumps(run(args.manifest, args.threshold if args.threshold is not None else engine.default_threshold,
                            args.margin if args.margin is not None else engine.default_margin, engine), ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
