"""Durable admission and receipt storage for Companion task submissions."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3


class TaskOperations:
    def __init__(self, path, client_id):
        self.path = path
        self.client_id = client_id
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS task_operations (
                client_id TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                receipt TEXT,
                PRIMARY KEY (client_id, operation_id)
            )""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=1)

    def lookup(self, operation_id):
        with closing(self.connect()) as db:
            return db.execute(
                "SELECT fingerprint, receipt FROM task_operations WHERE client_id=? AND operation_id=?",
                (self.client_id, operation_id),
            ).fetchone()

    @staticmethod
    def fingerprint(tool, arguments):
        payload = json.dumps([tool, arguments], sort_keys=True, separators=(",", ":"))
        return sha256(payload.encode("utf-8")).hexdigest()

    def claim(self, operation_id, tool, arguments):
        """Commit admission before returning; an existing row is never reclaimed."""
        fingerprint = self.fingerprint(tool, arguments)
        key = (self.client_id, operation_id)
        with closing(self.connect()) as db, db:
            inserted = db.execute(
                "INSERT INTO task_operations VALUES (?, ?, ?, NULL) ON CONFLICT DO NOTHING",
                (*key, fingerprint),
            ).rowcount
            if inserted:
                return None
            recorded, receipt = db.execute(
                "SELECT fingerprint, receipt FROM task_operations WHERE client_id = ? AND operation_id = ?",
                key,
            ).fetchone()
            return recorded == fingerprint, json.loads(receipt) if receipt is not None else None

    def finish(self, operation_id, reply):
        receipt = json.dumps({key: value for key, value in reply.items() if key != "id"}, ensure_ascii=True)
        with closing(self.connect()) as db, db:
            updated = db.execute(
                "UPDATE task_operations SET receipt = ? "
                "WHERE client_id = ? AND operation_id = ? AND receipt IS NULL",
                (receipt, self.client_id, operation_id),
            ).rowcount
            if updated != 1:
                raise RuntimeError("Task operation reservation is missing or already completed")
