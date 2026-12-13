"""Один запуск: подготовка базы, сервер, браузер. Ключ --reset удаляет базу."""
import os
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
HOST, PORT = "127.0.0.1", 8000

def prepare(reset: bool):
    from app.db import database_path
    from app.import_data import import_sources

    db = database_path()
    if reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
        print("База сброшена")
    if not db.exists():
        print("Первый запуск: импорт данных...")
        report = import_sources(db, ROOT / "data")
        for source, info in report.items():
            print(f"  {source}: {info['state']}")


if __name__ == "__main__":
    os.chdir(ROOT)
    prepare("--reset" in sys.argv)
    threading.Timer(1.5, webbrowser.open, [f"http://{HOST}:{PORT}/ui/"]).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT)