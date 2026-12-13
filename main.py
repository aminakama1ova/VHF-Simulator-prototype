"""MB-VHF-DSC: учебный сервер.
Раздаёт интерфейс, регистрирует пользователей, ведёт попытки и журнал событий."""
import json
import random
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import db
import scoring
import sample
import voice_rules

BASE = Path(__file__).parent
SCEN_DIR = BASE / "scenarios"  # карточки сценариев (файлы S03.json и т. д.)
MAX_FAILS = 5          # неудачных входов подряд
LOCK_SECONDS = 600     # на сколько минут блокируется вход (10 минут)
MODES = {"Обучение", "Свободная практика", "Теор. экзамен", "Практ. экзамен"}

app = FastAPI(title="MB-VHF-DSC")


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
        "SELECT u.*, s.last_seen AS s_seen, s.created_at AS s_created FROM sessions s"
        " JOIN users u ON u.id = s.user_id WHERE s.token = ?", (token,)
    ).fetchone()
    if not user:
        raise HTTPException(401, "Нужно войти")
    # версия 14: отключённая учётная запись и истёкший сеанс не работают
    if not user["active"]:
        con.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        con.commit()
        raise HTTPException(401, "Учётная запись отключена администратором")
    seen = user["s_seen"] or user["s_created"]
    hours = float(db.get_settings(con).get("session_hours") or 8)
    age = datetime.now(timezone.utc).timestamp() - _ts(seen)
    if age > hours * 3600:
        con.execute("DELETE FROM sessions WHERE token = ?", (token,))
        con.commit()
        raise HTTPException(401, "Сеанс завершён из-за долгого бездействия. Войдите снова.")
    if age > 60:
        con.execute("UPDATE sessions SET last_seen = ? WHERE token = ?", (db.now(), token))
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
    variant: Optional[str] = None  # выбор набора и ветви (только Обучение и Свободная практика)
    assignment_id: Optional[int] = None  # версия 14: попытка по назначению инструктора


class Event(BaseModel):
    text: str
    channel: Optional[int] = None
    client_ts: Optional[str] = None
    code: Optional[str] = None
    data: Optional[dict] = None


def name_key(name: str) -> str:
    """ФИО без лишних пробелов и без учёта регистра — для проверки на повтор."""
    return " ".join(name.split()).casefold()


def require_listener(user):
    """v15.1: тренажёр и экзамен — для слушателей. Учётная запись без роли слушателя не создаёт своих попыток
    (результаты слушателей не смешиваются с действиями сотрудников; сеансы слушателей сотрудник открывает в Кабинете)."""
    if "listener" not in db.roles_of(user):
        raise HTTPException(403, "У этой учётной записи нет роли слушателя: тренажёр и экзамен — для слушателей. "
                                 "Сеансы слушателей открываются в Кабинете. Если нужно пройти упражнение самому, администратор "
                                 "добавит роль слушателя.")


def training_hint(sc, events):
    """Подсказка «Обучения» + образец фразы (v15.1, «от себя»; ТЗ SIM06: в обучении можно показывать правильный следующий шаг).
    Вызывается только для режима «Обучение»; в экзамене и «Свободной практике» подсказок и образцов нет."""
    h = scoring.next_hint(sc, events)
    try:
        s = sample.sample_for(sc, events, h)
    except Exception:
        s = None
    return (h + "\n\nОбразец фразы: «" + s + "»") if s else h


def load_scenario(sid: str):
    if not re.fullmatch(r"S\d{2}", sid):
        return None
    path = SCEN_DIR / f"{sid}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def record_content(con, sid: str) -> Optional[str]:
    """Версия 14: попытка ссылается на неизменяемую копию карточки сценария.
    Возвращает метку вида S03@0.2-draft#ab12cd34ef56 и сохраняет копию карточки в базе."""
    path = SCEN_DIR / f"{sid}.json"
    if not path.exists():
        return None
    import hashlib
    raw = path.read_bytes()
    try:
        ver = json.loads(raw.decode("utf-8")).get("version", "")
    except ValueError:
        ver = ""
    tag = f"{sid}@{ver}#{hashlib.sha256(raw).hexdigest()[:12]}"
    cur = con.execute("INSERT OR IGNORE INTO content_versions (ver, scenario_id, body, created_at) VALUES (?,?,?,?)",
                      (tag, sid, raw.decode("utf-8"), db.now()))
    if cur.rowcount:  # версия 15: появление новой версии карточки фиксируется в журнале изменений
        db.audit(con, None, "content_version", f"scenario:{sid}", ver=tag, version=ver)
    return tag


def public_view(sc: dict) -> dict:
    """Что видит кадет: условие и исходные данные, но не рубрику с ответами."""
    return {k: sc.get(k) for k in ("scenario_id", "title", "condition", "parameters", "initial_state")}


def attempt_scenario(att):
    """Карточка сценария попытки с учётом её варианта (набор данных и ветвь, если они есть)."""
    sc = load_scenario(att["scenario_id"])
    return scoring.apply_variant(sc, att["variant"]) if sc else None


def attempt_events(con, attempt_id: int):
    out = []
    for r in con.execute("SELECT code, data, ts FROM attempt_events WHERE attempt_id = ? AND NOT voided ORDER BY id",
                         (attempt_id,)):  # версия 14: события, отменённые возвратом к контрольной точке, не оцениваются
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        if isinstance(data, dict):
            data["_ts"] = r["ts"]  # время сервера: нужно S01 (занятость канала), браузеру не доверяем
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
    if db.get_settings(con).get("allow_register") != "1":
        raise HTTPException(403, "Самостоятельная регистрация выключена: учётную запись выдаёт администратор")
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
            "INSERT INTO users (username, full_name, password_salt, password_hash, created_at, roles)"
            " VALUES (?,?,?,?,?,'listener')",
            (username, full_name, salt, pw_hash, db.now()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Такой логин уже занят")
    return {"token": open_session(con, cur.lastrowid)}


@app.post("/api/login")
def login(data: Login, con=Depends(get_db)):
    key = data.username.strip().casefold()
    st = db.get_settings(con)  # версия 15: число попыток и время блокировки задаёт администратор
    max_fails = int(st.get("login_max_fails") or MAX_FAILS)
    lock_seconds = int(st.get("login_lock_minutes") or LOCK_SECONDS // 60) * 60
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=lock_seconds)).isoformat(timespec="seconds")
    con.execute("DELETE FROM login_failures WHERE ts <= ?", (cutoff,))
    fails = con.execute(
        "SELECT COUNT(*) FROM login_failures WHERE username = ? AND ts > ?", (key, cutoff)
    ).fetchone()[0]
    if fails >= max_fails:
        con.commit()
        raise HTTPException(429, f"Слишком много неудачных попыток входа. Подождите {lock_seconds // 60} мин."
                                 " или обратитесь к администратору.")
    user = con.execute(
        "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (data.username.strip(),)
    ).fetchone()
    if not user or not db.check_password(data.password, user["password_salt"], user["password_hash"]):
        con.execute("INSERT INTO login_failures (username, ts) VALUES (?, ?)", (key, db.now()))
        con.commit()  # без commit запись пропала бы вместе с ошибкой 401
        raise HTTPException(401, "Неверный логин или пароль")
    if not user["active"]:  # версия 14: учётная запись отключена администратором
        raise HTTPException(403, "Учётная запись отключена. Обратитесь к администратору.")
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
    exam = active_exam(con, user["id"])
    if exam and exam["status"] != "in_progress":  # время вышло: экзамен закрыт, активной попытки нет
        active = None
    resp = {
        "active_exam": exam_state(con, exam) if exam and exam["status"] == "in_progress" else None,
        "user": {"id": user["id"], "username": user["username"],
                 "full_name": user["full_name"], "role": user["role"]},
        "active_attempt": active,
        "attempts": attempts,
    }
    staff.me_extra(con, user, resp)  # версия 14: роли, группа, назначения
    return resp


@app.get("/api/scenarios")
def scenarios():
    out = []
    for path in sorted(SCEN_DIR.glob("S*.json")):
        try:
            sc = json.loads(path.read_text(encoding="utf-8"))
            out.append({"id": sc["scenario_id"], "title": sc["title"], "variants": scoring.variant_list(sc)})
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
    if data.mode == EXAM_MODE:  # экзамен из трёх заданий запускается отдельно: POST /api/exams
        raise HTTPException(422, "Практический экзамен запускается кнопкой «Начать экзамен»")
    require_listener(user)
    admin.require_notice(con, user)  # версия 15: до записи голоса — уведомление и согласие
    t = db.now()
    # незавершённая прошлая попытка закрывается как брошенная
    con.execute(
        "UPDATE attempts SET status='abandoned', finished_at=? WHERE user_id=? AND status='in_progress'",
        (t, user["id"]),
    )
    # в обучении вариант выбирает кадет, в экзамене — случайный; у S03, S07 вариантов нет (None)
    wanted = data.variant if data.mode in ("Обучение", "Свободная практика") else None
    variant = scoring.choose_variant(sc, wanted)
    try:
        sc = scoring.apply_variant(sc, variant)
    except (KeyError, ValueError) as err:  # карточка и scoring.py разных версий: понятное сообщение вместо ошибки 500
        raise HTTPException(422, f"Сценарий {data.scenario_id} не запускается: замените вместе с ним scoring.py и main.py ({err})")
    cur = con.execute(
        "INSERT INTO attempts (user_id, scenario_id, mode, started_at, variant, content_ver, assignment_id)"
        " VALUES (?,?,?,?,?,?,?)",
        (user["id"], data.scenario_id, data.mode, t, variant, record_content(con, data.scenario_id),
         staff.check_assignment(con, user, data.assignment_id)),
    )
    resp = {"id": cur.lastrowid, "started_at": t, "scenario": public_view(sc)}
    if data.mode == "Обучение":  # подсказки только в обучении
        resp["hint"] = training_hint(sc, [])
    return resp


def own_attempt(con, attempt_id: int, user_id: int):
    row = con.execute(
        "SELECT * FROM attempts WHERE id = ? AND user_id = ?", (attempt_id, user_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Попытка не найдена")
    return row


def push_incoming(con, att, sc, by_timer=False):
    """Реплика собеседника, если она положена по карточке, записывается в журнал попытки.
    by_timer=True (версия 15.2, S13): вызов из опроса /api/live для реплик «по времени тишины» (SEELONCE FEENEE,
    назначение канала 6) — такая реплика отдаётся браузеру через /api/live сразу (due = сейчас) вместе с подсказкой."""
    attempt_id = att["id"]
    inc = scoring.next_incoming(sc, attempt_events(con, attempt_id))
    inc = staff.shape_incoming(con, att, inc)  # версия 14: «нет ответа» и задержка ответа
    if not inc:
        return None
    if by_timer and not inc.get("due"):
        inc["due"] = db.now()
    con.execute(
        "INSERT INTO attempt_events (attempt_id, ts, client_ts, channel, text, code, data)"
        " VALUES (?,?,?,?,?,?,?)",
        (attempt_id, db.now(), None, inc["ch"], f"Приём CH{inc['ch']}: {inc['text']}"[:500],
         "shore_query", json.dumps({"ch": inc["ch"], **{k: inc[k] for k in ("key", "wch") if k in inc},  # S02, S13, S14: ключ реплики
                                   **({"due": inc["due"], "msg": inc} if inc.get("due") else {})},
                                   ensure_ascii=False)),
    )
    if by_timer and att["mode"] == "Обучение":  # подсказка к реплике, пришедшей без действия слушателя
        inc["hint"] = training_hint(sc, attempt_events(con, attempt_id))
        con.execute("UPDATE attempt_events SET data = ? WHERE id = (SELECT MAX(id) FROM attempt_events WHERE attempt_id = ?)",
                    (json.dumps({"ch": inc["ch"], "key": inc.get("key"), "due": inc["due"], "msg": inc}, ensure_ascii=False),
                     attempt_id))
    return inc


@app.post("/api/attempts/{attempt_id}/events")
def add_event(attempt_id: int, ev: Event, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    if att["status"] != "in_progress":
        raise HTTPException(409, "Попытка уже завершена")
    if att["exam_id"] and exam_expired(con, att["exam_id"]):
        raise HTTPException(409, "Время экзамена истекло")
    staff.check_client_event(att, ev.code)  # версия 14: пауза инструктора, служебные коды недоступны браузеру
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
    sc = attempt_scenario(att)
    if sc:
        # ответ собеседника (береговой станции) решает сервер, во всех режимах
        inc = push_incoming(con, att, sc)
        if inc and not inc.get("due"):  # отложенный ответ браузер получит позже через /api/live
            resp["incoming"] = inc
    if att["mode"] == "Обучение" and sc:
        resp["hint"] = training_hint(sc, attempt_events(con, attempt_id))
    return resp


@app.post("/api/attempts/{attempt_id}/finish")
def finish_attempt(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    if att["status"] != "in_progress":
        if att["exam_id"]:  # задание закрыто по времени экзамена: отдать итог экзамена
            exam_expired(con, att["exam_id"])
            ex = con.execute("SELECT * FROM exams WHERE id=?", (att["exam_id"],)).fetchone()
            if ex["status"] != "in_progress":
                return {"ok": True, "result": stored_result(con, attempt_id), "exam_result": exam_summary(con, ex)}
        return {"ok": True, "result": stored_result(con, attempt_id)}
    con.execute("UPDATE attempts SET status='finished', finished_at=? WHERE id=?", (db.now(), attempt_id))
    result = None
    sc = attempt_scenario(att)
    if sc:
        result = scoring.evaluate(sc, attempt_events(con, attempt_id))
        add_voice(con, attempt_id, sc, result)  # речь: распознанный текст и оценка 55 баллов
        con.execute(
            "INSERT OR REPLACE INTO attempt_results (attempt_id, earned, max_auto, details, created_at)"
            " VALUES (?,?,?,?,?)",
            (attempt_id, result["earned"], result["max_auto"], json.dumps(result, ensure_ascii=False), db.now()),
        )
    if att["exam_id"]:  # задание экзамена: выдать следующее или подвести итог
        return exam_after_task(con, user["id"], att, result)
    return {"ok": True, "result": result}


@app.get("/api/attempts/{attempt_id}")
def attempt_detail(attempt_id: int, user=Depends(current_user), con=Depends(get_db)):
    att = own_attempt(con, attempt_id, user["id"])
    events = con.execute(
        "SELECT id, ts, channel, text || CASE WHEN voided THEN ' [отменено возвратом к контрольной точке]' ELSE '' END"
        " AS text FROM attempt_events WHERE attempt_id = ? ORDER BY id", (attempt_id,)
    ).fetchall()
    resp = {"attempt": {k: att[k] for k in att.keys() if k not in ("ctl",)}, "events": [dict(e) for e in events],
            "result": staff.listener_result(con, att, stored_result(con, attempt_id))}
    if att["status"] == "in_progress":
        sc = attempt_scenario(att)
        resp["scenario"] = public_view(sc) if sc else None
        if sc and att["mode"] == "Обучение":  # версия 14: подсказка после перезагрузки и после «повтора» инструктора
            resp["hint"] = training_hint(sc, attempt_events(con, attempt_id))
        # версия 14: последнее подтверждённое сервером состояние станции — для продолжения после сбоя
        resp["state"] = scoring._final_state(attempt_events(con, attempt_id), sc) if sc else None
    return resp


# ---- Речь: запись при PTT → Whisper (stt_whisper.py) → текст в журнал попытки ----
# Модуль распознавания и модель (папка engine рядом с stt_whisper.py) не обязательны:
# без них симулятор работает как раньше, а в журнал пишется, что речь не распознана.
AUDIO_DIR = BASE / "audio"               # исходные записи: audio/attempt_<id>/...
MAX_AUDIO_BYTES = 8 * 1024 * 1024        # PTT ограничен 60 с, запись opus занимает меньше 1 МБ
_stt = {"mod": None, "err": None}
_stt_lock = threading.Lock()


def stt_module():
    """Загружает stt_whisper один раз (модель грузится при импорте). Ошибку запоминает до перезапуска."""
    with _stt_lock:
        if _stt["mod"] is None and _stt["err"] is None:
            try:
                import stt_whisper
                _stt["mod"] = stt_whisper
            except Exception as err:  # нет faster-whisper или папки engine с моделью
                _stt["err"] = f"{type(err).__name__}: {err}"
                print("Распознавание речи недоступно:", _stt["err"])
    return _stt["mod"]


# модель загружается в фоне сразу после старта сервера, чтобы первое нажатие PTT не ждало
threading.Thread(target=stt_module, daemon=True).start()


STT_STATS = {"queue": 0, "done": 0, "errors": 0, "last_ms": None}  # версия 15: мониторинг очереди ASR


def _transcribe(mod, path: Path, lang: str) -> dict:
    STT_STATS["queue"] += 1
    t0 = datetime.now(timezone.utc)
    try:
        if hasattr(mod, "transcribe_detailed"):
            r = mod.transcribe_detailed(path, language=lang)
        else:
            r = {"text": mod.transcribe_audio_file(path, language=lang), "confidence": None}
        STT_STATS["done"] += 1
        return r
    except Exception:
        STT_STATS["errors"] += 1
        raise
    finally:
        STT_STATS["queue"] -= 1
        STT_STATS["last_ms"] = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)


def speech_list(con, attempt_id: int):
    out = []
    for r in con.execute("SELECT data FROM attempt_events WHERE attempt_id = ? AND code = 'speech' ORDER BY id",
                         (attempt_id,)):
        d = json.loads(r["data"] or "{}")
        out.append({k: d.get(k) for k in ("ch", "text", "confidence", "review", "error")})
    return out


def _speech_prepare(con, attempt_id: int, user_id: int):
    """Работа с базой вынесена в обычные функции: их запускают в пуле потоков, не в цикле событий
    (иначе sqlite «database is locked» блокирует весь сервер)."""
    att = own_attempt(con, attempt_id, user_id)
    if att["status"] != "in_progress":
        raise HTTPException(409, "Попытка уже завершена")
    if att["paused"]:
        raise HTTPException(423, "Пауза: упражнение приостановлено инструктором")
    admin.require_notice(con, att["user_id"])  # версия 15: без уведомления голос не записывается
    # канал берём из последнего PTT этой попытки на сервере
    row = con.execute("SELECT channel FROM attempt_events WHERE attempt_id = ? AND code = 'ptt_on' "
                      "ORDER BY id DESC LIMIT 1", (attempt_id,)).fetchone()
    n = con.execute("SELECT COUNT(*) FROM attempt_events WHERE attempt_id = ? AND code = 'ptt_on'",
                    (attempt_id,)).fetchone()[0]
    return (row["channel"] if row else None), (attempt_scenario(att) or {}), n


def _speech_save(con, attempt_id: int, ch, line: str, rec: dict):
    con.execute(
        "INSERT INTO attempt_events (attempt_id, ts, client_ts, channel, text, code, data) VALUES (?,?,?,?,?,?,?)",
        (attempt_id, db.now(), None, ch, line[:500], "speech", json.dumps(rec, ensure_ascii=False)),
    )
    if rec.get("sha256"):  # версия 15: реестр контрольных сумм
        con.execute("INSERT OR REPLACE INTO file_integrity (path, kind, sha256, bytes, registered_at) VALUES (?,?,?,?,?)",
                    (rec["file"], "audio", rec["sha256"], rec.get("bytes") or 0, db.now()))
    con.commit()  # сразу освобождаем запись в базу


PASS_SCORE = 80  # ТЗ 4.9.3: сценарий зачтён от 80 баллов из 100 без критических ошибок


def add_voice(con, attempt_id: int, sc: dict, result: dict):
    """Добавляет к кнопочной оценке оценку речи (voice_rules) и итог из 100 баллов."""
    result["speech"] = speech_list(con, attempt_id)
    try:
        v = voice_rules.evaluate_voice(sc, attempt_events(con, attempt_id))
    except Exception as err:  # ошибка правил речи не должна терять кнопочную оценку
        vmax = result.get("voice_max", 55)
        v = {"version": voice_rules.VERSION, "items": [], "earned": 0, "max": vmax, "review_points": vmax,
             "critical": [], "note": f"Оценка речи не выполнена ({type(err).__name__}): нужна проверка."}
    mode_row = con.execute("SELECT mode FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
    if mode_row and mode_row["mode"] != "Практ. экзамен" and v.get("review_points"):
        # v15.1 (решение Амины): в тренировке и свободной практике проверять некому, итог выдаёт система
        # по распознанному тексту; неуверенное распознавание остаётся пометкой, а не ожиданием проверки.
        for it in v.get("items", []):
            if it.get("status") == "review":
                it["status"] = "fail"
                it["note"] = (it.get("note") or "") + " Распознано неуверенно; в тренировке засчитано по тексту, проверки человеком нет."
        v["review_points"] = 0
        v["note"] = (v.get("note") or "") + " Неуверенно распознанное засчитано по тексту (тренировка)."
    result["voice"] = v
    result["voice_earned"] = v["earned"]
    result["review_points"] = v["review_points"]
    result["critical"] = list(result.get("critical") or []) + v["critical"]
    result["total"] = result["earned"] + v["earned"]
    if result["critical"]:
        key, title, reason = "fail", "НЕ ЗАЧТЕНО", "критическая ошибка: " + "; ".join(c["title"] for c in result["critical"])
    elif result["total"] + v["review_points"] < PASS_SCORE:
        key, title, reason = "low", "НЕ ЗАЧТЕНО", f"набрано {result['total']} из 100, нужно не меньше {PASS_SCORE}"
    elif v["review_points"]:
        key, title, reason = "review", "ТРЕБУЕТ ПРОВЕРКИ", (f"{v['review_points']} баллов речи распознаны неуверенно, "
                                                            "решение за экзаменатором")
    else:
        key, title, reason = "pass", "ЗАЧТЕНО", f"{result['total']} из 100, критических ошибок нет"
    result["verdict_key"], result["verdict_title"], result["verdict_reason"] = key, title, reason
    result["verdict"] = title.lower() + ": " + reason
    return result


@app.post("/api/attempts/{attempt_id}/speech")
async def add_speech(attempt_id: int, request: Request, ms: Optional[int] = None,
                     user=Depends(current_user), con=Depends(get_db)):
    """Принимает запись одной передачи PTT (тело запроса = аудио webm/ogg), сохраняет и распознаёт.
    Текст речи — только данные: он ничего не выполняет и не меняет правила."""
    ch, sc, ptt_n = await run_in_threadpool(_speech_prepare, con, attempt_id, user["id"])
    body = await request.body()
    if not body:
        raise HTTPException(422, "Пустая запись")
    if len(body) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Слишком длинная запись")
    ctype = request.headers.get("content-type", "")
    ext = ".ogg" if "ogg" in ctype else (".mp4" if "mp4" in ctype else ".webm")
    folder = AUDIO_DIR / f"attempt_{attempt_id}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f") + ext)
    path.write_bytes(body)
    import hashlib  # версия 15: контрольная сумма записи, чтобы обнаружить повреждение файла
    audio_sha = hashlib.sha256(body).hexdigest()
    lang = sc.get("voice_lang", "en")    # английский по умолчанию; русский — "voice_lang": "ru" в карточке
    min_conf = (sc.get("voice") or {}).get("min_confidence") or voice_rules.MIN_CONF
    rec = {"ch": ch, "file": path.relative_to(BASE).as_posix(), "ms": ms, "lang": lang, "ptt_n": ptt_n,
           "sha256": audio_sha, "bytes": len(body)}
    mod = await run_in_threadpool(stt_module)
    if mod is None:
        rec.update(text="", confidence=None, review=True, error="Whisper не подключён: " + str(_stt["err"]))
    else:
        try:
            r = await run_in_threadpool(_transcribe, mod, path, lang)
            rec.update(text=str(r.get("text", ""))[:1000], confidence=r.get("confidence"))
            conf = rec["confidence"]
            rec["review"] = (not rec["text"]) or (conf is not None and conf < min_conf)  # VOI09: на проверку, не ноль
        except Exception as err:
            rec.update(text="", confidence=None, review=True, error=f"Ошибка распознавания: {type(err).__name__}: {err}")
    if rec.get("error"):
        line = f"Речь CH{ch}: не распознана ({rec['error']})"
    else:
        line = f"Речь CH{ch}: «{rec['text'] or '…'}»" + (" [требуется проверка]" if rec["review"] else "")
    await run_in_threadpool(_speech_save, con, attempt_id, ch, line, rec)
    return rec


# ---- Практический экзамен: S03 + одно задание группы B + одно группы C, до 40 минут
EXAM_MODE = "Практ. экзамен"
EXAM_SECONDS = 40 * 60      # ТЗ SC04: базовая длительность практики до 40 минут
EXAM_GROUPS = ("A", "B", "C")  # порядок заданий: S03 (группа A), затем B, затем C


def _ts(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


def exam_tasks():
    """S03 обязательно, из групп B и C — по одному случайному доступному сценарию."""
    by_group = {}
    for path in sorted(SCEN_DIR.glob("S*.json")):
        try:
            sc = json.loads(path.read_text(encoding="utf-8"))
            by_group.setdefault(sc.get("group"), []).append(sc["scenario_id"])
        except (ValueError, KeyError):
            continue
    if "S03" not in by_group.get("A", []):
        raise HTTPException(422, "Для экзамена нужен сценарий S03")
    tasks = ["S03"]
    for g in ("B", "C"):
        if not by_group.get(g):
            raise HTTPException(422, f"Для экзамена нет ни одного сценария группы {g}")
        tasks.append(random.choice(by_group[g]))
    return tasks


def active_exam(con, user_id: int):
    """Незавершённый экзамен кадета; если время вышло, он закрывается здесь же."""
    ex = con.execute("SELECT * FROM exams WHERE user_id=? AND status='in_progress' ORDER BY id DESC LIMIT 1",
                     (user_id,)).fetchone()
    if ex and exam_left(ex) <= 0:
        close_exam(con, ex, "timeout")
        ex = con.execute("SELECT * FROM exams WHERE id=?", (ex["id"],)).fetchone()
    return ex


def exam_left(ex) -> int:
    total = (ex["duration_s"] if "duration_s" in ex.keys() and ex["duration_s"] else EXAM_SECONDS)  # версия 15: длительность из профиля на момент начала
    return int(total - (datetime.now(timezone.utc).timestamp() - _ts(ex["started_at"])))


def exam_expired(con, exam_id: int) -> bool:
    ex = con.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
    if not ex or ex["status"] != "in_progress":
        return True
    if exam_left(ex) <= 0:
        close_exam(con, ex, "timeout")
        return True
    return False


def score_attempt(con, att):
    """Закрыть попытку и посчитать результат (как в finish_attempt)."""
    con.execute("UPDATE attempts SET status='finished', finished_at=? WHERE id=?", (db.now(), att["id"]))
    sc = attempt_scenario(att)
    if not sc:
        return None
    result = scoring.evaluate(sc, attempt_events(con, att["id"]))
    add_voice(con, att["id"], sc, result)  # речь: распознанный текст и оценка 55 баллов
    con.execute(
        "INSERT OR REPLACE INTO attempt_results (attempt_id, earned, max_auto, details, created_at)"
        " VALUES (?,?,?,?,?)",
        (att["id"], result["earned"], result["max_auto"], json.dumps(result, ensure_ascii=False), db.now()),
    )
    return result


def close_exam(con, ex, status: str):
    """Закрыть экзамен. Незавершённое задание оценивается как есть (время сервера)."""
    for att in con.execute("SELECT * FROM attempts WHERE exam_id=? AND status='in_progress'", (ex["id"],)).fetchall():
        score_attempt(con, att)
    con.execute("UPDATE exams SET status=?, finished_at=? WHERE id=?", (status, db.now(), ex["id"]))
    con.commit()


def exam_attempt(con, user_id: int, ex_id: int, pos: int, sid: str):
    """Попытка-задание экзамена: вариант всегда случайный, подсказок нет."""
    sc = load_scenario(sid)
    if not sc:
        raise HTTPException(422, f"Сценарий {sid} недоступен")
    variant = scoring.choose_variant(sc, None)
    sc = scoring.apply_variant(sc, variant)
    t = db.now()
    cur = con.execute(
        "INSERT INTO attempts (user_id, scenario_id, mode, started_at, variant, exam_id, exam_pos, content_ver)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (user_id, sid, EXAM_MODE, t, variant, ex_id, pos, record_content(con, sid)),
    )
    return {"id": cur.lastrowid, "started_at": t, "scenario": public_view(sc)}


def exam_state(con, ex):
    tasks = json.loads(ex["tasks"])
    cur = con.execute("SELECT id, exam_pos FROM attempts WHERE exam_id=? AND status='in_progress'",
                      (ex["id"],)).fetchone()
    return {"id": ex["id"], "total": len(tasks), "pos": cur["exam_pos"] if cur else None,
            "attempt": cur["id"] if cur else None, "left": max(0, exam_left(ex)), "status": ex["status"]}


TASK_STATUS = {
    "fail": "не зачтено: критическая ошибка",
    "review": "требует проверки: часть речи распознана неуверенно",
    "missing": "не выполнено: время экзамена истекло",
    "low": "не зачтено: ниже проходного балла",
    "pass": "зачтено",
}
EXAM_PASS = 80  # ТЗ 4.9.3: каждый сценарий не менее 80 баллов из 100


def exam_summary(con, ex):
    """Итог экзамена по ТЗ 4.9.3: каждое задание отдельно, среднее не компенсирует провал."""
    tasks = json.loads(ex["tasks"])
    out = []
    for pos, sid in enumerate(tasks):
        att = con.execute("SELECT * FROM attempts WHERE exam_id=? AND exam_pos=?", (ex["id"], pos)).fetchone()
        res = stored_result(con, att["id"]) if att else None
        if not res:
            key = "missing"
        elif res.get("critical"):
            key = "fail"
        elif "total" in res:  # речь оценена (voice_rules): итог из 100
            key = res.get("verdict_key", "review")
        elif res.get("earned", 0) + res.get("voice_max", 0) < EXAM_PASS:
            key = "low"
        else:
            key = "review"
        out.append({"pos": pos + 1, "scenario_id": sid, "attempt": att["id"] if att else None,
                     "variant": att["variant"] if att else None, "result": res,
                     "status": key, "status_text": TASK_STATUS[key]})
    overall = ("Не сдал" if any(t["status"] in ("fail", "missing", "low") for t in out)
               else "Сдал" if all(t["status"] == "pass" for t in out) else "Требует проверки")
    return {"id": ex["id"], "status": ex["status"], "started_at": ex["started_at"],
            "finished_at": ex["finished_at"], "tasks": out, "overall": overall,
            "note": f"Зачёт: каждое задание от {EXAM_PASS} баллов из 100 и без критических ошибок; "
                    "среднее не компенсирует. Неуверенно распознанная речь — «требует проверки»."}


@app.post("/api/exams")
def start_exam(user=Depends(current_user), con=Depends(get_db)):
    require_listener(user)
    theory.practice_gate(con, user)  # версия 16: практика после зачтённой теории, если включено в профиле
    assignment = staff.exam_permit(con, user)  # версия 14: назначение экзамена и нет другой активной попытки
    admin.require_notice(con, user)  # версия 15
    admin.require_free_space(con)    # версия 15: нехватка места блокирует новый экзамен до начала записи
    t = db.now()
    con.execute("UPDATE attempts SET status='abandoned', finished_at=? WHERE user_id=? AND status='in_progress'",
                (t, user["id"]))
    con.execute("UPDATE exams SET status='abandoned', finished_at=? WHERE user_id=? AND status='in_progress'",
                (t, user["id"]))
    tasks = exam_tasks()
    prof = examiner.current_profile(con)  # версия 15: параметры фиксируются до начала экзамена
    cur = con.execute("INSERT INTO exams (user_id, tasks, started_at, assignment_id, duration_s, profile_ver, pass_score)"
                      " VALUES (?,?,?,?,?,?,?)",
                      (user["id"], json.dumps(tasks), t, assignment, prof["exam_minutes"] * 60, prof["version"], prof["pass_score"]))
    ex_id = cur.lastrowid
    first = exam_attempt(con, user["id"], ex_id, 0, tasks[0])
    ex = con.execute("SELECT * FROM exams WHERE id=?", (ex_id,)).fetchone()
    return {"exam": exam_state(con, ex), "attempt": first}


def exam_after_task(con, user_id: int, att, result):
    ex = con.execute("SELECT * FROM exams WHERE id=?", (att["exam_id"],)).fetchone()
    tasks = json.loads(ex["tasks"])
    nxt = att["exam_pos"] + 1
    if ex["status"] == "in_progress" and exam_left(ex) > 0 and nxt < len(tasks):
        attempt = exam_attempt(con, user_id, ex["id"], nxt, tasks[nxt])
        return {"ok": True, "result": result, "exam": exam_state(con, ex), "next": attempt}
    if ex["status"] == "in_progress":
        close_exam(con, ex, "finished" if exam_left(ex) > 0 else "timeout")
        ex = con.execute("SELECT * FROM exams WHERE id=?", (ex["id"],)).fetchone()
    return {"ok": True, "result": result, "exam_result": exam_summary(con, ex)}


@app.get("/api/exams/{exam_id}")
def exam_detail(exam_id: int, user=Depends(current_user), con=Depends(get_db)):
    ex = con.execute("SELECT * FROM exams WHERE id=? AND user_id=?", (exam_id, user["id"])).fetchone()
    if not ex:
        raise HTTPException(404, "Экзамен не найден")
    if ex["status"] == "in_progress" and exam_left(ex) <= 0:
        close_exam(con, ex, "timeout")
        ex = con.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
    if ex["status"] == "in_progress":
        return {"exam": exam_state(con, ex)}
    return {"exam_result": exam_summary(con, ex)}


# ---- Версия 14: роли, кабинет инструктора, проверка записей, протоколы, обучение и справка (staff.py) ----
import staff  # noqa: E402  (модуль использует функции, объявленные выше)
import examiner  # noqa: E402  версия 15: профиль экзамена и возражения
import theory  # noqa: E402  версия 16: теоретический экзамен и банк вопросов
import admin  # noqa: E402  версия 15: администрирование

app.include_router(staff.router)
app.include_router(admin.router)
app.include_router(examiner.router)
app.include_router(theory.router)
examiner.apply_profile()

app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")
