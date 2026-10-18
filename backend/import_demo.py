"""Register provided reference photos through the same domain method as the UI."""
import argparse
import base64
import hashlib
import json
import mimetypes
from pathlib import Path

from .engines import MODEL_ROOT, NeuralEngine
from .store import Store


def main():
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description='Добавить четыре реальные сумки из примера; наблюдения не создаются')
    parser.add_argument('--manifest', default=str(root/'experiments'/'five-bags'/'manifest.json'))
    parser.add_argument('--db', default=str(root/'data'/'neural.sqlite3'))
    parser.add_argument('--model-dir', default=str(MODEL_ROOT))
    parser.add_argument('--model', choices=['small', 'base'], default='small')
    args = parser.parse_args()
    path = Path(args.manifest)
    manifest = json.loads(path.read_text())
    engine = NeuralEngine(model=args.model, model_dir=args.model_dir, device='cpu')
    store = Store(args.db, engine=engine)
    references = {}
    for ref in manifest['references']:
        photo = path.parent/ref['path']
        references.setdefault(ref['bag_id'], []).append({'type': mimetypes.guess_type(photo.name)[0],
            'data': base64.b64encode(photo.read_bytes()).decode()})
    for bag, images in references.items():
        result = store.register({'event_id': 'sample-reference-'+hashlib.sha256(bag.encode()).hexdigest()[:16],
                                 'name': 'Реальная сумка '+bag, 'flight': 'BV101', 'images': images},
                                {'role': 'passenger', 'owner': 'p1'})
        print(bag, '→', result['bag_id'])
    print('Эталоны добавлены пассажиру Александр. Загрузите отдельное фото через «Новое наблюдение».')


if __name__ == '__main__':
    main()
