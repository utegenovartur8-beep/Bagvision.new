"""Local publication diagnostics. Only controlled labels/codes enter logs."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import urllib.error
import urllib.request


class Failure(Exception):
    def __init__(self, reason, status=None, code=None):
        self.reason, self.status, self.code = reason, status, code
        super().__init__(reason)


JOURNAL = None
CURRENT = 'startup'


def record(stage, state, **fields):
    if JOURNAL is None:
        return
    path = Path(JOURNAL)
    try:
        previous = json.loads(path.read_text()) if path.exists() else {}
        events = previous.get('events', [])[-99:]
        entry = {'stage': stage, 'state': state,
                 'time': datetime.now(timezone.utc).isoformat(timespec='seconds'), **fields}
        events.append(entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps({'last': entry, 'events': events}, ensure_ascii=False, indent=2) + '\n')
        temp.replace(path)
    except (OSError, ValueError):
        print('[diagnostics.journal] Не удалось записать журнал этапов; секреты в журнал не записываются.', flush=True)


def describe(exc):
    if isinstance(exc, Failure):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        return http_failure(exc)
    if isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)):
        return Failure('Нет соединения или истёк срок ожидания. Результат операции записи может быть неизвестен; сначала выполните --diagnose.')
    if isinstance(exc, ModuleNotFoundError):
        return Failure('Не найдена локальная Python-зависимость. Используйте .venv; проверьте requirements.txt. Имя и текст исключения скрыты.')
    if isinstance(exc, EOFError):
        return Failure('Скрытый ввод не завершён: терминал закрыл поток ввода. Запустите команду в интерактивном локальном терминале.')
    if isinstance(exc, FileNotFoundError):
        return Failure('Не найден необходимый локальный файл состояния или исходник. Путь и текст исключения скрыты.')
    if isinstance(exc, (json.JSONDecodeError, UnicodeError)):
        return Failure('Получен некорректный JSON или повреждён файл состояния. Исходный ответ скрыт.')
    if isinstance(exc, (KeyError, TypeError, AttributeError)):
        return Failure('Неожиданная структура ответа или файла состояния. Содержимое скрыто; проверьте указанный этап.')
    if isinstance(exc, AssertionError):
        return Failure('Результат проверки не соответствует ожидаемому. Содержимое ответа скрыто.')
    # DomainError deliberately hides Supabase's original HTTP error; diagnostic
    # Supabase requests below avoid this loss. Never print arbitrary exc.message.
    return Failure('Неожиданная ошибка на указанном этапе. Текст исключения скрыт, чтобы исключить утечку секретов.')


@contextmanager
def stage(name):
    global CURRENT
    CURRENT = name
    print(f'[{name}] START', flush=True)
    record(name, 'started')
    try:
        yield
    except Exception as exc:
        failure = describe(exc)
        if not hasattr(failure, 'stage'):
            failure.stage = name
        status = str(failure.status) if failure.status is not None else 'нет HTTP-ответа'
        print(f'[{name}] FAIL | HTTP {status} | {failure.reason}', flush=True)
        record(name, 'failed', http_status=failure.status, error_code=failure.code, reason=failure.reason)
        raise failure from None
    else:
        print(f'[{name}] OK', flush=True)
        record(name, 'ok')


def http_failure(exc):
    # Parse an error discriminator in memory. Neither remote messages nor bodies
    # nor arbitrary discriminator values are ever logged.
    raw = exc.read(16384)
    text = raw.decode('utf-8', errors='replace')
    if exc.code == 401 and (
            'vercel.com/sso-api' in text or '_vercel/sso' in text
            or ('Authentication Required' in text and 'Vercel' in text)):
        return Failure('Уникальный адрес deployment защищён Vercel Deployment Protection. Проверяйте публичный production-домен; токены, ключи и административную защиту приложения менять не нужно.',
                       401, 'VERCEL_DEPLOYMENT_PROTECTION')
    try:
        body = json.loads(raw)
        error = body.get('error', body)
        code = error.get('code') if isinstance(error, dict) else None
    except (ValueError, OSError, AttributeError):
        code = None
    reasons = {
        'PGRST202': 'Не найдена необходимая RPC-функция Supabase. Структура не изменялась.',
        '42883': 'Не найдена необходимая SQL-функция Supabase. Структура не изменялась.',
        '42P01': 'Не найдена необходимая таблица Supabase. Структура не изменялась.',
        '42501': 'У серверного ключа нет необходимых прав Supabase. Ключ не сбрасывался.',
        'PGRST301': 'Supabase отклонил JWT. Проверьте соответствие ключа выбранному проекту.',
        'invalid_token': 'Vercel отклонил токен. Проверьте срок действия и выбранную команду.',
        'forbidden': 'Недостаточно прав для операции в выбранной команде или проекте.',
        'project_already_exists': 'Проект с этим именем уже существует. Дубликат не создаётся; выполните --diagnose.',
    }
    known = code if isinstance(code, str) and code in reasons else None
    platform_code = exc.headers.get('x-vercel-error') if exc.headers else None
    if platform_code == 'FUNCTION_INVOCATION_FAILED':
        return Failure('Развёрнутая функция завершилась ошибкой. Откройте Runtime Logs именно проекта bagvision-landing; это не отказ авторизации Vercel.', exc.code, platform_code)
    reason = reasons.get(known) or {
        400: 'Сервис отклонил параметры операции. Проверьте этап; тело ответа скрыто.',
        401: 'Авторизация отклонена. Проверьте токен/ключ соответствующего сервиса и срок действия.',
        403: 'Доступ запрещён: проверьте права на нужную команду, проект или RPC.',
        404: 'Ресурс не найден либо не виден текущим учётным данным.',
        409: 'Конфликт: ресурс или операция уже существуют. Сначала выполните --diagnose.',
        429: 'Достигнут лимит сервиса. Подключение платного тарифа не выполняется.',
    }.get(exc.code, 'Сервис вернул ошибку. Проверьте доступность и журнал соответствующего проекта.')
    return Failure(reason, exc.code, known)


def request_json(request, timeout=60):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            print(f'[{CURRENT}] HTTP {response.status}', flush=True)
            record(CURRENT, 'http_response', http_status=response.status)
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise http_failure(exc) from None


def report(exc):
    failure = describe(exc)
    # Failures in a stage are already printed with context. Other failures still
    # receive safe diagnostics, never the arbitrary exception repr/traceback.
    print(f'Остановка: {getattr(failure, "stage", CURRENT)}. HTTP: {failure.status or "нет HTTP-ответа"}. {failure.reason}', flush=True)
