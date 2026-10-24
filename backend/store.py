"""Transactional SQLite domain model shared by both interfaces."""
import hashlib
import io
import json
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageDraw
from .vision import descriptor
from .engines import BasicEngine
from .product import ProductMixin

ZONES = [
    {"id": "checkin", "name": "Приём багажа", "short": "Приём", "kind": "accepted"},
    {"id": "sort", "name": "Сортировка", "short": "Сортировка", "kind": "sorting"},
    {"id": "a", "name": "Зона погрузки A", "short": "Зона A", "kind": "loading"},
    {"id": "b", "name": "Зона погрузки B", "short": "Зона B", "kind": "loading"},
    {"id": "aircraft_a", "name": "Борт · рейс BV 101", "short": "Борт BV 101", "kind": "loaded"},
    {"id": "aircraft_b", "name": "Борт · рейс BV 202", "short": "Борт BV 202", "kind": "loaded"},
]
FLIGHTS = [
    {"id": "BV101", "number": "BV 101", "destination": "Санкт-Петербург", "departure": "14:30", "zone": "a", "aircraft": "aircraft_a"},
    {"id": "BV202", "number": "BV 202", "destination": "Казань", "departure": "15:10", "zone": "b", "aircraft": "aircraft_b"},
]
STATUS = {"accepted": "Принят", "sorting": "На сортировке", "loading": "В зоне погрузки", "loaded": "Погружен"}


class DomainError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


class Store(ProductMixin):
    def __init__(self, path, engine=None, seed_demo=False):
        self.engine = engine or BasicEngine()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS flights(id TEXT PRIMARY KEY, number TEXT NOT NULL, destination TEXT NOT NULL,
                    departure TEXT NOT NULL, zone TEXT NOT NULL, aircraft TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS zones(id TEXT PRIMARY KEY, name TEXT NOT NULL, short TEXT NOT NULL, kind TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS bags(
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, flight TEXT NOT NULL,
                    demo INTEGER NOT NULL, created REAL NOT NULL, watch INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS photos(
                    id TEXT PRIMARY KEY, bag_id TEXT REFERENCES bags(id), data BLOB NOT NULL,
                    features TEXT NOT NULL, demo INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS observations(
                    id TEXT PRIMARY KEY, event_key TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                    ts REAL NOT NULL, zone TEXT NOT NULL, source TEXT NOT NULL,
                    photo_id TEXT REFERENCES photos(id), bag_id TEXT REFERENCES bags(id),
                    result TEXT NOT NULL, candidates TEXT NOT NULL, demo INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS alerts(
                    id TEXT PRIMARY KEY, bag_id TEXT REFERENCES bags(id), observation_id TEXT REFERENCES observations(id),
                    kind TEXT NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL,
                    state TEXT NOT NULL DEFAULT 'open', restored REAL, closed REAL, demo INTEGER NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS active_bag_alert ON alerts(bag_id, kind)
                    WHERE state != 'closed' AND bag_id IS NOT NULL AND kind != 'identity';
                CREATE TABLE IF NOT EXISTS actions(
                    id TEXT PRIMARY KEY, event_key TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                    bag_id TEXT REFERENCES bags(id), alert_id TEXT REFERENCES alerts(id),
                    observation_id TEXT REFERENCES observations(id), kind TEXT NOT NULL,
                    ts REAL NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL, demo INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, role TEXT NOT NULL, owner TEXT NOT NULL, expires REAL NOT NULL);
            ''')
            for f in FLIGHTS:
                db.execute("INSERT OR IGNORE INTO flights VALUES(?,?,?,?,?,?)", tuple(f[k] for k in ("id", "number", "destination", "departure", "zone", "aircraft")))
            for z in ZONES:
                db.execute("INSERT OR IGNORE INTO zones VALUES(?,?,?,?)", tuple(z[k] for k in ("id", "name", "short", "kind")))
            settings = self.get_meta(db, 'settings')
            previous_engine = self.get_meta(db, 'matching_engine') or 'basic-v1'
            if settings and previous_engine != self.engine.signature:
                self.set_meta(db, 'settings:' + previous_engine, settings)
                settings = self.get_meta(db, 'settings:' + self.engine.signature)
            if not settings:
                settings = {'threshold': self.engine.default_threshold, 'margin': self.engine.default_margin, 'wait_seconds': 180}
            self.set_meta(db, 'settings', settings)
            self.set_meta(db, 'matching_engine', self.engine.signature)
            if not self.get_meta(db, "demo"):
                self.set_meta(db, "demo", {"clock": time.time(), "running": False, "next_step": 0})
                if seed_demo:  # Explicit test/developer fixture only; never normal startup.
                    self.seed(db)
            # Rebuild references atomically on engine/model changes. Keep observations/history intact.
            for photo in db.execute('SELECT id,data,features FROM photos WHERE bag_id IS NOT NULL AND demo=0').fetchall():
                if not self.engine.compatible(json.loads(photo['features'])):
                    with Image.open(io.BytesIO(photo['data'])) as image:
                        features = self.engine.extract(image.convert('RGB'))
                    db.execute('UPDATE photos SET features=? WHERE id=?', (json.dumps(features), photo['id']))

    @contextmanager
    def db(self):
        with self.lock:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    @staticmethod
    def get_meta(db, key):
        row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def set_meta(db, key, value):
        db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def now(self, db, demo):
        return self.get_meta(db, "demo")["clock"] if demo else time.time()

    @staticmethod
    def uid(prefix):
        return prefix + uuid.uuid4().hex[:16]

    @staticmethod
    def fingerprint(payload):
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @staticmethod
    def event_key(payload):
        value = payload.get("event_id")
        if not isinstance(value, str) or not 8 <= len(value) <= 100:
            raise DomainError("Для события нужен уникальный event_id длиной 8–100 символов.")
        return value

    @staticmethod
    def flight(bag):
        return next(f for f in FLIGHTS if f["id"] == bag["flight"])

    @staticmethod
    def latest(db, bag_id):
        return db.execute("SELECT * FROM observations WHERE bag_id=? AND result IN ('confirmed','matched') ORDER BY ts DESC, rowid DESC LIMIT 1", (bag_id,)).fetchone()

    def login(self, profile):
        profiles = {"passenger": ("passenger", "p1"), "other": ("passenger", "p2"), "staff": ("staff", "employee-demo"), "workspace": ("staff", "presentation")}
        if not isinstance(profile, str) or profile not in profiles:
            raise DomainError("Неизвестный тестовый профиль.")
        token = secrets.token_urlsafe(32)
        role, owner = profiles[profile]
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (token, role, owner, time.time() + 86400))
        return {"token": token, "role": role, "owner": owner, "workspace": True} if profile == "workspace" else {"token": token, "role": role, "owner": owner, "profile": profile}

    def session(self, token):
        with self.db() as db:
            row = db.execute("SELECT * FROM sessions WHERE token=? AND expires>?", (token, time.time())).fetchone()
        if not row:
            raise DomainError("Откройте рабочее пространство заново.", 401)
        return dict(row)

    @staticmethod
    def staff(session):
        if session["role"] != "staff":
            raise DomainError("Это действие доступно сотруднику.", 403)

    def allowed_bag(self, db, bag_id, session):
        row = db.execute("SELECT * FROM bags WHERE id=?", (bag_id,)).fetchone()
        if not row or session["role"] != "staff" and row["owner"] != session["owner"]:
            raise DomainError("Багаж не найден.", 404)
        return row

    def add_photo(self, db, bag_id, data, features, demo):
        photo_id = self.uid("ph_")
        db.execute("INSERT INTO photos VALUES(?,?,?,?,?)", (photo_id, bag_id, data, json.dumps(features), int(demo)))
        return photo_id

    def seed(self, db):
        now = time.time()
        self.set_meta(db, "demo", {"clock": now, "running": False, "next_step": 0})
        specs = [("DEMO-001", "p1", "Синий чемодан", "BV101", "#387994"),
                 ("DEMO-002", "p1", "Песочная сумка", "BV202", "#c79e68"),
                 ("DEMO-003", "p2", "Терракотовый чемодан", "BV202", "#c0664d"),
                 ("DEMO-004", "p2", "Графитовый чемодан", "BV101", "#535e69"),
                 ("DEMO-005", "p2", "Серый чемодан", "BV101", "#5a646f")]
        for bag_id, owner, name, flight, color in specs:
            db.execute("INSERT INTO bags VALUES(?,?,?,?,?,?,0)", (bag_id, owner, name, flight, 1, now))
            im = Image.new("RGB", (640, 700), "#e8ecec")
            d = ImageDraw.Draw(im)
            d.ellipse((120, 590, 525, 643), fill="#d2d8d8")
            d.rounded_rectangle((249, 75, 391, 182), radius=20, outline="#333e48", width=15)
            d.rounded_rectangle((153, 158, 487, 600), radius=45, fill=color, outline="#364451", width=4)
            for x in range(194, 460, 38):
                d.rounded_rectangle((x, 193, x+9, 556), radius=5, fill="#ffffff", width=1)
            d.rounded_rectangle((440, 215, 477, 300), radius=6, fill="#fbf1d9")
            d.rectangle((450, 226, 467, 265), fill="#364451")
            for x in (193, 424):
                d.rounded_rectangle((x, 583, x+26, 624), radius=10, fill="#333e48")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=88)
            photo_id = self.add_photo(db, bag_id, out.getvalue(), descriptor(im), True)
            self.insert_observation(db, {"event_id": "seed-"+bag_id, "zone": "checkin", "source": "simulation"},
                                    bag_id, "matched", [{"bag_id": bag_id, "score": 1}], photo_id, True)
        db.execute("UPDATE bags SET watch=0 WHERE demo=1")

    def register(self, payload, session):
        if session["role"] != "passenger" and not (session["role"] == "staff" and session["owner"] == "presentation"):
            raise DomainError("Регистрация недоступна в этой сессии.", 403)
        name = payload.get("name", "").strip() if isinstance(payload.get("name"), str) else ""
        if not 2 <= len(name) <= 80 or not isinstance(payload.get("flight"), str) or payload.get("flight") not in {f["id"] for f in FLIGHTS}:
            raise DomainError("Укажите название длиной 2–80 символов и доступный рейс.")
        images = payload.get("images")
        if not isinstance(images, list) or not 1 <= len(images) <= 4:
            raise DomainError("Добавьте от одной до четырёх фотографий.")
        try:
            decoded = [self.engine.decode(image) for image in images]
            for _, features in decoded:
                self.engine.validate_reference(features)
        except ValueError as e:
            raise DomainError(str(e)) from None
        key = self.event_key(payload)
        digest = self.fingerprint(payload)
        with self.db() as db:
            previous = db.execute("SELECT * FROM actions WHERE event_key=?", (key,)).fetchone()
            if previous:
                if previous["fingerprint"] != digest or previous["actor"] != session["owner"]:
                    raise DomainError("event_id уже использован для другого события.", 409)
                return {"bag_id": previous["bag_id"]}
            bag_id = "BV-" + secrets.token_hex(4).upper()
            db.execute("INSERT INTO bags VALUES(?,?,?,?,?,?,0)", (bag_id, session["owner"], name, payload["flight"], 0, time.time()))
            for data, features in decoded:
                self.add_photo(db, bag_id, data, features, False)
            # Registration is not a physical observation: status remains awaiting acceptance.
            self.action(db, session, "registered", bag_id, None, None, "Фотографии зарегистрированы. Ожидаем наблюдение на приёме.", False, key, digest)
            return {"bag_id": bag_id}

    def action(self, db, session, kind, bag_id, alert_id, observation_id, note, demo, key=None, digest=""):
        action_id = self.uid("act_")
        db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?,?,?)", (action_id, key or action_id, digest, bag_id, alert_id,
                   observation_id, kind, self.now(db, demo), session["owner"], note, int(demo)))
        return action_id

    def alert(self, db, bag_id, obs_id, kind, reason, demo):
        active = db.execute("SELECT id FROM alerts WHERE bag_id IS ? AND kind=? AND state!='closed'" +
                            (" AND observation_id=?" if bag_id is None else ""),
                            (bag_id, kind, obs_id) if bag_id is None else (bag_id, kind)).fetchone()
        if active:
            db.execute("UPDATE alerts SET restored=NULL, reason=?, observation_id=? WHERE id=? AND restored IS NOT NULL", (reason, obs_id, active["id"]))
            return active["id"]
        alert_id = self.uid("al_")
        db.execute("INSERT INTO alerts(id,bag_id,observation_id,kind,reason,created,demo) VALUES(?,?,?,?,?,?,?)",
                   (alert_id, bag_id, obs_id, kind, reason, self.now(db, demo), int(demo)))
        return alert_id

    def evaluate(self, db, bag_id, obs_id):
        bag = db.execute("SELECT * FROM bags WHERE id=?", (bag_id,)).fetchone()
        obs = db.execute("SELECT * FROM observations WHERE id=?", (obs_id,)).fetchone()
        flight = self.flight(bag)
        expected = ["checkin", "sort", flight["zone"], flight["aircraft"]]
        if obs["zone"] not in expected:
            actual = next(z["name"] for z in ZONES if z["id"] == obs["zone"])
            wanted = next(z["name"] for z in ZONES if z["id"] == flight["zone"])
            self.alert(db, bag_id, obs_id, "route", f"Назначена {wanted}. Багаж обнаружен: {actual}.", bag["demo"])
        # Check intermediate stages only when there is evidence at a later zone.
        index = expected.index(obs["zone"]) if obs["zone"] in expected else 0
        seen = {r[0] for r in db.execute("SELECT zone FROM observations WHERE bag_id=? AND result IN ('confirmed','matched') AND ts<=?", (bag_id, obs["ts"]))}
        missing = [z for z in expected[:index] if z not in seen]
        if missing:
            names = ", ".join(next(z["short"] for z in ZONES if z["id"] == k) for k in missing)
            self.alert(db, bag_id, obs_id, "missing", f"Нет подтверждения этапов: {names}. Последнее наблюдение сохранено; требуется проверка истории.", bag["demo"])
        db.execute("UPDATE bags SET watch=1 WHERE id=?", (bag_id,))

    def insert_observation(self, db, payload, bag_id, result, candidates, photo_id, demo, digest=None):
        obs_id = self.uid("ob_")
        db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?)", (obs_id, payload["event_id"], digest or self.fingerprint(payload),
                   self.now(db, demo), payload["zone"], payload["source"], photo_id, bag_id, result, json.dumps(candidates), int(demo)))
        if bag_id:
            self.evaluate(db, bag_id, obs_id)
        else:
            reason = "Несколько похожих сумок. Проверьте фотографии и подтвердите личность." if result == "ambiguous" else "Уверенное совпадение не найдено. Проверьте кандидатов или отметьте объект как неизвестный."
            if not demo and self.engine.neural and not self.engine.status()['automatic_matching'] and result == 'ambiguous':
                reason = 'Нейросеть предложила кандидатов. Включена ручная проверка: сравните фотографии и подтвердите личность.'
            self.alert(db, None, obs_id, "identity", reason, demo)
        return obs_id

    def observe(self, payload, session):
        self.staff(session)
        if not isinstance(payload.get("zone"), str) or payload.get("zone") not in {z["id"] for z in ZONES} or payload.get("source") != "upload":
            raise DomainError("Выберите контрольную зону. Для этого метода источник — загруженное изображение.")
        key = self.event_key(payload)
        digest = self.fingerprint(payload)
        with self.db() as db:
            previous = db.execute("SELECT id,fingerprint,result,candidates FROM observations WHERE event_key=?", (key,)).fetchone()
            if previous:
                if previous["fingerprint"] != digest:
                    raise DomainError("event_id уже использован для другого наблюдения.", 409)
                return {"observation_id": previous["id"], "result": previous["result"],
                        "candidates": json.loads(previous["candidates"]), "duplicate": True}
            try:
                data, features = self.engine.decode(payload.get("image"))
                if self.engine.neural and payload.get('region') is not None:
                    features = {**self.engine.extract_region(data,payload['region']), 'image':features.get('image',{}), 'region':payload['region']}
                elif self.engine.neural and features.get('multiple_objects'):
                    return {'selection_required':True,'regions':features.get('regions',[]),'candidates':[]}
            except ValueError as e:
                raise DomainError(str(e)) from None
            refs = [(r["bag_id"], json.loads(r["features"])) for r in db.execute("SELECT p.bag_id,p.features FROM photos p JOIN bags b ON b.id=p.bag_id WHERE p.demo=0 AND b.owner NOT LIKE 'guest:%'")]
            if session["owner"].startswith("admin:"): refs=self.references(db)
            settings = self.get_meta(db, "settings")
            result, candidates = self.engine.retrieve(features, refs, settings["threshold"], settings["margin"])
            # The presentation workspace always requires a human decision, including
            # an explicitly selected local basic-engine run. Scoring/thresholds stay unchanged.
            if (session["owner"] == "presentation" or session["owner"].startswith("admin:")) and result == "matched":
                result = "ambiguous"
            bag_id = candidates[0]["bag_id"] if result == "matched" else None
            photo_id = self.add_photo(db, None, data, features, False)
            obs_id = self.insert_observation(db, payload, bag_id, result, candidates, photo_id, False, digest)
            return {"observation_id": obs_id, "result": result, "candidates": candidates}

    def perform(self, payload, session):
        self.staff(session)
        key = self.event_key(payload)
        digest = self.fingerprint(payload)
        kind = payload.get("kind")
        with self.db() as db:
            previous = db.execute("SELECT id,fingerprint FROM actions WHERE event_key=?", (key,)).fetchone()
            if previous:
                if previous["fingerprint"] != digest:
                    raise DomainError("event_id уже использован для другого действия.", 409)
                return {"action_id": previous["id"], "duplicate": True}
            alert = db.execute("SELECT * FROM alerts WHERE id=?", (payload.get("alert_id"),)).fetchone()
            if not alert or alert["state"] == "closed":
                raise DomainError("Активное предупреждение не найдено.", 409)
            bag_id = alert["bag_id"]
            obs_id = alert["observation_id"]
            note = ""
            if kind == "claim":
                if alert["state"] != "open":
                    raise DomainError("Предупреждение уже взято в работу.", 409)
                db.execute("UPDATE alerts SET state='working' WHERE id=?", (alert["id"],))
                note = "Сотрудник взял предупреждение в работу."
            elif kind == "confirm":
                obs = db.execute("SELECT * FROM observations WHERE id=?", (obs_id,)).fetchone()
                if alert["kind"] != "identity" or obs["bag_id"] or obs["result"] == "rejected":
                    raise DomainError("Подтверждённую личность нельзя менять этим действием.", 409)
                bag = self.allowed_bag(db, payload.get("bag_id"), session)
                if session["owner"].startswith("admin:"):
                    self.catalog_bag(db, bag["id"])
                    if not bag["flight"]: raise DomainError("Сначала назначьте рейс объекту каталога.")
                if bool(bag["demo"]) != bool(obs["demo"]):
                    raise DomainError("Симуляция и реальные фотографии проверяются отдельно.")
                bag_id = bag["id"]
                db.execute("UPDATE observations SET bag_id=?,result='confirmed' WHERE id=?", (bag_id, obs_id))
                db.execute("UPDATE alerts SET bag_id=?,restored=? WHERE id=?", (bag_id, self.now(db, alert["demo"]), alert["id"]))
                self.evaluate(db, bag_id, obs_id)
                note = "Сотрудник подтвердил личность по фотографии наблюдения."
            elif kind == "unknown":
                obs = db.execute("SELECT * FROM observations WHERE id=?", (obs_id,)).fetchone()
                if alert["kind"] != "identity" or obs["bag_id"] or obs["result"] == "rejected":
                    raise DomainError("Этот объект уже связан с багажом.", 409)
                db.execute("UPDATE observations SET result='rejected' WHERE id=?", (obs_id,))
                db.execute("UPDATE alerts SET restored=? WHERE id=?", (self.now(db, alert["demo"]), alert["id"]))
                note = "Сотрудник отметил объект как неизвестный. Связь с багажом не создана."
            elif kind == "restore":
                if alert["kind"] not in ("route", "delay") or not bag_id:
                    raise DomainError("Для этого предупреждения восстановление маршрута неприменимо.")
                bag = self.allowed_bag(db, bag_id, session)
                latest = self.latest(db, bag_id)
                flight = self.flight(bag)
                valid_zones = [flight["zone"], flight["aircraft"]] if alert["kind"] == "route" else ["checkin", "sort", flight["zone"], flight["aircraft"]]
                if not latest or latest["zone"] not in valid_zones or latest["ts"] <= alert["created"]:
                    raise DomainError("Сначала нужно новое подтверждённое наблюдение в назначенном маршруте.", 409)
                if latest["zone"] != flight["aircraft"] and self.now(db, bag["demo"]) - latest["ts"] > self.get_meta(db, "settings")["wait_seconds"]:
                    raise DomainError("Новое наблюдение уже устарело. Требуется актуальная проверка.", 409)
                if alert["restored"] is not None:
                    raise DomainError("Восстановление уже зафиксировано.", 409)
                db.execute("UPDATE alerts SET restored=? WHERE id=?", (self.now(db, alert["demo"]), alert["id"]))
                obs_id = latest["id"]
                note = "Сотрудник подтвердил восстановление по новому наблюдению."
            elif kind == "close":
                if alert["kind"] == "missing":
                    note = str(payload.get("note", "")).strip()
                    if not 8 <= len(note) <= 500:
                        raise DomainError("Опишите результат проверки пропущенного этапа (8–500 символов).")
                elif alert["restored"] is None:
                    raise DomainError("Сначала подтвердите личность, неизвестный объект или восстановление по наблюдению.", 409)
                if alert["kind"] in ("route", "delay"):
                    bag = self.allowed_bag(db, bag_id, session)
                    latest = self.latest(db, bag_id)
                    flight = self.flight(bag)
                    allowed = [flight["zone"], flight["aircraft"]] if alert["kind"] == "route" else ["checkin", "sort", flight["zone"], flight["aircraft"]]
                    if latest["zone"] not in allowed or (latest["zone"] != flight["aircraft"] and self.now(db, bag["demo"]) - latest["ts"] > self.get_meta(db, "settings")["wait_seconds"]):
                        raise DomainError("Состояние снова требует проверки. Нужны актуальное наблюдение и результат сотрудника.", 409)
                db.execute("UPDATE alerts SET state='closed',closed=? WHERE id=?", (self.now(db, alert["demo"]), alert["id"]))
                note = "Предупреждение закрыто. " + note
            else:
                raise DomainError("Неизвестное действие сотрудника.")
            # One workspace decision completes its own task atomically. Route incidents
            # remain independent when identity is confirmed.
            if (session["owner"] == "presentation" or session["owner"].startswith("admin:")) and kind in ("confirm", "unknown", "restore"):
                db.execute("UPDATE alerts SET state='closed',closed=? WHERE id=?",
                           (self.now(db, alert["demo"]), alert["id"]))
            action_id = self.action(db, session, kind, bag_id, alert["id"], obs_id, note, alert["demo"], key, digest)
            return {"action_id": action_id}

    def sweep(self, db):
        wait = self.get_meta(db, "settings")["wait_seconds"]
        for bag in db.execute("SELECT * FROM bags WHERE watch=1 AND owner!='presentation' AND owner NOT LIKE 'guest:%' AND owner!='catalog'").fetchall():
            latest = self.latest(db, bag["id"])
            if not latest or latest["zone"] == self.flight(bag)["aircraft"]:
                continue
            age = self.now(db, bag["demo"]) - latest["ts"]
            if age > wait:
                # Closing a delayed episode must not recreate it on the same observation.
                closed = db.execute("SELECT 1 FROM alerts WHERE bag_id=? AND kind='delay' AND observation_id=? AND state='closed'", (bag["id"], latest["id"])).fetchone()
                if not closed:
                    zone = next(z["name"] for z in ZONES if z["id"] == latest["zone"])
                    self.alert(db, bag["id"], latest["id"], "delay", f"Следующее наблюдение не поступило за {wait} с. Последняя зона: {zone}. Это задержка данных, а не подтверждение потери.", bag["demo"])

    def tick(self, elapsed=1):
        with self.db() as db:
            demo = self.get_meta(db, "demo")
            if demo["running"]:
                demo["clock"] += elapsed
                demo["next_step"] -= elapsed
                self.set_meta(db, "demo", demo)
                if demo["next_step"] <= 0:
                    bag = db.execute("SELECT * FROM bags WHERE id='DEMO-001'").fetchone()
                    latest = self.latest(db, bag["id"])
                    next_zone = {"checkin": "sort", "sort": "a", "a": "aircraft_a"}.get(latest["zone"])
                    if next_zone:
                        self.sim_observation(db, bag["id"], next_zone)
                        demo = self.get_meta(db, "demo")
                        demo["next_step"] = 8
                    if next_zone == "aircraft_a" or next_zone is None:
                        demo["running"] = False
                    self.set_meta(db, "demo", demo)
            self.sweep(db)

    def sim_observation(self, db, bag_id, zone):
        demo = self.get_meta(db, "demo")
        demo["clock"] += .01
        self.set_meta(db, "demo", demo)
        photo_id = db.execute("SELECT id FROM photos WHERE bag_id=? LIMIT 1", (bag_id,)).fetchone()[0]
        return self.insert_observation(db, {"event_id": self.uid("sim_"), "zone": zone, "source": "simulation"}, bag_id,
                                       "matched", [{"bag_id": bag_id, "score": 1}], photo_id, True)

    def demo_control(self, payload, session):
        self.staff(session)
        command = payload.get("command")
        with self.db() as db:
            demo = self.get_meta(db, "demo")
            if command == "reset":
                for table in ("actions", "alerts", "observations", "photos", "bags"):
                    db.execute(f"DELETE FROM {table} WHERE demo=1")
                self.seed(db)
            elif command == "start":
                latest = self.latest(db, "DEMO-001")
                if latest["zone"] not in ("checkin", "sort", "a"):
                    raise DomainError("Для продолжения нужно корректное наблюдение или сброс демонстрации.", 409)
                demo.update(running=True, next_step=3)
                self.set_meta(db, "demo", demo)
            elif command == "pause":
                demo["running"] = False
                self.set_meta(db, "demo", demo)
            elif command in ("wrong", "correct", "delay", "recover_delay", "ambiguous"):
                demo["running"] = False
                self.set_meta(db, "demo", demo)
                if command in ("wrong", "correct"):
                    if self.latest(db, "DEMO-001")["zone"] == "aircraft_a":
                        raise DomainError("Багаж уже погружен. Сбросьте демонстрацию для нового показа.", 409)
                    self.sim_observation(db, "DEMO-001", "b" if command == "wrong" else "a")
                elif command == "recover_delay":
                    self.sim_observation(db, "DEMO-003", "b")
                elif command == "delay":
                    self.sim_observation(db, "DEMO-003", "sort")
                    demo = self.get_meta(db, "demo")
                    demo["clock"] += self.get_meta(db, "settings")["wait_seconds"] + 1
                    self.set_meta(db, "demo", demo)
                    self.sweep(db)
                else:
                    photo = db.execute("SELECT id FROM photos WHERE bag_id='DEMO-004'").fetchone()[0]
                    self.insert_observation(db, {"event_id": self.uid("sim_"), "zone": "sort", "source": "simulation"}, None,
                                            "ambiguous", [{"bag_id": "DEMO-004", "score": .94}, {"bag_id": "DEMO-005", "score": .93}], photo, True)
            else:
                raise DomainError("Неизвестная команда демонстрации.")
        return {"ok": True}

    def settings(self, payload, session):
        self.staff(session)
        try:
            values = {"threshold": float(payload["threshold"]), "margin": float(payload["margin"]), "wait_seconds": int(payload["wait_seconds"])}
        except (ValueError, TypeError, KeyError, OverflowError):
            raise DomainError("Проверьте настройки.") from None
        if not (.5 <= values["threshold"] <= 1 and .01 <= values["margin"] <= .5 and 10 <= values["wait_seconds"] <= 86400):
            raise DomainError("Порог: 0,5–1; разница: 0,01–0,5; ожидание: 10–86400 с.")
        with self.db() as db:
            self.set_meta(db, "settings", values)
        return values

    def photo(self, photo_id, session):
        with self.db() as db:
            photo = db.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
            if not photo:
                raise DomainError("Фотография не найдена.", 404)
            if session["role"] != "staff":
                allowed = db.execute("SELECT 1 FROM bags WHERE id=? AND owner=?", (photo["bag_id"], session["owner"])).fetchone()
                if not allowed:
                    allowed = db.execute("SELECT 1 FROM observations o JOIN bags b ON o.bag_id=b.id WHERE o.photo_id=? AND b.owner=?", (photo_id, session["owner"])).fetchone()
                if not allowed:
                    raise DomainError("Фотография не найдена.", 404)
            return photo["data"]

    def snapshot(self, session, sweep=True):
        with self.db() as db:
            if sweep:self.sweep(db)
            bags = [dict(r) for r in db.execute("SELECT * FROM bags ORDER BY created,id") if session["role"] == "staff" or r["owner"] == session["owner"]]
            bag_ids = {b["id"] for b in bags}
            observations = []
            for row in db.execute("SELECT * FROM observations ORDER BY ts DESC,rowid DESC"):
                if session["role"] != "staff" and row["bag_id"] not in bag_ids:
                    continue
                obs = dict(row)
                obs.pop("fingerprint")
                obs.pop("event_key")
                obs["candidates"] = json.loads(obs["candidates"]) if session["role"] == "staff" else []
                observations.append(obs)
            alerts = [dict(r) for r in db.execute("SELECT * FROM alerts ORDER BY created DESC") if session["role"] == "staff" or r["bag_id"] in bag_ids]
            actions = [dict(r) for r in db.execute("SELECT * FROM actions ORDER BY ts DESC") if session["role"] == "staff" or r["bag_id"] in bag_ids]
            for action in actions:
                action.pop("fingerprint")
                action.pop("event_key")
            for bag in bags:
                bag["photos"] = [r[0] for r in db.execute("SELECT id FROM photos WHERE bag_id=? ORDER BY rowid", (bag["id"],))]
                latest = self.latest(db, bag["id"])
                bag["last"] = dict(latest) if latest else None
                if bag["last"]:
                    for key in ("fingerprint", "event_key", "candidates"):
                        bag["last"].pop(key, None)
                bag["status"] = next((z["kind"] for z in ZONES if latest and z["id"] == latest["zone"]), "registered")
                if bag["status"] == "loaded" and latest["zone"] != self.flight(bag)["aircraft"]:
                    bag["status"] = "loading"
                bag["status_label"] = STATUS.get(bag["status"], "Ожидает приёма")
                bag["age_seconds"] = max(0, self.now(db, bag["demo"]) - latest["ts"]) if latest else None
                bag["stale"] = bag["status"] != "loaded" and bag["age_seconds"] is not None and bag["age_seconds"] > self.get_meta(db, "settings")["wait_seconds"]
            return {"bags": bags, "flights": [dict(r) for r in db.execute("SELECT * FROM flights ORDER BY id")], "zones": [dict(r) for r in db.execute("SELECT * FROM zones ORDER BY rowid")], "observations": observations, "alerts": alerts, "actions": actions,
                    "server_time": time.time(), "demo": self.get_meta(db, "demo"), "settings": self.get_meta(db, "settings"),
                    "profile": {"role": session["role"], "owner": session["owner"]}, "matching": self.engine.status(),
                    "sources": [{"id": "upload", "name": "Загрузка фотографий", "available": True, "detail": self.engine.status()['name']},
                                {"id": "simulation", "name": "Симуляция", "available": True, "detail": "Сценарные события, отдельное время"},
                                {"id": "camera", "name": "Камера", "available": False, "detail": "Не подключена · используйте загрузку"}]}
