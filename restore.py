"""Восстановление из резервной копии MB-VHF-DSC (версия 15).

Перед запуском остановите сервер (Ctrl+C). Использование:
    python restore.py backups\\backup_20261209_120000.zip          восстановить в эту папку программы
    python restore.py backups\\backup_20261209_120000.zip --to D:\\проверка   развернуть копию в другую папку (чистый стенд)

Текущие journal.db и audio не удаляются, а переименовываются (journal.db.before_restore_<время>).
Перед восстановлением проверяются контрольные суммы всех файлов копии (manifest.json).
"""
import hashlib
import json
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    src = Path(sys.argv[1]).resolve()
    here = Path(__file__).resolve().parent
    target = Path(sys.argv[sys.argv.index("--to") + 1]).resolve() if "--to" in sys.argv else here
    if not src.exists():
        print("Нет файла копии:", src)
        return 1
    side = src.with_name(src.name + ".sha256")
    if side.exists() and side.read_text(encoding="utf-8").split()[0] != sha(src):
        print("ОШИБКА: контрольная сумма копии не совпадает — файл повреждён. Восстановление отменено.")
        return 2
    tmp = target / ("_restore_tmp_" + datetime.now().strftime("%H%M%S"))
    tmp.mkdir(parents=True)
    try:
        if src.suffix == ".zip":
            with zipfile.ZipFile(src) as z:
                z.extractall(tmp)
            man = json.loads((tmp / "manifest.json").read_text(encoding="utf-8"))
            bad = [a for a, h in man["files"].items() if sha(tmp / a) != h]
            if bad:
                print("ОШИБКА: повреждены файлы в копии:", ", ".join(bad[:10]))
                return 2
        else:  # копия только базы (версия 14)
            shutil.copy(src, tmp / "journal.db")
        con = sqlite3.connect(tmp / "journal.db")
        check = con.execute("PRAGMA integrity_check").fetchone()[0]
        n = con.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
        con.close()
        if check != "ok":
            print("ОШИБКА: база в копии не прошла проверку:", check)
            return 2
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        for suffix in ("-wal", "-shm"):  # хвосты журнала WAL старой базы не должны примениться к восстановленной
            old = target / ("journal.db" + suffix)
            if old.exists():
                old.rename(target / f"journal.db{suffix}.before_restore_{stamp}")
        for name in ("journal.db", "audio"):
            cur = target / name
            if cur.exists():
                cur.rename(target / f"{name}.before_restore_{stamp}" if name.endswith(".db") else target / f"{name}_before_restore_{stamp}")
            if (tmp / name).exists():
                shutil.move(str(tmp / name), str(cur))
        if target != here:  # чистый стенд: карточки сценариев и тексты тоже из копии
            for name in ("scenarios", "content"):
                if (tmp / name).exists() and not (target / name).exists():
                    shutil.move(str(tmp / name), str(target / name))
        print(f"Готово: восстановлено в {target} (попыток в базе: {n}). Запустите сервер.")
        print("Удаления персональных данных, сделанные после создания копии, повторятся при запуске (pd_erased.json).")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
