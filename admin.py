"""MB-VHF-DSC, версия 15: администрирование.

ТЗ USR04 (учётные записи, резервирование, технические параметры и права; право администратора не даёт права
утверждать содержание или оценку), SEC01 (вход, блокировка, завершение сеанса), SEC03 (уведомление и согласие
до записи), SEC04 (внешние сервисы выключены), SEC05 (журнал изменений, контроль целостности файлов),
SEC07 (сроки хранения, запросы доступа, исправления и удаления), TEC12 (резервная копия базы и аудио,
проверка восстановления, контроль свободного места), TEC15 (мониторинг очереди ASR, места и ошибок записи).

Подключается в конце main.py после staff.py: `import admin; app.include_router(admin.router)`.
Права проверяются здесь, на сервере.
"""
import hashlib
import io
import json
import secrets
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

import db
import main as M
import staff as S

router = APIRouter()
BASE = M.BASE
BACKUP_DIR = S.BACKUP_DIR
ERASED_FILE = BASE / "pd_erased.json"   # список обезличенных пользователей; копия восстановления его не затирает
need = S.need
jl = S.jl


def utcnow():
    return datetime.now(timezone.utc)


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_admin_only(user) -> bool:
    return db.roles_of(user) == {"admin"}


# ================================================================ учётные записи и вход

def lock_info(con, username: str):
    st = db.get_settings(con)
    lock_min = int(st.get("login_lock_minutes") or 10)
    cutoff = (utcnow() - timedelta(minutes=lock_min)).isoformat(timespec="seconds")
    r = con.execute("SELECT COUNT(*) AS n, MAX(ts) AS last FROM login_failures WHERE username = ? AND ts > ?",
                    (username.casefold(), cutoff)).fetchone()
    n = r["n"] or 0
    locked = n >= int(st.get("login_max_fails") or 5)
    until = None
    if locked and r["last"]:
        until = (datetime.fromisoformat(r["last"]) + timedelta(minutes=lock_min)).isoformat(timespec="seconds")
    return {"fails": n, "locked": locked, "locked_until": until}


def account_extra(con, u) -> dict:
    """Дополнение к строке списка учётных записей: блокировка, открытые сеансы, уведомление о ПД.
    Результатов и баллов здесь нет: администратор их не видит."""
    sessions = con.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (u["id"],)).fetchone()[0]
    cur = current_notice(con)
    ack = con.execute("SELECT kind, ts FROM consents WHERE user_id = ? AND version = ? ORDER BY id DESC LIMIT 1",
                      (u["id"], cur["version"])).fetchone() if cur else None
    return {**lock_info(con, u["username"]), "sessions": sessions,
            "notice": (dict(ack) if ack else None), "erased": u["username"].startswith("deleted_")}


@router.post("/api/admin/users/{uid}/unlock")
def admin_unlock(uid: int, user=Depends(need("admin")), con=Depends(M.get_db)):
    u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    n = con.execute("DELETE FROM login_failures WHERE username = ?", (u["username"].casefold(),)).rowcount
    db.audit(con, user["id"], "user_unlock", f"user:{uid}", username=u["username"], fails=n)
    return {"ok": True}


@router.post("/api/admin/users/{uid}/logout")
def admin_logout_user(uid: int, user=Depends(need("admin")), con=Depends(M.get_db)):
    """завершение сеанса — администратор закрывает все открытые сеансы пользователя."""
    u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    n = con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,)).rowcount
    db.audit(con, user["id"], "user_logout", f"user:{uid}", username=u["username"], sessions=n)
    return {"ok": True, "closed": n}


# ================================================================ уведомление и согласие

DEFAULT_NOTICE = """Уведомление об обработке персональных данных
Учебный центр Marine Bolashak

1. Цель. Учебные тренировки и внутренняя оценка навыков радиосвязи на тренажёре VHF DSC: выдача заданий, запись и распознавание ваших голосовых передач, расчёт баллов, проверка экзаменатором, протокол.
2. Какие данные. ФИО, логин, учебный идентификатор, группа; записи голоса при нажатии PTT; тексты распознавания; действия на виртуальной станции; баллы, заключения и решения экзаменатора; время входа.
3. Сроки хранения. Аудио — {audio} дн., ответы и тексты распознавания — {answers} дн., протоколы — {protocols} дн., технические журналы — {logs} дн. Записи, по которым идёт проверка или рассматривается возражение, хранятся до её окончания.
4. Кто получает. Инструкторы вашей группы, экзаменаторы центра; администратор системы — только учётную запись. Данные хранятся на сервере центра в Республике Казахстан. Внешним сервисам и для обучения внешних моделей данные не передаются.
5. Голос используется только для распознавания содержания передачи, не для установления личности.
6. Ваши права. Вы можете получить копию своих данных, попросить исправить или удалить их: «Справка → Мои данные» или обратитесь к администратору{contacts}. Удаление выполняется в пределах применимых оснований: доказательства действующей проверки удаляются после её окончания."""


def notice_vars(con):
    st = db.get_settings(con)
    return {"audio": st["retention_audio_days"], "answers": st["retention_answers_days"],
            "protocols": st["retention_protocol_days"], "logs": st["retention_logs_days"],
            "contacts": (": " + st["contacts"]) if st.get("contacts") else ""}


def current_notice(con):
    r = con.execute("SELECT * FROM consent_texts ORDER BY version DESC LIMIT 1").fetchone()
    if not r:  # первая версия текста создаётся автоматически (её утверждает центр)
        con.execute("INSERT INTO consent_texts (basis, requires_consent, body, created_by, created_at) VALUES (?,?,?,?,?)",
                    ("Согласие слушателя (ст. 8 Закона РК «О персональных данных и их защите»)", 1, DEFAULT_NOTICE,
                     None, db.now()))
        r = con.execute("SELECT * FROM consent_texts ORDER BY version DESC LIMIT 1").fetchone()
    return dict(r)


def render_notice(con, n):
    try:
        return n["body"].format(**notice_vars(con))
    except (KeyError, ValueError, IndexError):
        return n["body"]


def require_notice(con, user_or_id):
    """До записи голоса слушатель ознакомлен с действующей версией уведомления и, если нужно, дал согласие."""
    uid = user_or_id if isinstance(user_or_id, int) else user_or_id["id"]
    n = current_notice(con)
    if not con.execute("SELECT 1 FROM consents WHERE user_id = ? AND version = ?", (uid, n["version"])).fetchone():
        raise HTTPException(428, "Сначала прочитайте уведомление об обработке персональных данных"
                                 + (" и подтвердите согласие" if n["requires_consent"] else "") + "")


@router.get("/api/notice")
def notice_get(user=Depends(M.current_user), con=Depends(M.get_db)):
    n = current_notice(con)
    ack = con.execute("SELECT kind, ts, method FROM consents WHERE user_id = ? AND version = ? ORDER BY id DESC LIMIT 1",
                      (user["id"], n["version"])).fetchone()
    return {"version": n["version"], "basis": n["basis"], "requires_consent": bool(n["requires_consent"]),
            "text": render_notice(con, n), "accepted": dict(ack) if ack else None}


class NoticeAccept(BaseModel):
    version: int
    consent: bool = False


@router.post("/api/notice/accept")
def notice_accept(data: NoticeAccept, user=Depends(M.current_user), con=Depends(M.get_db)):
    n = current_notice(con)
    if data.version != n["version"]:
        raise HTTPException(409, "Текст уведомления обновился: прочитайте новую версию")
    if n["requires_consent"] and not data.consent:
        raise HTTPException(422, "Отметьте согласие, чтобы продолжить")
    kind = "consent" if n["requires_consent"] else "notice"
    con.execute("INSERT INTO consents (user_id, version, kind, method, ts) VALUES (?,?,?,?,?)",
                (user["id"], n["version"], kind, "электронная отметка в интерфейсе тренажёра после показа текста", db.now()))
    return {"ok": True}


class NoticeNew(BaseModel):
    basis: str
    requires_consent: bool = True
    body: str


@router.get("/api/admin/notice")
def admin_notice(user=Depends(need("admin")), con=Depends(M.get_db)):
    current_notice(con)
    out = []
    for r in con.execute("SELECT * FROM consent_texts ORDER BY version DESC"):
        n = con.execute("SELECT COUNT(DISTINCT user_id) FROM consents WHERE version = ?", (r["version"],)).fetchone()[0]
        out.append({**dict(r), "author": S.name_of(con, r["created_by"]) if r["created_by"] else "система", "accepted": n,
                    "preview": render_notice(con, r)})
    total = con.execute("SELECT COUNT(*) FROM users WHERE active = 1 AND username NOT LIKE 'deleted\\_%' ESCAPE '\\'").fetchone()[0]
    return {"versions": out, "users": total, "placeholders": "{audio} {answers} {protocols} {logs} {contacts}"}


@router.post("/api/admin/notice")
def admin_notice_new(data: NoticeNew, user=Depends(need("admin")), con=Depends(M.get_db)):
    body = data.body.strip()
    basis = " ".join(data.basis.split())[:300]
    if len(body) < 50 or len(basis) < 5:
        raise HTTPException(422, "Укажите правовое основание и полный текст уведомления (цели, состав данных, сроки, получатели, порядок обращения)")
    cur = con.execute("INSERT INTO consent_texts (basis, requires_consent, body, created_by, created_at) VALUES (?,?,?,?,?)",
                      (basis, 1 if data.requires_consent else 0, body[:20000], user["id"], db.now()))
    db.audit(con, user["id"], "notice_version", f"notice:{cur.lastrowid}", basis=basis, requires_consent=data.requires_consent)
    return {"version": cur.lastrowid}


# ================================================================ свободное место и мониторинг

def disk_state(con):
    du = shutil.disk_usage(BASE)
    need_mb = int(db.get_settings(con).get("min_free_mb") or 2048)
    return {"free_mb": du.free // 1048576, "total_mb": du.total // 1048576, "min_free_mb": need_mb,
            "ok": du.free // 1048576 >= need_mb}


def require_free_space(con):
    d = disk_state(con)
    if not d["ok"]:
        raise HTTPException(507, f"На сервере мало свободного места ({d['free_mb']} МБ, нужно не меньше {d['min_free_mb']} МБ). "
                                 "Новый экзамен не начнётся, пока администратор не освободит место.")


def folder_size(path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def last_backup():
    if not BACKUP_DIR.exists():
        return None
    files = sorted(list(BACKUP_DIR.glob("backup_*.zip")) + list(BACKUP_DIR.glob("journal_*.db")),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None
    return {"name": files[0].name, "ts": datetime.fromtimestamp(files[0].stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}


@router.get("/api/admin/system")
def admin_system(user=Depends(need("admin")), con=Depends(M.get_db)):
    day = (utcnow() - timedelta(days=1)).isoformat(timespec="seconds")
    rec_err = con.execute("SELECT COUNT(*) FROM attempt_events WHERE code = 'speech' AND ts > ? AND data LIKE '%\"error\"%'",
                          (day,)).fetchone()[0]
    mic_fail = con.execute("SELECT COUNT(*) FROM attempt_events WHERE code = 'mic_fail' AND ts > ?", (day,)).fetchone()[0]
    stt_ok = M._stt["mod"] is not None
    run = con.execute("SELECT * FROM integrity_runs ORDER BY id DESC LIMIT 1").fetchone()
    roles = {}
    for u in con.execute("SELECT * FROM users WHERE active = 1"):
        for r in db.roles_of(u):
            roles[r] = roles.get(r, 0) + 1
    online = sum(1 for p in S.PRES.values() if (utcnow().timestamp() - p.get("ts", 0)) < 15)
    pending = con.execute("SELECT COUNT(*) FROM pd_requests WHERE status = 'new'").fetchone()[0]
    locked = sum(1 for u in con.execute("SELECT username FROM users") if lock_info(con, u["username"])["locked"])
    return {
        "version": S.APP_VERSION,
        "disk": disk_state(con),
        "sizes_mb": {"db": round(M.db.DB_PATH.stat().st_size / 1048576, 1) if M.db.DB_PATH.exists() else 0,
                     "audio": round(folder_size(M.AUDIO_DIR) / 1048576, 1),
                     "backups": round(folder_size(BACKUP_DIR) / 1048576, 1)},
        "asr": {"ready": stt_ok, "error": M._stt["err"], "queue": max(0, M.STT_STATS["queue"]), "done": M.STT_STATS["done"],
                "errors": M.STT_STATS["errors"], "last_ms": M.STT_STATS["last_ms"]},
        "recording_errors_24h": rec_err, "mic_fail_24h": mic_fail,
        "last_backup": last_backup(),
        "integrity": ({"ts": run["ts"], "ok": bool(run["ok"]), "summary": jl(run["summary"])} if run else None),
        "users": roles, "accounts": con.execute("SELECT COUNT(*) FROM users WHERE active = 1").fetchone()[0], "online": online, "locked": locked, "pd_pending": pending,
        "external": EXTERNAL,
    }


# SEC04, TEC02: перечень внешних сервисов. Базовая поставка работает без интернета; передача наружу выключена.
EXTERNAL = [
    {"name": "Распознавание речи", "where": "локально на сервере центра (faster-whisper, папка engine)", "external": False},
    {"name": "Шрифты интерфейса", "where": "локально (папка static/fonts)", "external": False},
    {"name": "Голос собеседника", "where": "синтез речи браузера: выбирается локальный голос Windows; текст реплик — учебный, без персональных данных",
     "external": False},
    {"name": "Передача записей внешнему сервису", "where": "выключена; учебные записи не используются для обучения внешних моделей",
     "external": False},
]


# ================================================================ контроль целостности

CHECK_LOCK = threading.Lock()


def run_integrity(con, actor_id=None) -> dict:
    """Проверяет базу, записи голоса, карточки сценариев, тексты, модель распознавания и резервные копии.
    Повреждённый или пропавший файл попадает в список проблем; ничего не исправляется молча."""
    with CHECK_LOCK:
        problems, stats = [], {}
        # 1. база данных
        q = con.execute("PRAGMA quick_check").fetchone()[0]
        stats["db"] = q
        if q != "ok":
            problems.append({"what": "База данных journal.db", "issue": "встроенная проверка SQLite: " + str(q)[:200]})
        # 2. записи голоса
        known = {r["path"]: dict(r) for r in con.execute("SELECT * FROM file_integrity WHERE kind = 'audio'")}
        n_ok = n_new = 0
        for e in con.execute("SELECT id, attempt_id, data FROM attempt_events WHERE code = 'speech'"):
            d = jl(e["data"])
            f = d.get("file")
            if not f or d.get("audio_deleted"):
                continue
            p = BASE / f
            want = d.get("sha256") or (known.get(f) or {}).get("sha256")
            if not p.exists():
                problems.append({"what": f"Запись голоса (попытка №{e['attempt_id']}, событие №{e['id']})", "issue": "файл отсутствует",
                                 "path": f})
                continue
            got = sha256_file(p)
            if want is None:  # запись старой версии: контрольная сумма фиксируется при первой проверке
                con.execute("INSERT OR REPLACE INTO file_integrity (path, kind, sha256, bytes, registered_at) VALUES (?,?,?,?,?)",
                            (f, "audio", got, p.stat().st_size, db.now()))
                n_new += 1
            elif got != want:
                problems.append({"what": f"Запись голоса (попытка №{e['attempt_id']}, событие №{e['id']})",
                                 "issue": "содержимое изменилось: файл повреждён или заменён", "path": f})
            else:
                n_ok += 1
        stats["audio"] = {"ok": n_ok, "registered_now": n_new}
        # 3. карточки сценариев: читаются, и каждая версия записана в журнал (новая версия = запись «Содержание»)
        n_sc = 0
        for p in sorted(M.SCEN_DIR.glob("S*.json")):
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError) as err:
                problems.append({"what": f"Карточка сценария {p.name}", "issue": f"не читается: {err}"[:200], "path": "scenarios/" + p.name})
                continue
            M.record_content(con, p.stem)
            n_sc += 1
        stats["scenarios"] = n_sc
        for p in sorted(S.CONTENT_DIR.glob("*.json")):
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError) as err:
                problems.append({"what": f"Тексты {p.name}", "issue": f"не читается: {err}"[:200], "path": "content/" + p.name})
        # 4. модель распознавания: сумма фиксируется при первой проверке, дальше сравнивается
        eng = BASE / "engine"
        n_m = 0
        for p in sorted(eng.glob("*")) if eng.exists() else []:
            if not p.is_file():
                continue
            rel = p.relative_to(BASE).as_posix()
            got = sha256_file(p)
            row = con.execute("SELECT sha256 FROM file_integrity WHERE path = ?", (rel,)).fetchone()
            if not row:
                con.execute("INSERT INTO file_integrity (path, kind, sha256, bytes, registered_at) VALUES (?,?,?,?,?)",
                            (rel, "model", got, p.stat().st_size, db.now()))
            elif row["sha256"] != got:
                problems.append({"what": f"Модель распознавания {p.name}", "issue": "файл изменился с момента первой проверки "
                                 "(повреждение или замена модели)", "path": rel})
            n_m += 1
        stats["model_files"] = n_m
        # 5. резервные копии
        n_b = 0
        if BACKUP_DIR.exists():
            for p in sorted(list(BACKUP_DIR.glob("backup_*.zip")) + list(BACKUP_DIR.glob("journal_*.db"))):
                sf = p.with_name(p.name + ".sha256")
                if not sf.exists():
                    continue
                if sf.read_text(encoding="utf-8").split()[0] != sha256_file(p):
                    problems.append({"what": f"Резервная копия {p.name}", "issue": "контрольная сумма не совпадает: копия повреждена",
                                     "path": "backups/" + p.name})
                n_b += 1
        stats["backups"] = n_b
        ok = not problems
        summary = {"stats": stats, "problems": problems}
        con.execute("INSERT INTO integrity_runs (ts, actor_id, ok, summary) VALUES (?,?,?,?)",
                    (db.now(), actor_id, 1 if ok else 0, json.dumps(summary, ensure_ascii=False)))
        db.audit(con, actor_id, "integrity_check", "files", ok=ok, problems=len(problems))
        con.commit()
        return {"ok": ok, **summary, "ts": db.now()}


@router.post("/api/admin/integrity/check")
def admin_integrity(user=Depends(need("admin")), con=Depends(M.get_db)):
    return run_integrity(con, user["id"])


@router.get("/api/admin/integrity/history")
def admin_integrity_hist(user=Depends(need("admin")), con=Depends(M.get_db)):
    return [{"ts": r["ts"], "ok": bool(r["ok"]), "by": S.name_of(con, r["actor_id"]) if r["actor_id"] else "автоматически при запуске",
             "summary": jl(r["summary"])} for r in con.execute("SELECT * FROM integrity_runs ORDER BY id DESC LIMIT 20")]


# ================================================================ резервное копирование базы и аудио

@router.post("/api/admin/backup/full")
def admin_backup_full(user=Depends(need("admin")), con=Depends(M.get_db)):
    """Одна копия: база, аудио, карточки сценариев, тексты и manifest.json с SHA-256 каждого файла."""
    need_bytes = (M.db.DB_PATH.stat().st_size if M.db.DB_PATH.exists() else 0) + folder_size(M.AUDIO_DIR)
    if shutil.disk_usage(BASE).free < need_bytes * 1.2 + 50 * 1048576:
        raise HTTPException(507, "Недостаточно свободного места для резервной копии")
    BACKUP_DIR.mkdir(exist_ok=True)
    name = "backup_" + utcnow().strftime("%Y%m%d_%H%M%S") + ".zip"
    con.commit()
    manifest = {"app_version": S.APP_VERSION, "created_utc": db.now(), "files": {}}
    with tempfile.TemporaryDirectory() as tmp:
        snap = f"{tmp}/journal.db"
        dst = sqlite3.connect(snap)
        con.backup(dst)
        dst.close()
        with zipfile.ZipFile(BACKUP_DIR / name, "w", zipfile.ZIP_DEFLATED) as z:
            def put(src, arc):
                z.write(src, arc)
                manifest["files"][arc] = sha256_file(src)
            put(snap, "journal.db")
            for folder in (M.AUDIO_DIR, M.SCEN_DIR, S.CONTENT_DIR):
                if folder.exists():
                    for p in sorted(folder.rglob("*")):
                        if p.is_file():
                            put(p, p.relative_to(BASE).as_posix())
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    digest = sha256_file(BACKUP_DIR / name)
    (BACKUP_DIR / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="utf-8")
    db.audit(con, user["id"], "backup_create", name, sha256=digest, files=len(manifest["files"]))
    return {"name": name, "files": len(manifest["files"]), "mb": round((BACKUP_DIR / name).stat().st_size / 1048576, 1)}


@router.get("/api/admin/backup/list")
def admin_backup_list(user=Depends(need("admin"))):
    out = []
    if BACKUP_DIR.exists():
        for p in sorted(list(BACKUP_DIR.glob("backup_*.zip")) + list(BACKUP_DIR.glob("journal_*.db")),
                        key=lambda x: x.stat().st_mtime, reverse=True):
            sf = p.with_name(p.name + ".sha256")
            vf = p.with_name(p.name + ".verified.json")
            want = sf.read_text(encoding="utf-8").split()[0] if sf.exists() else None
            out.append({"name": p.name, "kind": "база и аудио" if p.suffix == ".zip" else "только база (v14)",
                        "mb": round(p.stat().st_size / 1048576, 2),
                        "ts": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
                        "intact": (want == sha256_file(p)) if want else None,
                        "verified": json.loads(vf.read_text(encoding="utf-8")) if vf.exists() else None})
    return out


class BackupName(BaseModel):
    name: str


@router.post("/api/admin/backup/verify")
def admin_backup_verify(data: BackupName, user=Depends(need("admin")), con=Depends(M.get_db)):
    """Проверка восстановления: копия разворачивается во временную папку, как на чистом стенде,
    сверяются контрольные суммы всех файлов, база открывается и проверяется, считаются записи."""
    p = BACKUP_DIR / data.name
    if "/" in data.name or "\\" in data.name or not p.exists():
        raise HTTPException(404, "Копия не найдена")
    res = {"name": data.name, "ts": db.now(), "by": S.name_of(con, user["id"])}
    with tempfile.TemporaryDirectory() as tmp:
        if p.suffix == ".zip":
            with zipfile.ZipFile(p) as z:
                z.extractall(tmp)
            man = json.loads(open(f"{tmp}/manifest.json", encoding="utf-8").read())
            bad = [arc for arc, h in man["files"].items() if sha256_file(f"{tmp}/{arc}") != h]
            res["files"] = len(man["files"])
            res["bad_files"] = bad
            dbp = f"{tmp}/journal.db"
        else:
            shutil.copy(p, f"{tmp}/journal.db")
            res["files"], res["bad_files"] = 1, []
            dbp = f"{tmp}/journal.db"
        c2 = sqlite3.connect(dbp)
        try:
            res["db_check"] = c2.execute("PRAGMA integrity_check").fetchone()[0]
            res["counts"] = {t: c2.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                             for t in ("users", "attempts", "attempt_events", "exams", "reviews", "audit")
                             if c2.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone()}
        finally:
            c2.close()
    res["ok"] = res["db_check"] == "ok" and not res["bad_files"]
    p.with_name(p.name + ".verified.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    db.audit(con, user["id"], "backup_verify", data.name, ok=res["ok"], bad=len(res["bad_files"]))
    return res


# ================================================================ сроки хранения

def protected_attempt(con, att) -> bool:
    """Доказательства действующей проверки не удаляются: идёт, техническое прерывание, экзамен без решения."""
    if att["status"] in ("in_progress", "tech"):
        return True
    return att["mode"] == S.EXAM_MODE and not S.last_decision(con, att["id"])


@router.get("/api/admin/retention/overview")
def admin_retention_overview(user=Depends(need("admin")), con=Depends(M.get_db)):
    st = db.get_settings(con)
    days, cand, kept = S.retention_candidates(con)

    def older(k):
        return (utcnow() - timedelta(days=int(st[k]))).isoformat(timespec="seconds")
    ans = 0
    for a in con.execute("SELECT * FROM attempts WHERE COALESCE(finished_at, started_at) < ?", (older("retention_answers_days"),)):
        if not protected_attempt(con, a) and con.execute(
                "SELECT 1 FROM attempt_events WHERE attempt_id = ? AND code = 'speech' AND data NOT LIKE '%\"text_erased\"%'",
                (a["id"],)).fetchone():
            ans += 1
    prot = con.execute("SELECT COUNT(*) FROM attempts WHERE status = 'finished' AND finished_at < ?",
                       (older("retention_protocol_days"),)).fetchone()[0]
    logs = con.execute("SELECT COUNT(*) FROM login_failures").fetchone()[0] + con.execute(
        "SELECT COUNT(*) FROM integrity_runs WHERE ts < ?", (older("retention_logs_days"),)).fetchone()[0]
    return {"audio": {"days": days, "to_delete": len(cand), "protected": kept},
            "answers": {"days": int(st["retention_answers_days"]), "attempts": ans},
            "protocols": {"days": int(st["retention_protocol_days"]), "attempts": prot},
            "logs": {"days": int(st["retention_logs_days"]), "records": logs}}


def erase_answers(con, att_id):
    """Тексты распознавания удаляются из событий и из сохранённого разбора; баллы остаются."""
    n = 0
    for e in con.execute("SELECT id, data, text FROM attempt_events WHERE attempt_id = ? AND code = 'speech'", (att_id,)).fetchall():
        d = jl(e["data"])
        if d.get("text_erased"):
            continue
        d["text"] = ""
        d["text_erased"] = db.now()
        con.execute("UPDATE attempt_events SET data = ?, text = ? WHERE id = ?",
                    (json.dumps(d, ensure_ascii=False), f"Речь CH{d.get('ch')}: [текст удалён по сроку хранения или запросу]", e["id"]))
        n += 1
    r = con.execute("SELECT details FROM attempt_results WHERE attempt_id = ?", (att_id,)).fetchone()
    if r:
        det = jl(r["details"])
        for s in det.get("speech") or []:
            s["text"] = ""
        for it in (det.get("voice") or {}).get("items") or []:
            if it.get("said"):
                it["said"] = []
        con.execute("UPDATE attempt_results SET details = ? WHERE attempt_id = ?", (json.dumps(det, ensure_ascii=False), att_id))
    return n


class RetentionApply(BaseModel):
    kind: str  # answers / logs


@router.post("/api/admin/retention/apply2")
def admin_retention_apply2(data: RetentionApply, user=Depends(need("admin")), con=Depends(M.get_db)):
    st = db.get_settings(con)
    if data.kind == "answers":
        cutoff = (utcnow() - timedelta(days=int(st["retention_answers_days"]))).isoformat(timespec="seconds")
        n = kept = 0
        for a in con.execute("SELECT * FROM attempts WHERE COALESCE(finished_at, started_at) < ?", (cutoff,)).fetchall():
            if protected_attempt(con, a):
                kept += 1
                continue
            n += erase_answers(con, a["id"])
        db.audit(con, user["id"], "retention_answers", "answers", erased=n, protected=kept)
        return {"erased": n, "protected": kept}
    if data.kind == "logs":
        cutoff = (utcnow() - timedelta(days=int(st["retention_logs_days"]))).isoformat(timespec="seconds")
        lock_cut = (utcnow() - timedelta(minutes=int(st["login_lock_minutes"]))).isoformat(timespec="seconds")
        n = con.execute("DELETE FROM login_failures WHERE ts < ?", (lock_cut,)).rowcount
        n += con.execute("DELETE FROM integrity_runs WHERE ts < ?", (cutoff,)).rowcount
        db.audit(con, user["id"], "retention_logs", "logs", deleted=n)
        return {"deleted": n}
    raise HTTPException(422, "Неизвестный вид данных")


# ================================================================ запросы по персональным данным

PD_KIND = {"access": "копия данных", "correct": "исправление", "delete": "удаление"}


class PdNew(BaseModel):
    kind: str
    text: str = ""
    user_id: Optional[int] = None


def pd_row(con, r):
    u = S.user_brief(con, r["user_id"]) or {}
    return {**dict(r), "user": u.get("full_name") or u.get("username"), "username": u.get("username"),
            "kind_ru": PD_KIND.get(r["kind"], r["kind"]), "handled": S.name_of(con, r["handled_by"]) if r["handled_by"] else None}


@router.post("/api/my/pd-request")
def my_pd_request(data: PdNew, user=Depends(M.current_user), con=Depends(M.get_db)):
    if data.kind not in PD_KIND:
        raise HTTPException(422, "Выберите вид запроса")
    cur = con.execute("INSERT INTO pd_requests (user_id, kind, text, source, received_at) VALUES (?,?,?,?,?)",
                      (user["id"], data.kind, data.text.strip()[:1000], "listener", db.now()))
    db.audit(con, user["id"], "pd_request", f"pd:{cur.lastrowid}", kind=data.kind)
    return {"id": cur.lastrowid}


@router.get("/api/my/pd-requests")
def my_pd_requests(user=Depends(M.current_user), con=Depends(M.get_db)):
    return [pd_row(con, r) for r in con.execute("SELECT * FROM pd_requests WHERE user_id = ? ORDER BY id DESC", (user["id"],))]


@router.get("/api/admin/pd/requests")
def admin_pd_list(user=Depends(need("admin")), con=Depends(M.get_db)):
    return [pd_row(con, r) for r in con.execute("SELECT * FROM pd_requests ORDER BY status = 'new' DESC, id DESC LIMIT 300")]


@router.post("/api/admin/pd/requests")
def admin_pd_new(data: PdNew, user=Depends(need("admin")), con=Depends(M.get_db)):
    if data.kind not in PD_KIND or not data.user_id:
        raise HTTPException(422, "Выберите пользователя и вид запроса")
    if not S.user_brief(con, data.user_id):
        raise HTTPException(404, "Пользователь не найден")
    cur = con.execute("INSERT INTO pd_requests (user_id, kind, text, source, received_at) VALUES (?,?,?,?,?)",
                      (data.user_id, data.kind, data.text.strip()[:1000], "admin", db.now()))
    db.audit(con, user["id"], "pd_request", f"pd:{cur.lastrowid}", kind=data.kind, user=data.user_id)
    return {"id": cur.lastrowid}


class PdClose(BaseModel):
    status: str  # done / rejected
    result: str


@router.post("/api/admin/pd/requests/{rid}/close")
def admin_pd_close(rid: int, data: PdClose, user=Depends(need("admin")), con=Depends(M.get_db)):
    r = con.execute("SELECT * FROM pd_requests WHERE id = ?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "Запрос не найден")
    if data.status not in ("done", "rejected") or len(data.result.strip()) < 3:
        raise HTTPException(422, "Укажите результат (что сделано или основание отказа)")
    con.execute("UPDATE pd_requests SET status = ?, result = ?, handled_by = ?, closed_at = ? WHERE id = ?",
                (data.status, data.result.strip()[:1000], user["id"], db.now(), rid))
    db.audit(con, user["id"], "pd_request_close", f"pd:{rid}", status=data.status, result=data.result.strip()[:200])
    return {"ok": True}


def user_export_zip(con, uid) -> bytes:
    """Копия данных человека (SEC07, запрос доступа): профиль, согласия, попытки с событиями, тексты и аудио."""
    u = con.execute("SELECT id, username, full_name, student_code, group_id, created_at, roles FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("profile.json", json.dumps({**dict(u), "group": (S.user_brief(con, uid) or {}).get("group_name")}, ensure_ascii=False, indent=1))
        z.writestr("consents.json", json.dumps([dict(r) for r in con.execute(
            "SELECT version, kind, method, ts FROM consents WHERE user_id = ? ORDER BY id", (uid,))], ensure_ascii=False, indent=1))
        atts = []
        for a in con.execute("SELECT * FROM attempts WHERE user_id = ? ORDER BY id", (uid,)).fetchall():
            res = M.stored_result(con, a["id"])
            eff = S.effective(con, a, res) if res else {}
            evs = []
            for e in con.execute("SELECT id, ts, channel, text, code, data FROM attempt_events WHERE attempt_id = ? ORDER BY id", (a["id"],)):
                d = jl(e["data"])
                evs.append({"id": e["id"], "ts": e["ts"], "channel": e["channel"], "text": e["text"]})
                if e["code"] == "speech" and d.get("file") and not d.get("audio_deleted"):
                    p = BASE / d["file"]
                    if p.exists() and M.AUDIO_DIR.resolve() in p.resolve().parents:
                        z.write(p, "audio/" + p.parent.name + "/" + p.name)
            atts.append({"id": a["id"], "scenario": a["scenario_id"], "mode": a["mode"], "status": a["status"],
                         "started_at": a["started_at"], "finished_at": a["finished_at"], "total": eff.get("total"),
                         "verdict": S.VERDICT_RU.get(eff.get("verdict_key")), "decision": (eff.get("decision") or {}).get("title"),
                         "events": evs})
        z.writestr("attempts.json", json.dumps(atts, ensure_ascii=False, indent=1))
        z.writestr("README.txt", "Копия персональных данных из тренажёра MB-VHF-DSC.\n"
                                 "profile.json — учётная запись; consents.json — подтверждения уведомления;\n"
                                 "attempts.json — попытки, события и итоги; audio — записи ваших передач.\n")
    return buf.getvalue()


def zip_response(data: bytes, name: str):
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/my/data")
def my_data(user=Depends(M.current_user), con=Depends(M.get_db)):
    if S.in_exam(con, user):
        raise HTTPException(423, "Во время экзамена выгрузка недоступна")
    db.audit(con, user["id"], "pd_export_self", f"user:{user['id']}")
    return zip_response(user_export_zip(con, user["id"]), f"my_data_{user['username']}.zip")


@router.get("/api/admin/pd/users/{uid}/export")
def admin_pd_export(uid: int, user=Depends(need("admin")), con=Depends(M.get_db)):
    db.audit(con, user["id"], "pd_export", f"user:{uid}")
    return zip_response(user_export_zip(con, uid), f"pd_user_{uid}.zip")


def erase_user(con, uid, actor_id=None, reason=""):
    """Удаление персональных данных из рабочего хранилища: аудио и тексты удаляются, ФИО и логин обезличиваются.
    Баллы и протоколы остаются без имени (учебная статистика). Действующая проверка блокирует удаление."""
    u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    if "admin" in db.roles_of(u) and not S.admins_left(con, uid):
        raise HTTPException(409, "Нельзя удалить последнего администратора")
    busy = [a["id"] for a in con.execute("SELECT * FROM attempts WHERE user_id = ?", (uid,)).fetchall() if protected_attempt(con, a)]
    if busy:
        raise HTTPException(409, "Идёт проверка (попытки № " + ", ".join(map(str, busy[:10])) + "): доказательства действующей "
                                 "проверки удаляются только после решения экзаменатора")
    files = 0
    for a in con.execute("SELECT id FROM attempts WHERE user_id = ?", (uid,)).fetchall():
        for e in con.execute("SELECT id, data FROM attempt_events WHERE attempt_id = ? AND code = 'speech'", (a["id"],)).fetchall():
            d = jl(e["data"])
            if d.get("file") and not d.get("audio_deleted"):
                p = (BASE / d["file"]).resolve()
                if M.AUDIO_DIR.resolve() in p.parents and p.exists():
                    p.unlink()
                    files += 1
                d["audio_deleted"] = db.now()
                con.execute("UPDATE attempt_events SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), e["id"]))
        erase_answers(con, a["id"])
    salt, h = db.hash_password(secrets.token_hex(16))
    con.execute("UPDATE users SET username = ?, full_name = ?, student_code = NULL, active = 0, password_salt = ?, password_hash = ?"
                " WHERE id = ?", (f"deleted_{uid}", f"Удалён по запросу (№{uid})", salt, h, uid))
    con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    con.execute("DELETE FROM login_failures WHERE username = ?", (u["username"].casefold(),))
    # список хранится вне базы: после восстановления старой копии удаление повторяется при запуске
    lst = json.loads(ERASED_FILE.read_text(encoding="utf-8")) if ERASED_FILE.exists() else []
    if uid not in [x["id"] for x in lst]:
        lst.append({"id": uid, "ts": db.now()})
        ERASED_FILE.write_text(json.dumps(lst, ensure_ascii=False, indent=1), encoding="utf-8")
    db.audit(con, actor_id, "pd_erase", f"user:{uid}", audio_files=files, reason=reason[:200])
    return files


class Erase(BaseModel):
    reason: str
    request_id: Optional[int] = None


@router.post("/api/admin/pd/users/{uid}/erase")
def admin_pd_erase(uid: int, data: Erase, user=Depends(need("admin")), con=Depends(M.get_db)):
    if len(data.reason.strip()) < 5:
        raise HTTPException(422, "Укажите основание удаления (например, номер запроса)")
    if uid == user["id"]:
        raise HTTPException(409, "Свою учётную запись удаляет другой администратор")
    n = erase_user(con, uid, user["id"], data.reason)
    if data.request_id:
        con.execute("UPDATE pd_requests SET status = 'done', result = ?, handled_by = ?, closed_at = ? WHERE id = ?",
                    (f"Данные удалены из рабочего хранилища (аудио: {n}); из резервных копий выводятся по сроку их хранения",
                     user["id"], db.now(), data.request_id))
    return {"ok": True, "audio_files": n}


def reapply_erasures(con):
    if not ERASED_FILE.exists():
        return
    for x in json.loads(ERASED_FILE.read_text(encoding="utf-8")):
        u = con.execute("SELECT username FROM users WHERE id = ?", (x["id"],)).fetchone()
        if u and not u["username"].startswith("deleted_"):
            try:
                erase_user(con, x["id"], None, "повторно после восстановления из резервной копии")
            except HTTPException:
                pass


# ================================================================ журнал изменений по категориям

CAT_RU = {"rights": "Права доступа", "content": "Содержание", "exam": "Параметры экзамена", "scores": "Баллы и решения",
          "tech": "Технические параметры", "backup": "Резервирование и целостность", "pd": "Персональные данные",
          "export": "Выгрузки", "work": "Учебная работа"}
EXAM_KEYS = {"exam_requires_assignment", "listener_feedback"}
SET_RU = {"allow_register": "самостоятельная регистрация", "exam_requires_assignment": "экзамен только по назначению",
          "listener_feedback": "что слушатель видит по экзамену", "session_hours": "срок сеанса, ч", "tz_offset": "часовой пояс, ч",
          "tz_name": "название пояса", "brand": "бренд", "tts_voice": "голос станции", "contacts": "контакты", "retention_audio_days": "хранить аудио, дн.",
          "retention_protocol_days": "хранить протоколы, дн.", "retention_logs_days": "хранить журналы, дн.",
          "retention_answers_days": "хранить ответы, дн.", "login_max_fails": "неудачных входов до блокировки",
          "login_lock_minutes": "блокировка входа, мин", "min_free_mb": "минимум свободного места, МБ"}
ROLE_SET = lambda rs: ", ".join(S.ROLE_RU.get(r, r) for r in (rs or [])) or "—"


def audit_cats(a, d):
    if a in ("user_create", "user_edit", "group_edit", "group_member_add", "group_member_remove", "user_unlock", "user_logout",
             "seed_test_accounts", "password_change"):
        return ["rights"]
    if a.startswith("bank_"):
        return ["content"] if a != "bank_export" else ["export"]
    if a == "theory_profile":
        return ["exam"]
    if a == "theory_decision":
        return ["scores"]
    if a.startswith("content") or a == "notice_version" or a.startswith("scenario_"):
        return ["content"] if a != "notice_version" else ["content", "pd"]
    if a.startswith("exam_profile"):
        return ["exam"]
    if a in ("review_adjust", "review_decision", "tech_stop") or a.startswith("objection"):
        return ["scores"]
    if a == "settings_change":
        keys = set((d.get("changes") or {}).keys())
        return (["exam"] if keys & EXAM_KEYS else []) + (["tech"] if keys - EXAM_KEYS else [])
    if a.startswith("backup") or a == "integrity_check":
        return ["backup"]
    if a.startswith("pd_") or a.startswith("retention"):
        return ["pd"]
    if a.startswith("export"):
        return ["export"]
    return ["work"]


def audit_text(con, a, d, target, show_scores):
    ch = d.get("changes") or {}
    if a == "user_create":
        return f"Создана учётная запись {d.get('username')}: роли — {ROLE_SET(d.get('roles'))}"
    if a == "user_edit":
        parts = []
        for k, v in ch.items():
            if k == "roles":
                parts.append(f"роли: {ROLE_SET(v[0])} → {ROLE_SET(v[1])}")
            elif k == "active":
                parts.append("включена" if v[1] else "отключена")
            elif k == "password":
                parts.append("пароль сброшен")
            elif k == "group_id":
                parts.append("группа изменена")
            elif k == "full_name":
                parts.append(f"ФИО: {v[0]} → {v[1]}")
            elif k == "student_code":
                parts.append("учебный ID изменён")
        return f"Учётная запись {d.get('username')}: " + "; ".join(parts)
    if a == "group_edit":
        p = []
        if "name" in ch:
            p.append(f"название «{ch['name'][0]}» → «{ch['name'][1]}»")
        if "staff" in ch:
            p.append("инструкторы: " + ", ".join(S.name_of(con, i) for i in ch["staff"][1]) if ch["staff"][1] else "инструкторы сняты")
        for k, ru in (("place", "место"), ("schedule", "время занятий"), ("note", "примечание")):
            if k in ch:
                p.append(f"{ru}: «{ch[k][0]}» → «{ch[k][1]}»")
        if "archived" in ch:
            p.append("в архив" if ch["archived"] else "из архива")
        return f"Группа {target.split(':')[-1]}: " + ("; ".join(p) or "без изменений")
    if a in ("group_member_add", "group_member_remove"):
        return ("Добавлен в группу " if a.endswith("add") else "Убран из группы ") + f"{target.split(':')[-1]}: {d.get('username', '')}"
    if a == "user_unlock":
        return f"Снята блокировка входа: {d.get('username')}"
    if a == "user_logout":
        return f"Завершены сеансы пользователя {d.get('username')} ({d.get('sessions')})"
    if a == "password_change":
        return "Пользователь сменил свой пароль"
    if a == "settings_change":
        return "Параметры: " + "; ".join(f"{SET_RU.get(k, k)}: {v[0]} → {v[1]}" for k, v in ch.items())
    if a == "content_version":
        return f"Новая версия карточки сценария {target.split(':')[-1]}: {d.get('ver')}"
    if a == "notice_version":
        return f"Новая версия уведомления о персональных данных №{target.split(':')[-1]} (основание: {d.get('basis')})"
    if a == "review_adjust":
        return f"Исправлен балл пункта «{d.get('title', d.get('item', ''))}» в попытке №{target.split(':')[-1]}" + (
            f": {d.get('old')} → {d.get('new')}; причина: {d.get('reason', '')}" if show_scores else "")
    if a == "review_decision":
        return f"Решение по попытке №{target.split(':')[-1]}, версия {d.get('version')}" + (
            f": {S.DECISIONS.get(d.get('decision'), d.get('decision'))}; основание: {d.get('reason', '')}" if show_scores else "")
    if a == "tech_stop":
        return f"Техническое прерывание попытки №{target.split(':')[-1]}: {d.get('reason')}"
    if a == "backup_create":
        return f"Создана резервная копия {target}"
    if a == "backup_verify":
        return f"Проверка восстановления копии {target}: " + ("успешно" if d.get("ok") else "ОШИБКА")
    if a == "integrity_check":
        return "Проверка целостности: " + ("нарушений нет" if d.get("ok") else f"проблем — {d.get('problems')}")
    if a == "pd_request":
        return f"Запрос по персональным данным №{target.split(':')[-1]}: {PD_KIND.get(d.get('kind'), d.get('kind'))}"
    if a == "pd_request_close":
        return f"Запрос №{target.split(':')[-1]} закрыт: " + ("выполнен" if d.get("status") == "done" else "отказ") + f" — {d.get('result')}"
    if a == "pd_erase":
        return f"Персональные данные пользователя №{target.split(':')[-1]} удалены (аудио: {d.get('audio_files')}); основание: {d.get('reason')}"
    if a in ("pd_export", "pd_export_self"):
        return "Выгрузка копии персональных данных" + (" самим пользователем" if a.endswith("self") else f" пользователя №{target.split(':')[-1]}")
    if a == "retention_audio":
        return f"Удалено аудио старше {d.get('days')} дн.: {d.get('deleted')} (защищено: {d.get('protected')})"
    if a == "retention_answers":
        return f"Удалены тексты ответов по сроку: {d.get('erased')} (защищено попыток: {d.get('protected')})"
    if a == "retention_logs":
        return f"Удалены технические журналы по сроку: {d.get('deleted')}"
    if a.startswith("export"):
        return {"export_csv": "Выгрузка CSV группы", "export_protocol": "Выгрузка протокола", "export_evidence": "Выгрузка архива доказательств"}.get(a, a) + f" ({target})"
    if a == "exam_profile":
        o, n = d.get("old") or {}, d.get("new") or {}
        return f"Профиль экзамена: {o.get('minutes')} мин → {n.get('minutes')} мин, проходной балл {o.get('pass')} → {n.get('pass')}; REPLAY в экзамене {'да' if o.get('replay', 1) else 'нет'} → {'да' if n.get('replay', 1) else 'нет'}; причина: {d.get('reason')}"
    if a == "theory_profile":
        o, n = d.get("old") or {}, d.get("new") or {}
        return (f"Профиль теории: {o.get('n')} вопр. → {n.get('n')}, {o.get('min')} мин → {n.get('min')}, зачёт {o.get('pass')} → {n.get('pass')}, допуск {o.get('valid')} → {n.get('valid')} дн., "
                f"попыток {o.get('attempts')} → {n.get('attempts')}, теория перед практикой {'да' if o.get('gate') else 'нет'} → {'да' if n.get('gate') else 'нет'}; причина: {d.get('reason')}")
    if a == "theory_decision":
        return f"Теоретический экзамен {target.split(':')[-1]}: решение экзаменатора — " + {"resume": "продолжить", "retake": "разрешить новую попытку", "grant": "разрешить новую попытку"}.get(d.get("act"), str(d.get("act"))) + f"; причина: {d.get('reason')}"
    if a == "bank_create":
        return f"Банк вопросов: создан вопрос {target.split(':')[-1]}"
    if a == "bank_edit":
        return f"Банк вопросов: изменён вопрос {target.split(':')[-1]}" + (f" (новая версия {d.get('version')})" if d.get("new_version") else "")
    if a == "bank_status":
        R = {"draft": "черновик", "review": "на проверке", "approved": "утверждён", "archived": "в архиве"}
        return f"Банк вопросов: {target.split(':')[-1]} — {R.get(d.get('old'), d.get('old'))} → {R.get(d.get('new'), d.get('new'))}"
    if a == "bank_import":
        return f"Банк вопросов: импорт — принято {d.get('imported')}, отклонено {d.get('rejected')}"
    if a == "bank_export":
        return f"Банк вопросов: выгрузка {str(d.get('fmt')).upper()}, строк {d.get('n')}"
    if a == "objection_new":
        return f"Возражение слушателя по попытке №{target.split(':')[-1]}"
    if a == "objection_close":
        return f"Возражение по попытке №{target.split(':')[-1]} рассмотрено: " + ("принято" if d.get("status") == "accepted" else "отклонено")
    if a == "group_create":
        return f"Создана группа «{d.get('name')}»"
    if a == "assignment_create":
        w = (" · время: " + (S.fmt_local(con, d["starts_at"]) if d.get("starts_at") else "…") + " — " + (S.fmt_local(con, d["ends_at"]) if d.get("ends_at") else "…") + " (Астана)") if (d.get("starts_at") or d.get("ends_at")) else ""
        return "Назначение: " + ({"exam": "практический экзамен", "theory": "теоретический экзамен"}.get(d.get("kind"), "тренировка")) + f" ({target})" + w
    if a == "assignment_close":
        return f"Назначение закрыто ({target})"
    if a == "seed_test_accounts":
        return "Созданы тестовые учётные записи: " + ", ".join(d.get("accounts") or [])
    return a + " " + target


@router.get("/api/admin/audit")
def admin_audit(category: str = "", q: str = "", days: int = 0, limit: int = 500, system: int = 0,
                user=Depends(need("admin", "examiner")), con=Depends(M.get_db)):
    """Журнал изменений: по-русски, по категориям. Удалить запись нельзя ни одной ролью.
    Администратор видит факт исправления балла, но не сами баллы."""
    show_scores = "examiner" in db.roles_of(user)
    sql, args = "SELECT * FROM audit", []
    if days:
        sql += " WHERE ts >= ?"
        args.append((utcnow() - timedelta(days=days)).isoformat(timespec="seconds"))
    out = []
    for r in con.execute(sql + " ORDER BY id DESC LIMIT 5000", args):
        if not system and not r["actor_id"]:  # записи самой системы (версии карточек, ежедневные проверки) скрыты по умолчанию
            continue
        d = jl(r["details"])
        cats = audit_cats(r["action"], d)
        if category and category not in cats:
            continue
        text = audit_text(con, r["action"], d, r["target"], show_scores)
        actor = S.name_of(con, r["actor_id"]) if r["actor_id"] else "система"
        if q and q.casefold() not in (text + " " + actor).casefold():
            continue
        out.append({"id": r["id"], "ts": r["ts"], "actor": actor, "cats": [CAT_RU[c] for c in cats], "text": text})
        if len(out) >= max(1, min(limit, 2000)):
            break
    return {"categories": CAT_RU, "rows": out}


# ================================================================ запуск сервера

def startup():
    """При запуске: новые версии карточек сценариев попадают в журнал, повторяются удаления после восстановления
    копии, выполняется проверка целостности (результат — в «Настройки → Резервирование и целостность»)."""
    con = db.connect()
    try:
        current_notice(con)
        reapply_erasures(con)
        con.commit()
        run_integrity(con, None)
    except Exception as err:  # проверка не должна мешать запуску
        print("Проверка целостности при запуске не выполнена:", err)
    finally:
        con.close()


threading.Thread(target=startup, daemon=True).start()
