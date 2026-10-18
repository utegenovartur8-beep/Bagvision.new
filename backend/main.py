"""BagVision demo HTTP server, for local use or a single hosted instance."""
import argparse
import json
import logging
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .store import Store, DomainError
from .engines import MODEL_ROOT, build_engine

ROOT = Path(__file__).resolve().parent.parent
MAX_BODY = 29 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "BagVision/1"

    def log_message(self, fmt, *args):
        # Never log media query parameters (they contain a short-lived demo token).
        logging.info("%s %s", self.command, urlparse(self.path).path)

    def send(self, code, data, content_type="application/json; charset=utf-8"):
        raw = json.dumps(data, ensure_ascii=False).encode() if content_type.startswith("application/json") else data
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def session(self, media=False):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if media and not token:
            token = parse_qs(urlparse(self.path).query).get("token", [""])[0]
        return self.server.store.session(token)

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise DomainError("Некорректный размер запроса.") from None
        if length <= 0 or length > MAX_BODY:
            raise DomainError("Запрос слишком большой или пустой.", 413)
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise DomainError("Нужен запрос application/json.", 415)
        try:
            payload = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise DomainError("Некорректный JSON.") from None
        if not isinstance(payload, dict):
            raise DomainError("Ожидается объект JSON.")
        return payload

    def handle_request(self, method):
        path = urlparse(self.path).path
        store = self.server.store
        try:
            if method == "GET":
                if path == "/api/health":
                    with store.db() as db:
                        db.execute("SELECT id FROM bags LIMIT 1").fetchone()
                    return self.send(200, {"ok": True, "mode": "demo"})
                if path == "/api/state":
                    return self.send(200, store.snapshot(self.session()))
                if path.startswith("/api/bags/"):
                    session = self.session()
                    bag_id = path.rsplit("/", 1)[1]
                    with store.db() as db:
                        store.allowed_bag(db, bag_id, session)
                    return self.send(200, next(b for b in store.snapshot(session)["bags"] if b["id"] == bag_id))
                if path.startswith("/api/photos/"):
                    return self.send(200, store.photo(path.rsplit("/", 1)[1], self.session(media=True)), "image/jpeg")
                if path.startswith("/api/"):
                    raise DomainError("Метод не найден.", 404)
                allowed = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/favicon.svg": "favicon.svg"}
                if path not in allowed:
                    raise DomainError("Страница не найдена.", 404)
                file = ROOT / "frontend" / allowed[path]
                return self.send(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            if method == "POST":
                payload = self.body()
                if path == "/api/demo/login":
                    return self.send(200, store.login(payload.get("profile")))
                session = self.session()
                routes = {"/api/bags": store.register, "/api/observations": store.observe, "/api/actions": store.perform,
                          "/api/demo": store.demo_control, "/api/settings": store.settings}
                if path not in routes:
                    raise DomainError("Метод не найден.", 404)
                return self.send(200, routes[path](payload, session))
            raise DomainError("Метод не поддерживается.", 405)
        except DomainError as e:
            self.send(e.status, {"error": e.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("Request failed: %s", path)
            self.send(500, {"error": "Не удалось обработать запрос. Состояние не изменено; попробуйте ещё раз."})

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")


def create_server(path, port=8000, host="127.0.0.1", engine=None):
    store = Store(path, engine=engine)
    server = ThreadingHTTPServer((host, port), Handler)
    server.store = store
    server.daemon_threads = True
    return server


def port_number(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("Порт должен быть целым числом от 1 до 65535.") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("Порт должен быть целым числом от 1 до 65535.")
    return port


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="BagVision · демонстрационная версия")
    parser.add_argument("--host", default="127.0.0.1", help="Адрес: 127.0.0.1 локально, 0.0.0.0 на Render")
    parser.add_argument("--port", type=port_number, default=os.environ.get("PORT", "8000"),
                        help="Порт: аргумент --port, затем переменная PORT, затем 8000")
    parser.add_argument("--db", default=str(ROOT / "data" / "bagvision.sqlite3"))
    parser.add_argument('--engine', choices=['basic', 'neural'], default='basic')
    parser.add_argument('--model', choices=['small', 'base'], default='small')
    parser.add_argument('--detector', choices=['mobile', 'resnet', 'none'], default='mobile')
    parser.add_argument('--device', choices=['auto', 'cpu', 'mps', 'cuda'], default='auto')
    parser.add_argument('--model-dir', default=str(MODEL_ROOT))
    parser.add_argument('--resolution', type=int, choices=[224, 336], default=336)
    parser.add_argument('--allow-auto-match', action='store_true', help='Разрешить экспериментальное автоматическое назначение личности')
    return parser.parse_args(argv)


def main():
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        engine = build_engine(args.engine, model=args.model, detector=args.detector, device=args.device,
                              model_dir=args.model_dir, allow_auto=args.allow_auto_match, resolution=args.resolution)
        server = create_server(args.db, args.port, args.host, engine=engine)
    except (RuntimeError, ValueError, OSError) as exc:
        raise SystemExit(f'Не удалось запустить BagVision: {exc}') from exc
    stop = threading.Event()

    def clock_loop():
        previous = time.monotonic()
        while not stop.wait(1):
            now = time.monotonic()
            try:
                server.store.tick(min(5, now - previous))
            except Exception:
                logging.exception("Background tick failed")
            previous = now

    threading.Thread(target=clock_loop, daemon=True).start()
    print(f"BagVision слушает {args.host}:{server.server_port} · демонстрационная версия, общие тестовые профили", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
