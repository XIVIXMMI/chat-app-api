"""Thread-safe storage for rooms and messages.

Rooms and messages persist in SQLite (a file path, or ``":memory:"``); live
presence (who is online) stays in process memory and resets on restart.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from threading import Lock

from .models import Message, Room

_MAX_MESSAGES_PER_ROOM = 500


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass
class _StoredMessage:
    id: str
    room_id: str
    content: str
    created_at: str
    user: str | None = None
    type: str = "message"


@dataclass
class _StoredRoom:
    id: str
    name: str
    created_at: str
    # username -> number of live connections for that user in this room
    connected_users: dict[str, int] = field(default_factory=dict)


class RoomStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self._lock = Lock()
        # In-memory presence: room_id -> {username: live connections}
        self._connected: dict[str, dict[str, int]] = {}
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "CREATE TABLE IF NOT EXISTS rooms ("
                    " id TEXT PRIMARY KEY, "
                    " name TEXT NOT NULL, "
                    " created_at TEXT NOT NULL)"
                )
                self._conn.execute(
                    "CREATE TABLE IF NOT EXISTS messages ("
                    " seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                    " id TEXT UNIQUE NOT NULL, "
                    " room_id TEXT NOT NULL REFERENCES rooms(id), "
                    " user TEXT, "
                    " content TEXT NOT NULL, "
                    " created_at TEXT NOT NULL, "
                    " type TEXT NOT NULL DEFAULT 'message')"
                )
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_messages_room_seq "
                    "ON messages(room_id, seq)"
                )

    # -- rooms ----------------------------------------------------------

    def create_room(self, name: str) -> _StoredRoom:
        name = " ".join(name.split())
        room = _StoredRoom(
            id=uuid.uuid4().hex[:8], name=name[:40], created_at=_now_iso()
        )
        with self._lock:
            with self._conn:
                row = self._conn.execute(
                    "SELECT 1 FROM rooms WHERE lower(name) = ?", (room.name.lower(),)
                ).fetchone()
                if row is not None:
                    raise ValueError("room name already exists")
                self._conn.execute(
                    "INSERT INTO rooms (id, name, created_at) VALUES (?, ?, ?)",
                    (room.id, room.name, room.created_at),
                )
        return room

    def get_room(self, room_id: str) -> _StoredRoom | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, created_at FROM rooms WHERE id = ?",
                (room_id,),
            ).fetchone()
            if row is None:
                return None
            return _StoredRoom(
                id=row["id"],
                name=row["name"],
                created_at=row["created_at"],
                connected_users=self._connected.get(room_id, {}),
            )

    def list_rooms(self) -> list[_StoredRoom]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, created_at FROM rooms ORDER BY created_at, name"
            ).fetchall()
            return [
                _StoredRoom(
                    id=row["id"],
                    name=row["name"],
                    created_at=row["created_at"],
                    connected_users=self._connected.get(row["id"], {}),
                )
                for row in rows
            ]

    # -- messages -------------------------------------------------------

    def add_message(
        self, room_id: str, content: str, *, user: str | None = None, type: str = "message"
    ) -> _StoredMessage:
        content = " ".join(content.split())
        if not content:
            raise ValueError("message content must not be blank")
        msg = _StoredMessage(
            id=uuid.uuid4().hex[:12],
            room_id=room_id,
            content=content[:2000],
            created_at=_now_iso(),
            user=user,
            type=type,
        )
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO messages (id, room_id, user, content, created_at, type) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (msg.id, msg.room_id, msg.user, msg.content, msg.created_at, msg.type),
                )
                # Keep only the newest 500 messages per room: drop the oldest
                # rows that fall beyond the cap.
                self._conn.execute(
                    "DELETE FROM messages WHERE room_id = ? AND seq <= ("
                    " SELECT seq FROM messages WHERE room_id = ? "
                    " ORDER BY seq DESC LIMIT 1 OFFSET ?)",
                    (room_id, room_id, _MAX_MESSAGES_PER_ROOM),
                )
        return msg

    def get_messages(self, room_id: str) -> list[_StoredMessage]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, room_id, user, content, created_at, type "
                "FROM messages WHERE room_id = ? ORDER BY seq",
                (room_id,),
            ).fetchall()
            return [
                _StoredMessage(
                    id=row["id"],
                    room_id=row["room_id"],
                    content=row["content"],
                    created_at=row["created_at"],
                    user=row["user"],
                    type=row["type"],
                )
                for row in rows
            ]

    # -- presence -------------------------------------------------------

    def join(self, room_id: str, user: str) -> bool:
        """Register a live connection. Returns True if this is the user's
        first connection in the room (i.e. the user came online)."""
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM rooms WHERE id = ?", (room_id,)
            ).fetchone()
            if exists is None:
                return False
            users = self._connected.setdefault(room_id, {})
            prev = users.get(user, 0)
            users[user] = prev + 1
            return prev == 0

    def leave(self, room_id: str, user: str) -> bool:
        """Decrement the connection count for *user*.

        Returns True if the user still has other live connections.
        """
        with self._lock:
            users = self._connected.get(room_id)
            if users is None:
                return False
            count = users.get(user, 0) - 1
            if count <= 0:
                users.pop(user, None)
                if not users:
                    self._connected.pop(room_id, None)
                return False
            users[user] = count
            return True

    def online_users(self, room_id: str) -> list[str]:
        with self._lock:
            return sorted(self._connected.get(room_id, {}), key=str.lower)

    # -- serializers ----------------------------------------------------

    def to_message(self, msg: _StoredMessage) -> Message:
        return Message(
            id=msg.id,
            room_id=msg.room_id,
            user=msg.user,
            content=msg.content,
            created_at=msg.created_at,
            type=msg.type,
        )

    def to_room(self, room: _StoredRoom) -> Room:
        with self._lock:
            count = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE room_id = ?",
                (room.id,),
            ).fetchone()[0]
        return Room(
            id=room.id,
            name=room.name,
            created_at=room.created_at,
            message_count=count,
            online_count=sum(room.connected_users.values()),
        )
