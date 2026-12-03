"""MB-VHF-DSC: учебный сервер.
Раздаёт интерфейс, регистрирует пользователей, ведёт попытки и журнал событий."""
import tempfile
from fastapi import File, UploadFile
from stt_whisper import transcribe_audio_file
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import db
import scoring

BASE = Path(__file__).parent
SCEN_DIR = BASE / "scenarios"  # карточки сценариев (файлы S03.json и т. д.)
MAX_FAILS = 5          # неудачных входов подряд
LOCK_SECONDS = 600     # на сколько минут блокируется вход (10 минут)
MODES = {"Обучение", "Свободная практика", "Теор. экзамен", "Практ. экзамен"}

app = FastAPI(title="MB-VHF-DSC")



@app.post("/api/ptt/transcribe")
async def ptt_transcribe(audio: UploadFile = File(...)):
    if not audio.filename:
        raise HTTPException(400, "Не передан аудиофайл")

    suffix = Path(audio.filename).suffix or ".webm"
    tmp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            content = await audio.read()
            if not content:
                raise HTTPException(400, "Пустой аудиопоток")
            tmp.write(content)
            tmp_path = Path(tmp.name)

        text = transcribe_audio_file(tmp_path)
        return {"text": text}
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@app.middleware("http")
async def no_cache(request, call_next):
    """Браузер всегда берёт свежие файлы интерфейса (удобно при разработке)."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"
    return response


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
    code: Optional[str] = None
    data: Optional[dict] = None


def name_key(name: str) -> str:
    """ФИО без лишних пробелов и без учёта регистра — для проверки на повтор."""
    return " ".join(name.split()).casefold()


def load_scenario(sid: str):
    if not re.fullmatch(r"S\d{2}", sid):
        return None
    path = SCEN_DIR / f"{sid}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def public_view(sc: dict) -> dict:
    """Что видит курсант: условие и исходные данные, но не рубрику с ответами."""
    return {k: sc.get(k) for k in ("scenario_id", "title", "condition", "parameters", "initial_state")}


def attempt_events(con, attempt_id: int):
    out = []
    for r in con.execute("SELECT code, data FROM attempt_events WHERE attempt_id = ? ORDER BY id", (attempt_id,)):
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        out.append({"code": r["code"], "data": data})
    return out


def stored_result(con, attempt_id: int):
    row = con.execute("SELECT details FROM attempt_results WHERE attempt_id = ?", (attempt_id,)).fetchone()
    return json.loads(row["details"]) if row else None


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
    full_name = " ".join(data.full_name.split())[:100]
    if len(full_name) < 3:
        raise HTTPException(422, "Укажите ФИО (не короче 3 символов)")
    key = name_key(full_name)
    if con.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone():
        raise HTTPException(409, "Такой логин уже занят")
    for row in con.execute("SELECT full_name FROM users WHERE full_name <> ''"):
        if name_key(row["full_name"]) == key:
            raise HTTPException(409, "Пользователь с таким ФИО уже зарегистрирован")
    salt, pw_hash = db.hash_password(data.password)
    try:
        cur = con.execute(
            "INSERT INTO users (username, full_name, password_salt, password_hash, created_at)"
            " VALUES (?,?,?,?,?)",
            (username, full_name, salt, pw_hash, db.now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Такой логин уже занят")
    return {"token": open_session(con, cur.lastrowid)}


@app.post("/api/login")
def login(data: Login, con=Depends(get_db)):
    key = data.username.strip().casefold()
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=LOCK_SECONDS)).isoformat(timespec="seconds")
    con.execute("DELETE FROM login_failures WHERE ts <= ?", (cutoff,))
    fails = con.execute(
        "SELECT COUNT(*) FROM login_failures WHERE username = ? AND ts > ?", (key, cutoff)
    ).fetchone()[0]
    if fails >= MAX_FAILS:
        con.commit()
        raise HTTPException(429, "Слишком много неудачных попыток входа. Подождите 10 минут.")
    user = con.execute(
        "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (data.username.strip(),)
    ).fetchone()
    if not user or not db.check_password(data.password, user["password_salt"], user["password_hash"]):
        con.execute("INSERT INTO login_failures (username, ts) VALUES (?, ?)", (key, db.now()))
        con.commit()  # без commit запись пропала бы вместе с ошибкой 401
        raise HTTPException(401, "Неверный логин или пароль")
    con.execute("DELETE FROM login_failures WHERE username = ?", (key,))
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


@app.get("/api/scenarios")
def scenarios():
    out = []
    for path in sorted(SCEN_DIR.glob("S*.json")):
        try:
            sc = json.loads(path.read_text(encoding="utf-8"))
            out.append({"id": sc["scenario_id"], "title": sc["title"]})
        except (ValueError, KeyError):
            continue
    return out


@app.post("/api/attempts")
def start_attempt(data: NewAttempt, user=Depends(current_user), con=Depends(get_db)):
    sc = load_scenario(data.scenario_id)
    if not sc:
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
    resp = {"id": cur.lastrowid, "started_at": t, "scenario": public_view(sc)}
    if data.mode == "Обучение":  # подсказки только в обучении
        resp["hint"] = scoring.next_hint(sc, [])
    return resp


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
    code = ev.code[:40] if ev.code else None
    data = json.dumps(ev.data or {}, ensure_ascii=False)
    if len(data) > 2000:
        data = "{}"
    con.execute(
        "INSERT INTO attempt_events (attempt_id, ts, client_ts, channel, text, code, data)"
        " VALUES (?,?,?,?,?,?,?)",
        (attempt_id, db.now(), ev.client_ts, ev.channel, ev.text[:500], code, data),
    )
    resp = {"ok": True}
    if att["mode"] == "Обучение":
        sc = load_scenario(att["scenario_id"])
        if sc:
            resp["hint"] = scoring.next_hint(sc, attempt_events(con, attempt_id))
    return resp


@app.post("/api/attempts/{attempt_id}/finish")
def finish_attempt(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    if att["status"] != "in_progress":
        return {"ok": True, "result": stored_result(con, attempt_id)}
    con.execute("UPDATE attempts SET status='finished', finished_at=? WHERE id=?", (db.now(), attempt_id))
    result = None
    sc = load_scenario(att["scenario_id"])
    if sc:
        result = scoring.evaluate(sc, attempt_events(con, attempt_id))
        con.execute(
            "INSERT OR REPLACE INTO attempt_results (attempt_id, earned, max_auto, details, created_at)"
            " VALUES (?,?,?,?,?)",
            (attempt_id, result["earned"], result["max_auto"], json.dumps(result, ensure_ascii=False), db.now()),
        )
    return {"ok": True, "result": result}


@app.get("/api/attempts/{attempt_id}")
def attempt_detail(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    events = con.execute(
        "SELECT id, ts, channel, text FROM attempt_events WHERE attempt_id = ? ORDER BY id", (attempt_id,)
    ).fetchall()
    resp = {"attempt": dict(att), "events": [dict(e) for e in events],
            "result": stored_result(con, attempt_id)}
    if att["status"] == "in_progress":
        sc = load_scenario(att["scenario_id"])
        resp["scenario"] = public_view(sc) if sc else None
    return resp


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")
