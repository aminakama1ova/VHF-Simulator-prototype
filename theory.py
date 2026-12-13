"""MB-VHF-DSC, версия 15.3: теоретическая часть.

Что делает модуль:
  * банк вопросов (таблица bank_questions): версии, статусы draft / review / approved / archived, поиск, редактор, дубликаты,
    экспорт и импорт JSON и CSV UTF-8 с отчётом об ошибочных строках;
  * профиль теории (versionируется): 30 вопросов, 40 минут, зачёт от 24, квоты по темам, срок допуска, число попыток;
  * экзамен: выбор 30 разных вопросов по квотам, перемешивание порядка вопросов и ответов, ключ привязан к ID варианта,
    seed и версии сохраняются, таймер на сервере, каждый ответ сохраняется на сервере,
    события потери фокуса и связи записываются и не считаются нарушением, технический статус и решение экзаменатора;
  * тренировочный тест: объяснение и ссылка после каждого ответа;
  * кабинет: инструктор видит свои группы, экзаменатор — все; групповой отчёт по темам и вопросам.
Права проверяет сервер. Администратор баллов и вопросов не видит и вопросы не утверждает.
"""
import csv
import difflib
import io
import json
import random
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

import db
import main as M
import staff as S

router = APIRouter()
need = S.need
BASE = Path(__file__).resolve().parent
SEED_CSV = BASE / "content" / "bank" / "VHF-approved-questions-v08.csv"

TOPICS = {  # ТЗ 4.5.1: раздел банка, в банке (цель), в попытке (квота)
    "T01": ("Регламент и правовые основы", 40, 2),
    "T02": ("Основы VHF и место в ГМССБ", 40, 2),
    "T03": ("Управление и подготовка станции", 60, 3),
    "T04": ("Каналы, мощность, simplex и duplex", 60, 4),
    "T05": ("DSC, MMSI и обработка вызовов", 75, 5),
    "T06": ("Бедствие и действия при приёме distress", 75, 5),
    "T07": ("Срочность и сообщения безопасности", 45, 3),
    "T08": ("Обычная связь, SMCP и передача данных", 45, 3),
    "T09": ("Наблюдение, журнал и типичные ошибки", 35, 2),
    "T10": ("Проверки, GNSS и неисправности", 25, 1),
}
DIFFS = ("easy", "medium", "hard")
LANGS = ("ru", "en", "kk")
STATUSES = ("draft", "review", "approved", "archived")
COLS = ["question_id", "version", "topic_id", "competency_id", "semantic_family_id", "difficulty", "language", "stem",
        "option_a_id", "option_a", "option_b_id", "option_b", "option_c_id", "option_c", "option_d_id", "option_d",
        "correct_option_id", "explanation", "source_ref", "review_note", "change_note", "source_check", "author",
        "reviewer", "review_date", "status", "created_at"]
REQUIRED = ["question_id", "version", "topic_id", "competency_id", "semantic_family_id", "difficulty", "language", "stem",
            "option_a_id", "option_a", "option_b_id", "option_b", "option_c_id", "option_c", "option_d_id", "option_d",
            "correct_option_id", "explanation", "source_ref", "author", "status"]
BAD_WORDS = re.compile(r"(всё перечисленное|все перечисленное|все вышеперечисленное|всё вышеперечисленное|"
                       r"\bверны\s+(а|б|в|г|a|b|c|d)\b|\bответы?\s+(а|б|в|г|a|b|c|d)\s+и\b|оба варианта)", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bank_questions (
  question_id TEXT NOT NULL, version INTEGER NOT NULL, topic_id TEXT NOT NULL, competency_id TEXT, semantic_family_id TEXT,
  difficulty TEXT, language TEXT, stem TEXT NOT NULL, options TEXT NOT NULL, correct_option_id TEXT NOT NULL,
  explanation TEXT, source_ref TEXT, source_check TEXT, review_note TEXT, change_note TEXT,
  author TEXT, reviewer TEXT, review_date TEXT, status TEXT NOT NULL DEFAULT 'draft', created_at TEXT, updated_at TEXT,
  PRIMARY KEY (question_id, version));
CREATE TABLE IF NOT EXISTS theory_profiles (
  version INTEGER PRIMARY KEY AUTOINCREMENT, n_questions INTEGER NOT NULL, minutes INTEGER NOT NULL, pass_score INTEGER NOT NULL,
  quotas TEXT NOT NULL, valid_days INTEGER NOT NULL, max_attempts INTEGER NOT NULL, retake_wait_hours INTEGER NOT NULL,
  practice_requires_theory INTEGER NOT NULL DEFAULT 0, reason TEXT, created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS theory_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'in_progress',
  started_at TEXT NOT NULL, finished_at TEXT, duration_s INTEGER, extra_s INTEGER NOT NULL DEFAULT 0, tech_at TEXT, tech_reason TEXT,
  seed TEXT, profile_ver INTEGER, pass_score INTEGER, n INTEGER, assignment_id INTEGER, topic TEXT,
  score INTEGER, passed INTEGER, result TEXT, retake_ok INTEGER NOT NULL DEFAULT 0, decision TEXT);
CREATE TABLE IF NOT EXISTS theory_items (
  attempt_id INTEGER NOT NULL, pos INTEGER NOT NULL, question_id TEXT NOT NULL, qversion INTEGER NOT NULL, option_order TEXT NOT NULL,
  chosen TEXT, flagged INTEGER NOT NULL DEFAULT 0, answered_at TEXT, PRIMARY KEY (attempt_id, pos));
CREATE TABLE IF NOT EXISTS theory_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id INTEGER NOT NULL, ts TEXT NOT NULL, code TEXT NOT NULL, data TEXT);
CREATE INDEX IF NOT EXISTS ix_tattempts_user ON theory_attempts (user_id);
"""
_ready = {"ok": False}


def ensure(con):
    if _ready["ok"]:
        return
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM theory_profiles").fetchone():
        quotas = {k: v[2] for k, v in TOPICS.items()}
        con.execute("INSERT INTO theory_profiles (n_questions, minutes, pass_score, quotas, valid_days, max_attempts, retake_wait_hours,"
                    " practice_requires_theory, reason, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (30, 40, 24, json.dumps(quotas), 365, 3, 0, 0, "базовый профиль", None, db.now()))
    if not con.execute("SELECT 1 FROM bank_questions LIMIT 1").fetchone() and SEED_CSV.exists():
        try:
            text = SEED_CSV.read_text(encoding="utf-8-sig")
            rows, errs = parse_rows(text, "csv")
            ok, bad = validate_rows(con, rows)
            insert_rows(con, ok)
        except Exception:
            pass
    con.commit()
    _ready["ok"] = True


def get_con():
    # зависимость: обычное соединение + создание таблиц при первом обращении
    gen = M.get_db()
    con = next(gen)
    try:
        ensure(con)
        yield con
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def jl(s, default=None):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default


def now_dt():
    return datetime.now(timezone.utc)


def parse_iso(v):
    return S.parse_iso(v)


def user_roles(user):
    return db.roles_of(user)


# ---------------------------------------------------------------- профиль

def current_profile(con):
    r = con.execute("SELECT * FROM theory_profiles ORDER BY version DESC LIMIT 1").fetchone()
    p = dict(r)
    p["quotas"] = jl(p["quotas"], {})
    return p


class ProfileNew(BaseModel):
    n_questions: int = 30
    minutes: int = 40
    pass_score: int = 24
    quotas: dict
    valid_days: int = 365
    max_attempts: int = 3
    retake_wait_hours: int = 0
    practice_requires_theory: bool = False
    reason: str


@router.get("/api/theory/profile")
def profile_get(user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    cur = current_profile(con)
    hist = []
    for r in con.execute("SELECT * FROM theory_profiles ORDER BY version DESC"):
        d = dict(r)
        d["quotas"] = jl(d["quotas"], {})
        d["author"] = S.name_of(con, d["created_by"]) if d["created_by"] else "система"
        hist.append(d)
    return {"current": cur, "history": hist, "topics": {k: {"name": v[0], "target": v[1], "quota": v[2]} for k, v in TOPICS.items()},
            "can_edit": "examiner" in user_roles(user)}


@router.post("/api/theory/profile")
def profile_new(data: ProfileNew, user=Depends(need("examiner")), con=Depends(get_con)):
    q = {k: int(v) for k, v in data.quotas.items() if k in TOPICS}
    if sum(q.values()) != data.n_questions:
        raise HTTPException(422, f"Сумма квот по темам ({sum(q.values())}) должна равняться числу вопросов ({data.n_questions})")
    if not 5 <= data.n_questions <= 100 or not 5 <= data.minutes <= 240:
        raise HTTPException(422, "Число вопросов: 5–100, длительность: 5–240 минут")
    if not 1 <= data.pass_score <= data.n_questions:
        raise HTTPException(422, "Проходной балл должен быть от 1 до числа вопросов")
    if not 1 <= data.max_attempts <= 20 or not 0 <= data.retake_wait_hours <= 720 or not 1 <= data.valid_days <= 3650:
        raise HTTPException(422, "Проверьте число попыток, паузу и срок допуска")
    if len(data.reason.strip()) < 5:
        raise HTTPException(422, "Укажите причину изменения профиля")
    old = current_profile(con)
    same = (old["n_questions"], old["minutes"], old["pass_score"], old["quotas"], old["valid_days"], old["max_attempts"],
            old["retake_wait_hours"], old["practice_requires_theory"]) == (data.n_questions, data.minutes, data.pass_score, q, data.valid_days,
                                                                          data.max_attempts, data.retake_wait_hours, 1 if data.practice_requires_theory else 0)
    if same:
        raise HTTPException(409, "Параметры не изменились")
    cur = con.execute("INSERT INTO theory_profiles (n_questions, minutes, pass_score, quotas, valid_days, max_attempts, retake_wait_hours,"
                      " practice_requires_theory, reason, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (data.n_questions, data.minutes, data.pass_score, json.dumps(q), data.valid_days, data.max_attempts,
                       data.retake_wait_hours, 1 if data.practice_requires_theory else 0, data.reason.strip()[:300], user["id"], db.now()))
    db.audit(con, user["id"], "theory_profile", f"theory_profile:{cur.lastrowid}",
             old={"n": old["n_questions"], "min": old["minutes"], "pass": old["pass_score"], "valid": old["valid_days"],
                  "attempts": old["max_attempts"], "gate": old["practice_requires_theory"]},
             new={"n": data.n_questions, "min": data.minutes, "pass": data.pass_score, "valid": data.valid_days,
                  "attempts": data.max_attempts, "gate": 1 if data.practice_requires_theory else 0}, reason=data.reason.strip()[:200])
    return {"version": cur.lastrowid}


# ---------------------------------------------------------------- банк: чтение и выбор опубликованных версий

def qrow(r, with_key=True):
    d = dict(r)
    d["options"] = jl(d["options"], [])
    if not with_key:
        d.pop("correct_option_id", None)
    return d


def published(con):
    """Опубликованные вопросы: для каждого ID — старшая одобренная версия, если новее её нет архивной."""
    out = {}
    newest = {}
    for r in con.execute("SELECT question_id, version, status FROM bank_questions"):
        if r["question_id"] not in newest or r["version"] > newest[r["question_id"]][0]:
            newest[r["question_id"]] = (r["version"], r["status"])
    for r in con.execute("SELECT * FROM bank_questions WHERE status = 'approved' ORDER BY version"):
        nv = newest.get(r["question_id"])
        if nv and nv[1] == "archived":
            continue
        out[r["question_id"]] = qrow(r)
    return out


def bank_counts(con):
    pub = published(con)
    by = {t: 0 for t in TOPICS}
    for q in pub.values():
        by[q["topic_id"]] = by.get(q["topic_id"], 0) + 1
    return pub, by


# ---------------------------------------------------------------- допуск и назначения

def theory_assignments(con, user):
    out = []
    for a in S.my_assignments(con, user):
        if a["kind"] == "theory":
            used = con.execute("SELECT COUNT(*) FROM theory_attempts WHERE assignment_id = ? AND user_id = ? AND kind = 'exam' AND status <> 'abandoned'",
                               (a["id"], user["id"])).fetchone()[0]
            a = dict(a, done=used)
            out.append(a)
    return out


def valid_pass(con, uid, prof=None):
    """Зачтённая теория в пределах срока допуска: последняя успешная попытка."""
    prof = prof or current_profile(con)
    r = con.execute("SELECT * FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND passed = 1 ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
    if not r:
        return None
    fin = parse_iso(r["finished_at"])
    until = fin + timedelta(days=prof["valid_days"]) if fin else None
    if until and now_dt() > until:
        return None
    return {"attempt_id": r["id"], "score": r["score"], "n": r["n"], "until": until.isoformat(timespec="minutes") if until else None,
            "finished_at": r["finished_at"]}


def attempts_left(con, uid, prof):
    used = con.execute("SELECT COUNT(*) FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status NOT IN ('abandoned','tech')", (uid,)).fetchone()[0]
    grants = con.execute("SELECT COUNT(*) FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND retake_ok = 1", (uid,)).fetchone()[0]
    return prof["max_attempts"] + grants - used


def exam_permit(con, user):
    """назначение и отсутствие другой активной попытки; EX05: срок допуска; профиль: число попыток и пауза."""
    prof = current_profile(con)
    act = con.execute("SELECT id FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status = 'in_progress'", (user["id"],)).fetchone()
    if act:
        return {"ok": False, "reason": "Теоретический экзамен уже идёт: продолжите его", "active": act["id"]}
    tech = con.execute("SELECT id FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status = 'tech'", (user["id"],)).fetchone()
    if tech:
        return {"ok": False, "reason": f"Экзамен №{tech['id']} прерван по технической причине: решение принимает экзаменатор"}
    pe = con.execute("SELECT id FROM exams WHERE user_id = ? AND status = 'in_progress'", (user["id"],)).fetchone()
    if pe:
        return {"ok": False, "reason": "Идёт практический экзамен: сначала завершите его"}
    vp = valid_pass(con, user["id"], prof)
    if vp:
        return {"ok": False, "reason": f"Теория уже зачтена ({vp['score']} из {vp['n']}), допуск действует до {S.fmt_local(con, vp['until'])}"}
    if attempts_left(con, user["id"], prof) <= 0:
        return {"ok": False, "reason": "Лимит попыток исчерпан. Новую попытку разрешает экзаменатор"}
    if prof["retake_wait_hours"]:
        last = con.execute("SELECT finished_at FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status IN ('finished','timeout')"
                           " AND retake_ok = 0 ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone()
        fin = parse_iso(last["finished_at"]) if last else None
        if fin and now_dt() < fin + timedelta(hours=prof["retake_wait_hours"]):
            return {"ok": False, "reason": "Пересдача возможна после " + S.fmt_local(con, (fin + timedelta(hours=prof["retake_wait_hours"])).isoformat())}
    asg = [a for a in theory_assignments(con, user)]
    strict = S.settings(con).get("exam_requires_assignment") == "1"
    waiting = expired = None
    for a in asg:
        if a["done"] > con.execute("SELECT COUNT(*) FROM theory_attempts WHERE assignment_id = ? AND user_id = ? AND retake_ok = 1", (a["id"], user["id"])).fetchone()[0]:
            continue
        if a["window"] == "future":
            waiting = waiting or a
        elif a["window"] == "expired":
            expired = expired or a
        else:
            return {"ok": True, "assignment_id": a["id"], "attempts_left": attempts_left(con, user["id"], prof)}
    if waiting:
        return {"ok": False, "reason": "Экзамен ещё не открыт: начало назначено на " + S.fmt_local(con, waiting["starts_at"])}
    if expired and strict:
        return {"ok": False, "reason": "Срок назначенного экзамена истёк (" + S.fmt_local(con, expired["ends_at"]) + "). Нужно новое назначение"}
    if strict:
        return {"ok": False, "reason": "Теоретический экзамен не назначен. Его назначает инструктор"}
    return {"ok": True, "assignment_id": None, "attempts_left": attempts_left(con, user["id"], prof)}


def practice_gate(con, user):
    """EX05: практический экзамен только после зачтённой теории, если так записано в профиле. Вызывается из start_exam."""
    ensure(con)
    prof = current_profile(con)
    if not prof["practice_requires_theory"]:
        return
    if not valid_pass(con, user["id"], prof):
        raise HTTPException(403, "Практический экзамен доступен только после зачтённой теории в рамках действующего допуска. "
                                 "Откройте вкладку «Теоретический экзамен».")


# ---------------------------------------------------------------- формирование варианта

def seen_before(con, uid):
    return {r["question_id"] for r in con.execute(
        "SELECT i.question_id FROM theory_items i JOIN theory_attempts a ON a.id = i.attempt_id WHERE a.user_id = ? AND a.kind = 'exam'", (uid,))}


def build_variant(con, uid, prof, assignment_id, rng, topic=None, n=None):
    pub = published(con)
    seen = seen_before(con, uid)
    quotas = prof["quotas"] if topic is None else {topic: n}
    picked = []
    problems = []
    for t, k in sorted(quotas.items()):
        cands = [q for q in pub.values() if q["topic_id"] == t]
        rng.shuffle(cands)
        cands.sort(key=lambda q: 1 if q["question_id"] in seen else 0)   # TH09: сначала ещё не показанные
        fams, take = {f for f in (p["semantic_family_id"] for p in picked) if f}, []
        for q in cands:
            f = q["semantic_family_id"]
            if f and f in fams:
                continue                                                   # TH07: не два вопроса одной семьи
            take.append(q)
            if f:
                fams.add(f)
            if len(take) == k:
                break
        if len(take) < k:
            problems.append(f"{t} «{TOPICS[t][0]}»: нужно {k}, доступно {len(take)} (с учётом ограничения по семьям)")
        picked += take
    if problems:
        raise HTTPException(409, "Вариант экзамена не сформирован: квоты несовместимы с банком. " + "; ".join(problems)
                            + ". Сообщите экзаменатору.")
    rng.shuffle(picked)
    return picked


def same_set_exists(con, assignment_id, qids):
    if assignment_id is None:
        return False
    key = sorted(qids)
    for a in con.execute("SELECT id FROM theory_attempts WHERE assignment_id = ? AND kind = 'exam' AND status <> 'abandoned'", (assignment_id,)):
        other = sorted(r["question_id"] for r in con.execute("SELECT question_id FROM theory_items WHERE attempt_id = ?", (a["id"],)))
        if other == key:
            return True
    return False


def create_attempt(con, user, kind, assignment_id=None, topic=None, n=None):
    prof = current_profile(con)
    seed = secrets.token_hex(8)
    for _ in range(30):
        rng = random.Random(seed)
        picked = build_variant(con, user["id"], prof, assignment_id, rng, topic if kind == "train" else None, n if kind == "train" else None)
        if kind == "exam" and same_set_exists(con, assignment_id, [q["question_id"] for q in picked]):
            seed = secrets.token_hex(8)
            continue
        break
    else:
        raise HTTPException(409, "Не удалось подобрать уникальный набор вопросов для сессии. Сообщите экзаменатору.")
    cur = con.execute(
        "INSERT INTO theory_attempts (user_id, kind, started_at, duration_s, seed, profile_ver, pass_score, n, assignment_id, topic)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (user["id"], kind, db.now(), prof["minutes"] * 60 if kind == "exam" else None, seed, prof["version"],
         prof["pass_score"] if kind == "exam" else None, len(picked), assignment_id, topic))
    aid = cur.lastrowid
    rng2 = random.Random(seed + "-opts")
    for pos, q in enumerate(picked):
        order = [o["id"] for o in q["options"]]
        rng2.shuffle(order)
        con.execute("INSERT INTO theory_items (attempt_id, pos, question_id, qversion, option_order) VALUES (?,?,?,?,?)",
                    (aid, pos, q["question_id"], q["version"], json.dumps(order)))
    log_event(con, aid, "start", {"seed": seed, "profile": prof["version"], "n": len(picked)})
    return aid


def log_event(con, aid, code, data=None):
    con.execute("INSERT INTO theory_events (attempt_id, ts, code, data) VALUES (?,?,?,?)",
                (aid, db.now(), code, json.dumps(data or {}, ensure_ascii=False)))


def get_att(con, aid):
    a = con.execute("SELECT * FROM theory_attempts WHERE id = ?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Попытка не найдена")
    return a


def deadline(a):
    if not a["duration_s"]:
        return None
    return parse_iso(a["started_at"]) + timedelta(seconds=a["duration_s"] + (a["extra_s"] or 0))


def time_left(a):
    d = deadline(a)
    if not d:
        return None
    if a["status"] == "tech" and a["tech_at"]:
        return max(0, int((d - parse_iso(a["tech_at"])).total_seconds()))
    return max(0, int((d - now_dt()).total_seconds()))


def question_at(con, qid, ver):
    r = con.execute("SELECT * FROM bank_questions WHERE question_id = ? AND version = ?", (qid, ver)).fetchone()
    return qrow(r) if r else None


def finalize(con, a, by_timeout=False):
    """Окончательная отправка: идемпотентна, считает только подтверждённые сервером ответы."""
    if a["status"] not in ("in_progress",):
        return get_att(con, a["id"])
    items = con.execute("SELECT * FROM theory_items WHERE attempt_id = ? ORDER BY pos", (a["id"],)).fetchall()
    score, topics, detail = 0, {}, []
    for it in items:
        q = question_at(con, it["question_id"], it["qversion"])
        ok = bool(q and it["chosen"] and it["chosen"] == q["correct_option_id"])
        t = topics.setdefault(q["topic_id"], {"n": 0, "ok": 0})
        t["n"] += 1
        t["ok"] += 1 if ok else 0
        score += 1 if ok else 0
        detail.append({"pos": it["pos"], "qid": it["question_id"], "ok": ok, "answered": bool(it["chosen"])})
    passed = 1 if (a["kind"] == "exam" and score >= (a["pass_score"] or 0)) else 0
    res = {"score": score, "n": len(items), "topics": topics, "unanswered": sum(1 for d in detail if not d["answered"])}
    n = con.execute("UPDATE theory_attempts SET status = ?, finished_at = ?, score = ?, passed = ?, result = ? WHERE id = ? AND status = 'in_progress'",
                    ("timeout" if by_timeout else "finished", db.now(), score, passed if a["kind"] == "exam" else None, json.dumps(res), a["id"])).rowcount
    if n:
        log_event(con, a["id"], "finish", {"by_timeout": by_timeout, "score": score})
    return get_att(con, a["id"])


def refresh(con, a):
    """Если время вышло — работа отправляется автоматически с последними подтверждёнными ответами."""
    if a["status"] == "in_progress" and a["kind"] == "exam" and time_left(a) == 0:
        return finalize(con, a, by_timeout=True)
    return a


# ---------------------------------------------------------------- представление для слушателя

def feedback_allowed(con):
    return S.settings(con).get("listener_feedback") == "full"


def view_attempt(con, a, owner=True):
    a = refresh(con, a)
    done = a["status"] in ("finished", "timeout")
    train = a["kind"] == "train"
    items = []
    for it in con.execute("SELECT * FROM theory_items WHERE attempt_id = ? ORDER BY pos", (a["id"],)):
        q = question_at(con, it["question_id"], it["qversion"])
        texts = {o["id"]: o["text"] for o in q["options"]}
        order = jl(it["option_order"], [])
        d = {"pos": it["pos"], "stem": q["stem"], "topic_id": q["topic_id"], "options": [{"id": o, "text": texts.get(o, "")} for o in order],
             "chosen": it["chosen"], "flagged": bool(it["flagged"])}
        if train and it["chosen"] or (done and feedback_allowed(con)):   # TH12: ключи только в тренировке и после экзамена
            d.update({"correct": q["correct_option_id"], "explanation": q["explanation"], "source_ref": q["source_ref"]})
        items.append(d)
    res = jl(a["result"], None)
    out = {"id": a["id"], "kind": a["kind"], "status": a["status"], "n": a["n"], "started_at": a["started_at"], "finished_at": a["finished_at"],
           "left_s": time_left(a) if a["status"] in ("in_progress", "tech") else None, "duration_s": a["duration_s"], "pass_score": a["pass_score"],
           "items": items, "topic": a["topic"], "tech_reason": a["tech_reason"], "topics": {k: v[0] for k, v in TOPICS.items()}}
    if done and res:
        out["result"] = {"score": res["score"], "n": res["n"], "passed": bool(a["passed"]) if a["kind"] == "exam" else None,
                         "topics": res["topics"], "unanswered": res["unanswered"], "full": feedback_allowed(con)}
    return out


@router.get("/api/theory/state")
def state(user=Depends(M.current_user), con=Depends(get_con)):
    prof = current_profile(con)
    permit = exam_permit(con, user) if "listener" in user_roles(user) else {"ok": False, "reason": "Нет роли слушателя"}
    act = con.execute("SELECT id, kind FROM theory_attempts WHERE user_id = ? AND status IN ('in_progress','tech') ORDER BY id DESC LIMIT 1", (user["id"],)).fetchone()
    last = [dict(r) for r in con.execute(
        "SELECT id, kind, status, started_at, finished_at, score, n, passed, pass_score FROM theory_attempts WHERE user_id = ? ORDER BY id DESC LIMIT 15", (user["id"],))]
    pub, by = bank_counts(con)
    return {"profile": {"n": prof["n_questions"], "minutes": prof["minutes"], "pass_score": prof["pass_score"], "version": prof["version"],
                        "valid_days": prof["valid_days"], "max_attempts": prof["max_attempts"]},
            "permit": permit, "active": dict(act) if act else None, "history": last,
            "valid_pass": valid_pass(con, user["id"], prof), "topics": {k: {"name": v[0], "available": by.get(k, 0)} for k, v in TOPICS.items()},
            "assignments": [{"id": a["id"], "starts_at": a["starts_at"], "ends_at": a["ends_at"], "window": a["window"], "note": a["note"], "done": a["done"]}
                            for a in theory_assignments(con, user)]}


@router.post("/api/theory/exams")
def start_exam(user=Depends(M.current_user), con=Depends(get_con)):
    M.require_listener(user)
    import admin  # ТЗ SEC03: уведомление о персональных данных прочитано
    admin.require_notice(con, user)
    p = exam_permit(con, user)
    if not p["ok"]:
        raise HTTPException(409 if p.get("active") else 403, p["reason"])
    aid = create_attempt(con, user, "exam", p.get("assignment_id"))
    return view_attempt(con, get_att(con, aid))


class TrainNew(BaseModel):
    topic: Optional[str] = None
    n: int = 10


@router.post("/api/theory/train")
def start_train(data: TrainNew, user=Depends(M.current_user), con=Depends(get_con)):
    M.require_listener(user)
    import admin
    admin.require_notice(con, user)
    if con.execute("SELECT 1 FROM theory_attempts WHERE user_id = ? AND kind = 'exam' AND status IN ('in_progress','tech')", (user["id"],)).fetchone():
        raise HTTPException(409, "Идёт теоретический экзамен: тренировка недоступна")
    con.execute("UPDATE theory_attempts SET status = 'abandoned', finished_at = ? WHERE user_id = ? AND kind = 'train' AND status = 'in_progress'", (db.now(), user["id"]))
    n = max(3, min(30, data.n))
    pub, by = bank_counts(con)
    if data.topic:
        if data.topic not in TOPICS:
            raise HTTPException(422, "Неизвестная тема")
        n = min(n, by.get(data.topic, 0))
        if n < 1:
            raise HTTPException(409, "В этой теме пока нет опубликованных вопросов")
        topic = data.topic
        aid = create_attempt(con, user, "train", None, topic, n)
    else:
        # по всем темам: пропорционально квотам профиля, но не больше доступного
        prof = current_profile(con)
        scale = n / max(1, prof["n_questions"])
        quotas = {t: max(0, min(by.get(t, 0), round(k * scale))) for t, k in prof["quotas"].items()}
        quotas = {t: k for t, k in quotas.items() if k}
        seed = secrets.token_hex(8)
        rng = random.Random(seed)
        picked = []
        for t, k in quotas.items():
            picked += build_variant(con, user["id"], prof, None, rng, t, k)
        rng.shuffle(picked)
        picked = picked[:n]
        cur = con.execute("INSERT INTO theory_attempts (user_id, kind, started_at, seed, profile_ver, n, topic) VALUES (?,?,?,?,?,?,?)",
                          (user["id"], "train", db.now(), seed, prof["version"], len(picked), None))
        aid = cur.lastrowid
        r2 = random.Random(seed + "-opts")
        for pos, q in enumerate(picked):
            order = [o["id"] for o in q["options"]]
            r2.shuffle(order)
            con.execute("INSERT INTO theory_items (attempt_id, pos, question_id, qversion, option_order) VALUES (?,?,?,?,?)",
                        (aid, pos, q["question_id"], q["version"], json.dumps(order)))
    return view_attempt(con, get_att(con, aid))


def own_attempt(con, aid, user):
    a = get_att(con, aid)
    if a["user_id"] != user["id"]:
        raise HTTPException(403, "Это не ваша попытка")
    return a


@router.get("/api/theory/attempts/{aid}")
def attempt_get(aid: int, user=Depends(M.current_user), con=Depends(get_con)):
    return view_attempt(con, own_attempt(con, aid, user))


class Answer(BaseModel):
    pos: int
    option_id: Optional[str] = None
    flagged: Optional[bool] = None


@router.post("/api/theory/attempts/{aid}/answer")
def answer(aid: int, data: Answer, user=Depends(M.current_user), con=Depends(get_con)):
    a = refresh(con, own_attempt(con, aid, user))
    if a["status"] != "in_progress":
        raise HTTPException(409, "Работа уже отправлена или время вышло" if a["status"] != "tech" else "Попытка прервана по технической причине")
    it = con.execute("SELECT * FROM theory_items WHERE attempt_id = ? AND pos = ?", (aid, data.pos)).fetchone()
    if not it:
        raise HTTPException(404, "Вопрос не найден")
    if data.option_id is not None and data.option_id != "" and data.option_id not in jl(it["option_order"], []):
        raise HTTPException(422, "Такого варианта ответа нет")
    chosen = it["chosen"]
    if data.option_id is not None:
        chosen = data.option_id or None
    flagged = it["flagged"] if data.flagged is None else (1 if data.flagged else 0)
    con.execute("UPDATE theory_items SET chosen = ?, flagged = ?, answered_at = ? WHERE attempt_id = ? AND pos = ?", (chosen, flagged, db.now(), aid, data.pos))
    out = {"ok": True, "saved_at": db.now(), "left_s": time_left(a)}
    if a["kind"] == "train" and chosen:
        q = question_at(con, it["question_id"], it["qversion"])
        out.update({"correct": q["correct_option_id"], "explanation": q["explanation"], "source_ref": q["source_ref"]})
    return out


@router.post("/api/theory/attempts/{aid}/finish")
def finish(aid: int, user=Depends(M.current_user), con=Depends(get_con)):
    a = own_attempt(con, aid, user)
    if a["status"] == "in_progress":
        a = finalize(con, a, by_timeout=(a["kind"] == "exam" and time_left(a) == 0))
    return view_attempt(con, a)


class Ev(BaseModel):
    code: str
    data: Optional[dict] = None


@router.post("/api/theory/attempts/{aid}/event")
def event(aid: int, data: Ev, user=Depends(M.current_user), con=Depends(get_con)):
    a = own_attempt(con, aid, user)
    if data.code not in ("focus_lost", "focus_back", "offline", "online", "window_hidden", "window_closed", "fullscreen_exit"):
        raise HTTPException(422, "Неизвестное событие")
    if a["status"] in ("in_progress", "tech"):
        log_event(con, aid, data.code, data.data)   # EX06: только фиксируем, нарушением не считаем
    return {"ok": True}


class Tech(BaseModel):
    reason: str = ""


@router.post("/api/theory/attempts/{aid}/tech")
def tech(aid: int, data: Tech, user=Depends(M.current_user), con=Depends(get_con)):
    """Слушатель сообщает о технической невозможности продолжить: таймер останавливается, решение — за экзаменатором."""
    a = refresh(con, own_attempt(con, aid, user))
    if a["status"] != "in_progress" or a["kind"] != "exam":
        raise HTTPException(409, "Попытка не идёт")
    con.execute("UPDATE theory_attempts SET status = 'tech', tech_at = ?, tech_reason = ? WHERE id = ?", (db.now(), data.reason.strip()[:200] or "техническая причина", aid))
    log_event(con, aid, "tech", {"reason": data.reason[:200]})
    return view_attempt(con, get_att(con, aid))


# ---------------------------------------------------------------- проверка и решения (экзаменатор, инструктор)

def can_see(con, user, a):
    roles = user_roles(user)
    if "examiner" in roles:
        return True
    return "instructor" in roles and S.instructs(con, user, a["user_id"])


def staff_view(con, a):
    a = refresh(con, a)
    u = S.user_brief(con, a["user_id"]) or {}
    items = []
    for it in con.execute("SELECT * FROM theory_items WHERE attempt_id = ? ORDER BY pos", (a["id"],)):
        q = question_at(con, it["question_id"], it["qversion"])
        texts = {o["id"]: o["text"] for o in q["options"]}
        order = jl(it["option_order"], [])
        items.append({"pos": it["pos"] + 1, "qid": q["question_id"], "version": q["version"], "topic_id": q["topic_id"], "stem": q["stem"],
                      "options": [{"id": o, "text": texts.get(o, ""), "correct": o == q["correct_option_id"], "chosen": o == it["chosen"]} for o in order],
                      "ok": bool(it["chosen"] and it["chosen"] == q["correct_option_id"]), "answered": bool(it["chosen"]), "flagged": bool(it["flagged"]),
                      "explanation": q["explanation"], "source_ref": q["source_ref"]})
    events = [{"ts": e["ts"], "code": e["code"], "data": jl(e["data"], {})} for e in con.execute("SELECT * FROM theory_events WHERE attempt_id = ? ORDER BY id", (a["id"],))]
    return {"id": a["id"], "kind": a["kind"], "status": a["status"], "user": u.get("full_name") or u.get("username"), "started_at": a["started_at"],
            "finished_at": a["finished_at"], "score": a["score"], "n": a["n"], "passed": a["passed"], "pass_score": a["pass_score"], "seed": a["seed"],
            "profile_ver": a["profile_ver"], "tech_reason": a["tech_reason"], "retake_ok": a["retake_ok"], "decision": jl(a["decision"], None),
            "items": items, "events": events, "result": jl(a["result"], None), "topics": {k: v[0] for k, v in TOPICS.items()}}


@router.get("/api/theory/review")
def review_list(status: str = "", group_id: int = 0, user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    q = ("SELECT a.*, u.full_name, u.username, g.name AS group_name FROM theory_attempts a JOIN users u ON u.id = a.user_id"
         " LEFT JOIN study_groups g ON g.id = u.group_id WHERE a.kind = 'exam'")
    args = []
    if status:
        q += " AND a.status = ?"
        args.append(status)
    if group_id:
        q += " AND u.group_id = ?"
        args.append(group_id)
    rows = []
    for r in con.execute(q + " ORDER BY a.id DESC LIMIT 300", args):
        if not can_see(con, user, r):
            continue
        r = refresh(con, r)
        rows.append({"id": r["id"], "user": r["full_name"] or r["username"], "group": r["group_name"], "started_at": r["started_at"], "status": r["status"],
                     "score": r["score"], "n": r["n"], "passed": r["passed"], "pass_score": r["pass_score"], "tech_reason": r["tech_reason"]})
    return rows


@router.get("/api/theory/review/{aid}")
def review_one(aid: int, user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    a = get_att(con, aid)
    if not can_see(con, user, a):
        raise HTTPException(403, "Нет доступа к этой попытке")
    return {**staff_view(con, a), "can_decide": "examiner" in user_roles(user)}


class Decision(BaseModel):
    action: str   # resume / retake / grant
    reason: str


@router.post("/api/theory/review/{aid}/decision")
def decision(aid: int, data: Decision, user=Depends(need("examiner")), con=Depends(get_con)):
    """EX06 / GR05: возобновить техническую попытку (время не теряется) или разрешить новую; история сохраняется."""
    a = get_att(con, aid)
    if len(data.reason.strip()) < 5:
        raise HTTPException(422, "Укажите причину решения")
    old = a["status"]
    if data.action == "resume":
        if a["status"] != "tech":
            raise HTTPException(409, "Возобновить можно только попытку с техническим статусом")
        pause = int((now_dt() - parse_iso(a["tech_at"])).total_seconds())
        con.execute("UPDATE theory_attempts SET status = 'in_progress', extra_s = extra_s + ?, tech_at = NULL WHERE id = ?", (pause, aid))
    elif data.action in ("retake", "grant"):
        if a["status"] not in ("tech", "finished", "timeout"):
            raise HTTPException(409, "Новую попытку можно разрешить после завершения или технического прерывания")
        con.execute("UPDATE theory_attempts SET retake_ok = 1 WHERE id = ?", (aid,))
    else:
        raise HTTPException(422, "Неизвестное решение")
    hist = jl(a["decision"], []) or []
    if isinstance(hist, dict):
        hist = [hist]
    hist.append({"action": data.action, "reason": data.reason.strip()[:300], "by": S.name_of(con, user["id"]), "ts": db.now(), "was": old})
    con.execute("UPDATE theory_attempts SET decision = ? WHERE id = ?", (json.dumps(hist, ensure_ascii=False), aid))
    log_event(con, aid, "decision", {"action": data.action, "by": user["id"]})
    db.audit(con, user["id"], "theory_decision", f"theory:{aid}", act=data.action, reason=data.reason.strip()[:200])
    return {"ok": True}


@router.get("/api/theory/report")
def report(group_id: int, user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    """INS03: итоги группы, ошибки по темам, статистика вопросов (после накопления данных)."""
    if "examiner" not in user_roles(user) and group_id not in S.my_group_ids(con, user):
        raise HTTPException(403, "Это не ваша группа")
    prof = current_profile(con)
    members = []
    topic_stat = {t: {"n": 0, "ok": 0} for t in TOPICS}
    qstat = {}
    for u in S.group_members(con, group_id):
        atts = [refresh(con, r) for r in con.execute("SELECT * FROM theory_attempts WHERE user_id = ? AND kind = 'exam' ORDER BY id", (u["id"],))]
        last = next((a for a in reversed(atts) if a["status"] in ("finished", "timeout")), None)
        act = next((a for a in reversed(atts) if a["status"] in ("in_progress", "tech")), None)
        prog = None
        if act:
            answered = con.execute("SELECT COUNT(*) FROM theory_items WHERE attempt_id = ? AND chosen IS NOT NULL", (act["id"],)).fetchone()[0]
            prog = {"id": act["id"], "answered": answered, "n": act["n"], "left_s": time_left(act), "status": act["status"]}
        vp = valid_pass(con, u["id"], prof)
        members.append({"id": u["id"], "name": u["full_name"] or u["username"], "attempts": len([a for a in atts if a["status"] != "abandoned"]),
                        "best": max([a["score"] for a in atts if a["score"] is not None], default=None),
                        "last": {"id": last["id"], "score": last["score"], "n": last["n"], "passed": last["passed"], "ts": last["finished_at"]} if last else None,
                        "valid_until": vp["until"] if vp else None, "in_progress": prog})
        for a in atts:
            if a["status"] not in ("finished", "timeout"):
                continue
            for it in con.execute("SELECT * FROM theory_items WHERE attempt_id = ?", (a["id"],)):
                q = question_at(con, it["question_id"], it["qversion"])
                ok = bool(it["chosen"] and it["chosen"] == q["correct_option_id"])
                t = topic_stat.setdefault(q["topic_id"], {"n": 0, "ok": 0})
                t["n"] += 1
                t["ok"] += 1 if ok else 0
                s = qstat.setdefault(q["question_id"], {"stem": q["stem"], "topic": q["topic_id"], "n": 0, "ok": 0})
                s["n"] += 1
                s["ok"] += 1 if ok else 0
    MIN_N = 10   # статистику вопроса показываем после накопления данных; «слишком сложный» вопрос автоматически не удаляется
    hard = sorted([{"qid": k, **v, "pct": round(100 * v["ok"] / v["n"])} for k, v in qstat.items() if v["n"] >= MIN_N], key=lambda x: x["pct"])[:10]
    scores = [m["last"]["score"] for m in members if m["last"] and m["last"]["score"] is not None]
    return {"members": members, "topics": [{"id": t, "name": TOPICS[t][0], "n": v["n"], "pct": round(100 * v["ok"] / v["n"]) if v["n"] else None}
                                           for t, v in sorted(topic_stat.items())],
            "hard": hard, "min_n": MIN_N, "scores": scores, "pass_score": prof["pass_score"], "n": prof["n_questions"],
            "pass_rate": round(100 * sum(1 for m in members if m["last"] and m["last"]["passed"]) / max(1, sum(1 for m in members if m["last"])))
            if any(m["last"] for m in members) else None}


# ---------------------------------------------------------------- банк: просмотр, редактор, импорт и экспорт

def norm_stem(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def find_dupes(con, q, exclude=None):
    out = []
    a = norm_stem(q["stem"])
    for r in con.execute("SELECT question_id, version, stem, semantic_family_id, status FROM bank_questions WHERE topic_id = ?", (q["topic_id"],)):
        if r["question_id"] == q["question_id"] or (exclude and r["question_id"] == exclude):
            continue
        ratio = difflib.SequenceMatcher(None, a, norm_stem(r["stem"])).ratio()
        if ratio >= 0.85:
            out.append({"question_id": r["question_id"], "ratio": round(ratio, 2), "stem": r["stem"], "status": r["status"]})
    return sorted(out, key=lambda x: -x["ratio"])[:5]


def bank_row_to_flat(d):
    flat = {k: d.get(k, "") if d.get(k) is not None else "" for k in COLS if not k.startswith("option_")}
    opts = d["options"] if isinstance(d.get("options"), list) else jl(d.get("options"), [])
    for i, letter in enumerate("abcd"):
        o = opts[i] if i < len(opts) else {"id": "", "text": ""}
        flat[f"option_{letter}_id"], flat[f"option_{letter}"] = o["id"], o["text"]
    return flat


def parse_rows(text, fmt):
    if fmt == "json":
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("questions", [])
        rows = []
        for d in data:
            if isinstance(d.get("options"), list):
                d = {**d, **bank_row_to_flat(d)}
            rows.append({k: ("" if v is None else str(v) if k == "version" else v) for k, v in d.items() if k != "options"})
        return rows, []
    rd = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    return [dict(r) for r in rd], []


def validate_rows(con, rows):
    ok, bad, seen = [], [], set()
    for i, r in enumerate(rows, start=2):
        err = []
        miss = [c for c in REQUIRED if not str(r.get(c) or "").strip()]
        if miss:
            err.append("нет обязательных полей: " + ", ".join(miss))
        else:
            if r["topic_id"] not in TOPICS:
                err.append(f"недопустимая тема {r['topic_id']}")
            if r["difficulty"] not in DIFFS:
                err.append("сложность: easy, medium или hard")
            if r["language"] not in LANGS:
                err.append("язык: ru, en или kk")
            if r["status"] not in STATUSES:
                err.append("статус: draft, review, approved или archived")
            try:
                ver = int(r["version"])
                if ver < 1:
                    raise ValueError
            except Exception:
                ver = None
                err.append("версия должна быть целым числом от 1")
            ids = [r[f"option_{x}_id"].strip() for x in "abcd"]
            texts = [r[f"option_{x}"].strip() for x in "abcd"]
            if len(set(ids)) != 4:
                err.append("ID четырёх вариантов должны быть разными")
            if len(set(t.lower() for t in texts)) != 4:
                err.append("тексты вариантов должны отличаться")
            if r["correct_option_id"].strip() not in ids:
                err.append("правильный ответ не совпадает ни с одним из четырёх ID (нужен ровно один)")
            if any(BAD_WORDS.search(t) for t in texts):
                err.append("формулировка «всё перечисленное» или ссылка на другие варианты")
            key = (r["question_id"], ver)
            if key in seen:
                err.append("повтор пары ID и версии в файле")
            seen.add(key)
            if ver and con.execute("SELECT 1 FROM bank_questions WHERE question_id = ? AND version = ?", (r["question_id"], ver)).fetchone():
                err.append("такая версия вопроса уже есть в банке")
        (bad if err else ok).append({"line": i, "question_id": r.get("question_id", ""), "errors": err} if err else r)
    return ok, bad


def insert_rows(con, rows):
    for r in rows:
        opts = [{"id": r[f"option_{x}_id"].strip(), "text": r[f"option_{x}"].strip()} for x in "abcd"]
        con.execute(
            "INSERT INTO bank_questions (question_id, version, topic_id, competency_id, semantic_family_id, difficulty, language, stem, options,"
            " correct_option_id, explanation, source_ref, source_check, review_note, change_note, author, reviewer, review_date, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (r["question_id"].strip(), int(r["version"]), r["topic_id"], r.get("competency_id"), r.get("semantic_family_id"), r["difficulty"], r["language"],
             r["stem"].strip(), json.dumps(opts, ensure_ascii=False), r["correct_option_id"].strip(), r.get("explanation"), r.get("source_ref"),
             r.get("source_check") or "", r.get("review_note") or "", r.get("change_note") or "", r.get("author"), r.get("reviewer") or "",
             r.get("review_date") or "", r["status"], r.get("created_at") or db.now()[:10], db.now()))


@router.get("/api/bank/stats")
def bank_stats(user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    pub, by = bank_counts(con)
    st = {}
    for r in con.execute("SELECT status, COUNT(*) AS n FROM bank_questions GROUP BY status"):
        st[r["status"]] = r["n"]
    prof = current_profile(con)
    return {"published": len(pub), "target": 500, "by_topic": [{"id": t, "name": v[0], "target": v[1], "published": by.get(t, 0), "quota": prof["quotas"].get(t, 0)} for t, v in TOPICS.items()],
            "statuses": st, "ready": all(by.get(t, 0) >= prof["quotas"].get(t, 0) for t in TOPICS)}


@router.get("/api/bank/questions")
def bank_list(topic: str = "", status: str = "", difficulty: str = "", q: str = "", page: int = 1, size: int = 25,
              user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    latest = {}
    for r in con.execute("SELECT * FROM bank_questions ORDER BY question_id, version"):
        latest[r["question_id"]] = r
    rows = list(latest.values())
    s = norm_stem(q)
    out = [r for r in rows if (not topic or r["topic_id"] == topic) and (not status or r["status"] == status) and (not difficulty or r["difficulty"] == difficulty)
           and (not s or s in norm_stem(r["stem"]) or s in r["question_id"].lower())]
    total = len(out)
    out = out[(page - 1) * size: page * size]
    return {"total": total, "rows": [{k: r[k] for k in ("question_id", "version", "topic_id", "difficulty", "language", "stem", "status", "author", "reviewer", "semantic_family_id")} for r in out]}


@router.get("/api/bank/questions/{qid}")
def bank_one(qid: str, user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    rows = [qrow(r) for r in con.execute("SELECT * FROM bank_questions WHERE question_id = ? ORDER BY version DESC", (qid,))]
    if not rows:
        raise HTTPException(404, "Вопрос не найден")
    used = con.execute("SELECT COUNT(*) FROM theory_items WHERE question_id = ?", (qid,)).fetchone()[0]
    return {"versions": rows, "used_in_attempts": used, "dupes": find_dupes(con, rows[0])}


class QIn(BaseModel):
    question_id: Optional[str] = None
    topic_id: str
    competency_id: str
    semantic_family_id: str
    difficulty: str
    language: str = "ru"
    stem: str
    options: List[str]
    correct_index: int
    explanation: str
    source_ref: str
    source_check: str = ""
    change_note: str = ""


def check_in(d: QIn):
    if d.topic_id not in TOPICS:
        raise HTTPException(422, "Выберите тему")
    if d.difficulty not in DIFFS or d.language not in LANGS:
        raise HTTPException(422, "Проверьте сложность и язык")
    opts = [o.strip() for o in d.options]
    if len(opts) != 4 or not all(opts) or len({o.lower() for o in opts}) != 4:
        raise HTTPException(422, "Нужно ровно четыре разных непустых варианта ответа")
    if not 0 <= d.correct_index < 4:
        raise HTTPException(422, "Укажите один правильный ответ")
    if any(BAD_WORDS.search(o) for o in opts):
        raise HTTPException(422, "Уберите «всё перечисленное» и ссылки на другие варианты: они нарушают перемешивание")
    for f, label in ((d.stem, "текст вопроса"), (d.explanation, "объяснение"), (d.source_ref, "нормативный источник"), (d.competency_id, "компетенция"), (d.semantic_family_id, "семейство")):
        if not f.strip():
            raise HTTPException(422, f"Заполните поле: {label}")
    return opts


def next_id(con, topic):
    n = 0
    for r in con.execute("SELECT question_id FROM bank_questions WHERE question_id LIKE ?", (f"Q-{topic}-%",)):
        m = re.match(r"Q-T\d+-(\d+)$", r["question_id"])
        if m:
            n = max(n, int(m.group(1)))
    return f"Q-{topic}-{n + 1:03d}"


@router.post("/api/bank/questions")
def bank_create(d: QIn, user=Depends(need("examiner")), con=Depends(get_con)):
    opts = check_in(d)
    qid = d.question_id or next_id(con, d.topic_id)
    if con.execute("SELECT 1 FROM bank_questions WHERE question_id = ?", (qid,)).fetchone():
        raise HTTPException(409, "Вопрос с таким ID уже есть")
    options = [{"id": f"{qid}-{'abcd'[i]}", "text": t} for i, t in enumerate(opts)]
    con.execute("INSERT INTO bank_questions (question_id, version, topic_id, competency_id, semantic_family_id, difficulty, language, stem, options, correct_option_id,"
                " explanation, source_ref, source_check, author, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (qid, 1, d.topic_id, d.competency_id.strip(), d.semantic_family_id.strip(), d.difficulty, d.language, d.stem.strip(), json.dumps(options, ensure_ascii=False),
                 options[d.correct_index]["id"], d.explanation.strip(), d.source_ref.strip(), d.source_check, S.name_of(con, user["id"]), "draft", db.now()[:10], db.now()))
    db.audit(con, user["id"], "bank_create", f"question:{qid}", version=1)
    return {"question_id": qid, "version": 1, "dupes": find_dupes(con, {"question_id": qid, "topic_id": d.topic_id, "stem": d.stem})}


@router.put("/api/bank/questions/{qid}")
def bank_edit(qid: str, d: QIn, user=Depends(need("examiner")), con=Depends(get_con)):
    """Черновик и «на проверке» правятся на месте; опубликованный, архивный или уже использованный в экзамене вопрос получает новую версию."""
    opts = check_in(d)
    cur = con.execute("SELECT * FROM bank_questions WHERE question_id = ? ORDER BY version DESC LIMIT 1", (qid,)).fetchone()
    if not cur:
        raise HTTPException(404, "Вопрос не найден")
    used = con.execute("SELECT 1 FROM theory_items WHERE question_id = ? AND qversion = ?", (qid, cur["version"])).fetchone()
    if cur["status"] in ("approved", "archived") or used:
        if len(d.change_note.strip()) < 5:
            raise HTTPException(422, "Для новой версии укажите, что изменено (поле «Что изменилось»)")
        ver = cur["version"] + 1
        options = [{"id": f"{qid}-{'abcd'[i]}", "text": t} for i, t in enumerate(opts)]
        con.execute("INSERT INTO bank_questions (question_id, version, topic_id, competency_id, semantic_family_id, difficulty, language, stem, options, correct_option_id,"
                    " explanation, source_ref, source_check, change_note, author, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (qid, ver, d.topic_id, d.competency_id.strip(), d.semantic_family_id.strip(), d.difficulty, d.language, d.stem.strip(), json.dumps(options, ensure_ascii=False),
                     options[d.correct_index]["id"], d.explanation.strip(), d.source_ref.strip(), d.source_check, d.change_note.strip(), S.name_of(con, user["id"]), "draft", db.now()[:10], db.now()))
        db.audit(con, user["id"], "bank_edit", f"question:{qid}", version=ver, new_version=True, note=d.change_note.strip()[:150])
        return {"question_id": qid, "version": ver, "new_version": True}
    options = [{"id": f"{qid}-{'abcd'[i]}", "text": t} for i, t in enumerate(opts)]
    con.execute("UPDATE bank_questions SET topic_id=?, competency_id=?, semantic_family_id=?, difficulty=?, language=?, stem=?, options=?, correct_option_id=?,"
                " explanation=?, source_ref=?, source_check=?, change_note=?, status='draft', updated_at=? WHERE question_id=? AND version=?",
                (d.topic_id, d.competency_id.strip(), d.semantic_family_id.strip(), d.difficulty, d.language, d.stem.strip(), json.dumps(options, ensure_ascii=False),
                 options[d.correct_index]["id"], d.explanation.strip(), d.source_ref.strip(), d.source_check, d.change_note.strip(), db.now(), qid, cur["version"]))
    db.audit(con, user["id"], "bank_edit", f"question:{qid}", version=cur["version"], new_version=False)
    return {"question_id": qid, "version": cur["version"], "new_version": False}


class Status(BaseModel):
    to: str
    version: Optional[int] = None


@router.post("/api/bank/questions/{qid}/status")
def bank_status(qid: str, d: Status, user=Depends(need("examiner")), con=Depends(get_con)):
    """draft → review → approved (публикация) → archived. Автор не утверждает свой вопрос."""
    if d.to not in STATUSES:
        raise HTTPException(422, "Неизвестный статус")
    cur = con.execute("SELECT * FROM bank_questions WHERE question_id = ? AND version = COALESCE(?, (SELECT MAX(version) FROM bank_questions WHERE question_id = ?))",
                      (qid, d.version, qid)).fetchone()
    if not cur:
        raise HTTPException(404, "Вопрос не найден")
    me = S.name_of(con, user["id"])
    flow = {"draft": ("review", "archived"), "review": ("draft", "approved", "archived"), "approved": ("archived",), "archived": ("draft",)}
    if d.to not in flow[cur["status"]]:
        raise HTTPException(409, f"Из статуса «{cur['status']}» в «{d.to}» перейти нельзя")
    if d.to == "approved":
        if (cur["author"] or "").strip() == me:
            raise HTTPException(403, "Автор не может утвердить свой вопрос: нужен другой проверяющий")
        dup = [x for x in find_dupes(con, qrow(cur)) if x["ratio"] >= 0.97 and x["status"] == "approved"]
        if dup:
            raise HTTPException(409, f"Почти такой же вопрос уже опубликован: {dup[0]['question_id']}")
        con.execute("UPDATE bank_questions SET status='approved', reviewer=?, review_date=?, updated_at=? WHERE question_id=? AND version=?",
                    (me, db.now()[:10], db.now(), qid, cur["version"]))
    else:
        con.execute("UPDATE bank_questions SET status=?, updated_at=? WHERE question_id=? AND version=?", (d.to, db.now(), qid, cur["version"]))
    db.audit(con, user["id"], "bank_status", f"question:{qid}", version=cur["version"], old=cur["status"], new=d.to)
    return {"ok": True}


@router.get("/api/bank/export")
def bank_export(fmt: str = "csv", user=Depends(need("examiner")), con=Depends(get_con)):
    rows = [dict(r) for r in con.execute("SELECT * FROM bank_questions ORDER BY question_id, version")]
    db.audit(con, user["id"], "bank_export", "bank", fmt=fmt, n=len(rows))
    if fmt == "json":
        for r in rows:
            r["options"] = jl(r["options"], [])
        return Response(json.dumps({"schema": "mb-vhf-bank-1", "questions": rows}, ensure_ascii=False, indent=1).encode("utf-8"),
                        media_type="application/json", headers={"Content-Disposition": 'attachment; filename="bank.json"'})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        r["options"] = jl(r["options"], [])
        w.writerow(bank_row_to_flat(r) | {k: ("" if r.get(k) is None else r[k]) for k in COLS if not k.startswith("option_") and k in r})
    return Response(("﻿" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="bank.csv"'})


class ImportIn(BaseModel):
    format: str
    text: str
    dry_run: bool = False


@router.post("/api/bank/import")
def bank_import(d: ImportIn, user=Depends(need("examiner")), con=Depends(get_con)):
    """TH11: проверяет обязательные поля, уникальность ID, четыре ответа и один правильный, допустимые темы. Ошибочные строки — в отчёте."""
    try:
        rows, _ = parse_rows(d.text, d.format)
    except Exception as e:
        raise HTTPException(422, f"Файл не читается ({type(e).__name__}). Нужен UTF-8, схема описана в справке банка")
    ok, bad = validate_rows(con, rows)
    if not d.dry_run:
        insert_rows(con, ok)
        db.audit(con, user["id"], "bank_import", "bank", imported=len(ok), rejected=len(bad))
    return {"imported": 0 if d.dry_run else len(ok), "valid": len(ok), "rejected": len(bad), "errors": bad[:300], "dry_run": d.dry_run,
            "note": "Строки без ошибок " + ("будут добавлены" if d.dry_run else "добавлены") + "; строки с ошибками не добавлены и перечислены в отчёте."}


@router.get("/api/bank/schema")
def bank_schema(user=Depends(need("examiner", "instructor")), con=Depends(get_con)):
    return {"columns": COLS, "required": REQUIRED, "topics": {k: v[0] for k, v in TOPICS.items()}, "difficulty": DIFFS, "language": LANGS, "status": STATUSES,
            "rules": ["Кодировка UTF-8.", "Один вопрос — одна строка: четыре варианта с собственными ID (option_a_id … option_d_id) и один правильный ID.",
                      "Пара question_id + version уникальна. Новая версия вопроса — та же question_id и большая version.",
                      "Тема — T01…T10.", "Запрещены «всё перечисленное» и ссылки на буквы других вариантов.",
                      "Ошибочные строки не добавляются и выдаются отдельным списком."]}


# ---------------------------------------------------------------- протокол теории

@router.get("/api/protocol/theory/{aid}")
def protocol_theory(aid: int, user=Depends(M.current_user), con=Depends(get_con)):
    a = get_att(con, aid)
    mine = a["user_id"] == user["id"]
    if not mine and not can_see(con, user, a):
        raise HTTPException(403, "Нет доступа")
    a = refresh(con, a)
    if a["status"] in ("in_progress", "tech"):
        raise HTTPException(409, "Попытка ещё не завершена")
    owner = con.execute("SELECT u.*, g.name AS group_name FROM users u LEFT JOIN study_groups g ON g.id = u.group_id WHERE u.id = ?", (a["user_id"],)).fetchone()
    prof = con.execute("SELECT * FROM theory_profiles WHERE version = ?", (a["profile_ver"],)).fetchone()
    sv = staff_view(con, a)
    full = (not mine) or feedback_allowed(con)
    st = S.settings(con)
    B = [("title", f"{st.get('brand')} · Протокол теоретической попытки"),
         ("small", "Протокол является результатом учебной оценки Marine Bolashak. Он не является дипломом или свидетельством радиооператора и не заменяет "
                   "государственный документ.")]
    B.append(("kv", [("ФИО", owner["full_name"] or "—"), ("Учебный идентификатор", owner["student_code"] or f"логин {owner['username']}"), ("Группа", owner["group_name"] or "—"),
                     ("Дата и время начала", S.tz_fmt(con, a["started_at"])), ("Часовой пояс отображения", st.get("tz_name")),
                     ("Попытка", f"№{a['id']} ({'экзамен' if a['kind'] == 'exam' else 'тренировка'})"), ("Версия программы", S.APP_VERSION),
                     ("Профиль теории", f"версия {a['profile_ver']}: {prof['n_questions']} вопросов, {prof['minutes']} мин, зачёт от {prof['pass_score']}" if prof else "—"),
                     ("Начальное состояние генератора (seed)", a["seed"] or "—"),
                     ("Версии вопросов", ", ".join(f"{i['qid']} v{i['version']}" for i in sv["items"])[:900]),
                     ("Статус", {"finished": "завершена", "timeout": "завершена по времени"}.get(a["status"], a["status"])),
                     ("Балл", f"{a['score']} из {a['n']}" + (" · " + ("ЗАЧТЕНО" if a["passed"] else "НЕ ЗАЧТЕНО") if a["kind"] == "exam" else "")),
                     ("Сформирован", S.tz_fmt(con, db.now()) + f", {S.name_of(con, user['id'])}")]))
    res = jl(a["result"], {}) or {}
    B.append(("h", "Результат по темам"))
    B.append(("table", ["Тема", "Верно", "Всего"], [[f"{t} {TOPICS[t][0]}", v["ok"], v["n"]] for t, v in sorted((res.get("topics") or {}).items())], [6, 1, 1]))
    if full:
        B.append(("h", "Ответы и ключи (для проверяющего)"))
        rows = []
        for i in sv["items"]:
            ch = next((o["text"] for o in i["options"] if o["chosen"]), "— нет ответа")
            ok = next((o["text"] for o in i["options"] if o["correct"]), "")
            rows.append([i["pos"], f"{i['qid']} v{i['version']}", i["stem"], ch, ok, "верно" if i["ok"] else "нет"])
        B.append(("table", ["№", "Вопрос", "Текст", "Ответ слушателя", "Правильный ответ", "Итог"], rows, [1, 2.2, 6, 4.5, 4.5, 1.6]))
    else:
        B.append(("small", "Центр разрешил слушателю только итог: ответы и ключи в этом протоколе не приводятся."))
    if sv["events"] and not mine:
        B.append(("h", "Технические события (не считаются нарушением)"))
        B.append(("table", ["Время", "Событие"], [[S.tz_fmt(con, e["ts"]), e["code"]] for e in sv["events"]], [3, 2]))
    if sv["decision"]:
        B.append(("h", "Решения экзаменатора"))
        B.append(("table", ["Когда", "Кто", "Решение", "Основание"], [[S.tz_fmt(con, d["ts"]), d["by"], d["action"], d["reason"]] for d in sv["decision"]], [3, 2, 2, 4]))
    db.audit(con, user["id"], "export_protocol", f"theory:{aid}", full=full)
    return S.render_protocol(B, f"protocol_theory_{aid}")
