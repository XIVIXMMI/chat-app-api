"""REST API tests: health, rooms, message history."""

import pytest


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_room_returns_201(client):
    response = client.post("/api/rooms", json={"name": "General"})
    assert response.status_code == 201
    assert response.json()["name"] == "General"


@pytest.mark.parametrize("name", ["", "x" * 41])
def test_create_room_rejects_invalid_names(client, name):
    response = client.post("/api/rooms", json={"name": name})
    assert response.status_code == 422


def test_list_rooms_shows_zero_counts(client):
    client.post("/api/rooms", json={"name": "General"})
    rooms = client.get("/api/rooms").json()
    assert len(rooms) == 1
    assert rooms[0]["name"] == "General"
    assert rooms[0]["message_count"] == 0
    assert rooms[0]["online_count"] == 0


def test_messages_404_for_unknown_room(client):
    assert client.get("/api/rooms/nope/messages").status_code == 404
    response = client.post(
        "/api/rooms/nope/messages", json={"user": "Alice", "content": "hi"}
    )
    assert response.status_code == 404


def test_send_message_201_and_appears_in_history(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    response = client.post(
        f"/api/rooms/{room_id}/messages", json={"user": "Alice", "content": "hello"}
    )
    assert response.status_code == 201
    assert response.json()["content"] == "hello"
    history = client.get(f"/api/rooms/{room_id}/messages").json()
    assert [message["content"] for message in history] == ["hello"]


def test_send_message_rejects_blank_content(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    response = client.post(
        f"/api/rooms/{room_id}/messages", json={"user": "Alice", "content": ""}
    )
    assert response.status_code == 422


def test_create_room_rejects_duplicate_names(client):
    assert client.post("/api/rooms", json={"name": "General"}).status_code == 201
    assert client.post("/api/rooms", json={"name": "General"}).status_code == 409
    assert client.post("/api/rooms", json={"name": "general"}).status_code == 409
    # Whitespace collapsing applies before the uniqueness check.
    assert client.post("/api/rooms", json={"name": "  General  "}).status_code == 409
    assert client.post("/api/rooms", json={"name": "Other"}).status_code == 201


def test_history_is_capped_at_500_messages(client):
    room_id = client.post("/api/rooms", json={"name": "General"}).json()["id"]
    for i in range(501):
        response = client.post(
            f"/api/rooms/{room_id}/messages", json={"user": "Alice", "content": f"m{i}"}
        )
        assert response.status_code == 201
    history = client.get(f"/api/rooms/{room_id}/messages").json()
    assert len(history) == 500
    assert history[0]["content"] == "m1"  # oldest one was evicted
    assert history[-1]["content"] == "m500"
