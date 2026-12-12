"""MB-VHF-DSC, версия 15: профиль экзамена и возражения слушателя.

ТЗ NOR01 (число заданий, проходной балл, длительность — настройки версионируемого профиля, не универсальные
требования IMO), EX02 (параметры фиксируются до начала экзамена и отображаются в протоколе), USR04 (администратор
не решает вопросы оценки, поэтому профиль меняет экзаменатор), SEC08 (возражение: дата получения, рассмотрение
в течение трёх рабочих дней, уведомление слушателя, человеческий пересмотр, контроль срока и уведомление ответственного).
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import db
import main as M
import staff as S

router = APIRouter()
need = S.need
BASE_PROFILE = {"exam_minutes": 40, "pass_score": 80}   # ТЗ SC04 (до 40 минут), 4.9.3 (80 из 100)


def current_profile(con):
    r = con.execute("SELECT * FROM exam_profiles ORDER BY version DESC LIMIT 1").fetchone()
    if not r:
        con.execute("INSERT INTO exam_profiles (exam_minutes, pass_score, reason, created_by, created_at) VALUES (?,?,?,?,?)",
                    (BASE_PROFILE["exam_minutes"], BASE_PROFILE["pass_score"], "базовый профиль по ТЗ (SC04, 4.9.3)", None, db.now()))
        r = con.execute("SELECT * FROM exam_profiles ORDER BY version DESC LIMIT 1").fetchone()
    return dict(r)


def apply_profile():
    """Проходной балл действует для новых оценок сразу после публикации версии профиля."""
    con = db.connect()
    try:
        p = current_profile(con)
        con.commit()
        M.PASS_SCORE = M.EXAM_PASS = p["pass_score"]
    finally:
        con.close()


class ProfileNew(BaseModel):
    exam_minutes: int
    pass_score: int
    reason: str
    replay_ok: bool = True


@router.get("/api/exam/profile")
def profile_get(user=Depends(need("examiner", "instructor")), con=Depends(M.get_db)):
    cur = current_profile(con)
    hist = [{**dict(r), "author": S.name_of(con, r["created_by"]) if r["created_by"] else "система"}
            for r in con.execute("SELECT * FROM exam_profiles ORDER BY version DESC")]
    return {"current": cur, "history": hist, "can_edit": "examiner" in db.roles_of(user),
            "fixed": ["3 задания: S03 + одно из группы B + одно из группы C (ТЗ SC04)",
                      "Зачёт: каждый сценарий не ниже проходного балла и без подтверждённой критической ошибки; среднее не компенсирует (ТЗ GR03, GR04)"]}


@router.post("/api/exam/profile")
def profile_new(data: ProfileNew, user=Depends(need("examiner")), con=Depends(M.get_db)):
    if not 5 <= data.exam_minutes <= 240:
        raise HTTPException(422, "Длительность: от 5 до 240 минут")
    if not 50 <= data.pass_score <= 100:
        raise HTTPException(422, "Проходной балл: от 50 до 100")
    if len(data.reason.strip()) < 5:
        raise HTTPException(422, "Укажите причину изменения профиля")
    cur_p = current_profile(con)
    rp = 1 if data.replay_ok else 0
    if (cur_p["exam_minutes"], cur_p["pass_score"], cur_p.get("replay_ok", 1)) == (data.exam_minutes, data.pass_score, rp):
        raise HTTPException(409, "Параметры не изменились")
    cur = con.execute("INSERT INTO exam_profiles (exam_minutes, pass_score, reason, created_by, created_at, replay_ok) VALUES (?,?,?,?,?,?)",
                      (data.exam_minutes, data.pass_score, data.reason.strip()[:300], user["id"], db.now(), rp))
    M.PASS_SCORE = M.EXAM_PASS = data.pass_score
    db.audit(con, user["id"], "exam_profile", f"profile:{cur.lastrowid}",
             old={"minutes": cur_p["exam_minutes"], "pass": cur_p["pass_score"], "replay": cur_p.get("replay_ok", 1)},
             new={"minutes": data.exam_minutes, "pass": data.pass_score, "replay": rp}, reason=data.reason.strip()[:200])
    return {"version": cur.lastrowid}


# ---------------------------------------------------------------- возражения (SEC08)

def add_workdays(start: datetime, n: int) -> datetime:
    """Три рабочих дня со дня получения: суббота и воскресенье не считаются (праздничные дни центр учитывает сам)."""
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


class ObjNew(BaseModel):
    attempt_id: int
    text: str


class ObjClose(BaseModel):
    status: str   # accepted / rejected
    result: str


def obj_row(con, r):
    u = S.user_brief(con, r["user_id"]) or {}
    a = con.execute("SELECT scenario_id, mode FROM attempts WHERE id = ?", (r["attempt_id"],)).fetchone()
    overdue = r["status"] == "new" and datetime.now(timezone.utc) > datetime.fromisoformat(r["due_at"])
    return {**dict(r), "user": u.get("full_name") or u.get("username"), "scenario_id": a["scenario_id"] if a else "",
            "overdue": overdue, "handled": S.name_of(con, r["handled_by"]) if r["handled_by"] else None}


@router.post("/api/my/objections")
def obj_new(data: ObjNew, user=Depends(M.current_user), con=Depends(M.get_db)):
    att = con.execute("SELECT * FROM attempts WHERE id = ? AND user_id = ?", (data.attempt_id, user["id"])).fetchone()
    if not att:
        raise HTTPException(404, "Попытка не найдена")
    if att["status"] not in ("finished", "tech"):
        raise HTTPException(409, "Возразить можно после завершения попытки")
    if len(data.text.strip()) < 10:
        raise HTTPException(422, "Опишите, с чем вы не согласны (не короче 10 символов)")
    if con.execute("SELECT 1 FROM objections WHERE attempt_id = ? AND status = 'new'", (att["id"],)).fetchone():
        raise HTTPException(409, "По этой попытке возражение уже рассматривается")
    now = datetime.now(timezone.utc)
    due = add_workdays(now, 3)
    cur = con.execute("INSERT INTO objections (user_id, attempt_id, text, received_at, due_at) VALUES (?,?,?,?,?)",
                      (user["id"], att["id"], data.text.strip()[:1500], now.isoformat(timespec="seconds"), due.isoformat(timespec="seconds")))
    db.audit(con, user["id"], "objection_new", f"attempt:{att['id']}", objection=cur.lastrowid)
    return {"id": cur.lastrowid, "due_at": due.isoformat(timespec="seconds")}


@router.get("/api/my/objections")
def obj_mine(user=Depends(M.current_user), con=Depends(M.get_db)):
    return [obj_row(con, r) for r in con.execute("SELECT * FROM objections WHERE user_id = ? ORDER BY id DESC", (user["id"],))]


@router.get("/api/exam/objections")
def obj_list(user=Depends(need("examiner")), con=Depends(M.get_db)):
    rows = [obj_row(con, r) for r in con.execute("SELECT * FROM objections ORDER BY status = 'new' DESC, due_at")]
    return {"rows": rows, "open": sum(1 for r in rows if r["status"] == "new"), "overdue": sum(1 for r in rows if r["overdue"])}


@router.post("/api/exam/objections/{oid}/close")
def obj_close(oid: int, data: ObjClose, user=Depends(need("examiner")), con=Depends(M.get_db)):
    r = con.execute("SELECT * FROM objections WHERE id = ?", (oid,)).fetchone()
    if not r:
        raise HTTPException(404, "Возражение не найдено")
    if r["status"] != "new":
        raise HTTPException(409, "Возражение уже рассмотрено")
    att = con.execute("SELECT user_id FROM attempts WHERE id = ?", (r["attempt_id"],)).fetchone()
    if att and att["user_id"] == user["id"]:
        raise HTTPException(403, "Своё возражение рассматривает другой экзаменатор (человеческий пересмотр, ТЗ SEC08)")
    if data.status not in ("accepted", "rejected") or len(data.result.strip()) < 5:
        raise HTTPException(422, "Укажите решение и пояснение для слушателя")
    con.execute("UPDATE objections SET status = ?, result = ?, handled_by = ?, closed_at = ? WHERE id = ?",
                (data.status, data.result.strip()[:1000], user["id"], db.now(), oid))
    db.audit(con, user["id"], "objection_close", f"attempt:{r['attempt_id']}", objection=oid, status=data.status)
    return {"ok": True}
