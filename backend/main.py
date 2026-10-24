"""BagVision demo HTTP server, for local use or a single hosted instance."""
import argparse
import errno
import json
import logging
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .store import Store, DomainError
from .engines import MODEL_ROOT, build_engine
from .service import API_CONTRACT, LocalGateway, handle
from .public_site import PUBLIC_FILES

ROOT = Path(__file__).resolve().parent.parent
MAX_BODY = 29 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "BagVision/1"

    def log_message(self, fmt, *args):
        # Never log media query parameters (they contain a short-lived demo token).
        logging.info("%s %s", self.command, urlparse(self.path).path)

    def send(self, code, data, content_type="application/json; charset=utf-8", extra=None):
        raw = json.dumps(data, ensure_ascii=False).encode() if content_type.startswith("application/json") else data
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-BagVision-API", API_CONTRACT)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self), microphone=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        for key,value in (extra or {}).items():
            if key.lower()!='x-bagvision-api':self.send_header(key,value)
        self.end_headers()
        self.wfile.write(raw)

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
                    return self.send(200, {"ok": True, "mode": "demo", "api_contract":API_CONTRACT,"pid":os.getpid()})
                if path.startswith('/api/'):
                    data,extra=handle(LocalGateway(store),method,self.path,{k.lower():v for k,v in self.headers.items()})
                    return self.send(200,data,'image/jpeg' if isinstance(data,bytes) else 'application/json; charset=utf-8',extra)
                allowed = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/camera.js": "camera.js", "/region.js": "region.js", "/style.css": "style.css", "/favicon.svg": "favicon.svg"}
                allowed.update(PUBLIC_FILES)
                if path not in allowed:
                    raise DomainError("Страница не найдена.", 404)
                file = ROOT / "frontend" / allowed[path]
                return self.send(200, file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            if method == "POST":
                payload = self.body()
                data,extra=handle(LocalGateway(store),method,self.path,{k.lower():v for k,v in self.headers.items()},payload)
                return self.send(200,data,extra=extra)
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
    server = ThreadingHTTPServer((host, port), Handler)
    try:server.store = Store(path, engine=engine)
    except Exception:
        server.server_close()
        raise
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
        if isinstance(exc,OSError) and exc.errno==errno.EADDRINUSE:
            raise SystemExit(f'Порт {args.port} уже занят. Остановите прежний BagVision (Ctrl+C в его терминале), затем повторите запуск. Старый процесс не обновляет Python-код автоматически.') from None
        raise SystemExit(f'Не удалось запустить BagVision: {exc}') from exc
    print(f"BagVision слушает {args.host}:{server.server_port} · PID {os.getpid()} · API {API_CONTRACT} · {ROOT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
