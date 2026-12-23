"""Account-scoped durable inbox/outbox. Remote ACK follows a successful commit."""

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class LocalStore:
    def __init__(self, path: Path):
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            path.chmod(0o600)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS messages (
                account TEXT NOT NULL, id TEXT NOT NULL, peer TEXT NOT NULL,
                body TEXT NOT NULL, outgoing INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','sent','received')),
                created_at TEXT NOT NULL, PRIMARY KEY(account,id)
            );
            CREATE INDEX IF NOT EXISTS messages_peer ON messages(account,peer,created_at);
            CREATE TABLE IF NOT EXISTS notes (
                id TEXT PRIMARY KEY, body TEXT NOT NULL, created_at TEXT NOT NULL
            );
            PRAGMA user_version=1;
        """)

    @staticmethod
    def timestamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    def queue(self, account: str, peer: str, body: str) -> str:
        body = body.strip()
        if not body or len(body) > 4000:
            raise ValueError("الرسالة يجب أن تحتوي بين 1 و4000 حرف")
        message_id = str(uuid4())
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO messages VALUES (?,?,?,?,?,?,?)",
                (account, message_id, peer, body, 1, "pending", self.timestamp()),
            )
        return message_id

    def receive(self, account: str, message: dict) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO messages VALUES (?,?,?,?,?,?,?) ON CONFLICT(account,id) DO NOTHING",
                (account, message["id"], message["sender_id"], message["body"],
                 0, "received", message["created_at"]),
            )

    def mark_sent(self, account: str, message_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "UPDATE messages SET state='sent' WHERE account=? AND id=? AND outgoing=1",
                (account, message_id),
            )

    def pending(self, account: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(
                "SELECT * FROM messages WHERE account=? AND state='pending' ORDER BY created_at",
                (account,),
            )]

    def conversation(self, account: str, peer: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE account=? AND peer=? "
                "ORDER BY created_at DESC,id DESC LIMIT 200) ORDER BY created_at,id", (account, peer),
            )
            return [dict(r) for r in rows]

    def save_note(self, body: str) -> None:
        body = body.strip()
        if not body or len(body) > 4000:
            raise ValueError("اكتب ملاحظة من 1 إلى 4000 حرف")
        with self._lock, self.db:
            self.db.execute("INSERT INTO notes VALUES (?,?,?)", (str(uuid4()), body, self.timestamp()))

    def notes(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM notes ORDER BY created_at DESC")]

    def close(self) -> None:
        with self._lock:
            self.db.close()
