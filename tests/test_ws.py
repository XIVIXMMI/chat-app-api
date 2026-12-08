"""WebSocket tests: hello snapshot, message/typing broadcasts, presence."""

import pytest
from starlette.websockets import WebSocketDisconnect

from app.main import RATE_LIMIT_MAX


def test_unknown_room_closes_with_4404(client):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/nope?user=Alice"):
            pass
    assert exc_info.value.code == 4404


def test_newcomer_receives_hello_with_own_name(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        # A 0->1 join announces presence (to everyone, incl. the newcomer)...
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        # ...then the newcomer gets its hello snapshot.
        hello = alice.receive_json()
        assert hello["type"] == "hello"
        assert hello["user"] == "Alice"
        assert "Alice" in hello["online_users"]


def test_message_reaches_other_user(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            alice.send_json({"type": "message", "content": "hi"})
            event = bob.receive_json()
            assert event["type"] == "message"
            assert event["message"]["user"] == "Alice"
            assert event["message"]["content"] == "hi"


def test_second_connection_same_user_does_not_broadcast_presence(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice_1:
        assert alice_1.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice_1.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice_2:
            # Second tab of the same user: no presence event, just the hello.
            assert alice_2.receive_json()["type"] == "hello"
            # Probe what alice_1 received: if a presence had been broadcast on
            # alice_2's connect, it would be queued before this typing event.
            alice_2.send_json({"type": "typing"})
            assert alice_1.receive_json() == {"type": "typing", "user": "Alice"}


def test_closing_last_connection_broadcasts_offline(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    # Bob is the outer session: nested websocket sessions exit LIFO, so bob
    # must outlive alice_1 in order to receive the offline event.
    with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
        assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
        assert bob.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice_1:
            assert alice_1.receive_json() == {"type": "presence", "user": "Alice", "online": True}
            assert alice_1.receive_json()["type"] == "hello"
            # Alice's 0->1 join was announced to bob.
            assert bob.receive_json() == {"type": "presence", "user": "Alice", "online": True}
            with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice_2:
                assert alice_2.receive_json()["type"] == "hello"
            # alice_2 left but Alice still has alice_1: bob stays quiet.
        # alice_1 was Alice's last connection: bob is told she is offline.
        assert bob.receive_json() == {"type": "presence", "user": "Alice", "online": False}


def test_typing_is_broadcast(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            alice.send_json({"type": "typing"})
            assert bob.receive_json() == {"type": "typing", "user": "Alice"}


def test_blank_message_content_is_ignored(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            alice.send_json({"type": "message", "content": "   "})
            # Probe with a typing event: a broadcast of the blank message
            # would be queued before it.
            alice.send_json({"type": "typing"})
            assert bob.receive_json() == {"type": "typing", "user": "Alice"}
    assert client.get(f"/api/rooms/{room_id}/messages").json() == []


@pytest.mark.parametrize("payload", ["not json", "[1,2]"])
def test_invalid_payload_closes_with_1003(client, payload):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
            assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
            assert alice.receive_json()["type"] == "hello"
            alice.send_text(payload)
            # The server must close the socket with 1003 (bad payload)
            # instead of swallowing the error and keeping it open.
            alice.receive_json()
    assert exc_info.value.code == 1003


def test_bad_payload_broadcasts_offline_presence(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            assert alice.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            alice.send_text("not json")
            # Alice's handler exits; cleanup must still tell Bob she is offline.
            assert bob.receive_json() == {"type": "presence", "user": "Alice", "online": False}


def test_rate_limited_message_is_dropped(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            # Alice was told about Bob's join (queued before her message echoes).
            assert alice.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            for i in range(RATE_LIMIT_MAX + 1):
                alice.send_json({"type": "message", "content": f"m{i}"})
            # Bob must have received exactly RATE_LIMIT_MAX broadcasts.
            for _ in range(RATE_LIMIT_MAX):
                assert bob.receive_json()["type"] == "message"
            # Alice gets the first RATE_LIMIT_MAX echoes, then the error event.
            for _ in range(RATE_LIMIT_MAX):
                assert alice.receive_json()["type"] == "message"
            assert alice.receive_json() == {"type": "error", "code": "rate_limited"}
            # Probe Bob with a typing event: the dropped message must not
            # surface there, and the error must not have been broadcast.
            alice.send_json({"type": "typing"})
            assert bob.receive_json() == {"type": "typing", "user": "Alice"}
    # The dropped message must not have been stored either.
    history = client.get(f"/api/rooms/{room_id}/messages").json()
    assert len(history) == RATE_LIMIT_MAX


def test_typing_is_not_rate_limited(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    with client.websocket_connect(f"/ws/{room_id}?user=Alice") as alice:
        assert alice.receive_json() == {"type": "presence", "user": "Alice", "online": True}
        assert alice.receive_json()["type"] == "hello"
        with client.websocket_connect(f"/ws/{room_id}?user=Bob") as bob:
            assert bob.receive_json() == {"type": "presence", "user": "Bob", "online": True}
            assert bob.receive_json()["type"] == "hello"
            # Flooding typing events must never trip the message rate limit.
            for _ in range(RATE_LIMIT_MAX * 2):
                alice.send_json({"type": "typing"})
            for _ in range(RATE_LIMIT_MAX * 2):
                assert bob.receive_json() == {"type": "typing", "user": "Alice"}
            # And a message still goes through afterwards.
            alice.send_json({"type": "message", "content": "hi"})
            assert bob.receive_json()["type"] == "message"
