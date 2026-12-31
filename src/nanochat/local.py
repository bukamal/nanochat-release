"""Account-scoped durable inbox/outbox with encrypted local content."""

import base64
import binascii
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LOCAL_PREFIX = "enc:v1:"
LOCAL_KEY_BYTES = 32
LOCAL_DECRYPT_FAILED = "[تعذر فك تشفير البيانات المحلية]"
KEY_CHECK_SETTING = "key_check"
KEY_CHECK_VALUE = "nanochat-local-key-v1"
ENCRYPTED_TABLES = ("messages", "notes", "bottles", "drafts", "notifications")


class LocalStore:
    def __init__(self, path: Path, key_path: Path | None = None, key_bytes: bytes | None = None):
        self._lock = threading.RLock()
        self.raw_key = key_bytes if key_bytes and len(key_bytes) == LOCAL_KEY_BYTES else self._load_key(path, key_path)
        self._cipher = AESGCM(self.raw_key)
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
                delivered_at TEXT, read_at TEXT,
                PRIMARY KEY(account,id)
            );
            CREATE INDEX IF NOT EXISTS messages_peer ON messages(account,peer,created_at);
            CREATE TABLE IF NOT EXISTS notes (
                id TEXT PRIMARY KEY, body TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bottles (
                account TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL,
                created_at TEXT NOT NULL, PRIMARY KEY(account,id)
            );
            CREATE INDEX IF NOT EXISTS bottles_account ON bottles(account,created_at);
            CREATE TABLE IF NOT EXISTS drafts (
                account TEXT NOT NULL, peer TEXT NOT NULL, body TEXT NOT NULL,
                updated_at TEXT NOT NULL, PRIMARY KEY(account,peer)
            );
            CREATE TABLE IF NOT EXISTS conversation_settings (
                account TEXT NOT NULL, peer TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0, muted INTEGER NOT NULL DEFAULT 0,
                archived INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
                PRIMARY KEY(account,peer)
            );
            CREATE TABLE IF NOT EXISTS pinned_messages (
                account TEXT NOT NULL, peer TEXT NOT NULL, message_id TEXT NOT NULL,
                created_at TEXT NOT NULL, PRIMARY KEY(account,peer,message_id)
            );
            CREATE TABLE IF NOT EXISTS story_views (
                account TEXT NOT NULL, story_id TEXT NOT NULL, viewed_at TEXT NOT NULL,
                PRIMARY KEY(account,story_id)
            );
            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY, account TEXT NOT NULL, kind TEXT NOT NULL,
                title TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
                read INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS notifications_account ON notifications(account,created_at);
        """)
        # Upgrade databases created before the seen flag existed.
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(messages)")}
        if "seen" not in columns:
            self.db.execute("ALTER TABLE messages ADD COLUMN seen INTEGER NOT NULL DEFAULT 0")
        if "delivered_at" not in columns:
            self.db.execute("ALTER TABLE messages ADD COLUMN delivered_at TEXT")
        if "read_at" not in columns:
            self.db.execute("ALTER TABLE messages ADD COLUMN read_at TEXT")
        self.key_valid = True
        self._verify_key()
        if self.key_valid:
            self._encrypt_legacy_rows()
        self.db.execute("PRAGMA user_version=10")

    @staticmethod
    def _load_key(path: Path, key_path: Path | None) -> bytes:
        if str(path) == ":memory:":
            return os.urandom(LOCAL_KEY_BYTES)
        key_file = key_path or Path(str(path) + ".key")
        try:
            raw = base64.b64decode(key_file.read_text(encoding="ascii").strip(), validate=True)
            if len(raw) == LOCAL_KEY_BYTES:
                return raw
        except (OSError, ValueError, binascii.Error):
            pass
        raw = os.urandom(LOCAL_KEY_BYTES)
        key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = key_file.with_suffix(key_file.suffix + ".tmp")
        temp.write_text(base64.b64encode(raw).decode("ascii"), encoding="ascii")
        temp.chmod(0o600)
        temp.replace(key_file)
        return raw

    def _encrypt(self, body):
        if not isinstance(body, str):
            return body
        nonce = os.urandom(12)
        ciphertext = self._cipher.encrypt(nonce, body.encode("utf-8"), None)
        return LOCAL_PREFIX + base64.b64encode(nonce + ciphertext).decode("ascii")

    def _decrypt(self, body):
        if not isinstance(body, str) or not body.startswith(LOCAL_PREFIX):
            return body
        try:
            raw = base64.b64decode(body[len(LOCAL_PREFIX):], validate=True)
            if len(raw) < 28:
                return LOCAL_DECRYPT_FAILED
            return self._cipher.decrypt(raw[:12], raw[12:], None).decode("utf-8")
        except (ValueError, binascii.Error, InvalidTag, UnicodeDecodeError):
            return LOCAL_DECRYPT_FAILED

    def _decrypt_row(self, row) -> dict:
        item = dict(row)
        if "body" in item:
            item["body"] = self._decrypt(item["body"])
        return item

    def _encrypted_sample(self):
        for table in ENCRYPTED_TABLES:
            row = self.db.execute(
                f"SELECT body FROM {table} WHERE body LIKE ? LIMIT 1", (LOCAL_PREFIX + "%",)
            ).fetchone()
            if row:
                return row["body"]
        row = self.db.execute(
            "SELECT value FROM app_settings WHERE value LIKE ? LIMIT 1", (LOCAL_PREFIX + "%",)
        ).fetchone()
        return row["value"] if row else None

    def _verify_key(self) -> None:
        row = self.db.execute(
            "SELECT value FROM app_settings WHERE key=?", (KEY_CHECK_SETTING,)
        ).fetchone()
        if row:
            self.key_valid = self._decrypt(row["value"]) == KEY_CHECK_VALUE
            return
        sample = self._encrypted_sample()
        if sample is not None and self._decrypt(sample) == LOCAL_DECRYPT_FAILED:
            self.key_valid = False
            return
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO app_settings(key,value) VALUES (?,?)",
                (KEY_CHECK_SETTING, self._encrypt(KEY_CHECK_VALUE)),
            )

    def _encrypt_legacy_rows(self) -> None:
        with self._lock, self.db:
            for table in ("messages", "notes", "bottles"):
                rows = self.db.execute(f"SELECT rowid, body FROM {table}").fetchall()
                for row in rows:
                    body = row["body"]
                    if isinstance(body, str) and not body.startswith(LOCAL_PREFIX):
                        self.db.execute(
                            f"UPDATE {table} SET body=? WHERE rowid=?",
                            (self._encrypt(body), row["rowid"]),
                        )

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
                (account, message_id, peer, self._encrypt(body), 1, "pending", self.timestamp(), 1),
            )
        return message_id

    def receive(self, account: str, message: dict) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO messages(account,id,peer,body,outgoing,state,created_at,seen) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(account,id) DO NOTHING",
                (account, message["id"], message["sender_id"], self._encrypt(message["body"]),
                 0, "received", message["created_at"], 0),
            )

    def mark_sent(self, account: str, message_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "UPDATE messages SET state='sent' WHERE account=? AND id=? AND outgoing=1",
                (account, message_id),
            )

    def mark_delivery(self, account: str, message_id: str,
                      delivered_at: str | None, read_at: str | None) -> None:
        with self._lock, self.db:
            self.db.execute(
                "UPDATE messages SET delivered_at=coalesce(?, delivered_at), "
                "read_at=coalesce(?, read_at) WHERE account=? AND id=? AND outgoing=1",
                (delivered_at, read_at, account, message_id),
            )

    def pending(self, account: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM messages WHERE account=? AND state='pending' ORDER BY created_at",
                (account,),
            )
            return [self._decrypt_row(row) for row in rows]

    def conversation(self, account: str, peer: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE account=? AND peer=? "
                "ORDER BY created_at DESC,id DESC LIMIT 200) ORDER BY created_at,id", (account, peer),
            )
            return [self._decrypt_row(row) for row in rows]

    def delete_message(self, account: str, message_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "DELETE FROM messages WHERE account=? AND id=?", (account, message_id)
            )
            self.db.execute(
                "DELETE FROM pinned_messages WHERE account=? AND message_id=?",
                (account, message_id),
            )

    def search_messages(self, account: str, query: str, limit: int = 100) -> list[dict]:
        query = query.strip().lower()
        if not query:
            return []
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM messages WHERE account=? ORDER BY created_at DESC LIMIT 500",
                (account,),
            )
            matches = []
            for row in rows:
                item = self._decrypt_row(row)
                if query in str(item["body"]).lower():
                    matches.append(item)
                    if len(matches) >= limit:
                        break
            return matches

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

    def total_unread(self, account: str) -> int:
        with self._lock:
            row = self.db.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE account=? AND outgoing=0 AND seen=0",
                (account,),
            ).fetchone()
            return int(row["n"])

    def last_message(self, account: str, peer: str) -> dict | None:
        with self._lock:
            row = self.db.execute(
                "SELECT * FROM messages WHERE account=? AND peer=? "
                "ORDER BY created_at DESC,id DESC LIMIT 1",
                (account, peer),
            ).fetchone()
            return self._decrypt_row(row) if row else None

    def save_note(self, body: str) -> None:
        body = body.strip()
        if not body or len(body) > 4000:
            raise ValueError("اكتب ملاحظة من 1 إلى 4000 حرف")
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO notes VALUES (?,?,?)", (str(uuid4()), self._encrypt(body), self.timestamp())
            )

    def notes(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM notes ORDER BY created_at DESC")
            return [self._decrypt_row(row) for row in rows]

    def add_notification(self, account: str, kind: str, title: str, body: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO notifications(id,account,kind,title,body,created_at,read) VALUES (?,?,?,?,?,?,0)",
                (str(uuid4()), account, kind, title, self._encrypt(body), self.timestamp()),
            )
            self.db.execute(
                "DELETE FROM notifications WHERE account=? AND id NOT IN "
                "(SELECT id FROM notifications WHERE account=? ORDER BY created_at DESC LIMIT 100)",
                (account, account),
            )

    def notifications(self, account: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM notifications WHERE account=? ORDER BY created_at DESC LIMIT 100",
                (account,),
            )
            return [self._decrypt_row(row) for row in rows]

    def unread_notifications(self, account: str) -> int:
        with self._lock:
            row = self.db.execute(
                "SELECT COUNT(*) AS n FROM notifications WHERE account=? AND read=0", (account,)
            ).fetchone()
            return int(row["n"])

    def mark_notifications_read(self, account: str) -> None:
        with self._lock, self.db:
            self.db.execute("UPDATE notifications SET read=1 WHERE account=?", (account,))

    def clear_notifications(self, account: str) -> None:
        with self._lock, self.db:
            self.db.execute("DELETE FROM notifications WHERE account=?", (account,))

    def mark_story_viewed(self, account: str, story_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO story_views(account,story_id,viewed_at) VALUES (?,?,?) "
                "ON CONFLICT(account,story_id) DO UPDATE SET viewed_at=excluded.viewed_at",
                (account, str(story_id), self.timestamp()),
            )

    def viewed_story_ids(self, account: str) -> set[str]:
        with self._lock:
            rows = self.db.execute(
                "SELECT story_id FROM story_views WHERE account=?", (account,)
            )
            return {str(row["story_id"]) for row in rows}

    def set_conversation_flag(self, account: str, peer: str, flag: str, value: bool) -> None:
        if flag not in ("pinned", "muted", "archived"):
            raise ValueError("إعداد محادثة غير صالح")
        with self._lock, self.db:
            now = self.timestamp()
            self.db.execute(
                "INSERT INTO conversation_settings(account,peer,pinned,muted,archived,updated_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(account,peer) DO UPDATE SET "
                "pinned = CASE WHEN ?='pinned' THEN ? ELSE pinned END, "
                "muted = CASE WHEN ?='muted' THEN ? ELSE muted END, "
                "archived = CASE WHEN ?='archived' THEN ? ELSE archived END, "
                "updated_at = excluded.updated_at",
                (account, peer, int(flag == "pinned" and value), int(flag == "muted" and value),
                 int(flag == "archived" and value), now,
                 flag, int(value), flag, int(value), flag, int(value)),
            )

    def conversation_flags(self, account: str) -> dict[str, dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT peer, pinned, muted, archived FROM conversation_settings WHERE account=?",
                (account,),
            )
            return {
                row["peer"]: {
                    "pinned": bool(row["pinned"]),
                    "muted": bool(row["muted"]),
                    "archived": bool(row["archived"]),
                }
                for row in rows
            }

    def pin_message(self, account: str, peer: str, message_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO pinned_messages(account,peer,message_id,created_at) VALUES (?,?,?,?) "
                "ON CONFLICT(account,peer,message_id) DO NOTHING",
                (account, peer, str(message_id), self.timestamp()),
            )

    def unpin_message(self, account: str, peer: str, message_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "DELETE FROM pinned_messages WHERE account=? AND peer=? AND message_id=?",
                (account, peer, str(message_id)),
            )

    def pinned_message_ids(self, account: str, peer: str) -> set[str]:
        with self._lock:
            rows = self.db.execute(
                "SELECT message_id FROM pinned_messages WHERE account=? AND peer=?",
                (account, peer),
            )
            return {str(row["message_id"]) for row in rows}

    def save_draft(self, account: str, peer: str, body: str) -> None:
        body = body.strip()
        with self._lock, self.db:
            if not body:
                self.db.execute("DELETE FROM drafts WHERE account=? AND peer=?", (account, peer))
                return
            self.db.execute(
                "INSERT INTO drafts(account,peer,body,updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(account,peer) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at",
                (account, peer, self._encrypt(body), self.timestamp()),
            )

    def draft(self, account: str, peer: str) -> str:
        with self._lock:
            row = self.db.execute(
                "SELECT body FROM drafts WHERE account=? AND peer=?", (account, peer)
            ).fetchone()
            if not row:
                return ""
            value = self._decrypt(row["body"])
            return value if isinstance(value, str) else ""

    def get_secret(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self.db.execute(
                "SELECT value FROM app_settings WHERE key=?", (key,)
            ).fetchone()
            if not row:
                return default
            value = self._decrypt(row["value"])
            return value if isinstance(value, str) else default

    def set_secret(self, key: str, value: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO app_settings(key,value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, self._encrypt(value)),
            )

    def delete_setting(self, key: str) -> None:
        with self._lock, self.db:
            self.db.execute("DELETE FROM app_settings WHERE key=?", (key,))

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self.db.execute(
                "SELECT value FROM app_settings WHERE key=?", (key,)
            ).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO app_settings(key,value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def save_bottle(self, account: str, bottle_id: str, body: str) -> None:
        body = body.strip()
        if not body or len(body) > 1000:
            raise ValueError("الرسالة يجب أن تحتوي بين 1 و1000 حرف")
        with self._lock, self.db:
            self.db.execute(
                "INSERT INTO bottles(account,id,body,created_at) VALUES (?,?,?,?) "
                "ON CONFLICT(account,id) DO NOTHING",
                (account, str(bottle_id), self._encrypt(body), self.timestamp()),
            )

    def bottles(self, account: str) -> list[dict]:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM bottles WHERE account=? AND created_at>=? "
                "ORDER BY created_at DESC LIMIT 30",
                (account, cutoff),
            )
            return [self._decrypt_row(row) for row in rows]

    def remove_bottle(self, account: str, bottle_id: str) -> None:
        with self._lock, self.db:
            self.db.execute(
                "DELETE FROM bottles WHERE account=? AND id=?", (account, str(bottle_id))
            )

    def forget_account(self, account: str) -> None:
        with self._lock, self.db:
            self.db.execute("DELETE FROM messages WHERE account=?", (account,))
            self.db.execute("DELETE FROM bottles WHERE account=?", (account,))
            self.db.execute("DELETE FROM drafts WHERE account=?", (account,))
            self.db.execute("DELETE FROM conversation_settings WHERE account=?", (account,))
            self.db.execute("DELETE FROM pinned_messages WHERE account=?", (account,))
            self.db.execute("DELETE FROM story_views WHERE account=?", (account,))
            self.db.execute("DELETE FROM notifications WHERE account=?", (account,))

    def close(self) -> None:
        with self._lock:
            self.db.close()


def database_has_encrypted_data(path: Path) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
    except sqlite3.Error:
        return True
    try:
        for table in ENCRYPTED_TABLES:
            try:
                row = db.execute(
                    f"SELECT 1 FROM {table} WHERE body LIKE ? LIMIT 1", (LOCAL_PREFIX + "%",)
                ).fetchone()
            except sqlite3.Error:
                continue
            if row:
                return True
        return False
    finally:
        db.close()
