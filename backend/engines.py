"""Explicit interchangeable image engines. Neural dependencies are optional."""
import math
import io
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .vision import decode_photo, descriptor, retrieve

MODEL_REVISIONS = {
    'small': ('facebook/dinov2-small', 'ed25f3a31f01632728cabb09d1542f84ab7b0056'),
    'base': ('facebook/dinov2-base', 'f9e44c814b77203eaa57a6bdbbd535f21ede1415'),
}
MODEL_ROOT = Path(__file__).resolve().parent.parent / 'models'


def region_bounds(region, size):
    if (not isinstance(region,list) or len(region)!=4 or
        any(type(v) not in (int,float) or not math.isfinite(v) for v in region)):
        raise ValueError('Выберите прямоугольную область сумки.')
    x1,y1,x2,y2 = region
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        raise ValueError('Область должна находиться внутри фотографии.')
    bounds = (math.floor(x1*size[0]),math.floor(y1*size[1]),math.ceil(x2*size[0]),math.ceil(y2*size[1]))
    if bounds[2]-bounds[0]<32 or bounds[3]-bounds[1]<32:
        raise ValueError('Выделенная сумка слишком мала. Выберите область не меньше 32 × 32 пикселей или снимите ближе.')
    return bounds


class BasicEngine:
    signature = 'basic-v1'
    neural = False
    default_threshold = .92
    default_margin = .06

    def decode(self, item):
        return decode_photo(item)

    def extract(self, image):
        return descriptor(image)

    def compatible(self, features):
        return all(k in features for k in ('hist', 'spatial', 'edge', 'contrast'))

    def validate_reference(self, features):
        pass

    def retrieve(self, query, references, threshold, margin):
        return retrieve(query, [(bag, f) for bag, f in references if self.compatible(f)], threshold, margin)

    def status(self):
        return {'name': 'Базовое сравнение цвета и контуров', 'neural': False,
                'signature': self.signature, 'device': 'cpu', 'automatic_matching': True}


def cosine(a, b):
    x, y = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    if x.shape != y.shape or x.ndim != 1 or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError('Несовместимые или повреждённые признаки изображения.')
    norm = float(np.linalg.norm(x) * np.linalg.norm(y))
    return float(np.clip(np.dot(x, y) / norm, -1, 1)) if norm else 0.0


def neural_retrieve(query, references, threshold, margin, signature, allow_auto=False):
    if query.get('signature') != signature:
        raise ValueError('Запрос и эталоны извлечены разными моделями.')
    grouped = {}
    for bag_id, features in references:
        if features.get('signature') != signature or not features.get('object_found') or features.get('multiple_objects'):
            continue
        score = round(max(0.0, cosine(query['embedding'], features['embedding'])), 4)
        grouped[bag_id] = max(grouped.get(bag_id, 0), score)
    candidates = [{'bag_id': key, 'score': value} for key, value in
                  sorted(grouped.items(), key=lambda item: (-item[1], item[0]))[:5]]
    if not query.get('object_found') or query.get('multiple_objects') or not candidates or candidates[0]['score'] < threshold:
        return 'unknown', candidates
    if len(candidates) > 1 and candidates[0]['score'] - candidates[1]['score'] < margin:
        return 'ambiguous', candidates
    # A high visual score alone is not sufficient evidence for physical identity.
    return ('matched' if allow_auto else 'ambiguous'), candidates


class NeuralEngine:
    neural = True
    default_threshold = .80  # Starting hypothesis, not a calibrated operating point.
    default_margin = .06

    def __init__(self, model='small', detector='mobile', device='auto', model_dir=MODEL_ROOT,
                 allow_auto=False, allow_download=False, resolution=336):
        try:
            import torch
            from transformers import AutoImageProcessor, AutoModel
            import torchvision
        except ImportError as exc:
            raise RuntimeError('Установите requirements-neural.txt для нейросетевого режима.') from exc
        if model not in MODEL_REVISIONS or detector not in ('mobile', 'resnet', 'none'):
            raise ValueError('Неизвестная модель или детектор.')
        if resolution not in (224, 336):
            raise ValueError('Разрешение модели: 224 или 336.')
        if device == 'auto':
            device = 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'
        if device not in ('cpu', 'cuda', 'mps'):
            raise ValueError('Устройство: auto, cpu, cuda или mps.')
        if device == 'cuda' and not torch.cuda.is_available() or device == 'mps' and not torch.backends.mps.is_available():
            raise RuntimeError(f'Устройство {device} недоступно; выберите cpu.')
        torch.set_num_threads(min(4, torch.get_num_threads()))
        self.torch, self.device, self.lock = torch, device, threading.RLock()
        self.model_name, self.detector_name, self.allow_auto = model, detector, allow_auto
        self.resolution = resolution
        model_id, revision = MODEL_REVISIONS[model]
        self.signature = f'dinov2-{model}:{revision}:{detector}:letterbox-cls-patch-v2:{resolution}'
        model_dir = Path(model_dir)
        location = model_dir / ('dinov2-' + model)
        if allow_download:
            from huggingface_hub import snapshot_download
            snapshot_download(model_id, revision=revision, local_dir=location,
                              allow_patterns=['config.json', 'preprocessor_config.json', 'model.safetensors'])
        if not (location / 'model.safetensors').is_file():
            raise RuntimeError('Веса не подготовлены. Выполните python -m backend.prepare_models.')
        self.processor = AutoImageProcessor.from_pretrained(location, local_files_only=True, use_fast=False)
        self.model = AutoModel.from_pretrained(location, local_files_only=True, use_safetensors=True,
                                              trust_remote_code=False).eval().to(device)
        self.detector = None
        if detector != 'none':
            from torchvision.models import detection
            weights, builder = (
                (detection.FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.COCO_V1,
                 detection.fasterrcnn_mobilenet_v3_large_320_fpn) if detector == 'mobile' else
                (detection.FasterRCNN_ResNet50_FPN_Weights.COCO_V1, detection.fasterrcnn_resnet50_fpn))
            weight_path = model_dir / (detector + '-detector.pth')
            if allow_download and not weight_path.is_file():
                model_dir.mkdir(parents=True, exist_ok=True)
                torch.hub.download_url_to_file(weights.url, str(weight_path),
                                              hash_prefix=Path(weights.url).stem.rsplit('-', 1)[1])
            if not weight_path.is_file():
                raise RuntimeError('Нет весов детектора. Выполните backend.prepare_models с нужным --detector.')
            self.detector = builder(weights=None, weights_backbone=None).eval()
            self.detector.load_state_dict(torch.load(weight_path, map_location='cpu', weights_only=True))
            # Detection stays on CPU: portable across Mac MPS and CPU with torchvision NMS.
            self.detector_transform = weights.transforms()
            self.categories = weights.meta['categories']
        self._torchvision_version = torchvision.__version__

    def decode(self, item):
        return decode_photo(item, self.extract)

    def compatible(self, features):
        return features.get('signature') == self.signature

    def validate_reference(self, features):
        if not features.get('object_found'):
            raise ValueError('Детектор не обнаружил сумку с необходимой уверенностью. Снимите сумку целиком при ровном освещении.')
        if features.get('multiple_objects'):
            raise ValueError('Детектор выделил несколько объектов. Снимите одну расправленную сумку целиком без других сумок в кадре.')

    def crop(self, image):
        if self.detector is None:
            return image, {'object_found': True, 'multiple_objects': False, 'crop_method': 'full-image'}
        variants = [image.rotate(angle, expand=True) for angle in (0, 90, 180, 270)]
        tensors = []
        for im in variants:
            small = im.copy()
            small.thumbnail((640, 640))
            tensors.append(self.detector_transform(small))
        predictions = self.detector(tensors)
        choices, multiple = [], False
        regions = []
        for angle_index, prediction in enumerate(predictions):
            boxes = []
            for box, label, score in zip(prediction['boxes'], prediction['labels'], prediction['scores']):
                category = self.categories[int(label)]
                if category not in ('backpack', 'handbag', 'suitcase') or float(score) < .5:
                    continue
                b = box.tolist()
                # Collapse duplicate labels/boxes for the same physical object.
                def overlaps(other):
                    ix = max(0, min(b[2], other[2]) - max(b[0], other[0]))
                    iy = max(0, min(b[3], other[3]) - max(b[1], other[1]))
                    inter = ix * iy
                    area = (b[2]-b[0])*(b[3]-b[1]) + (other[2]-other[0])*(other[3]-other[1]) - inter
                    return area > 0 and inter / area > .5
                if any(overlaps(other[0]) for other in boxes):
                    continue
                boxes.append((b, float(score), category))
            multiple = multiple or len(boxes) > 1
            for b, score, category in boxes:
                im = variants[angle_index]
                width, height = tensors[angle_index].shape[-1], tensors[angle_index].shape[-2]
                xscale, yscale = im.width / width, im.height / height
                x1, y1, x2, y2 = b[0]*xscale, b[1]*yscale, b[2]*xscale, b[3]*yscale
                padx, pady = (x2-x1)*.05, (y2-y1)*.05
                bounds = (max(0, int(x1-padx)), max(0, int(y1-pady)),
                          min(im.width, int(math.ceil(x2+padx))), min(im.height, int(math.ceil(y2+pady))))
                if bounds[2] > bounds[0] and bounds[3] > bounds[1]:
                    choices.append((score, im.crop(bounds), category, angle_index*90, bounds))
                    # Map every orientation back to the displayed, EXIF-normalized image.
                    points = [(bounds[x]/im.width, bounds[y]/im.height) for x,y in ((0,1),(2,1),(0,3),(2,3))]
                    inverse = (lambda x,y:(x,y), lambda x,y:(1-y,x), lambda x,y:(1-x,1-y), lambda x,y:(y,1-x))[angle_index]
                    points = [inverse(x,y) for x,y in points]
                    region = [min(x for x,y in points),min(y for x,y in points),max(x for x,y in points),max(y for x,y in points)]
                    regions.append({'box':region,'score':score})
        if not choices:
            return image, {'object_found': False, 'multiple_objects': False, 'crop_method': 'full-image-fallback'}
        unique = []
        for candidate in sorted(regions, key=lambda r:-r['score']):
            a = candidate['box']
            def same_object(other):
                b = other['box']
                intersection = max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
                union = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-intersection
                return union > 0 and intersection/union > .5
            if not any(same_object(other) for other in unique):unique.append(candidate)
        multiple = multiple or len(unique)>1
        score, selected, category, angle, bounds = max(choices, key=lambda item: item[0])
        return selected, {'object_found': True, 'multiple_objects': multiple, 'crop_method': 'detector',
                          'object_class': category, 'detection_score': round(score, 4),
                          'rotation': angle, 'crop_box': list(bounds),
                          'regions': [{'box':r['box'],'score':round(r['score'],4)} for r in unique]}

    def extract_region(self, raw, region):
        with Image.open(io.BytesIO(raw)) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
        bounds = region_bounds(region, image.size)
        return self.extract(image, region=bounds)

    def extract(self, image, region=None):
        with self.lock, self.torch.inference_mode():
            if region is None:
                selected, info = self.crop(image)
            else:
                selected = image.crop(region)
                info = {'object_found':False, 'multiple_objects':False, 'manual_region':True,
                        'crop_method':'user-region', 'crop_box':list(region), 'rotation':0}

            # Pool four orientations, avoiding dependence on portrait/landscape uploads.
            fill = tuple(round(value*255) for value in self.processor.image_mean)
            views = [ImageOps.pad(selected.rotate(angle, expand=True), (self.resolution, self.resolution),
                                  method=Image.Resampling.LANCZOS, color=fill) for angle in (0, 90, 180, 270)]
            inputs = self.processor(images=views, do_resize=False, do_center_crop=False,
                                    return_tensors='pt').to(self.device)
            hidden = self.model(**inputs).last_hidden_state
            cls = self.torch.nn.functional.normalize(hidden[:, 0], dim=1)
            patches = self.torch.nn.functional.normalize(hidden[:, 1:].mean(dim=1), dim=1)
            output = self.torch.cat((cls, patches), dim=1)
            output = self.torch.nn.functional.normalize(output, dim=1).mean(dim=0)
            output = self.torch.nn.functional.normalize(output, dim=0)
            return {'signature': self.signature, 'embedding': output.cpu().tolist(), **info}

    def retrieve(self, query, references, threshold, margin):
        return neural_retrieve(query, references, threshold, margin, self.signature, self.allow_auto)

    def status(self):
        return {'name': f'DINOv2 {self.model_name} · нейросетевое сопоставление',
                'neural': True, 'signature': self.signature, 'device': self.device,
                'detector': self.detector_name, 'automatic_matching': self.allow_auto,
                'resolution': self.resolution,
                'detail': 'Экспериментальная модель; сходство не является вероятностью.'}


def build_engine(mode='basic', **kwargs):
    return BasicEngine() if mode == 'basic' else NeuralEngine(**kwargs) if mode == 'neural' else _unknown_mode()


def _unknown_mode():
    raise ValueError('Режим сопоставления: basic или neural.')
