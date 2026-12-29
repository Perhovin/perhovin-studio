"""What happened and when: one SQLite file that can be read without the program."""
import json
import sqlite3
from datetime import datetime

from .messages import TEXTS, describe

FIELDS = ("id", "at", "kind", "code", "params", "versions", "virtual")


class Journal:
    def __init__(self, file):
        self._db = sqlite3.connect(file, isolation_level=None)
        self._db.execute("""CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, code TEXT NOT NULL,
                            text TEXT NOT NULL, params TEXT NOT NULL, versions TEXT NOT NULL, virtual INTEGER NOT NULL)""")
        self._db.execute("CREATE INDEX IF NOT EXISTS by_time ON events (at)")

    def add(self, code, params=None, versions=None, virtual=False, at=None):
        """The text in the file is English. The window makes its own text from the code and the parameters."""
        params, kind = params or {}, TEXTS["events"][code]["kind"]
        event = {"at": at or datetime.now().isoformat(timespec="seconds"), "kind": kind, "code": code, "params": params, "versions": versions or {}, "virtual": bool(virtual)}
        row = self._db.execute(
            "INSERT INTO events (at, kind, code, text, params, versions, virtual) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event["at"], kind, code, describe(code, params), json.dumps(params, ensure_ascii=False), json.dumps(event["versions"], ensure_ascii=False), int(virtual)))
        return {"id": row.lastrowid} | event

    def list(self, kind=None, before=None, limit=100):
        """Newest first. `before` is (time, id) of the last event that is already shown."""
        where, values = ["1"], []
        if kind:
            where.append("kind = ?")
            values.append(kind)
        if before:
            where.append("(at, id) < (?, ?)")
            values += before
        rows = self._db.execute(f"SELECT {', '.join(FIELDS)} FROM events WHERE {' AND '.join(where)} ORDER BY at DESC, id DESC LIMIT ?", (*values, limit))
        return [dict(zip(FIELDS, row)) | {"params": json.loads(row[4]), "versions": json.loads(row[5]), "virtual": bool(row[6])} for row in rows]

    def of(self, *codes):
        """All events with these codes, the newest first."""
        rows = self._db.execute(f"SELECT at, code, params FROM events WHERE code IN ({', '.join('?' * len(codes))}) ORDER BY id DESC", codes)
        return [{"at": at, "code": code, "params": json.loads(params)} for at, code, params in rows]

    def kinds(self):
        return [kind for kind, in self._db.execute("SELECT DISTINCT kind FROM events")]

    def last(self, *codes):
        row = self._db.execute(f"SELECT code FROM events WHERE code IN ({', '.join('?' * len(codes))}) ORDER BY id DESC LIMIT 1", codes).fetchone()
        return row and row[0]

    def close(self):
        self._db.close()
