"""Thread-safe in-memory storage for rooms and messages.

Good enough for a mini chat app; swap for a real database if persistence
is ever needed.
"""

from __future__ import annotations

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
    messages: list[_StoredMessage] = field(default_factory=list)
    # username -> number of live connections for that user in this room
    connected_users: dict[str, int] = field(default_factory=dict)


class RoomStore:
    def __init__(self) -> None:
        self._rooms: dict[str, _StoredRoom] = {}
        self._lock = Lock()

    # -- rooms ----------------------------------------------------------

    def create_room(self, name: str) -> _StoredRoom:
        name = " ".join(name.split())
        room = _StoredRoom(id=uuid.uuid4().hex[:8], name=name[:40], created_at=_now_iso())
        with self._lock:
            self._rooms[room.id] = room
        return room

    def get_room(self, room_id: str) -> _StoredRoom | None:
        with self._lock:
            return self._rooms.get(room_id)

    def list_rooms(self) -> list[_StoredRoom]:
        with self._lock:
            return sorted(self._rooms.values(), key=lambda r: (r.created_at, r.name))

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
            room = self._rooms[room_id]
            room.messages.append(msg)
            del room.messages[:-_MAX_MESSAGES_PER_ROOM]
        return msg

    def get_messages(self, room_id: str) -> list[_StoredMessage]:
        with self._lock:
            room = self._rooms.get(room_id)
            return list(room.messages) if room else []

    # -- presence -------------------------------------------------------

    def join(self, room_id: str, user: str) -> bool:
        """Register a live connection. Returns True if this is the user's
        first connection in the room (i.e. the user came online)."""
        with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False
            prev = room.connected_users.get(user, 0)
            room.connected_users[user] = prev + 1
            return prev == 0

    def leave(self, room_id: str, user: str) -> bool:
        """Decrement the connection count for *user*.

        Returns True if the user still has other live connections.
        """
        with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False
            count = room.connected_users.get(user, 0) - 1
            if count <= 0:
                room.connected_users.pop(user, None)
                return False
            room.connected_users[user] = count
            return True

    def online_users(self, room_id: str) -> list[str]:
        with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return []
            return sorted(room.connected_users, key=str.lower)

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
        return Room(
            id=room.id,
            name=room.name,
            created_at=room.created_at,
            message_count=len(room.messages),
            online_count=sum(room.connected_users.values()),
        )
