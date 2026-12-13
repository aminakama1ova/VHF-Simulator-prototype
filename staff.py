"""MB-VHF-DSC, версия 14: роли и сопровождение.

ТЗ USR01–USR04 (роли и права, проверка на сервере), INS01–INS03 (кабинет инструктора, групповой отчёт),
SIM03–SIM04 (инструктор-собеседник, помехи, отсутствие ответа), REP01–REP05 (протокол, хронология,
PDF и CSV, архив доказательств), USR03 (проверка экзаменатором, ручные исправления с историей),
SEC01, SEC05, SEC07 (сеанс, журнал изменений, сроки хранения), EX06 (технические события),
вкладки «Обучение» и «Справка» (раздел 4.2.2).

Модуль подключается в конце main.py: `import staff; app.include_router(staff.router)`.
Права проверяются здесь, на сервере: скрытие кнопок в браузере ничего не разрешает.
"""
import csv
import hashlib
import io
import json
import re
import shutil
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

import db
import main as M  # модуль main уже загружен до этой строки (staff импортируется в его конце)
import scoring
import voice_rules

APP_VERSION = "15.0"
STATION_PROFILE = "MB-VHF-DSC класс A, учебный профиль 1 (таблица каналов демонстрационная)"
BASE = M.BASE
CONTENT_DIR = BASE / "content"
BACKUP_DIR = BASE / "backups"
EXAM_MODE = M.EXAM_MODE
TRAIN_MODES = ("Обучение", "Свободная практика")
ROLE_RU = {"listener": "слушатель", "instructor": "инструктор", "examiner": "экзаменатор", "admin": "администратор"}
# коды событий, которые пишет только сервер; браузер слушателя их прислать не может
RESERVED = ("instr_", "shore_query", "speech", "review", "tech_", "exam_")
# события, которые браузер слушателя получает через /api/live
DELIVER = ("instr_say", "instr_dsc", "instr_hint", "instr_rollback", "instr_gnss", "shore_query")
# технические события: фиксируются, но сами по себе нарушением не считаются
TECH_CODES = ("focus_lost", "conn_restored", "window_close", "mic_fail", "tech_stop")
DECISIONS = {"pass": "ЗАЧТЕНО", "fail": "НЕ ЗАЧТЕНО", "retake": "НОВАЯ ПОПЫТКА (техническая причина)",
             "resume": "ВОЗОБНОВИТЬ ПОПЫТКУ"}
VERDICT_RU = {"pass": "зачтено", "fail": "не зачтено (критическая ошибка)", "low": "не зачтено (ниже проходного балла)",
              "review": "требует проверки", "missing": "не выполнено", None: "нет оценки"}

router = APIRouter()
PRES = {}  # присутствие слушателей: user_id -> {ts, st, mic, focus, attempt} (в памяти сервера)


# ---------------------------------------------------------------- общие помощники

def need(*roles):
    """Зависимость FastAPI: пользователь должен иметь хотя бы одну из ролей."""
    def dep(user=Depends(M.current_user)):
        if not (db.roles_of(user) & set(roles)):
            raise HTTPException(403, "Недостаточно прав: нужна роль «" + "» или «".join(ROLE_RU[r] for r in roles) + "»")
        return user
    return dep


def jl(text, default=None):
    try:
        return json.loads(text) if text else (default if default is not None else {})
    except ValueError:
        return default if default is not None else {}


def settings(con):
    return db.get_settings(con)


def tz_fmt(con, iso: Optional[str], with_utc=True) -> str:
    """Время для протокола: в часовом поясе отображения и в UTC."""
    if not iso:
        return "—"
    st = settings(con)
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    off = float(st.get("tz_offset") or 0)
    loc = t.astimezone(timezone(timedelta(hours=off)))
    s = loc.strftime("%d.%m.%Y %H:%M:%S") + f" ({st.get('tz_name')})"
    return s + (" · " + t.astimezone(timezone.utc).strftime("%H:%M:%S UTC") if with_utc else "")


def user_brief(con, uid):
    if uid is None:
        return None
    r = con.execute("SELECT u.id, u.username, u.full_name, u.student_code, u.group_id, g.name AS group_name"
                    " FROM users u LEFT JOIN study_groups g ON g.id = u.group_id WHERE u.id = ?", (uid,)).fetchone()
    return dict(r) if r else None


def name_of(con, uid):
    b = user_brief(con, uid)
    return (b["full_name"] or b["username"]) if b else "система"


def my_group_ids(con, user):
    return [r["group_id"] for r in con.execute("SELECT group_id FROM group_staff WHERE user_id = ?", (user["id"],))]


def instructs(con, user, listener_id) -> bool:
    """Инструктор видит только слушателей своих групп."""
    if "instructor" not in db.roles_of(user):
        return False
    row = con.execute("SELECT 1 FROM users u JOIN group_staff s ON s.group_id = u.group_id"
                      " WHERE u.id = ? AND s.user_id = ?", (listener_id, user["id"])).fetchone()
    return bool(row)


def get_attempt(con, aid):
    att = con.execute("SELECT * FROM attempts WHERE id = ?", (aid,)).fetchone()
    if not att:
        raise HTTPException(404, "Попытка не найдена")
    return att


def can_view(con, user, att, examiner_ok=True) -> bool:
    roles = db.roles_of(user)
    if att["user_id"] == user["id"]:
        return True
    if examiner_ok and "examiner" in roles:  # общий доступ экзаменатора к проверке
        return True
    return instructs(con, user, att["user_id"])


def staff_event(con, att_id, actor_id, code, text, data=None, ch=None):
    cur = con.execute(
        "INSERT INTO attempt_events (attempt_id, ts, client_ts, channel, text, code, data, actor_id) VALUES (?,?,?,?,?,?,?,?)",
        (att_id, db.now(), None, ch, text[:500], code, json.dumps(data or {}, ensure_ascii=False), actor_id))
    return cur.lastrowid


def active_exam_row(con, uid):
    return M.active_exam(con, uid)


# ---------------------------------------------------------------- вызовы из main.py

def me_extra(con, user, resp):
    """/api/me: роли, группа, назначения, настройки, нужные браузеру."""
    roles = sorted(db.roles_of(user), key=list(ROLE_RU).index)
    b = user_brief(con, user["id"])
    resp["user"].update(roles=roles, group=b["group_name"], group_id=b["group_id"], student_code=b["student_code"],
                        must_change=bool(user["must_change"]))
    st = settings(con)
    resp["settings"] = {k: st[k] for k in ("exam_requires_assignment", "listener_feedback", "tz_name", "brand", "tts_voice")}
    try:
        import examiner as _ex
        resp["settings"]["exam_replay"] = 1 if (_ex.current_profile(con).get("replay_ok", 1) in (1, None)) else 0
    except Exception:
        resp["settings"]["exam_replay"] = 1
    resp["assignments"] = my_assignments(con, user)
    resp["app_version"] = APP_VERSION
    for a in resp.get("attempts", []):
        row = con.execute("SELECT paused, started_by FROM attempts WHERE id = ?", (a["id"],)).fetchone()
        a["paused"] = row["paused"]


def parse_iso(v):
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def window_state(a):
    """Окно назначения (v15.1, «от себя»; в ТЗ времени начала экзамена нет): none / future / open / expired."""
    st, en = parse_iso(a["starts_at"]) if a["starts_at"] else None, parse_iso(a["ends_at"]) if a["ends_at"] else None
    if not st and not en:
        return "none"
    now = datetime.now(timezone.utc)
    if st and now < st:
        return "future"
    if en and now > en:
        return "expired"
    return "open"


def my_assignments(con, user):
    rows = con.execute(
        "SELECT * FROM assignments WHERE active = 1 AND (user_id = ? OR (group_id IS NOT NULL AND group_id = ?))"
        " ORDER BY id DESC", (user["id"], user["group_id"] if "group_id" in user.keys() else None)).fetchall()
    out = []
    for a in rows:
        if a["kind"] == "theory":
            used = 0  # число попыток считает theory.theory_assignments (версия 16)
        elif a["kind"] == "exam":
            used = con.execute("SELECT COUNT(*) FROM exams WHERE assignment_id = ? AND user_id = ? AND status <> 'abandoned'",
                               (a["id"], user["id"])).fetchone()[0]
        else:
            used = con.execute("SELECT COUNT(*) FROM attempts WHERE assignment_id = ? AND user_id = ? AND status = 'finished'",
                               (a["id"], user["id"])).fetchone()[0]
        out.append({"id": a["id"], "kind": a["kind"], "scenario_id": a["scenario_id"], "variant": a["variant"],
                    "mode": a["mode"], "note": a["note"], "due": a["due"], "done": used,
                    "starts_at": a["starts_at"], "ends_at": a["ends_at"], "window": window_state(a),
                    "by": name_of(con, a["created_by"])})
    return out


def check_assignment(con, user, aid):
    """Перед учебной попыткой: не идёт ли экзамен, и принадлежит ли назначение слушателю."""
    ex = active_exam_row(con, user["id"])
    if ex and ex["status"] == "in_progress":
        raise HTTPException(409, "Идёт практический экзамен: сначала завершите его")
    if aid is None:
        return None
    if not any(a["id"] == aid and a["kind"] == "training" for a in my_assignments(con, user)):
        raise HTTPException(422, "Назначение не найдено или уже закрыто")
    return aid


def exam_retakes(con, uid, aid):
    """Сколько экзаменов по назначению экзаменатор разрешил пересдать (решение «retake»)."""
    n = 0
    for ex in con.execute("SELECT id FROM exams WHERE assignment_id = ? AND user_id = ? AND status <> 'abandoned'", (aid, uid)):
        for att in con.execute("SELECT id FROM attempts WHERE exam_id = ?", (ex["id"],)):
            d = last_decision(con, att["id"])
            if d and d["new_value"] == "retake":
                n += 1
                break
    return n


def exam_permit(con, user):
    """экзамен назначен и у слушателя нет другой активной попытки. Возвращает id назначения."""
    ex = active_exam_row(con, user["id"])
    if ex and ex["status"] == "in_progress":
        raise HTTPException(409, "Экзамен уже идёт: продолжите его")
    tech = con.execute("SELECT id FROM exams WHERE user_id = ? AND status = 'tech'", (user["id"],)).fetchone()
    if tech:
        raise HTTPException(409, f"Экзамен №{tech['id']} прерван по технической причине: решение о возобновлении "
                                 "или новой попытке принимает экзаменатор")
    exams = [a for a in my_assignments(con, user) if a["kind"] == "exam"]
    strict = settings(con).get("exam_requires_assignment") == "1"
    waiting = expired = None
    for a in exams:
        if a["done"] <= exam_retakes(con, user["id"], a["id"]):
            if a["window"] == "future":
                waiting = waiting or a      # другое назначение без времени или уже открытое может подойти
                continue
            if a["window"] == "expired":
                expired = expired or a
                continue
            return a["id"]
    if waiting:
        raise HTTPException(403, "Экзамен ещё не открыт: начало назначено на " + fmt_local(con, waiting["starts_at"])
                                 + ". Раньше времени начать нельзя.")
    if expired and strict:
        raise HTTPException(403, "Срок назначенного экзамена истёк (" + fmt_local(con, expired["ends_at"])
                                 + "). Нужно новое назначение от инструктора.")
    if settings(con).get("exam_requires_assignment") == "1":
        if exams:
            raise HTTPException(403, "Экзамен по назначению уже сдавался. Пересдачу разрешает экзаменатор.")
        raise HTTPException(403, "Практический экзамен не назначен. Его назначает инструктор.")
    return None


def fmt_local(con, iso):
    """Время для сообщений: Астана, UTC+5 (так подписан часовой пояс в параметрах центра)."""
    d = parse_iso(iso)
    if not d:
        return "—"
    return d.astimezone(timezone(timedelta(hours=5))).strftime("%d.%m.%Y %H:%M")


def check_client_event(att, code):
    if att["paused"]:
        raise HTTPException(423, "Пауза: упражнение приостановлено инструктором")
    if code and code.startswith(RESERVED):
        raise HTTPException(422, "Служебный код события недоступен")


def shape_incoming(con, att, inc):
    """Ответ автоматического собеседника с учётом учебной обстановки инструктора."""
    if not inc:
        return None
    ctl = jl(att["ctl"])
    if ctl.get("noanswer"):
        return None  # собеседник «молчит»; ответит, когда инструктор выключит режим
    inc = dict(inc)
    if ctl.get("weak"):
        inc["weak"] = 1
    d = int(ctl.get("delay") or 0)
    if d > 0:
        inc["due"] = (datetime.now(timezone.utc) + timedelta(seconds=d)).isoformat(timespec="seconds")
    return inc


def listener_result(con, att, res):
    """Результат для экрана слушателя: с учётом ручных исправлений и решения экзаменатора."""
    if not res:
        return res
    eff = effective(con, att, res)
    if att["mode"] == EXAM_MODE and settings(con).get("listener_feedback") == "summary":
        for k in ("items",):
            eff[k] = []
        if eff.get("voice"):
            eff["voice"] = dict(eff["voice"], items=[])
        eff["feedback_note"] = "Центр разрешил слушателю только итог экзамена. Подробный разбор — у инструктора."
    return eff


# ---------------------------------------------------------------- ручные исправления и решения

def last_decision(con, aid):
    return con.execute("SELECT * FROM reviews WHERE attempt_id = ? AND kind = 'decision' ORDER BY id DESC LIMIT 1",
                       (aid,)).fetchone()


def review_rows(con, aid):
    out = []
    for r in con.execute("SELECT * FROM reviews WHERE attempt_id = ? ORDER BY id", (aid,)):
        d = dict(r)
        d["examiner"] = name_of(con, r["examiner_id"])
        out.append(d)
    return out


def effective(con, att, res):
    """Машинный результат + последние ручные исправления по каждому пункту. Машинное значение сохраняется."""
    eff = json.loads(json.dumps(res))
    adj = {}
    for r in con.execute("SELECT * FROM reviews WHERE attempt_id = ? AND kind = 'adjust' ORDER BY id", (att["id"],)):
        adj[r["item_key"]] = r
    panel = eff.get("items") or []
    vitems = (eff.get("voice") or {}).get("items") or []
    review_pts = int(eff.get("review_points") or 0)
    for key, r in adj.items():
        part, _, idx = key.partition(":")
        lst = panel if part == "panel" else vitems
        try:
            it = lst[int(idx)]
        except (ValueError, IndexError):
            continue
        if it.get("status") == "review":
            review_pts -= it["points"]
        it["machine_earned"] = it.get("earned")
        it["earned"] = int(r["new_value"])
        it["status"] = "ok" if it["earned"] == it["points"] else ("fail" if it["earned"] == 0 else "partial")
        it["adjusted"] = {"by": name_of(con, r["examiner_id"]), "ts": r["ts"], "reason": r["reason"], "version": r["version"]}
    eff["earned"] = sum(i["earned"] for i in panel) if panel else eff.get("earned", 0)
    if eff.get("voice"):
        eff["voice"]["earned"] = sum(i["earned"] for i in vitems) if vitems else eff["voice"].get("earned", 0)
        eff["voice_earned"] = eff["voice"]["earned"]
        eff["review_points"] = max(0, review_pts)
        eff["total"] = eff["earned"] + eff["voice_earned"]
    eff["adjusted"] = bool(adj)
    d = last_decision(con, att["id"])
    eff["machine_verdict"] = res.get("verdict_key")
    eff["machine_verdict_text"] = res.get("verdict") or VERDICT_RU.get(res.get("verdict_key"), "нет оценки")
    if eff.get("voice") and adj:  # пересчёт заключения после исправлений (машинное остаётся в machine_verdict)
        if eff.get("critical"):
            k = "fail"
        elif eff["total"] + eff["review_points"] < M.PASS_SCORE:
            k = "low"
        elif eff["review_points"]:
            k = "review"
        else:
            k = "pass"
        eff["verdict_key"] = k
    eff["decision"] = ({"value": d["new_value"], "title": DECISIONS.get(d["new_value"], d["new_value"]),
                        "by": name_of(con, d["examiner_id"]), "ts": d["ts"], "reason": d["reason"],
                        "version": d["version"]} if d else None)
    return eff


# ---------------------------------------------------------------- вход, пароль, выход

class PasswordChange(BaseModel):
    old: str
    new: str


@router.post("/api/logout")
def logout(authorization: str = M.Header(default=""), con=Depends(M.get_db)):
    """завершение сеанса — токен удаляется на сервере, а не только в браузере."""
    token = authorization.removeprefix("Bearer ").strip()
    con.execute("DELETE FROM sessions WHERE token = ?", (token,))
    return {"ok": True}


@router.post("/api/password")
def change_password(data: PasswordChange, user=Depends(M.current_user), con=Depends(M.get_db)):
    if not db.check_password(data.old, user["password_salt"], user["password_hash"]):
        raise HTTPException(403, "Текущий пароль указан неверно")
    if len(data.new) < 6:
        raise HTTPException(422, "Новый пароль должен быть не короче 6 символов")
    salt, h = db.hash_password(data.new)
    con.execute("UPDATE users SET password_salt = ?, password_hash = ?, must_change = 0 WHERE id = ?", (salt, h, user["id"]))
    db.audit(con, user["id"], "password_change", f"user:{user['id']}")
    return {"ok": True}


# ---------------------------------------------------------------- связь браузера слушателя с сервером

class Live(BaseModel):
    attempt: Optional[int] = None
    after: int = -1
    st: Optional[dict] = None
    mic: Optional[str] = None
    focus: Optional[bool] = None


@router.post("/api/live")
def live(data: Live, user=Depends(M.current_user), con=Depends(M.get_db)):
    """Опрос каждые 2 с: присутствие и состояние станции для инструктора, реплики и команды инструктора, отложенные ответы собеседника. Заодно браузер узнаёт, что связь есть."""
    st = data.st if isinstance(data.st, dict) and len(json.dumps(data.st)) < 600 else {}
    PRES[user["id"]] = {"ts": time.time(), "st": st, "mic": (data.mic or "")[:20], "focus": data.focus,
                        "attempt": data.attempt}
    row = con.execute("SELECT * FROM attempts WHERE user_id = ? AND status = 'in_progress' ORDER BY id DESC LIMIT 1",
                      (user["id"],)).fetchone()
    resp = {"active_attempt": row["id"] if row else None, "server_time": db.now(), "events": []}
    if row:
        resp.update(mode=row["mode"], paused=bool(row["paused"]), ctl=jl(row["ctl"]), exam=bool(row["exam_id"]))
    if row and data.attempt == row["id"] and not row["paused"]:
        sc = M.attempt_scenario(row)  # версия 15.2: реплики «по времени тишины» выдаёт опрос, а не действие слушателя
        if sc and M.scoring.timed_incoming(sc) and not (row["exam_id"] and M.exam_expired(con, row["exam_id"])):
            M.push_incoming(con, row, sc, by_timer=True)
    if row and data.attempt == row["id"]:
        last = con.execute("SELECT COALESCE(MAX(id), 0) FROM attempt_events WHERE attempt_id = ?", (row["id"],)).fetchone()[0]
        if data.after < 0:
            resp["last_id"] = last
        else:
            now = db.now()
            upto = data.after
            for e in con.execute("SELECT id, code, text, channel, data, ts, actor_id FROM attempt_events WHERE attempt_id = ?"
                                 " AND id > ? ORDER BY id", (row["id"], data.after)):
                d = jl(e["data"])
                if e["code"] == "shore_query" and d.get("due"):
                    if d["due"] > now:
                        break  # ещё рано: заберём при следующем опросе
                    resp["events"].append({"id": e["id"], "code": "shore_query", "data": d.get("msg") or {}})
                elif e["code"] in DELIVER and e["code"] != "shore_query":
                    resp["events"].append({"id": e["id"], "code": e["code"], "data": d, "text": e["text"]})
                upto = e["id"]
            resp["last_id"] = upto
    elif data.attempt:
        old = con.execute("SELECT id, status, tech_reason FROM attempts WHERE id = ? AND user_id = ?",
                          (data.attempt, user["id"])).fetchone()
        if old:
            resp["ended"] = dict(old)
    return resp


class HelpReq(BaseModel):
    text: str = ""


@router.post("/api/attempts/{aid}/help")
def help_request(aid: int, data: HelpReq, user=Depends(M.current_user), con=Depends(M.get_db)):
    """Кнопка «Позвать инструктора»: запрос виден в кабинете инструктора."""
    att = M.own_attempt(con, aid, user["id"])
    if att["status"] != "in_progress":
        raise HTTPException(409, "Попытка уже завершена")
    text = " ".join(data.text.split())[:200] or "нужна помощь"
    staff_event(con, aid, None, "help_request", "Запрос инструктору: " + text, {"text": text})
    return {"ok": True}


# ---------------------------------------------------------------- кабинет инструктора: группы и слушатели

class GroupNew(BaseModel):
    name: str
    note: str = ""
    place: str = ""
    schedule: str = ""


class Member(BaseModel):
    username: str
    remove: bool = False


def group_or_404(con, gid):
    g = con.execute("SELECT * FROM study_groups WHERE id = ?", (gid,)).fetchone()
    if not g:
        raise HTTPException(404, "Группа не найдена")
    return g


def may_manage_group(con, user, gid) -> bool:
    return "admin" in db.roles_of(user) or gid in my_group_ids(con, user)


def group_members(con, gid):
    return [dict(r) for r in con.execute(
        "SELECT id, username, full_name, student_code, active FROM users WHERE group_id = ? ORDER BY full_name", (gid,))]


@router.get("/api/staff/groups")
def staff_groups(user=Depends(need("instructor", "examiner", "admin")), con=Depends(M.get_db)):
    roles = db.roles_of(user)
    if roles & {"examiner", "admin"}:
        rows = con.execute("SELECT * FROM study_groups ORDER BY archived, name").fetchall()
    else:
        rows = con.execute("SELECT g.* FROM study_groups g JOIN group_staff s ON s.group_id = g.id WHERE s.user_id = ?"
                           " ORDER BY g.archived, g.name", (user["id"],)).fetchall()
    mine = set(my_group_ids(con, user))
    out = []
    for g in rows:
        staff = [name_of(con, r["user_id"]) for r in con.execute("SELECT user_id FROM group_staff WHERE group_id = ?", (g["id"],))]
        out.append({**dict(g), "mine": g["id"] in mine, "staff": staff, "members": group_members(con, g["id"])})
    return out


@router.post("/api/staff/groups")
def staff_group_new(data: GroupNew, user=Depends(need("instructor", "admin")), con=Depends(M.get_db)):
    """инструктор создаёт группы (и становится их инструктором)."""
    name = " ".join(data.name.split())[:60]
    if len(name) < 2:
        raise HTTPException(422, "Название группы: не короче 2 символов")
    try:
        cur = con.execute("INSERT INTO study_groups (name, note, place, schedule, created_by, created_at) VALUES (?,?,?,?,?,?)",
                          (name, data.note[:200], data.place[:100], data.schedule[:100], user["id"], db.now()))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Группа с таким названием уже есть")
    if "instructor" in db.roles_of(user):
        con.execute("INSERT OR IGNORE INTO group_staff (group_id, user_id) VALUES (?,?)", (cur.lastrowid, user["id"]))
    db.audit(con, user["id"], "group_create", f"group:{cur.lastrowid}", name=name)
    return {"id": cur.lastrowid}


class GroupPatch(BaseModel):
    name: Optional[str] = None
    place: Optional[str] = None
    schedule: Optional[str] = None
    note: Optional[str] = None


@router.patch("/api/staff/groups/{gid}")
def staff_group_patch(gid: int, data: GroupPatch, user=Depends(need("instructor", "admin")), con=Depends(M.get_db)):
    """Инструктор правит свою группу: название, место, время занятий, примечание (v15.1, «от себя»; ТЗ USR02 — «управляет группами»)."""
    g = group_or_404(con, gid)
    if not may_manage_group(con, user, gid):
        raise HTTPException(403, "Это не ваша группа")
    ch = {}
    for k, lim in (("name", 60), ("place", 100), ("schedule", 100), ("note", 200)):
        v = getattr(data, k)
        if v is None:
            continue
        v = " ".join(v.split())[:lim]
        if k == "name" and len(v) < 2:
            raise HTTPException(422, "Название группы: не короче 2 символов")
        if v != (g[k] or ""):
            try:
                con.execute(f"UPDATE study_groups SET {k} = ? WHERE id = ?", (v, gid))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Группа с таким названием уже есть")
            ch[k] = [g[k] or "", v]
    if ch:
        db.audit(con, user["id"], "group_edit", f"group:{gid}", changes=ch)
    return {"ok": True, "changed": list(ch)}


@router.post("/api/staff/groups/{gid}/members")
def staff_group_member(gid: int, data: Member, user=Depends(need("instructor", "admin")), con=Depends(M.get_db)):
    group_or_404(con, gid)
    if not may_manage_group(con, user, gid):
        raise HTTPException(403, "Это не ваша группа")
    u = con.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (data.username.strip(),)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь с таким логином не найден")
    if "listener" not in db.roles_of(u):
        raise HTTPException(422, "В группу добавляются только слушатели")
    if data.remove:
        if u["group_id"] != gid:
            raise HTTPException(422, "Этот слушатель не в группе")
        con.execute("UPDATE users SET group_id = NULL WHERE id = ?", (u["id"],))
    else:
        if u["group_id"] and u["group_id"] != gid and "admin" not in db.roles_of(user) and u["group_id"] not in my_group_ids(con, user):
            raise HTTPException(409, "Слушатель уже в группе другого инструктора: перевод делает администратор")
        con.execute("UPDATE users SET group_id = ? WHERE id = ?", (gid, u["id"]))
    db.audit(con, user["id"], "group_member_remove" if data.remove else "group_member_add", f"group:{gid}",
             user=u["username"], before=u["group_id"])
    return {"ok": True}


# ---------------------------------------------------------------- кабинет инструктора: сеансы

def attempt_stage(con, att):
    """Этап для кабинета: задание экзамена или следующий шаг по сценарию (служебный — только для сотрудников)."""
    if att["exam_id"]:
        ex = con.execute("SELECT tasks FROM exams WHERE id = ?", (att["exam_id"],)).fetchone()
        n = len(jl(ex["tasks"], [])) if ex else 3
        return f"экзамен №{att['exam_id']}, задание {att['exam_pos'] + 1} из {n}"
    sc = M.attempt_scenario(att)
    if not sc:
        return ""
    try:
        h = scoring.next_hint(sc, M.attempt_events(con, att["id"]))
    except Exception:
        h = None
    return ("следующий шаг: " + h) if h else ""


def attempt_live_info(con, att):
    ev = con.execute("SELECT id, ts, code, text, channel, data FROM attempt_events WHERE attempt_id = ? AND NOT voided"
                     " ORDER BY id DESC LIMIT 1", (att["id"],)).fetchone()
    last_instr = con.execute("SELECT COALESCE(MAX(id), 0) FROM attempt_events WHERE attempt_id = ? AND actor_id IS NOT NULL",
                             (att["id"],)).fetchone()[0]
    req = [r["text"] for r in con.execute("SELECT text FROM attempt_events WHERE attempt_id = ? AND code = 'help_request'"
                                          " AND id > ? ORDER BY id", (att["id"], last_instr))]
    fails = con.execute("SELECT COUNT(*) FROM attempt_events WHERE attempt_id = ? AND (code IN ('focus_lost','conn_restored',"
                        "'window_close','mic_fail','tech_stop') OR (code = 'speech' AND data LIKE '%\"error\"%'))",
                        (att["id"],)).fetchone()[0]
    p = PRES.get(att["user_id"]) or {}
    online = bool(p) and time.time() - p.get("ts", 0) < 15
    st = p.get("st") or {}
    if not st and ev:
        st = jl(ev["data"]).get("st") or {}
    elapsed = int(time.time() - M._ts(att["started_at"]))
    info = {"id": att["id"], "scenario_id": att["scenario_id"], "variant": att["variant"], "mode": att["mode"],
            "exam_id": att["exam_id"], "exam_pos": att["exam_pos"], "started_at": att["started_at"], "elapsed": elapsed,
            "paused": bool(att["paused"]), "ctl": jl(att["ctl"]), "online": online, "mic": p.get("mic") or "",
            "focus": p.get("focus"), "st": st, "last": ev["text"] if ev else "", "requests": req, "failures": fails,
            "stage": attempt_stage(con, att), "status": att["status"]}
    if st.get("gnss") == 0:  # версия 15 (испытание A07): инструктору виден возраст данных позиции
        r = con.execute("SELECT ts FROM attempt_events WHERE attempt_id = ? AND data LIKE '%\"gnss\": 1%' ORDER BY id DESC LIMIT 1",
                        (att["id"],)).fetchone()
        info["gnss_age"] = int(time.time() - M._ts(r["ts"] if r else att["started_at"]))
    if att["exam_id"]:
        ex = con.execute("SELECT * FROM exams WHERE id = ?", (att["exam_id"],)).fetchone()
        if ex and ex["status"] == "in_progress":
            info["exam_left"] = max(0, M.exam_left(ex))
    return info


@router.get("/api/staff/sessions")
def staff_sessions(user=Depends(need("instructor")), con=Depends(M.get_db)):
    """свои группы и сеансы, этап, время, канал, микрофон, запросы и сбои."""
    out = []
    for gid in my_group_ids(con, user):
        g = con.execute("SELECT * FROM study_groups WHERE id = ?", (gid,)).fetchone()
        if not g or g["archived"]:
            continue
        mem = []
        for u in group_members(con, gid):
            att = con.execute("SELECT * FROM attempts WHERE user_id = ? AND status = 'in_progress' ORDER BY id DESC LIMIT 1",
                              (u["id"],)).fetchone()
            tech = con.execute("SELECT id, scenario_id, tech_reason FROM attempts WHERE user_id = ? AND status = 'tech'"
                               " ORDER BY id DESC LIMIT 1", (u["id"],)).fetchone()
            p = PRES.get(u["id"]) or {}
            mem.append({"id": u["id"], "name": u["full_name"] or u["username"], "username": u["username"],
                        "online": bool(p) and time.time() - p.get("ts", 0) < 15, "mic": p.get("mic") or "",
                        "attempt": attempt_live_info(con, att) if att else None,
                        "tech": dict(tech) if tech else None})
        out.append({"id": gid, "name": g["name"], "members": mem})
    return out


def staff_attempt_view(con, user, att, full=True):
    """Попытка глазами сотрудника: все события (с отменёнными и авторами), результат, решения."""
    evs = []
    for e in con.execute("SELECT * FROM attempt_events WHERE attempt_id = ? ORDER BY id", (att["id"],)):
        d = jl(e["data"])
        item = {"id": e["id"], "ts": e["ts"], "channel": e["channel"], "text": e["text"], "code": e["code"],
                "voided": bool(e["voided"]), "actor": name_of(con, e["actor_id"]) if e["actor_id"] else None,
                "st": d.get("st")}
        if e["code"] == "speech":
            item.update(speech={k: d.get(k) for k in ("text", "confidence", "review", "error", "ms", "lang")},
                        audio=bool(d.get("file")) and not d.get("audio_deleted"))
        evs.append(item)
    sc = M.attempt_scenario(att)
    res = M.stored_result(con, att["id"])
    out = {"attempt": {k: att[k] for k in att.keys() if k != "ctl"}, "ctl": jl(att["ctl"]),
           "user": user_brief(con, att["user_id"]), "events": evs,
           "scenario": M.public_view(sc) if sc else None, "result": res,
           "effective": effective(con, att, res) if res else None, "reviews": review_rows(con, att["id"]),
           "started_by": name_of(con, att["started_by"]) if att["started_by"] else None}
    if att["status"] == "in_progress":
        out["live"] = attempt_live_info(con, att)
    if att["exam_id"]:
        ex = con.execute("SELECT * FROM exams WHERE id = ?", (att["exam_id"],)).fetchone()
        out["exam"] = {"id": ex["id"], "status": ex["status"], "tasks": jl(ex["tasks"], []),
                       "attempts": [dict(r) for r in con.execute(
                           "SELECT id, exam_pos, scenario_id, status FROM attempts WHERE exam_id = ? ORDER BY exam_pos", (ex["id"],))]}
    roles = db.roles_of(user)
    out["can"] = {"control": instructs(con, user, att["user_id"]) and att["status"] == "in_progress",
                  "exam": bool(att["exam_id"]) or att["mode"] == EXAM_MODE,
                  "review": "examiner" in roles and att["user_id"] != user["id"],
                  "evidence": "examiner" in roles}
    return out


@router.get("/api/staff/attempts/{aid}")
def staff_attempt(aid: int, user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    att = get_attempt(con, aid)
    if not can_view(con, user, att):
        raise HTTPException(403, "Это попытка слушателя не из ваших групп")
    return staff_attempt_view(con, user, att)


@router.get("/api/staff/users/{uid}/attempts")
def staff_user_attempts(uid: int, user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    if not ("examiner" in db.roles_of(user) or instructs(con, user, uid)):
        raise HTTPException(403, "Это слушатель не из ваших групп")
    rows = con.execute("SELECT id, scenario_id, variant, mode, status, started_at, finished_at, exam_id FROM attempts"
                       " WHERE user_id = ? ORDER BY id DESC LIMIT 50", (uid,)).fetchall()
    out = []
    for r in rows:
        res = M.stored_result(con, r["id"])
        eff = effective(con, r, res) if res else None
        out.append({**dict(r), "total": eff.get("total") if eff else None, "verdict": eff.get("verdict_key") if eff else None,
                    "decision": (eff or {}).get("decision")})
    return {"user": user_brief(con, uid), "attempts": out}


# ---------------------------------------------------------------- управление упражнением и собеседник

class Control(BaseModel):
    action: str
    text: str = ""
    ch: Optional[int] = None
    role: str = ""          # shore / ship / vts
    station: str = ""
    mmsi: str = ""
    category: str = ""      # routine / safety / urgency / distress_ack
    level: int = 0
    on: bool = True
    seconds: int = 0
    event_id: Optional[int] = None
    how: str = "finish"


EXAM_ALLOWED = {"mark", "tech_stop"}   # ТЗ INS02: в экзамене только фиксация эпизода и техническое прерывание
ROLE_LABEL = {"shore": "Берег", "ship": "Судно", "vts": "VTS", "air": "Воздушное судно"}
DSC_CAT = {"routine": "ROUTINE", "safety": "SAFETY", "urgency": "URGENCY", "distress_ack": "DISTRESS ACK"}


def snapshot_at(con, aid, upto_id):
    r = con.execute("SELECT data FROM attempt_events WHERE attempt_id = ? AND id <= ? AND data LIKE '%\"st\"%'"
                    " ORDER BY id DESC LIMIT 1", (aid, upto_id)).fetchone()
    return (jl(r["data"]).get("st") if r else None) or {}


def set_ctl(con, att, **kw):
    ctl = jl(att["ctl"])
    ctl.update(kw)
    con.execute("UPDATE attempts SET ctl = ? WHERE id = ?", (json.dumps(ctl, ensure_ascii=False), att["id"]))
    return ctl


def new_training_attempt(con, actor, uid, sid, variant, mode, wanted_random=False):
    sc = M.load_scenario(sid)
    if not sc:
        raise HTTPException(422, "Сценарий недоступен")
    variant = scoring.choose_variant(sc, None if wanted_random else variant)
    scoring.apply_variant(sc, variant)
    t = db.now()
    cur = con.execute("INSERT INTO attempts (user_id, scenario_id, mode, started_at, variant, content_ver, started_by)"
                      " VALUES (?,?,?,?,?,?,?)", (uid, sid, mode, t, variant, M.record_content(con, sid), actor["id"]))
    staff_event(con, cur.lastrowid, actor["id"], "attempt_start",
                f"Попытка №{cur.lastrowid} начата инструктором {name_of(con, actor['id'])}: сценарий {sid}"
                + (f", вариант {variant}" if variant else "") + f", режим «{mode}»")
    return cur.lastrowid


@router.post("/api/staff/attempts/{aid}/control")
def control(aid: int, c: Control, user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    att = get_attempt(con, aid)
    roles = db.roles_of(user)
    mine = instructs(con, user, att["user_id"])
    if not mine and not ("examiner" in roles and c.action in EXAM_ALLOWED):
        raise HTTPException(403, "Управлять можно только упражнениями слушателей своих групп")
    if att["status"] != "in_progress":
        raise HTTPException(409, "Попытка уже не идёт")
    exam = bool(att["exam_id"]) or att["mode"] == EXAM_MODE
    if exam and c.action not in EXAM_ALLOWED:
        raise HTTPException(403, "В экзамене доступны только «Отметить эпизод» и «Техническое прерывание»")
    who = name_of(con, user["id"])
    a, resp = c.action, {"ok": True}
    text = " ".join(c.text.split())[:300]
    if a == "pause":
        con.execute("UPDATE attempts SET paused = 1 WHERE id = ?", (aid,))
        staff_event(con, aid, user["id"], "instr_pause", f"Инструктор {who}: пауза")
    elif a == "resume":
        con.execute("UPDATE attempts SET paused = 0 WHERE id = ?", (aid,))
        staff_event(con, aid, user["id"], "instr_resume", f"Инструктор {who}: продолжить")
    elif a == "hint":
        if not text:
            raise HTTPException(422, "Напишите текст подсказки")
        staff_event(con, aid, user["id"], "instr_hint", f"Подсказка инструктора {who}: {text}", {"text": text})
    elif a == "checkpoint":
        last = con.execute("SELECT COALESCE(MAX(id),0) FROM attempt_events WHERE attempt_id = ?", (aid,)).fetchone()[0]
        staff_event(con, aid, user["id"], "instr_checkpoint", f"Инструктор {who}: контрольная точка" + (f" «{text}»" if text else ""),
                    {"st": snapshot_at(con, aid, last), "label": text})
    elif a == "rollback":
        if c.event_id:
            tgt = con.execute("SELECT id FROM attempt_events WHERE id = ? AND attempt_id = ? AND NOT voided",
                              (c.event_id, aid)).fetchone()
        else:
            tgt = con.execute("SELECT id FROM attempt_events WHERE attempt_id = ? AND code = 'instr_checkpoint' AND NOT voided"
                              " ORDER BY id DESC LIMIT 1", (aid,)).fetchone()
        if not tgt:
            raise HTTPException(422, "Контрольная точка не найдена: сначала поставьте её или выберите событие")
        st = snapshot_at(con, aid, tgt["id"])
        n = con.execute("UPDATE attempt_events SET voided = 1 WHERE attempt_id = ? AND id > ? AND NOT voided",
                        (aid, tgt["id"])).rowcount
        con.execute("UPDATE attempts SET paused = 0 WHERE id = ?", (aid,))
        staff_event(con, aid, user["id"], "instr_rollback",
                    f"Инструктор {who}: возврат к контрольной точке (событие №{tgt['id']}), отменено событий: {n}",
                    {"to": tgt["id"], "st": st})
        resp["voided"] = n
    elif a == "restart":
        con.execute("UPDATE attempts SET status = 'abandoned', finished_at = ?, paused = 0 WHERE id = ?", (db.now(), aid))
        staff_event(con, aid, user["id"], "instr_restart", f"Инструктор {who}: повтор упражнения с начала")
        resp["new_attempt"] = new_training_attempt(con, user, att["user_id"], att["scenario_id"], att["variant"], att["mode"])
    elif a == "stop":
        staff_event(con, aid, user["id"], "instr_stop", f"Инструктор {who}: упражнение остановлено"
                    + (" с оценкой" if c.how == "finish" else " без оценки"))
        if c.how == "finish":
            M.score_attempt(con, get_attempt(con, aid))
        else:
            con.execute("UPDATE attempts SET status = 'abandoned', finished_at = ? WHERE id = ?", (db.now(), aid))
    elif a == "mark":
        staff_event(con, aid, user["id"], "instr_mark", f"{who}: отмечен эпизод" + (f" — {text}" if text else ""), {"text": text})
    elif a == "tech_stop":
        reason = text or "техническая причина"
        staff_event(con, aid, user["id"], "tech_stop", f"{who}: техническое прерывание — {reason}", {"reason": reason})
        con.execute("UPDATE attempts SET status = 'tech', tech_reason = ?, finished_at = ? WHERE id = ?", (reason, db.now(), aid))
        if att["exam_id"]:
            con.execute("UPDATE exams SET status = 'tech', tech_at = ? WHERE id = ? AND status = 'in_progress'",
                        (db.now(), att["exam_id"]))
        db.audit(con, user["id"], "tech_stop", f"attempt:{aid}", reason=reason, exam=att["exam_id"])
    elif a == "say":
        if not text:
            raise HTTPException(422, "Напишите текст реплики")
        ch = c.ch if c.ch and 1 <= c.ch <= 88 else 16
        role = ROLE_LABEL.get(c.role, "Берег")
        st = " ".join(c.station.split())[:40] or role.upper()
        staff_event(con, aid, user["id"], "instr_say", f"Приём CH{ch} ({role}, {st}; говорит {who}): {text}",
                    {"ch": ch, "from": st, "role": c.role, "text": text}, ch=ch)
    elif a == "dsc":
        cat = DSC_CAT.get(c.category)
        if not cat:
            raise HTTPException(422, "Выберите категорию DSC")
        mmsi = re.sub(r"\D", "", c.mmsi)[:9]
        st = " ".join(c.station.split())[:40] or ROLE_LABEL.get(c.role, "Берег").upper()
        wch = c.ch if c.ch and 1 <= c.ch <= 88 else None
        staff_event(con, aid, user["id"], "instr_dsc",
                    f"Приём DSC {cat} от {st}" + (f" (MMSI {mmsi})" if mmsi else "") + (f", рабочий канал {wch}" if wch else "")
                    + (f": {text}" if text else "") + f" [инструктор {who}]",
                    {"cat": cat, "from": st, "mmsi": mmsi, "wch": wch, "text": text, "role": c.role}, ch=70)
    elif a == "noise":
        lvl = max(0, min(3, c.level))
        set_ctl(con, att, noise=lvl)
        staff_event(con, aid, user["id"], "instr_noise", f"Инструктор {who}: помехи — уровень {lvl}", {"level": lvl})
    elif a == "weak":
        set_ctl(con, att, weak=1 if c.on else 0)
        staff_event(con, aid, user["id"], "instr_weak", f"Инструктор {who}: слабый сигнал собеседника {'ВКЛ' if c.on else 'ВЫКЛ'}")
    elif a == "noanswer":
        set_ctl(con, att, noanswer=1 if c.on else 0)
        staff_event(con, aid, user["id"], "instr_noanswer", f"Инструктор {who}: собеседник {'не отвечает' if c.on else 'снова отвечает'}")
    elif a == "delay":
        s = max(0, min(60, c.seconds))
        set_ctl(con, att, delay=s)
        staff_event(con, aid, user["id"], "instr_delay", f"Инструктор {who}: задержка ответа собеседника {s} с")
    elif a == "busy":  # версия 15: занятость канала чужим обменом
        ch = c.ch if c.on and c.ch and 1 <= c.ch <= 88 else 0
        set_ctl(con, att, busy_ch=ch)
        staff_event(con, aid, user["id"], "instr_busy", f"Инструктор {who}: " + (f"канал {ch} занят чужим обменом" if ch else "канал свободен"),
                    {"ch": ch}, ch=ch or None)
    elif a == "gnss":
        set_ctl(con, att, gnss_fault=1 if c.on else 0)
        staff_event(con, aid, user["id"], "instr_gnss", f"Инструктор {who}: GNSS {'отказ' if c.on else 'восстановлен'}",
                    {"fault": 1 if c.on else 0})
    else:
        raise HTTPException(422, "Неизвестное действие")
    if a in ("tech_stop", "restart", "stop", "rollback"):
        pass  # уже в журнале событий попытки; tech_stop дополнительно в аудите
    return resp


class StartFor(BaseModel):
    user_id: int
    scenario_id: str
    variant: Optional[str] = None
    mode: str = "Обучение"


@router.post("/api/staff/start")
def start_for(data: StartFor, user=Depends(need("instructor")), con=Depends(M.get_db)):
    """инструктор запускает упражнение у слушателя своей группы (только учебные режимы)."""
    if not instructs(con, user, data.user_id):
        raise HTTPException(403, "Это слушатель не из ваших групп")
    if data.mode not in TRAIN_MODES:
        raise HTTPException(422, "Инструктор запускает только учебные упражнения; экзамен слушатель начинает сам по назначению")
    ex = active_exam_row(con, data.user_id)
    if ex and ex["status"] == "in_progress":
        raise HTTPException(409, "У слушателя идёт экзамен")
    con.execute("UPDATE attempts SET status = 'abandoned', finished_at = ? WHERE user_id = ? AND status = 'in_progress'",
                (db.now(), data.user_id))
    aid = new_training_attempt(con, user, data.user_id, data.scenario_id, data.variant, data.mode,
                               wanted_random=(data.variant in (None, "", "random")))
    return {"id": aid}


# ---------------------------------------------------------------- назначения

class AssignNew(BaseModel):
    group_id: Optional[int] = None
    user_id: Optional[int] = None
    kind: str = "training"
    scenario_id: Optional[str] = None
    variant: Optional[str] = None
    mode: str = "Обучение"
    note: str = ""
    due: Optional[str] = None
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None


@router.get("/api/staff/assignments")
def assignments_list(user=Depends(need("instructor")), con=Depends(M.get_db)):
    gids = my_group_ids(con, user)
    if not gids:
        return []
    q = ",".join("?" * len(gids))
    rows = con.execute(f"SELECT a.*, g.name AS group_name, u.full_name AS user_name FROM assignments a"
                       f" LEFT JOIN study_groups g ON g.id = a.group_id LEFT JOIN users u ON u.id = a.user_id"
                       f" WHERE a.group_id IN ({q}) OR u.group_id IN ({q}) ORDER BY a.active DESC, a.id DESC", gids + gids).fetchall()
    return [dict(r) for r in rows]


@router.post("/api/staff/assignments")
def assignment_new(data: AssignNew, user=Depends(need("instructor")), con=Depends(M.get_db)):
    if data.kind not in ("training", "exam", "theory"):
        raise HTTPException(422, "Тип назначения: тренировка, практический или теоретический экзамен")
    if bool(data.group_id) == bool(data.user_id):
        raise HTTPException(422, "Выберите группу или одного слушателя")
    if data.group_id and data.group_id not in my_group_ids(con, user):
        raise HTTPException(403, "Это не ваша группа")
    if data.user_id and not instructs(con, user, data.user_id):
        raise HTTPException(403, "Это слушатель не из ваших групп")
    if data.kind == "training":
        if not M.load_scenario(data.scenario_id or ""):
            raise HTTPException(422, "Выберите сценарий")
        if data.mode not in TRAIN_MODES:
            raise HTTPException(422, "Режим тренировки: «Обучение» или «Свободная практика»")
    due = data.due if data.due and re.fullmatch(r"\d{4}-\d{2}-\d{2}", data.due) else None
    st, en = (parse_iso(data.starts_at) if data.starts_at else None), (parse_iso(data.ends_at) if data.ends_at else None)
    if (data.starts_at and not st) or (data.ends_at and not en):
        raise HTTPException(422, "Время указано неверно")
    if st and en and en <= st:
        raise HTTPException(422, "Окончание должно быть позже начала")
    st_s = st.astimezone(timezone.utc).isoformat(timespec="minutes") if st else None
    en_s = en.astimezone(timezone.utc).isoformat(timespec="minutes") if en else None
    cur = con.execute("INSERT INTO assignments (group_id, user_id, kind, scenario_id, variant, mode, note, due, created_by, created_at,"
                      " starts_at, ends_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (data.group_id, data.user_id, data.kind, data.scenario_id if data.kind == "training" else None,
                       (data.variant or None) if data.kind == "training" else None,
                       data.mode if data.kind == "training" else ("Теория" if data.kind == "theory" else EXAM_MODE), data.note[:200], due, user["id"], db.now(), st_s, en_s))
    db.audit(con, user["id"], "assignment_create", f"assignment:{cur.lastrowid}", kind=data.kind,
             scenario=data.scenario_id, group=data.group_id, user=data.user_id, starts_at=st_s, ends_at=en_s)
    return {"id": cur.lastrowid}


@router.post("/api/staff/assignments/{asg}/close")
def assignment_close(asg: int, user=Depends(need("instructor")), con=Depends(M.get_db)):
    a = con.execute("SELECT * FROM assignments WHERE id = ?", (asg,)).fetchone()
    if not a:
        raise HTTPException(404, "Назначение не найдено")
    ok = (a["group_id"] in my_group_ids(con, user)) or (a["user_id"] and instructs(con, user, a["user_id"]))
    if not ok:
        raise HTTPException(403, "Это назначение не ваших групп")
    con.execute("UPDATE assignments SET active = 0 WHERE id = ?", (asg,))
    db.audit(con, user["id"], "assignment_close", f"assignment:{asg}")
    return {"ok": True}


# ---------------------------------------------------------------- групповой отчёт и CSV

def report_attempts(con, gid, mode):
    q = ("SELECT a.*, u.full_name, u.username, u.student_code FROM attempts a JOIN users u ON u.id = a.user_id"
         " WHERE u.group_id = ? AND a.status IN ('finished','tech')")
    if mode == "exam":
        q += " AND a.mode = 'Практ. экзамен'"
    elif mode == "training":
        q += " AND a.mode <> 'Практ. экзамен'"
    return con.execute(q + " ORDER BY a.id", (gid,)).fetchall()


def may_report(con, user, gid):
    return "examiner" in db.roles_of(user) or gid in my_group_ids(con, user)


@router.get("/api/staff/report")
def group_report(group_id: int, mode: str = "all", user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    g = group_or_404(con, group_id)
    if not may_report(con, user, group_id):
        raise HTTPException(403, "Это не ваша группа")
    rows = report_attempts(con, group_id, mode)
    buckets = [["0–59", 0], ["60–79", 0], ["80–89", 0], ["90–100", 0]]
    verdicts, topics, viol, crit, scen, studs = {}, {}, {}, {}, {}, {}
    for att in rows:
        res = M.stored_result(con, att["id"])
        st = studs.setdefault(att["user_id"], {"name": att["full_name"] or att["username"], "n": 0, "totals": [],
                                              "last": None, "exams": set()})
        st["n"] += 1
        if att["exam_id"]:
            st["exams"].add(att["exam_id"])
        if not res:
            verdicts["tech" if att["status"] == "tech" else "missing"] = verdicts.get("tech" if att["status"] == "tech" else "missing", 0) + 1
            continue
        eff = effective(con, att, res)
        tot = eff.get("total")
        dv = (eff.get("decision") or {}).get("value")
        key = dv if dv in ("pass", "fail") else (eff.get("verdict_key") or "review")
        verdicts[key] = verdicts.get(key, 0) + 1
        st["last"] = key
        if tot is not None:
            st["totals"].append(tot)
            buckets[0 if tot < 60 else 1 if tot < 80 else 2 if tot < 90 else 3][1] += 1
        s = scen.setdefault(att["scenario_id"], {"id": att["scenario_id"], "n": 0, "sum": 0, "cnt": 0, "pass": 0})
        s["n"] += 1
        if tot is not None:
            s["sum"] += tot
            s["cnt"] += 1
        if key == "pass":
            s["pass"] += 1
        for it in (eff.get("items") or []) + ((eff.get("voice") or {}).get("items") or []):
            t = topics.setdefault(it["group"], {"group": it["group"], "lost": 0, "max": 0})
            t["max"] += it["points"]
            t["lost"] += it["points"] - it["earned"]
            if it.get("status") in ("fail", "partial"):
                k = (att["scenario_id"], it["title"])
                v = viol.setdefault(k, {"scenario": att["scenario_id"], "title": it["title"], "n": 0, "of": 0})
                v["n"] += 1
        for c in eff.get("critical") or []:
            crit[c["title"]] = crit.get(c["title"], 0) + 1
    for v in viol.values():
        v["of"] = scen[v["scenario"]]["n"]
    top = sorted(topics.values(), key=lambda t: -(t["lost"] / t["max"] if t["max"] else 0))
    for t in top:
        t["pct"] = round(100 * t["lost"] / t["max"]) if t["max"] else 0
    return {
        "group": {"id": g["id"], "name": g["name"]}, "mode": mode, "attempts": len(rows),
        "members": len(group_members(con, group_id)),
        "distribution": [{"label": b[0], "n": b[1]} for b in buckets],
        "verdicts": verdicts, "topics": top,
        "violations": sorted(viol.values(), key=lambda v: (-v["n"], v["title"]))[:12],
        "critical": sorted([{"title": k, "n": n} for k, n in crit.items()], key=lambda x: -x["n"]),
        "scenarios": [{"id": s["id"], "n": s["n"], "avg": round(s["sum"] / s["cnt"]) if s["cnt"] else None,
                       "pass": s["pass"]} for s in sorted(scen.values(), key=lambda s: s["id"])],
        "students": [{"name": s["name"], "n": s["n"], "avg": round(sum(s["totals"]) / len(s["totals"])) if s["totals"] else None,
                      "best": max(s["totals"]) if s["totals"] else None, "last": s["last"], "exams": len(s["exams"])}
                     for s in sorted(studs.values(), key=lambda s: s["name"])],
        "note": "Статистика вопросов теории появится вместе с теоретическим экзаменом. Автоматически вопросы не удаляются.",
    }


@router.get("/api/staff/report.csv")
def group_csv(group_id: int, mode: str = "all", user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    g = group_or_404(con, group_id)
    if not may_report(con, user, group_id):
        raise HTTPException(403, "Это не ваша группа")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["ФИО", "Учебный ID", "Логин", "Группа", "Попытка", "Экзамен", "Задание", "Сценарий", "Вариант", "Режим",
                f"Начало ({settings(con)['tz_name']})", "Начало UTC", "Статус попытки", "Панель", "Речь", "Итого",
                "На проверке", "Критические ошибки", "Машинное заключение", "Подтверждённое решение", "Экзаменатор",
                "Время решения UTC", "Версия решения", "Версия содержания", "Версия программы"])
    for att in report_attempts(con, group_id, mode):
        res = M.stored_result(con, att["id"])
        eff = effective(con, att, res) if res else {}
        d = eff.get("decision") or {}
        w.writerow([att["full_name"], att["student_code"] or "", att["username"], g["name"], att["id"], att["exam_id"] or "",
                    (att["exam_pos"] + 1) if att["exam_pos"] is not None else "", att["scenario_id"], att["variant"] or "",
                    att["mode"], tz_fmt(con, att["started_at"], False), att["started_at"],
                    {"finished": "завершена", "tech": "техническое прерывание"}.get(att["status"], att["status"]),
                    eff.get("earned", ""), eff.get("voice_earned", ""), eff.get("total", ""), eff.get("review_points", ""),
                    "; ".join(c["title"] for c in eff.get("critical") or []),
                    VERDICT_RU.get(eff.get("machine_verdict"), "") if res else "нет оценки",
                    d.get("title", "не утверждено"), d.get("by", ""), d.get("ts", ""), d.get("version", ""),
                    att["content_ver"] or "", APP_VERSION])
    db.audit(con, user["id"], "export_csv", f"group:{group_id}", mode=mode)
    data = "\ufeff" + buf.getvalue()  # BOM: Excel открывает русский текст без «кракозябр»
    fn = f"group_{group_id}_results.csv"
    return Response(data.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{fn}"'})


# ---------------------------------------------------------------- проверка записей экзаменатором

@router.get("/api/review/list")
def review_list(filter: str = "pending", group_id: Optional[int] = None, user=Depends(need("examiner")),
                con=Depends(M.get_db)):
    q = ("SELECT a.*, u.full_name, u.username, g.name AS group_name FROM attempts a JOIN users u ON u.id = a.user_id"
         " LEFT JOIN study_groups g ON g.id = u.group_id WHERE a.status IN ('finished','tech')")
    args = []
    if filter in ("pending", "exam"):
        q += " AND (a.mode = 'Практ. экзамен' OR a.status = 'tech')"
    if group_id:
        q += " AND u.group_id = ?"
        args.append(group_id)
    out = []
    for att in con.execute(q + " ORDER BY a.id DESC LIMIT 300", args).fetchall():
        res = M.stored_result(con, att["id"])
        eff = effective(con, att, res) if res else {}
        d = eff.get("decision")
        pending = (att["status"] == "tech" and not d) or (att["mode"] == EXAM_MODE and not d)
        if filter == "pending" and not pending:
            continue
        if filter == "review" and eff.get("verdict_key") != "review":
            continue
        out.append({"id": att["id"], "user": att["full_name"] or att["username"], "group": att["group_name"],
                    "scenario_id": att["scenario_id"], "variant": att["variant"], "mode": att["mode"],
                    "exam_id": att["exam_id"], "exam_pos": att["exam_pos"], "status": att["status"],
                    "finished_at": att["finished_at"], "total": eff.get("total"), "verdict": eff.get("verdict_key"),
                    "machine": eff.get("machine_verdict"), "review_points": eff.get("review_points"),
                    "critical": len(eff.get("critical") or []), "decision": d, "own": att["user_id"] == user["id"]})
    return out


class Adjust(BaseModel):
    part: str           # panel / voice
    index: int
    points: int
    reason: str


class Decision(BaseModel):
    decision: str       # pass / fail / retake / resume
    reason: str


def review_target(con, user, aid):
    att = get_attempt(con, aid)
    if att["user_id"] == user["id"]:
        raise HTTPException(403, "Свою попытку проверяет другой экзаменатор")
    return att


@router.post("/api/review/attempts/{aid}/adjust")
def review_adjust(aid: int, data: Adjust, user=Depends(need("examiner")), con=Depends(M.get_db)):
    """Ручное исправление балла пункта: причина обязательна, прежнее значение сохраняется."""
    att = review_target(con, user, aid)
    reason = " ".join(data.reason.split())
    if len(reason) < 5:
        raise HTTPException(422, "Укажите причину исправления (не короче 5 символов)")
    res = M.stored_result(con, aid)
    if not res:
        raise HTTPException(409, "У попытки нет машинной оценки")
    eff = effective(con, att, res)
    lst = eff.get("items") if data.part == "panel" else (eff.get("voice") or {}).get("items")
    if not lst or not (0 <= data.index < len(lst)):
        raise HTTPException(422, "Пункт не найден")
    it = lst[data.index]
    if not (0 <= data.points <= it["points"]):
        raise HTTPException(422, f"Балл пункта: от 0 до {it['points']}")
    key = f"{data.part}:{data.index}"
    ver = con.execute("SELECT COUNT(*) FROM reviews WHERE attempt_id = ? AND kind = 'adjust' AND item_key = ?",
                      (aid, key)).fetchone()[0] + 1
    con.execute("INSERT INTO reviews (attempt_id, kind, item_key, old_value, new_value, reason, version, examiner_id, ts)"
                " VALUES (?,?,?,?,?,?,?,?,?)", (aid, "adjust", key, str(it["earned"]), str(data.points), reason, ver,
                                                user["id"], db.now()))
    db.audit(con, user["id"], "review_adjust", f"attempt:{aid}", item=key, title=it["title"], old=it["earned"],
             new=data.points, reason=reason)
    return {"ok": True}


@router.post("/api/review/attempts/{aid}/decision")
def review_decision(aid: int, data: Decision, user=Depends(need("examiner")), con=Depends(M.get_db)):
    """Утверждение результата: фиксируются личность, время и версия решения; изменение — с причиной."""
    att = review_target(con, user, aid)
    if data.decision not in DECISIONS:
        raise HTTPException(422, "Неизвестное решение")
    reason = " ".join(data.reason.split())
    if len(reason) < 3:
        raise HTTPException(422, "Укажите основание решения")
    if data.decision == "resume" and att["status"] != "tech":
        raise HTTPException(422, "Возобновить можно только попытку с техническим прерыванием")
    if data.decision in ("pass", "fail") and att["status"] == "tech":
        raise HTTPException(422, "Попытка прервана технически: выберите «Возобновить» или «Новая попытка»")
    prev = last_decision(con, aid)
    ver = (prev["version"] + 1) if prev else 1
    con.execute("INSERT INTO reviews (attempt_id, kind, item_key, old_value, new_value, reason, version, examiner_id, ts)"
                " VALUES (?,?,?,?,?,?,?,?,?)", (aid, "decision", None, prev["new_value"] if prev else None, data.decision,
                                                reason, ver, user["id"], db.now()))
    if data.decision == "resume":  # ТЗ EX06: возобновление после технического сбоя, оставшееся время экзамена сохраняется
        con.execute("UPDATE attempts SET status = 'in_progress', finished_at = NULL, paused = 0 WHERE id = ?", (aid,))
        staff_event(con, aid, user["id"], "exam_resume", f"Экзаменатор {name_of(con, user['id'])}: попытка возобновлена — {reason}")
        if att["exam_id"]:
            ex = con.execute("SELECT * FROM exams WHERE id = ?", (att["exam_id"],)).fetchone()
            if ex and ex["status"] == "tech" and ex["tech_at"]:
                shift = datetime.now(timezone.utc) - datetime.fromisoformat(ex["tech_at"])
                started = (datetime.fromisoformat(ex["started_at"]) + shift).isoformat(timespec="seconds")
                con.execute("UPDATE exams SET status = 'in_progress', started_at = ?, tech_at = NULL WHERE id = ?",
                            (started, ex["id"]))
    elif data.decision == "retake" and att["status"] == "tech" and att["exam_id"]:
        con.execute("UPDATE exams SET status = 'abandoned', finished_at = ? WHERE id = ? AND status = 'tech'",
                    (db.now(), att["exam_id"]))
        # экзамен с решением «новая попытка» не считается использованным назначением
    db.audit(con, user["id"], "review_decision", f"attempt:{aid}", decision=data.decision, version=ver,
             previous=prev["new_value"] if prev else None, reason=reason)
    return {"ok": True, "version": ver}


def audio_path(con, user, event_id):
    e = con.execute("SELECT * FROM attempt_events WHERE id = ? AND code = 'speech'", (event_id,)).fetchone()
    if not e:
        raise HTTPException(404, "Запись не найдена")
    att = get_attempt(con, e["attempt_id"])
    if not can_view(con, user, att):
        raise HTTPException(403, "Нет доступа к записи")
    d = jl(e["data"])
    if not d.get("file") or d.get("audio_deleted"):
        raise HTTPException(404, "Аудио удалено по сроку хранения или не сохранялось")
    p = (BASE / d["file"]).resolve()
    if M.AUDIO_DIR.resolve() not in p.parents or not p.exists():  # ТЗ SEC02: только файлы из папки audio
        raise HTTPException(404, "Файл записи не найден")
    return p, att


@router.get("/api/review/audio/{event_id}")
def review_audio(event_id: int, user=Depends(need("instructor", "examiner")), con=Depends(M.get_db)):
    """Прослушивание записи: только сотрудникам с доступом к попытке; прямых ссылок на файлы нет."""
    p, _ = audio_path(con, user, event_id)
    mt = "audio/ogg" if p.suffix == ".ogg" else "audio/mp4" if p.suffix == ".mp4" else "audio/webm"
    return FileResponse(p, media_type=mt)


@router.get("/api/audit")
def audit_list(limit: int = 300, action: str = "", user=Depends(need("admin", "examiner")), con=Depends(M.get_db)):
    """Журнал изменений. Удалить запись из журнала нельзя ни одной ролью."""
    q, args = "SELECT * FROM audit", []
    if action:
        q += " WHERE action LIKE ?"
        args.append(action + "%")
    rows = con.execute(q + " ORDER BY id DESC LIMIT ?", args + [max(1, min(limit, 2000))]).fetchall()
    return [{**dict(r), "actor": name_of(con, r["actor_id"]) if r["actor_id"] else "система",
             "details": jl(r["details"])} for r in rows]


# ---------------------------------------------------------------- протокол и архив доказательств

_MODEL_ID = {}


def speech_model_id():
    if "v" not in _MODEL_ID:
        eng = BASE / "engine"
        try:
            cfg = hashlib.sha256((eng / "config.json").read_bytes()).hexdigest()[:10]
            size = (eng / "model.bin").stat().st_size / 1048576
            _MODEL_ID["v"] = f"faster-whisper, папка engine (model.bin {size:.1f} МБ, config #{cfg})"
        except OSError:
            _MODEL_ID["v"] = "модель распознавания не установлена (папка engine)"
    return _MODEL_ID["v"]


def tech_events(con, aid):
    return [dict(r) for r in con.execute(
        "SELECT id, ts, text, code, actor_id FROM attempt_events WHERE attempt_id = ? AND (code IN ('focus_lost','focus_back',"
        "'conn_restored','window_close','mic_fail','tech_stop','exam_resume') OR actor_id IS NOT NULL) ORDER BY id", (aid,))]


def protocol_blocks(con, viewer, atts, exam=None, full=True):
    """Протокол как список блоков; из него собираются PDF (reportlab) или HTML для печати."""
    st = settings(con)
    owner = user_brief(con, atts[0]["user_id"])
    B = [("title", f"{st.get('brand')} · Протокол учебной оценки"),
         ("small", "Протокол является результатом учебной оценки Marine Bolashak на тренажёре MB-VHF-DSC. Он не является "
                   "дипломом или свидетельством радиооператора и не заменяет государственный документ.")]
    first = atts[0]
    when = exam["started_at"] if exam else first["started_at"]
    kv = [("ФИО", owner["full_name"] or "—"), ("Учебный идентификатор", owner["student_code"] or f"логин {owner['username']}"),
          ("Группа", owner["group_name"] or "—"), ("Дата и время начала", tz_fmt(con, when)),
          ("Часовой пояс отображения", st.get("tz_name")),
          ("Экзамен" if exam else "Попытка", f"№{exam['id']} (попытки " + ", ".join(f"№{a['id']}" for a in atts) + ")"
           if exam else f"№{first['id']}"),
          ("Режим", first["mode"]), ("Версия программы", APP_VERSION), ("Профиль радиостанции", STATION_PROFILE),
          ("Версия банка и вопросов", "теоретический экзамен в этой версии не проводится"),
          ("Версии сценариев и рубрик", "; ".join(a["content_ver"] or f"{a['scenario_id']}: не записана (попытка до версии 14)"
                                                   for a in atts)),
          ("Речевая модель", f"оценка речи {voice_rules.VERSION}; распознавание: {speech_model_id()}"),
          ("Профиль экзамена (параметры)", (lambda ex: f"версия {ex['profile_ver']}: {int(ex['duration_s']) // 60} мин, проходной балл {ex['pass_score']} из 100"
                                           if ex and ex["profile_ver"] else "базовый (40 мин, 80 из 100)")(exam)) if exam else ("Профиль экзамена", "не применяется (тренировка)"),
          ("Сформирован", tz_fmt(con, db.now()) + f", {name_of(con, viewer['id'])}")]
    if exam and exam["assignment_id"]:
        asg = con.execute("SELECT starts_at, ends_at FROM assignments WHERE id = ?", (exam["assignment_id"],)).fetchone()
        if asg and (asg["starts_at"] or asg["ends_at"]):
            kv.insert(4, ("Назначенное время экзамена", (fmt_local(con, asg["starts_at"]) if asg["starts_at"] else "—") + " — "
                          + (fmt_local(con, asg["ends_at"]) if asg["ends_at"] else "—") + " (Астана); начат в срок: "
                          + ("да" if window_state({"starts_at": asg["starts_at"], "ends_at": asg["ends_at"]}) != "future" and
                             not (asg["ends_at"] and parse_iso(exam["started_at"]) and parse_iso(exam["started_at"]) > parse_iso(asg["ends_at"])) else "нет")))
    B.append(("kv", kv))
    B.append(("h", "Теоретическая часть"))
    try:  # версия 16: балл теории из теоретического модуля
        tr = con.execute("SELECT * FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status IN ('finished','timeout') ORDER BY id DESC LIMIT 1",
                         (exam["user_id"] if exam else first["user_id"],)).fetchone()
    except Exception:
        tr = None
    if tr:
        B.append(("p", f"Балл теории: {tr['score']} из {tr['n']} (попытка №{tr['id']}, {tz_fmt(con, tr['finished_at'])}); "
                       + ("ЗАЧТЕНО" if tr["passed"] else "НЕ ЗАЧТЕНО") + f", зачёт от {tr['pass_score']}. Подробный протокол теории выгружается отдельно."))
    else:
        B.append(("p", "Балл теории: теоретический экзамен не сдавался."))
    if exam:
        summ = M.exam_summary(con, exam)
        B.append(("h", f"Итог практического экзамена (машинный): {summ['overall']}"))
        B.append(("small", summ["note"]))
    for a in atts:
        res = M.stored_result(con, a["id"])
        title = (f"Задание {a['exam_pos'] + 1}: " if a["exam_pos"] is not None else "") + f"сценарий {a['scenario_id']}" \
                + (f", вариант {a['variant']}" if a["variant"] else "")
        B.append(("h", title))
        if not res:
            B.append(("p", "Оценки нет: " + ("техническое прерывание — " + (a["tech_reason"] or "") if a["status"] == "tech"
                                             else "попытка не завершена.")))
        else:
            eff = effective(con, a, res)
            tot = eff.get("total")
            B.append(("kv", [("Баллы", (f"{tot} из {eff.get('total_max', 100)}" if tot is not None else "—")
                              + f" (панель {eff.get('earned')} из {eff.get('max_auto')}"
                              + (f", речь {eff.get('voice_earned')} из {(eff.get('voice') or {}).get('max')}" if eff.get("voice") else "")
                              + (f", на проверке {eff.get('review_points')}" if eff.get("review_points") else "") + ")"),
                             ("Критические ошибки", "; ".join(c["title"] for c in eff.get("critical") or []) or "нет"),
                             ("Машинное заключение", res.get("verdict") or VERDICT_RU.get(res.get("verdict_key"), "—")),
                             ("Подтверждённое решение", (lambda d: f"{d['title']} — {d['by']}, {tz_fmt(con, d['ts'])}, версия {d['version']}. "
                                                         f"Основание: {d['reason']}" if d else "не утверждено экзаменатором")(eff.get("decision")))]))
            if full or settings(con).get("listener_feedback") == "full" or a["mode"] != EXAM_MODE:
                rows = []
                for i, it in enumerate(eff.get("items") or []):
                    rows.append([it["group"], it["title"], str(it["points"]),
                                 str(it.get("machine_earned", it["earned"])), str(it["earned"]), it.get("note") or ""])
                for it in (eff.get("voice") or {}).get("items") or []:
                    ev = it.get("note") or ""
                    if it.get("said"):
                        ev += " Сказано: «" + "»; «".join(it["said"][:2]) + "»"
                    if it.get("found"):
                        ev += " Найдено: " + str(it["found"])
                    rows.append([it["group"], it["title"], str(it["points"]),
                                 str(it.get("machine_earned", it["earned"])) + ("?" if it.get("status") == "review" and "machine_earned" not in it else ""),
                                 str(it["earned"]), ev])
                for c in eff.get("critical") or []:
                    rows.append(["Критическая ошибка", c["title"], "—", "незачёт", "незачёт", c.get("note") or ""])
                B.append(("table", ["Раздел", "Критерий", "Макс", "Машина", "Итог", "Основание и доказательство"], rows,
                          [66, 112, 34, 44, 34, 220]))
            adj = [r for r in review_rows(con, a["id"])]
            if adj:
                B.append(("p", "Ручные исправления и решения экзаменатора (история сохраняется):"))
                B.append(("table", ["Время", "Экзаменатор", "Что", "Было", "Стало", "Причина"],
                          [[tz_fmt(con, r["ts"], False), r["examiner"], ("пункт " + r["item_key"]) if r["kind"] == "adjust"
                            else f"решение, версия {r['version']}", r["old_value"] or "—",
                            DECISIONS.get(r["new_value"], r["new_value"]), r["reason"]] for r in adj],
                          [70, 80, 70, 45, 75, 170]))
        te = tech_events(con, a["id"])
        B.append(("p", "Технические события и действия сотрудников:"
                  if te else "Технических событий и вмешательств сотрудников нет."))
        if te:
            B.append(("table", ["Время", "Событие", "Автор"], [[tz_fmt(con, e["ts"], False), e["text"],
                                                                 name_of(con, e["actor_id"]) if e["actor_id"] else "слушатель/система"]
                                                                for e in te], [95, 300, 115]))
        if full:
            B.append(("p", "Хронология попытки: кнопки, меню, каналы, мощность, PTT, DSC, реплики, действия инструктора."))
            rows = []
            for n, e in enumerate(con.execute("SELECT * FROM attempt_events WHERE attempt_id = ? ORDER BY id", (a["id"],)), 1):
                rows.append([str(n), tz_fmt(con, e["ts"], False)[11:19], e["ts"][11:19], str(e["channel"] or ""),
                             e["text"] + (" [отменено возвратом]" if e["voided"] else ""),
                             name_of(con, e["actor_id"]) if e["actor_id"] else ""])
            B.append(("table", ["№", "Местн.", "UTC", "CH", "Событие", "Автор"], rows, [22, 45, 45, 25, 288, 85]))
    return B


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def blocks_html(B):
    h = ['<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>Протокол</title><style>'
         'body{font:12px/1.4 Arial,sans-serif;margin:20px;color:#000}h1{font-size:18px}h2{font-size:14px;margin:14px 0 4px}'
         'table{border-collapse:collapse;width:100%;margin:4px 0}td,th{border:1px solid #888;padding:2px 4px;vertical-align:top;text-align:left}'
         '.s{color:#444;font-size:11px}</style></head><body>']
    for b in B:
        if b[0] == "title":
            h.append(f"<h1>{_esc(b[1])}</h1>")
        elif b[0] == "h":
            h.append(f"<h2>{_esc(b[1])}</h2>")
        elif b[0] == "p":
            h.append(f"<p>{_esc(b[1])}</p>")
        elif b[0] == "small":
            h.append(f'<p class="s">{_esc(b[1])}</p>')
        elif b[0] == "kv":
            h.append("<table>" + "".join(f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>" for k, v in b[1]) + "</table>")
        elif b[0] == "table":
            h.append("<table><tr>" + "".join(f"<th>{_esc(x)}</th>" for x in b[1]) + "</tr>"
                     + "".join("<tr>" + "".join(f"<td>{_esc(x)}</td>" for x in r) + "</tr>" for r in b[2]) + "</table>")
    h.append("</body></html>")
    return "".join(h)


def _font():
    """Шрифт с кириллицей: из папки fonts проекта, затем Arial из Windows, затем DejaVu из Linux."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "MB" in pdfmetrics.getRegisteredFontNames():
        return "MB", "MB-Bold"
    pairs = [(BASE / "fonts" / "DejaVuSans.ttf", BASE / "fonts" / "DejaVuSans-Bold.ttf"),
             (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
             (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))]
    for reg, bold in pairs:
        if reg.exists():
            pdfmetrics.registerFont(TTFont("MB", str(reg)))
            pdfmetrics.registerFont(TTFont("MB-Bold", str(bold if bold.exists() else reg)))
            return "MB", "MB-Bold"
    raise RuntimeError("не найден шрифт с кириллицей (положите DejaVuSans.ttf в папку fonts)")


def blocks_pdf(B) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    f, fb = _font()
    sty = {"title": ParagraphStyle("t", fontName=fb, fontSize=14, leading=18, spaceAfter=4),
           "h": ParagraphStyle("h", fontName=fb, fontSize=11, leading=14, spaceBefore=8, spaceAfter=3),
           "p": ParagraphStyle("p", fontName=f, fontSize=9, leading=12, spaceAfter=3),
           "small": ParagraphStyle("s", fontName=f, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444")),
           "cell": ParagraphStyle("c", fontName=f, fontSize=7.5, leading=9),
           "cellb": ParagraphStyle("cb", fontName=fb, fontSize=7.5, leading=9)}
    story = []
    W = 180 * mm
    for b in B:
        if b[0] in ("title", "h", "p", "small"):
            story.append(Paragraph(_esc(b[1]), sty[b[0]]))
        else:
            if b[0] == "kv":
                data = [[Paragraph(_esc(k), sty["cellb"]), Paragraph(_esc(v), sty["cell"])] for k, v in b[1]]
                widths = [48 * mm, W - 48 * mm]
            else:
                data = [[Paragraph(_esc(x), sty["cellb"]) for x in b[1]]] + \
                       [[Paragraph(_esc(x), sty["cell"]) for x in r] for r in b[2]]
                tot = sum(b[3])
                widths = [W * x / tot for x in b[3]]
            t = Table(data, colWidths=widths, repeatRows=1 if b[0] == "table" else 0)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("BACKGROUND", (0, 0), (-1, 0 if b[0] == "table" else -1),
                                    colors.HexColor("#eeeeee") if b[0] == "table" else colors.white)]))
            story += [t, Spacer(1, 3)]
    buf = io.BytesIO()

    def foot(canvas, doc):
        canvas.setFont(f, 7)
        canvas.drawString(15 * mm, 8 * mm, f"MARINE BOLASHAK · MB-VHF-DSC {APP_VERSION} · учебная оценка, не диплом радиооператора · стр. {doc.page}")
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
                      title="Протокол учебной оценки").build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


def render_protocol(B, fname):
    """PDF, если установлен reportlab; иначе HTML для печати в PDF из браузера."""
    try:
        return Response(blocks_pdf(B), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.pdf"'})
    except ImportError:
        return Response(blocks_html(B).encode("utf-8"), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.html"', "X-Protocol-Format": "html"})


def protocol_access(con, user, att):
    """Слушатель — свой разрешённый отчёт; инструктор своих групп и экзаменатор — полный разбор."""
    if not can_view(con, user, att):
        raise HTTPException(403, "Нет доступа к протоколу")
    return att["user_id"] != user["id"] or bool(db.roles_of(user) & {"examiner"})


@router.get("/api/protocol/attempt/{aid}")
def protocol_attempt(aid: int, user=Depends(M.current_user), con=Depends(M.get_db)):
    att = get_attempt(con, aid)
    full = protocol_access(con, user, att)
    if att["status"] == "in_progress":
        raise HTTPException(409, "Попытка ещё идёт")
    if att["exam_id"]:
        return protocol_exam(att["exam_id"], user, con)
    db.audit(con, user["id"], "export_protocol", f"attempt:{aid}", full=full)
    return render_protocol(protocol_blocks(con, user, [att], None, full), f"protocol_attempt_{aid}")


@router.get("/api/protocol/exam/{eid}")
def protocol_exam(eid: int, user=Depends(M.current_user), con=Depends(M.get_db)):
    ex = con.execute("SELECT * FROM exams WHERE id = ?", (eid,)).fetchone()
    if not ex:
        raise HTTPException(404, "Экзамен не найден")
    atts = con.execute("SELECT * FROM attempts WHERE exam_id = ? ORDER BY exam_pos, id", (eid,)).fetchall()
    if not atts:
        raise HTTPException(404, "В экзамене нет заданий")
    full = protocol_access(con, user, atts[0])
    db.audit(con, user["id"], "export_protocol", f"exam:{eid}", full=full)
    return render_protocol(protocol_blocks(con, user, list(atts), ex, full), f"protocol_exam_{eid}")


@router.get("/api/review/attempts/{aid}/evidence")
def evidence_zip(aid: int, user=Depends(need("examiner")), con=Depends(M.get_db)):
    """Архив доказательств: аудио, журнал, результат, решения и манифест версий с контрольными суммами."""
    att = get_attempt(con, aid)
    files = {}
    evs = [dict(r) for r in con.execute("SELECT * FROM attempt_events WHERE attempt_id = ? ORDER BY id", (aid,))]
    for e in evs:
        e["actor"] = name_of(con, e["actor_id"]) if e["actor_id"] else None
    files["events.json"] = json.dumps(evs, ensure_ascii=False, indent=1).encode("utf-8")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["id", "время UTC", "время браузера", "канал", "код", "событие", "автор", "отменено"])
    for e in evs:
        w.writerow([e["id"], e["ts"], e["client_ts"] or "", e["channel"] or "", e["code"] or "", e["text"], e["actor"] or "",
                    "да" if e["voided"] else ""])
    files["events.csv"] = ("\ufeff" + buf.getvalue()).encode("utf-8")
    res = M.stored_result(con, aid)
    files["result_machine.json"] = json.dumps(res, ensure_ascii=False, indent=1).encode("utf-8")
    if res:
        files["result_effective.json"] = json.dumps(effective(con, att, res), ensure_ascii=False, indent=1).encode("utf-8")
    files["reviews.json"] = json.dumps(review_rows(con, aid), ensure_ascii=False, indent=1).encode("utf-8")
    card = con.execute("SELECT body FROM content_versions WHERE ver = ?", (att["content_ver"],)).fetchone() if att["content_ver"] else None
    if card:
        files["scenario_card.json"] = card["body"].encode("utf-8")
    B = protocol_blocks(con, user, [att], None, True)
    try:
        files["protocol.pdf"] = blocks_pdf(B)
    except ImportError:
        files["protocol.html"] = blocks_html(B).encode("utf-8")
    for e in evs:
        if e["code"] == "speech":
            d = jl(e["data"])
            p = (BASE / d["file"]) if d.get("file") else None
            if p and p.exists() and not d.get("audio_deleted"):
                files[f"audio/{e['id']}_{p.name}"] = p.read_bytes()
    manifest = {"program": "MB-VHF-DSC", "app_version": APP_VERSION, "attempt": aid, "exam": att["exam_id"],
                "listener": user_brief(con, att["user_id"]), "scenario": att["scenario_id"], "variant": att["variant"],
                "content_version": att["content_ver"], "voice_rules": voice_rules.VERSION, "speech_model": speech_model_id(),
                "station_profile": STATION_PROFILE, "generated_at": db.now(), "generated_by": name_of(con, user["id"]),
                "files": [{"name": n, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in files.items()]}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    db.audit(con, user["id"], "export_evidence", f"attempt:{aid}", files=len(files))
    return Response(out.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="evidence_attempt_{aid}.zip"'})


@router.get("/api/my/results")
def my_results(user=Depends(M.current_user), con=Depends(M.get_db)):
    """Вкладка «Результаты»: свои попытки и экзамены с итогом и решением экзаменатора."""
    out = []
    for a in con.execute("SELECT * FROM attempts WHERE user_id = ? AND status <> 'in_progress' ORDER BY id DESC LIMIT 100",
                         (user["id"],)).fetchall():
        res = M.stored_result(con, a["id"])
        eff = effective(con, a, res) if res else {}
        out.append({"id": a["id"], "scenario_id": a["scenario_id"], "variant": a["variant"], "mode": a["mode"],
                    "status": a["status"], "started_at": a["started_at"], "exam_id": a["exam_id"], "exam_pos": a["exam_pos"],
                    "total": eff.get("total"), "earned": eff.get("earned"), "verdict": eff.get("verdict_key"),
                    "critical": [c["title"] for c in eff.get("critical") or []], "decision": eff.get("decision")})
    exams = []
    for ex in con.execute("SELECT * FROM exams WHERE user_id = ? AND status NOT IN ('in_progress','abandoned') ORDER BY id DESC",
                          (user["id"],)).fetchall():
        s = M.exam_summary(con, ex) if ex["status"] != "tech" else {"overall": "Техническое прерывание"}
        exams.append({"id": ex["id"], "status": ex["status"], "started_at": ex["started_at"], "overall": s["overall"]})
    return {"attempts": out, "exams": exams, "theory": None}


# ---------------------------------------------------------------- администрирование

class UserNew(BaseModel):
    username: str
    full_name: str
    password: str
    roles: List[str] = ["listener"]
    group_id: Optional[int] = None
    student_code: str = ""


class UserEdit(BaseModel):
    full_name: Optional[str] = None
    roles: Optional[List[str]] = None
    group_id: Optional[int] = None
    clear_group: bool = False
    active: Optional[bool] = None
    student_code: Optional[str] = None
    password: Optional[str] = None


def admins_left(con, except_id):
    n = 0
    for u in con.execute("SELECT * FROM users WHERE active = 1 AND id <> ?", (except_id,)):
        if "admin" in db.roles_of(u):
            n += 1
    return n


def check_name_unique(con, full_name, except_id=None):
    key = M.name_key(full_name)
    for row in con.execute("SELECT id, full_name FROM users WHERE full_name <> ''"):
        if row["id"] != except_id and M.name_key(row["full_name"]) == key:
            raise HTTPException(409, "Пользователь с таким ФИО уже есть")


@router.get("/api/admin/users")
def admin_users(user=Depends(need("admin")), con=Depends(M.get_db)):
    out = []
    for u in con.execute("SELECT u.*, g.name AS group_name FROM users u LEFT JOIN study_groups g ON g.id = u.group_id ORDER BY u.id"):
        last = con.execute("SELECT MAX(COALESCE(last_seen, created_at)) FROM sessions WHERE user_id = ?", (u["id"],)).fetchone()[0]
        out.append({"id": u["id"], "username": u["username"], "full_name": u["full_name"], "roles": sorted(db.roles_of(u)),
                    "group_id": u["group_id"], "group": u["group_name"], "active": bool(u["active"]),
                    "student_code": u["student_code"] or "", "created_at": u["created_at"], "last_seen": last,
                    "must_change": bool(u["must_change"]), **admin_extra(con, u)})
    return out


def admin_extra(con, u):
    import admin  # версия 15: блокировка входа, открытые сеансы, уведомление о ПД (без результатов)
    return admin.account_extra(con, u)


@router.post("/api/admin/users")
def admin_user_new(data: UserNew, user=Depends(need("admin")), con=Depends(M.get_db)):
    username = data.username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        raise HTTPException(422, "Логин: 3–32 символа, латиница, цифры и _ . -")
    if len(data.password) < 6:
        raise HTTPException(422, "Пароль должен быть не короче 6 символов")
    full_name = " ".join(data.full_name.split())[:100]
    if len(full_name) < 3:
        raise HTTPException(422, "Укажите ФИО (не короче 3 символов)")
    roles = [r for r in db.ROLES if r in data.roles]
    if not roles:
        raise HTTPException(422, "Назначьте хотя бы одну роль")
    if con.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone():
        raise HTTPException(409, "Такой логин уже занят")
    check_name_unique(con, full_name)
    if data.group_id:
        group_or_404(con, data.group_id)
    salt, h = db.hash_password(data.password)
    cur = con.execute("INSERT INTO users (username, full_name, password_salt, password_hash, role, roles, group_id, student_code,"
                      " created_at, must_change) VALUES (?,?,?,?,?,?,?,?,?,1)",
                      (username, full_name, salt, h, roles[0], ",".join(roles), data.group_id if "listener" in roles else None,
                       data.student_code.strip()[:40] or None, db.now()))
    db.audit(con, user["id"], "user_create", f"user:{cur.lastrowid}", username=username, roles=roles, group=data.group_id)
    return {"id": cur.lastrowid}


@router.patch("/api/admin/users/{uid}")
def admin_user_edit(uid: int, data: UserEdit, user=Depends(need("admin")), con=Depends(M.get_db)):
    u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    before = {"full_name": u["full_name"], "roles": sorted(db.roles_of(u)), "group_id": u["group_id"],
              "active": bool(u["active"]), "student_code": u["student_code"]}
    after = dict(before)
    if data.full_name is not None:
        fn = " ".join(data.full_name.split())[:100]
        if len(fn) < 3:
            raise HTTPException(422, "ФИО не короче 3 символов")
        check_name_unique(con, fn, uid)
        after["full_name"] = fn
    if data.roles is not None:
        roles = [r for r in db.ROLES if r in data.roles]
        if not roles:
            raise HTTPException(422, "Назначьте хотя бы одну роль")
        if "admin" in before["roles"] and "admin" not in roles and not admins_left(con, uid):
            raise HTTPException(409, "Нельзя снять роль с последнего администратора")
        after["roles"] = roles
    if data.clear_group:
        after["group_id"] = None
    elif data.group_id is not None:
        group_or_404(con, data.group_id)
        after["group_id"] = data.group_id
    if data.active is not None:
        if not data.active and "admin" in before["roles"] and not admins_left(con, uid):
            raise HTTPException(409, "Нельзя отключить последнего администратора")
        after["active"] = data.active
    if data.student_code is not None:
        after["student_code"] = data.student_code.strip()[:40] or None
    con.execute("UPDATE users SET full_name = ?, roles = ?, role = ?, group_id = ?, active = ?, student_code = ? WHERE id = ?",
                (after["full_name"], ",".join(after["roles"]), after["roles"][0], after["group_id"], 1 if after["active"] else 0,
                 after["student_code"], uid))
    if not after["active"]:
        con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    changed = {k: [before[k], after[k]] for k in before if before[k] != after[k]}
    if data.password:
        if len(data.password) < 6:
            raise HTTPException(422, "Пароль должен быть не короче 6 символов")
        salt, h = db.hash_password(data.password)
        con.execute("UPDATE users SET password_salt = ?, password_hash = ?, must_change = 1 WHERE id = ?", (salt, h, uid))
        con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        changed["password"] = "сброшен администратором"
    if changed:
        db.audit(con, user["id"], "user_edit", f"user:{uid}", username=u["username"], changes=changed)
    return {"ok": True}


class GroupEdit(BaseModel):
    name: Optional[str] = None
    note: Optional[str] = None
    archived: Optional[bool] = None
    staff: Optional[List[int]] = None


@router.patch("/api/admin/groups/{gid}")
def admin_group_edit(gid: int, data: GroupEdit, user=Depends(need("admin")), con=Depends(M.get_db)):
    g = group_or_404(con, gid)
    ch = {}
    if data.name is not None:
        name = " ".join(data.name.split())[:60]
        if len(name) < 2:
            raise HTTPException(422, "Название группы: не короче 2 символов")
        try:
            con.execute("UPDATE study_groups SET name = ? WHERE id = ?", (name, gid))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Группа с таким названием уже есть")
        ch["name"] = [g["name"], name]
    if data.note is not None:
        con.execute("UPDATE study_groups SET note = ? WHERE id = ?", (data.note[:200], gid))
    if data.archived is not None:
        con.execute("UPDATE study_groups SET archived = ? WHERE id = ?", (1 if data.archived else 0, gid))
        ch["archived"] = data.archived
    if data.staff is not None:
        old = [r["user_id"] for r in con.execute("SELECT user_id FROM group_staff WHERE group_id = ?", (gid,))]
        for uid in data.staff:
            u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            if not u or "instructor" not in db.roles_of(u):
                raise HTTPException(422, "Назначить на группу можно только инструктора")
        con.execute("DELETE FROM group_staff WHERE group_id = ?", (gid,))
        for uid in data.staff:
            con.execute("INSERT OR IGNORE INTO group_staff (group_id, user_id) VALUES (?,?)", (gid, uid))
        ch["staff"] = [old, data.staff]
    db.audit(con, user["id"], "group_edit", f"group:{gid}", changes=ch)
    return {"ok": True}


SETTING_KEYS = {"allow_register": ("0", "1"), "exam_requires_assignment": ("0", "1"), "listener_feedback": ("full", "summary")}
SETTING_INTS = {"session_hours": (1, 72), "tz_offset": (-12, 14), "retention_audio_days": (1, 3650),
                "retention_protocol_days": (1, 7300), "retention_logs_days": (1, 3650),
                # версия 15
                "retention_answers_days": (1, 7300), "login_max_fails": (3, 20), "login_lock_minutes": (1, 1440),
                "min_free_mb": (100, 1000000)}


@router.get("/api/admin/settings")
def admin_settings(user=Depends(need("admin")), con=Depends(M.get_db)):
    return settings(con)


@router.put("/api/admin/settings")
def admin_settings_put(data: dict, user=Depends(need("admin")), con=Depends(M.get_db)):
    old = settings(con)
    ch = {}
    for k, v in data.items():
        v = str(v).strip()
        if k in SETTING_KEYS:
            if v not in SETTING_KEYS[k]:
                raise HTTPException(422, f"Недопустимое значение {k}")
        elif k in SETTING_INTS:
            try:
                n = int(float(v))
            except ValueError:
                raise HTTPException(422, f"{k}: нужно число")
            lo, hi = SETTING_INTS[k]
            if not lo <= n <= hi:
                raise HTTPException(422, f"{k}: от {lo} до {hi}")
            v = str(n)
        elif k in ("tz_name", "brand"):
            v = v[:40]
            if not v:
                raise HTTPException(422, f"{k}: пустое значение")
        elif k == "tts_voice":  # голос станции: имя голоса браузера, пусто — автоматически
            v = " ".join(v.split())[:120]
        elif k == "contacts":  # версия 15: контактные данные центра, могут быть пустыми
            v = " ".join(v.split())[:200]
        else:
            continue
        if old.get(k) != v:
            con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", (k, v))
            ch[k] = [old.get(k), v]
    if ch:
        db.audit(con, user["id"], "settings_change", "settings", changes=ch)
    return settings(con)


@router.post("/api/admin/backup")
def admin_backup(user=Depends(need("admin")), con=Depends(M.get_db)):
    """Резервная копия базы с контрольной суммой для проверки целостности."""
    BACKUP_DIR.mkdir(exist_ok=True)
    name = "journal_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + ".db"
    dst = sqlite3.connect(BACKUP_DIR / name)
    con.commit()
    con.backup(dst)
    dst.close()
    digest = hashlib.sha256((BACKUP_DIR / name).read_bytes()).hexdigest()
    (BACKUP_DIR / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="utf-8")
    db.audit(con, user["id"], "backup_create", name, sha256=digest)
    return {"name": name, "sha256": digest}


@router.get("/api/admin/backups")
def admin_backups(user=Depends(need("admin"))):
    out = []
    if BACKUP_DIR.exists():
        for p in sorted(BACKUP_DIR.glob("journal_*.db"), reverse=True):
            sf = p.with_name(p.name + ".sha256")
            want = sf.read_text(encoding="utf-8").split()[0] if sf.exists() else None
            ok = want == hashlib.sha256(p.read_bytes()).hexdigest() if want else None
            out.append({"name": p.name, "bytes": p.stat().st_size, "intact": ok})
    return out


def retention_candidates(con):
    """Аудио старше срока хранения, кроме доказательств действующей проверки:
    экзамен без утверждённого решения и попытки с техническим прерыванием не трогаются."""
    days = int(settings(con).get("retention_audio_days") or 365)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    out, kept = [], 0
    for e in con.execute("SELECT e.id, e.data, a.id AS aid, a.mode, a.status FROM attempt_events e JOIN attempts a ON a.id = e.attempt_id"
                         " WHERE e.code = 'speech' AND e.ts < ?", (cutoff,)):
        d = jl(e["data"])
        if not d.get("file") or d.get("audio_deleted"):
            continue
        if e["status"] in ("tech", "in_progress") or (e["mode"] == EXAM_MODE and not last_decision(con, e["aid"])):
            kept += 1
            continue
        out.append((e["id"], d))
    return days, out, kept


@router.get("/api/admin/retention")
def admin_retention(user=Depends(need("admin")), con=Depends(M.get_db)):
    days, cand, kept = retention_candidates(con)
    return {"days": days, "to_delete": len(cand), "protected": kept}


@router.post("/api/admin/retention/apply")
def admin_retention_apply(user=Depends(need("admin")), con=Depends(M.get_db)):
    days, cand, kept = retention_candidates(con)
    n = 0
    for eid, d in cand:
        p = (BASE / d["file"]).resolve()
        if M.AUDIO_DIR.resolve() in p.parents and p.exists():
            p.unlink()
            n += 1
        d["audio_deleted"] = db.now()
        con.execute("UPDATE attempt_events SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), eid))
    db.audit(con, user["id"], "retention_audio", "audio", days=days, deleted=n, protected=kept)
    return {"deleted": n, "protected": kept}


# ---------------------------------------------------------------- «Обучение» и «Справка» (раздел 4.2.2)

def _content(name):
    p = CONTENT_DIR / name
    if not p.exists():
        raise HTTPException(404, f"Нет файла content/{name}")
    return json.loads(p.read_text(encoding="utf-8"))


def in_exam(con, user) -> bool:
    ex = active_exam_row(con, user["id"])
    if ex and ex["status"] == "in_progress":
        return True
    try:  # версия 16: во время теоретического экзамена учебные ответы тоже недоступны
        return bool(con.execute("SELECT 1 FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status = 'in_progress'", (user["id"],)).fetchone())
    except Exception:
        return False


@router.get("/api/content/learn")
def content_learn(user=Depends(M.current_user), con=Depends(M.get_db)):
    if in_exam(con, user):
        raise HTTPException(423, "Во время экзамена учебные материалы недоступны")
    return _content("learn.json")


@router.get("/api/content/help")
def content_help(user=Depends(M.current_user), con=Depends(M.get_db)):
    """Справка: во время экзамена — только опубликованные правила оценки и техпомощь."""
    data = _content("help.json")
    roles = db.roles_of(user)
    exam = in_exam(con, user)
    secs = [s for s in data["sections"] if (not s.get("roles") or roles & set(s["roles"])) and (not exam or s.get("exam_ok"))]
    return {"exam": exam, "sections": secs}


# ---------------------------------------------------------------- тестовые учётные записи (первый запуск)

TEST_ACCOUNTS = [
    ("admin", "admin2026", "Админов Арман (тест)", "admin", None),
    ("instructor", "instr2026", "Ахметов Ерлан (тест)", "instructor", "Группа 1 (тест)"),
    ("instructor2", "instr2026", "Садыкова Дина (тест)", "instructor", "Группа 2 (тест)"),
    ("examiner", "exam2026", "Петров Олег (тест)", "examiner", None),
    ("kursant1", "kurs2026", "Кадетов Айбек (тест)", "listener", "Группа 1 (тест)"),
    ("kursant2", "kurs2026", "Кадетова Алия (тест)", "listener", "Группа 1 (тест)"),
    ("kursant3", "kurs2026", "Кадетов Тимур (тест)", "listener", "Группа 2 (тест)"),
]


def seed():
    con = db.connect()
    try:
        if db.get_settings(con).get("seeded_v14"):
            return
        has_admin = any("admin" in db.roles_of(u) for u in con.execute("SELECT * FROM users"))
        if not has_admin:
            gids = {}
            for name in ("Группа 1 (тест)", "Группа 2 (тест)"):
                r = con.execute("SELECT id FROM study_groups WHERE name = ?", (name,)).fetchone()
                gids[name] = r["id"] if r else con.execute(
                    "INSERT INTO study_groups (name, note, created_at) VALUES (?,?,?)", (name, "", db.now())).lastrowid
            for login, pw, fio, role, grp in TEST_ACCOUNTS:
                if con.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (login,)).fetchone():
                    continue
                salt, h = db.hash_password(pw)
                uid = con.execute("INSERT INTO users (username, full_name, password_salt, password_hash, role, roles, group_id, created_at)"
                                  " VALUES (?,?,?,?,?,?,?,?)", (login, fio, salt, h, role, role,
                                                                gids.get(grp) if role == "listener" else None, db.now())).lastrowid
                if role == "instructor":
                    con.execute("INSERT OR IGNORE INTO group_staff (group_id, user_id) VALUES (?,?)", (gids[grp], uid))
                if login == "instructor":
                    con.execute("INSERT INTO assignments (group_id, kind, mode, note, created_by, created_at) VALUES (?,?,?,?,?,?)",
                                (gids[grp], "exam", EXAM_MODE, "тестовое назначение экзамена", uid, db.now()))
            db.audit(con, None, "seed_test_accounts", "users", accounts=[a[0] for a in TEST_ACCOUNTS])
        con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('seeded_v14', ?)", (db.now(),))
        con.commit()
    finally:
        con.close()


seed()


@router.get("/api/channel-plan")
def channel_plan_api(user=Depends(M.current_user)):
    import json as _j, os as _o
    p = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "content", "channel_plan.json")
    with open(p, encoding="utf-8") as fh:
        return _j.load(fh)
