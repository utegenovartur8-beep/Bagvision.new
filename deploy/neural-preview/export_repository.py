"""Prepare a NEW repository from an explicit source allowlist, without local data."""
import argparse
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]


def export(destination):
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f'Refusing existing destination: {destination}')
    destination.mkdir(parents=True)
    for folder, suffixes in [('backend', {'.py'}), ('frontend', {'.html', '.css', '.js', '.svg'}),
                             ('deploy/neural-preview', {'.py', '.txt', '.template', '.md', '.json'})]:
        for source in (ROOT / folder).iterdir():
            if source.is_file() and (source.suffix in suffixes or source.name == 'Dockerfile'):
                target = destination / source.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    shutil.copy2(ROOT / '.dockerignore', destination / '.dockerignore')
    (destination / '.gitignore').write_text('.venv/\n__pycache__/\n*.pyc\nmodels/\ndata/\n.env*\n*.sqlite*\n*.db*\n')
    (destination / 'README.md').write_text('# BagVision Neural Preview\n\nSeparate neural demo. See [deployment instructions](deploy/neural-preview/README.md).\n')
    print(destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination', type=Path)
    export(parser.parse_args().destination)
