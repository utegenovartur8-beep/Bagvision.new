"""Fixed neural-only entrypoint. A fresh synthetic demo database for every boot."""
import os
from http.server import HTTPServer
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    sys.path.insert(0, str(ROOT))
    import backend.main as app
    # Bound memory: the preview processes one HTTP request at a time.
    # This also preserves the existing clock loop and shutdown behavior in main().
    app.ThreadingHTTPServer = HTTPServer
    # Never accept a path to an existing database or select a different engine.
    folder = Path(tempfile.mkdtemp(prefix='bagvision-neural-preview-'))
    sys.argv = ['bagvision-neural-preview', '--engine', 'neural', '--model', 'small',
                '--detector', 'mobile', '--device', 'cpu', '--host', '0.0.0.0',
                '--port', os.environ.get('PORT', '10000'),
                '--db', str(folder / 'demo.sqlite3')]
    app.main()  # Errors propagate and terminate the process; no basic-mode fallback.


if __name__ == '__main__':
    main()
