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
                created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(account,id)
            );
            CREATE INDEX IF NOT EXISTS messages_peer ON messages(account,peer,created_at);
            CREATE TABLE IF NOT EXISTS notes (
                id TEXT PRIMARY KEY, body TEXT NOT NULL, created_at TEXT NOT NULL
            );
        """)
        # Upgrade databases created before the seen flag existed.
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(messages)")}
        if "seen" not in columns:
            self.db.execute("ALTER TABLE messages ADD COLUMN seen INTEGER NOT NULL DEFAULT 0")
        self.db.execute("PRAGMA user_version=2")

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
                "INSERT INTO messages(account,id,peer,body,outgoing,state,created_at,seen) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (account, message_id, peer, body, 1, "pending", self.timestamp(), 1),
            )
        return message_id

    def receive(self, account: str, message: dict) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO messages(account,id,peer,body,outgoing,state,created_at,seen) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(account,id) DO NOTHING",
                (account, message["id"], message["sender_id"], message["body"],
                 0, "received", message["created_at"], 0),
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

    def mark_seen(self, account: str, peer: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "UPDATE messages SET seen=1 WHERE account=? AND peer=? AND outgoing=0 AND seen=0",
                (account, peer),
            )

    def unread_count(self, account: str, peer: str) -> int:
        with self._lock:
            row = self.db.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE account=? AND peer=? AND outgoing=0 AND seen=0",
                (account, peer),
            ).fetchone()
            return int(row["n"])

    def last_message(self, account: str, peer: str) -> dict | None:
        with self._lock:
            row = self.db.execute(
                "SELECT * FROM messages WHERE account=? AND peer=? "
                "ORDER BY created_at DESC,id DESC LIMIT 1",
                (account, peer),
            ).fetchone()
            return dict(row) if row else None

    def save_note(self, body: str) -> None:
        body = body.strip()
        if not body or len(body) > 4000:
            raise ValueError("اكتب ملاحظة من 1 إلى 4000 حرف")
        with self._lock, self.db:
            self.db.execute("INSERT INTO notes VALUES (?,?,?)", (str(uuid4()), body, self.timestamp()))

    def notes(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM notes ORDER BY created_at DESC")]

    def forget_account(self, account: str) -> None:
        with self._lock, self.db:
            self.db.execute("DELETE FROM messages WHERE account=?", (account,))

    def close(self) -> None:
        with self._lock:
            self.db.close()
