"""Download and load trusted pretrained weights before an offline presentation."""
import argparse
import json

from .engines import MODEL_ROOT, NeuralEngine


def main():
    parser = argparse.ArgumentParser(description='Подготовка нейросетей BagVision; требуется интернет только на этом шаге')
    parser.add_argument('--model', choices=['small', 'base'], default='small')
    parser.add_argument('--detector', choices=['mobile', 'resnet'], default='mobile')
    parser.add_argument('--model-dir', default=str(MODEL_ROOT))
    args = parser.parse_args()
    engine = NeuralEngine(model=args.model, detector=args.detector, model_dir=args.model_dir,
                          device='cpu', allow_download=True)
    print(json.dumps(engine.status(), ensure_ascii=False, indent=2))
    print('Веса загружены и прочитаны. Локальный запуск больше не требует скачивания моделей.')


if __name__ == '__main__':
    main()
