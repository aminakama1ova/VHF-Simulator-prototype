"""Подготовка к боевому использованию: убирает тестовые учётные записи и тестовые группы.

Остановите сервер (Ctrl+C), затем:
    python prepare_release.py                       спросит имя и пароль администратора
    python prepare_release.py --db путь\\journal.db   другая база

Что делает:
  1. сохраняет копию базы в backups\\before_prepare_release_<время>.db;
  2. задаёт администратору (учётная запись admin) ваше ФИО и новый пароль;
  3. удаляет тестовые записи instructor, instructor2, examiner, kursant1-3 и группы «(тест)»,
     если у них нет попыток и экзаменов; те, у кого они есть, отключаются (их результаты сохраняются);
  4. записывает действие в журнал изменений.
"""
import argparse, getpass, shutil, sqlite3, sys
from datetime import datetime
from pathlib import Path

TEST_LOGINS = ["instructor", "instructor2", "examiner", "kursant1", "kursant2", "kursant3"]


def ask_pw(prompt):
    return getpass.getpass(prompt) if sys.stdin.isatty() else input(prompt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(Path(__file__).with_name("journal.db")))
    ap.add_argument("--yes", action="store_true", help="не спрашивать подтверждение")
    a = ap.parse_args()
    src = Path(a.db)
    if not src.exists():
        print("Нет файла базы:", src); return 1
    sys.path.insert(0, str(Path(__file__).parent))
    import db
    name = input("ФИО администратора: ").strip()
    pw = ask_pw("Новый пароль администратора (не короче 10 символов): ")
    if len(pw) < 10 or pw != ask_pw("Повторите пароль: "):
        print("Пароль слишком короткий или не совпал."); return 1
    if not a.yes and input("Удалить тестовые записи? Напишите ДА: ").strip() != "ДА":
        print("Отменено."); return 1
    bdir = src.parent / "backups"; bdir.mkdir(exist_ok=True)
    dst = bdir / f"before_prepare_release_{datetime.now():%Y%m%d_%H%M%S}.db"
    con = sqlite3.connect(src); con.row_factory = sqlite3.Row
    bk = sqlite3.connect(dst); con.backup(bk); bk.close()
    print("Копия базы:", dst)
    salt, h = db.hash_password(pw)
    con.execute("UPDATE users SET full_name=?, password_salt=?, password_hash=?, must_change=0 WHERE username='admin'", (name, salt, h))
    removed, disabled = [], []
    for login in TEST_LOGINS:
        u = con.execute("SELECT id FROM users WHERE username=?", (login,)).fetchone()
        if not u: continue
        uid = u["id"]
        used = con.execute("SELECT (SELECT COUNT(*) FROM attempts WHERE user_id=?) + (SELECT COUNT(*) FROM exams WHERE user_id=?)", (uid, uid)).fetchone()[0]
        try:
            if used: raise sqlite3.IntegrityError("есть попытки")
            con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            con.execute("DELETE FROM group_staff WHERE user_id=?", (uid,))
            con.execute("DELETE FROM users WHERE id=?", (uid,))
            removed.append(login)
        except sqlite3.DatabaseError:
            con.execute("UPDATE users SET active=0 WHERE id=?", (uid,)); disabled.append(login)
    for g in con.execute("SELECT id FROM study_groups WHERE name LIKE '%(тест)%'").fetchall():
        left = con.execute("SELECT COUNT(*) FROM users WHERE group_id=?", (g["id"],)).fetchone()[0]
        if left == 0:
            try:
                con.execute("DELETE FROM assignments WHERE group_id=?", (g["id"],))
                con.execute("DELETE FROM group_staff WHERE group_id=?", (g["id"],))
                con.execute("DELETE FROM study_groups WHERE id=?", (g["id"],))
            except sqlite3.DatabaseError:
                pass
    try:
        db.audit(con, None, "prepare_release", "users", removed=removed, disabled=disabled)
    except Exception:
        pass
    con.commit(); con.close()
    print("Удалено:", ", ".join(removed) or "—"); print("Отключено (есть результаты):", ", ".join(disabled) or "—")
    print("Готово. Запустите сервер и войдите как admin с новым паролем.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
