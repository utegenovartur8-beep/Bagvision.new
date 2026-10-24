"""Stateless manual candidate ranking using BagVision's neural cosine similarity."""
import math
import time

from backend.engines import MODEL_REVISIONS, cosine

MAX_REFERENCES = 12
SIGNATURE = f'dinov2-small:{MODEL_REVISIONS["small"][1]}:mobile:letterbox-cls-patch-v2:336'


class InvalidGallery(ValueError):
    pass


def validate_features(features):
    if not isinstance(features, dict) or features.get('signature') != SIGNATURE:
        raise InvalidGallery('Признаки устарели или получены другой моделью. Добавьте фотографии заново.')
    vector = features.get('embedding')
    if (not isinstance(vector, list) or len(vector) != 768 or
            any(isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x)
                or abs(x) > 1 for x in vector) or sum(x*x for x in vector) < 1e-12):
        raise InvalidGallery('Некорректные нейросетевые признаки. Добавьте фотографию заново.')
    return features


def warning(features):
    if features.get('multiple_objects'):
        return 'Детектор увидел несколько объектов. Сравните фотографии вручную.'
    if not features.get('object_found'):
        return 'Детектор не выделил сумку: нейросетевые признаки рассчитаны по всему изображению.'
    return None


def rank_gallery(payload):
    started = time.perf_counter()
    if not isinstance(payload, dict):
        raise InvalidGallery('Ожидается запрос с галереей и признаками фотографии.')
    query = validate_features(payload.get('query'))
    references = payload.get('references')
    if not isinstance(references, list) or not 1 <= len(references) <= MAX_REFERENCES:
        raise InvalidGallery('Добавьте от 1 до 12 эталонных фотографий.')
    candidates, seen = [], set()
    for reference in references:
        if not isinstance(reference, dict):
            raise InvalidGallery('Некорректная запись галереи.')
        name, identity = reference.get('name'), reference.get('id')
        if (not isinstance(identity, str) or not 1 <= len(identity) <= 80 or identity in seen
                or not isinstance(name, str) or not 1 <= len(name.strip()) <= 80):
            raise InvalidGallery('Проверьте названия и уникальность эталонов.')
        seen.add(identity)
        features = validate_features(reference.get('features'))
        # Detection is still executed for every JPEG. Low-confidence crops remain visible
        # as manual suggestions, including the explicitly labelled synthetic illustrations.
        candidates.append({'id': identity, 'name': name.strip(),
                           'score': round(max(0.0, cosine(query['embedding'], features['embedding'])), 4),
                           'warning': warning(features)})
    candidates.sort(key=lambda row: (-row['score'], row['id']))
    return {'ok': True, 'candidates': candidates[:5], 'query_warning': warning(query),
            'automatic_matching': False, 'ranking_seconds': round(time.perf_counter()-started, 4),
            'notice': 'Сходство не является вероятностью правильного ответа. Решение принимает сотрудник.'}
