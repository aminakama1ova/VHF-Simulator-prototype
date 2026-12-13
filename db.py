"""База данных (SQLite) и работа с паролями. Только стандартная библиотека Python."""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "journal.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL DEFAULT '',
    password_salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'listener',   -- основная роль; с версии 14 полный набор ролей в столбце roles
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    scenario_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress / finished / abandoned
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS attempt_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER NOT NULL REFERENCES attempts(id),
    ts TEXT NOT NULL,            -- время сервера
    client_ts TEXT,              -- время браузера
    channel INTEGER,
    text TEXT NOT NULL,
    code TEXT,                   -- машинный код действия (ptt_on, distress_sent ...)
    data TEXT                    -- JSON с подробностями и состоянием станции
);
CREATE INDEX IF NOT EXISTS idx_events_attempt ON attempt_events(attempt_id);
CREATE TABLE IF NOT EXISTS login_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fail_user ON login_failures(username);
CREATE TABLE IF NOT EXISTS attempt_results (
    attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id),
    earned INTEGER NOT NULL,
    max_auto INTEGER NOT NULL,
    details TEXT NOT NULL,       -- JSON: разбивка по пунктам
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_READY = set()


def connect(path=DB_PATH) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI выполняет запрос в разных потоках
    con = sqlite3.connect(path, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA synchronous=NORMAL")
    if str(path) in _READY:  # схема и миграции уже выполнены в этом процессе: не повторяем на каждый запрос
        return con
    try:  # несколько одновременных слушателей: запись не блокирует чтение (журнал WAL)
        con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    con.executescript(SCHEMA)
    # база от прошлых версий: добавляем новые столбцы, если их ещё нет
    for column in ("code", "data"):
        cols = [r["name"] for r in con.execute("PRAGMA table_info(attempt_events)")]
        if column not in cols:
            try:
                con.execute(f"ALTER TABLE attempt_events ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError:
                pass
    # вариант сценария (набор данных и ветвь, например "D2-B1"), нужен для S05
    if "variant" not in [r["name"] for r in con.execute("PRAGMA table_info(attempts)")]:
        try:
            con.execute("ALTER TABLE attempts ADD COLUMN variant TEXT")
        except sqlite3.OperationalError:
            pass
    # практический экзамен: три задания подряд, общий таймер на сервере
    con.execute(
        "CREATE TABLE IF NOT EXISTS exams (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " user_id INTEGER NOT NULL REFERENCES users(id), tasks TEXT NOT NULL,"  # JSON: ["S03", "S05", "S01"]
        " started_at TEXT NOT NULL, finished_at TEXT,"
        " status TEXT NOT NULL DEFAULT 'in_progress')"  # in_progress / finished / timeout / abandoned
    )
    cols = [r["name"] for r in con.execute("PRAGMA table_info(attempts)")]
    for column in ("exam_id", "exam_pos"):  # попытка как задание экзамена: номер экзамена и номер задания (0, 1, 2)
        if column not in cols:
            try:
                con.execute(f"ALTER TABLE attempts ADD COLUMN {column} INTEGER")
            except sqlite3.OperationalError:
                pass
    migrate_v14(con)  # версия 14: роли, группы, назначения, проверка экзаменатором, аудит
    migrate_v15(con)  # версия 15: целостность файлов, согласие, запросы по персональным данным
    _READY.add(str(path))
    return con


def hash_password(password: str, salt: str | None = None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return salt, digest.hex()


def check_password(password: str, salt: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt)[1], expected_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)


# ---- версия 14: роли и сопровождение ----
# Всё хранится отдельно: пользователи и роли, группы, назначения, попытки, события,
# ручные решения экзаменатора и журнал изменений (аудит). Старая база дополняется сама.
ROLES = ("listener", "instructor", "examiner", "admin")

SCHEMA_V14 = """
CREATE TABLE IF NOT EXISTS study_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS group_staff (          -- инструкторы, назначенные на группу
    group_id INTEGER NOT NULL REFERENCES study_groups(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS assignments (          -- назначенные тренировки и экзамены
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER REFERENCES study_groups(id), -- для всей группы или
    user_id INTEGER REFERENCES users(id),         -- для одного слушателя
    kind TEXT NOT NULL,                           -- training / exam
    scenario_id TEXT, variant TEXT, mode TEXT,
    note TEXT NOT NULL DEFAULT '',
    due TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (              -- ручные исправления и решения экзаменатора
    id INTEGER PRIMARY KEY AUTOINCREMENT,         -- только добавление: прежние значения не стираются
    attempt_id INTEGER NOT NULL REFERENCES attempts(id),
    kind TEXT NOT NULL,                           -- adjust (балл пункта) / decision (утверждение) / note
    item_key TEXT,                                -- panel:3 или voice:5 для adjust
    old_value TEXT, new_value TEXT,
    reason TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,           -- номер версии решения
    examiner_id INTEGER NOT NULL REFERENCES users(id),
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_attempt ON reviews(attempt_id);
CREATE TABLE IF NOT EXISTS audit (                -- журнал изменений
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor_id INTEGER,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS content_versions (     -- неизменяемые копии карточек сценариев
    ver TEXT PRIMARY KEY,                         -- S03@0.2-draft#ab12cd34ef56
    scenario_id TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_V14_COLUMNS = {
    "users": {"roles": "TEXT", "group_id": "INTEGER", "active": "INTEGER NOT NULL DEFAULT 1",
              "student_code": "TEXT", "must_change": "INTEGER NOT NULL DEFAULT 0"},
    "sessions": {"last_seen": "TEXT"},
    "attempts": {"content_ver": "TEXT", "paused": "INTEGER NOT NULL DEFAULT 0", "started_by": "INTEGER",
                 "ctl": "TEXT", "assignment_id": "INTEGER", "tech_reason": "TEXT"},
    "attempt_events": {"actor_id": "INTEGER", "voided": "INTEGER NOT NULL DEFAULT 0", "due": "TEXT"},
    "exams": {"assignment_id": "INTEGER", "tech_at": "TEXT"},
}
_migrated = set()


def migrate_v14(con):
    key = str(con.execute("PRAGMA database_list").fetchone()["file"])
    if key in _migrated:
        return
    con.executescript(SCHEMA_V14)
    for table, cols in _V14_COLUMNS.items():
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, decl in cols.items():
            if name not in have:
                try:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                except sqlite3.OperationalError:
                    pass
    # у старых пользователей набор ролей = прежняя одна роль
    con.execute("UPDATE users SET roles = role WHERE roles IS NULL OR roles = ''")
    con.commit()
    _migrated.add(key)


def roles_of(user) -> set:
    raw = (user["roles"] if "roles" in user.keys() else None) or user["role"] or "listener"
    return {r for r in raw.split(",") if r in ROLES}


def audit(con, actor_id, action: str, target: str = "", **details):
    import json
    con.execute("INSERT INTO audit (ts, actor_id, action, target, details) VALUES (?,?,?,?,?)",
                (now(), actor_id, action, target, json.dumps(details, ensure_ascii=False)))


DEFAULT_SETTINGS = {
    "allow_register": "1",             # самостоятельная регистрация слушателей
    "exam_requires_assignment": "0",   # ТЗ EX01; по решению Амины по умолчанию выключено
    "session_hours": "8",              # срок сеанса без активности
    "tz_offset": "5",                  # часовой пояс отображения в протоколе, часы от UTC
    "tz_name": "Астана, UTC+5",
    "listener_feedback": "full",       # full — разбор по пунктам; summary — только итог
    "retention_audio_days": "365",     # сроки хранения, удаление — вручную администратором
    "retention_protocol_days": "1825",
    "retention_logs_days": "365",
    "brand": "MARINE BOLASHAK",
    "tts_voice": "",                   # имя голоса станции в браузере; пусто — выбрать автоматически
    # версия 15 (значения по умолчанию предложены ассистентом, меняются в «Настройках»)
    "login_max_fails": "5",            # ТЗ SEC01: неудачных входов подряд до блокировки
    "login_lock_minutes": "10",        # на сколько минут блокируется вход
    "min_free_mb": "2048",             # ТЗ TEC12: меньше свободного места — новый экзамен не начинается
    "retention_answers_days": "1825",  # ТЗ SEC07: ответы и тексты распознавания
    "contacts": "",                    # ТЗ UI02: контактные данные центра
}


def get_settings(con) -> dict:
    out = dict(DEFAULT_SETTINGS)
    for r in con.execute("SELECT key, value FROM settings"):
        out[r["key"]] = r["value"]
    return out


# ---- версия 15: администрирование ----
SCHEMA_V15 = """
CREATE TABLE IF NOT EXISTS file_integrity (       -- контрольные суммы файлов
    path TEXT PRIMARY KEY,                        -- путь относительно папки программы
    kind TEXT NOT NULL,                           -- audio / model / backup
    sha256 TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    registered_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS integrity_runs (       -- результаты проверок целостности
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor_id INTEGER,
    ok INTEGER NOT NULL,
    summary TEXT NOT NULL                         -- JSON
);
CREATE TABLE IF NOT EXISTS consent_texts (        -- версии уведомления об обработке персональных данных
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    basis TEXT NOT NULL,                          -- правовое основание
    requires_consent INTEGER NOT NULL DEFAULT 1,  -- нужно ли подтверждаемое согласие
    body TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consents (             -- кто, когда, какую версию и каким способом подтвердил
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    version INTEGER NOT NULL REFERENCES consent_texts(version),
    kind TEXT NOT NULL,                           -- consent (согласие) / notice (ознакомление)
    method TEXT NOT NULL,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_profiles (       -- версионируемый профиль практического экзамена
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_minutes INTEGER NOT NULL,                -- длительность практики
    pass_score INTEGER NOT NULL,                  -- проходной балл по каждому сценарию (из 100)
    reason TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS objections (           -- возражения слушателя
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    attempt_id INTEGER NOT NULL REFERENCES attempts(id),
    text TEXT NOT NULL,
    received_at TEXT NOT NULL,
    due_at TEXT NOT NULL,                         -- три рабочих дня со дня получения
    status TEXT NOT NULL DEFAULT 'new',           -- new / accepted / rejected
    result TEXT NOT NULL DEFAULT '',
    handled_by INTEGER,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS pd_requests (          -- запросы доступа, исправления и удаления
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL,                           -- access / correct / delete
    text TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,                         -- listener (сам слушатель) / admin (зарегистрировал администратор)
    received_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',           -- new / done / rejected
    result TEXT NOT NULL DEFAULT '',
    handled_by INTEGER,
    closed_at TEXT
);
"""


def migrate_v15(con):
    key = "v15:" + str(con.execute("PRAGMA database_list").fetchone()["file"])
    if key in _migrated:
        return
    con.executescript(SCHEMA_V15)
    for tbl, col, typ in (("assignments", "starts_at", "TEXT"), ("assignments", "ends_at", "TEXT"), ("study_groups", "place", "TEXT"),
                          ("study_groups", "schedule", "TEXT"), ("exam_profiles", "replay_ok", "INTEGER DEFAULT 1")):
        if col not in {r["name"] for r in con.execute(f"PRAGMA table_info({tbl})")}:
            try:
                con.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {typ}")   # v15.1: время экзамена, место и расписание группы, повтор в экзамене
            except Exception:
                pass
    if "duration_s" not in {r["name"] for r in con.execute("PRAGMA table_info(exams)")}:
        try:
            con.execute("ALTER TABLE exams ADD COLUMN duration_s INTEGER")      # длительность этого экзамена (профиль на момент начала)
            con.execute("ALTER TABLE exams ADD COLUMN profile_ver INTEGER")
            con.execute("ALTER TABLE exams ADD COLUMN pass_score INTEGER")
        except sqlite3.OperationalError:
            pass
    con.commit()
    _migrated.add(key)
