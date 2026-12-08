"""RoomStore persistence: a SQLite file survives reopen; presence does not."""

import pytest

from app.storage import RoomStore


def test_rooms_and_messages_persist_across_reopen(tmp_path):
    db_file = str(tmp_path / "chat.db")
    store = RoomStore(db_file)
    room = store.create_room("General")
    first = store.add_message(room.id, "first", user="Alice")
    second = store.add_message(room.id, "second", user="Bob")

    reopened = RoomStore(db_file)
    assert reopened.get_room(room.id) is not None
    assert reopened.get_room(room.id).name == "General"
    assert reopened.to_room(reopened.get_room(room.id)).message_count == 2
    messages = reopened.get_messages(room.id)
    assert [m.id for m in messages] == [first.id, second.id]  # oldest first
    assert [m.content for m in messages] == ["first", "second"]


def test_message_cap_persists_across_reopen(tmp_path):
    db_file = str(tmp_path / "chat.db")
    store = RoomStore(db_file)
    room = store.create_room("General")
    for i in range(501):
        store.add_message(room.id, f"m{i}", user="Alice")
    assert len(store.get_messages(room.id)) == 500

    reopened = RoomStore(db_file)
    messages = reopened.get_messages(room.id)
    assert len(messages) == 500
    assert messages[0].content == "m1"  # oldest was evicted
    assert messages[-1].content == "m500"


def test_duplicate_room_name_rejected_after_reopen(tmp_path):
    db_file = str(tmp_path / "chat.db")
    store = RoomStore(db_file)
    store.create_room("General")

    reopened = RoomStore(db_file)
    with pytest.raises(ValueError, match="room name already exists"):
        reopened.create_room("General")
    # Case-insensitive.
    with pytest.raises(ValueError, match="room name already exists"):
        reopened.create_room("general")


def test_presence_is_not_persisted(tmp_path):
    db_file = str(tmp_path / "chat.db")
    store = RoomStore(db_file)
    room = store.create_room("General")
    assert store.join(room.id, "Alice") is True
    assert store.online_users(room.id) == ["Alice"]
    assert store.leave(room.id, "Alice") is False

    reopened = RoomStore(db_file)
    assert reopened.online_users(room.id) == []
    assert reopened.to_room(reopened.get_room(room.id)).online_count == 0
