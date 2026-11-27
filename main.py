"""MB-VHF-DSC: учебный сервер.
Раздаёт интерфейс, регистрирует пользователей, ведёт попытки и журнал событий."""
import re
import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import db

BASE = Path(__file__).parent
SCENARIOS = {"S03"}  # сценарии, которые уже можно запускать
MODES = {"Обучение", "Свободная практика", "Теор. экзамен", "Практ. экзамен"}

app = FastAPI(title="MB-VHF-DSC")


def get_db():
    con = db.connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def current_user(authorization: str = Header(default=""), con=Depends(get_db)):
    token = authorization.removeprefix("Bearer ").strip()
    user = con.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,)
    ).fetchone()
    if not user:
        raise HTTPException(401, "Нужно войти")
    return user


class Register(BaseModel):
    username: str
    password: str
    full_name: str = ""


class Login(BaseModel):
    username: str
    password: str


class NewAttempt(BaseModel):
    scenario_id: str = "S03"
    mode: str = "Обучение"


class Event(BaseModel):
    text: str
    channel: Optional[int] = None
    client_ts: Optional[str] = None


def open_session(con, user_id: int) -> str:
    token = db.new_token()
    con.execute(
        "INSERT INTO sessions (token, user_id, created_at) VALUES (?,?,?)", (token, user_id, db.now())
    )
    return token


@app.get("/api/health")
def health():
    return {"status": "работаю"}


@app.post("/api/register")
def register(data: Register, con=Depends(get_db)):
    username = data.username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        raise HTTPException(422, "Логин: 3–32 символа, латиница, цифры и _ . -")
    if len(data.password) < 6:
        raise HTTPException(422, "Пароль должен быть не короче 6 символов")
    salt, pw_hash = db.hash_password(data.password)
    try:
        cur = con.execute(
            "INSERT INTO users (username, full_name, password_salt, password_hash, created_at)"
            " VALUES (?,?,?,?,?)",
            (username, data.full_name.strip()[:100], salt, pw_hash, db.now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Такой логин уже занят")
    return {"token": open_session(con, cur.lastrowid)}


@app.post("/api/login")
def login(data: Login, con=Depends(get_db)):
    user = con.execute("SELECT * FROM users WHERE username = ?", (data.username.strip(),)).fetchone()
    if not user or not db.check_password(data.password, user["password_salt"], user["password_hash"]):
        raise HTTPException(401, "Неверный логин или пароль")
    return {"token": open_session(con, user["id"])}


@app.get("/api/me")
def me(user=Depends(current_user), con=Depends(get_db)):
    rows = con.execute(
        "SELECT id, scenario_id, mode, status, started_at, finished_at FROM attempts"
        " WHERE user_id = ? ORDER BY id DESC LIMIT 20",
        (user["id"],),
    ).fetchall()
    attempts = [dict(r) for r in rows]
    active = next((a["id"] for a in attempts if a["status"] == "in_progress"), None)
    return {
        "user": {"id": user["id"], "username": user["username"],
                 "full_name": user["full_name"], "role": user["role"]},
        "active_attempt": active,
        "attempts": attempts,
    }


@app.post("/api/attempts")
def start_attempt(data: NewAttempt, user=Depends(current_user), con=Depends(get_db)):
    if data.scenario_id not in SCENARIOS:
        raise HTTPException(422, "Этот сценарий пока недоступен")
    if data.mode not in MODES:
        raise HTTPException(422, "Неизвестный режим")
    t = db.now()
    # незавершённая прошлая попытка закрывается как брошенная
    con.execute(
        "UPDATE attempts SET status='abandoned', finished_at=? WHERE user_id=? AND status='in_progress'",
        (t, user["id"]),
    )
    cur = con.execute(
        "INSERT INTO attempts (user_id, scenario_id, mode, started_at) VALUES (?,?,?,?)",
        (user["id"], data.scenario_id, data.mode, t),
    )
    return {"id": cur.lastrowid, "started_at": t}


def own_attempt(con, attempt_id: int, user_id: int):
    row = con.execute(
        "SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Попытка не найдена")
    return row


@app.post("/api/attempts/{attempt_id}/events")
def add_event(attempt_id: int, ev: Event, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    if att["status"] != "in_progress":
        raise HTTPException(409, "Попытка уже завершена")
    con.execute(
        "INSERT INTO attempt_events (attempt_id, ts, client_ts, channel, text) VALUES (?,?,?,?,?)",
        (attempt_id, db.now(), ev.client_ts, ev.channel, ev.text[:500]),
    )
    return {"ok": True}


@app.post("/api/attempts/{attempt_id}/finish")
def finish_attempt(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    if att["status"] == "in_progress":
        con.execute(
            "UPDATE attempts SET status='finished', finished_at=? WHERE id=?", (db.now(), attempt_id)
        )
    return {"ok": True}


@app.get("/api/attempts/{attempt_id}")
def attempt_detail(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    events = con.execute(
        "SELECT id, ts, channel, text FROM attempt_events WHERE attempt_id = ? ORDER BY id", (attempt_id,)
    ).fetchall()
    return {"attempt": dict(att), "events": [dict(e) for e in events]}


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")
