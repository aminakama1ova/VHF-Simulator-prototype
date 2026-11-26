"""MB-VHF-DSC: учебный сервер. Раздаёт интерфейс и записывает события в журнал (SQLite)."""
import sqlite3
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE = Path(__file__).parent
DB = BASE / "journal.db"

app = FastAPI(title="MB-VHF-DSC")


def db():
    con = sqlite3.connect(DB)
    con.execute(
        "CREATE TABLE IF NOT EXISTS events ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "ts TEXT, mode TEXT, channel INTEGER, text TEXT)"
    )
    return con


@app.get("/api/health")
def health():
    return {"status": "работаю"}


@app.post("/api/event")
def save_event(event: dict):
    """Принимает событие из интерфейса и пишет его в журнал."""
    with db() as con:
        con.execute(
            "INSERT INTO events (ts, mode, channel, text) VALUES (?,?,?,?)",
            (event.get("ts"), event.get("mode"), event.get("channel"), event.get("text")),
        )
    return {"ok": True}


@app.get("/api/events")
def list_events(limit: int = 100):
    """Последние события журнала (для проверки)."""
    with db() as con:
        rows = con.execute(
            "SELECT id, ts, mode, channel, text FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(zip(("id", "ts", "mode", "channel", "text"), r)) for r in rows]


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")
