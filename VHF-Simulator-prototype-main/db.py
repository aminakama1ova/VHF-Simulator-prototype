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
    role TEXT NOT NULL DEFAULT 'listener',   -- listener / instructor / examiner / admin (пока не проверяется)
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


def connect(path=DB_PATH) -> sqlite3.Connection:
    # check_same_thread=False: FastAPI выполняет запрос в разных потоках
    con = sqlite3.connect(path, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    # база от прошлых версий: добавляем новые столбцы, если их ещё нет
    for column in ("code", "data"):
        cols = [r["name"] for r in con.execute("PRAGMA table_info(attempt_events)")]
        if column not in cols:
            try:
                con.execute(f"ALTER TABLE attempt_events ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError:
                pass
    return con


def hash_password(password: str, salt: str | None = None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return salt, digest.hex()


def check_password(password: str, salt: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt)[1], expected_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)
