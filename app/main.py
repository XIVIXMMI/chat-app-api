"""Mini Chat — FastAPI backend.

REST API
    GET    /api/rooms                       list rooms
    POST   /api/rooms                       create a room
    GET    /api/rooms/{room_id}/messages    message history
    POST   /api/rooms/{room_id}/messages    send a message (also broadcast live)
    GET    /api/health                      liveness probe

WebSocket
    /ws/{room_id}?user=Name
        client -> {"type": "message", "content": "..."}
        client -> {"type": "typing"}
        server -> {"type": "hello",     "user": "...", "online_users": [...]}
        server -> {"type": "message",   "message": {...}}
        server -> {"type": "presence",  "user": "...", "online": true|false}
        server -> {"type": "typing",    "user": "..."}
        server -> {"type": "error",     "code": "rate_limited"}  (to that client only)

    `hello` is sent to the newly connected client only; `presence` is
    broadcast to the whole room only on 0→1 / 1→0 connection transitions,
    so extra tabs of the same user stay quiet.

    Each connection is rate limited: a "message" event arriving when that
    connection already sent RATE_LIMIT_MAX messages within the last
    RATE_LIMIT_WINDOW seconds is dropped (not stored, not broadcast) and the
    sender receives a `rate_limited` error. The connection stays open;
    "typing" events are never rate limited.

    The server closes the connection with code 1003 if the client sends
    a payload that is not a JSON object.

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import os
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .models import CreateMessageRequest, CreateRoomRequest, Message, Room
from .storage import RoomStore
from .ws import ConnectionManager

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

# Message rate limit per connection: more than RATE_LIMIT_MAX "message"
# events within RATE_LIMIT_WINDOW seconds are dropped.
RATE_LIMIT_MAX = 5
RATE_LIMIT_WINDOW = 3.0

app = FastAPI(title="Mini Chat", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = RoomStore(os.environ.get("MINI_CHAT_DB", "mini_chat.db"))
manager = ConnectionManager()


# --------------------------------------------------------------------------- #
# Frontend                                                                    #
# --------------------------------------------------------------------------- #

@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


# --------------------------------------------------------------------------- #
# REST API                                                                    #
# --------------------------------------------------------------------------- #

@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/rooms", response_model=list[Room])
async def list_rooms() -> list[Room]:
    return [store.to_room(r) for r in store.list_rooms()]


@app.post("/api/rooms", response_model=Room, status_code=201)
async def create_room(req: CreateRoomRequest) -> Room:
    try:
        room = store.create_room(req.name)
    except ValueError:
        raise HTTPException(status_code=409, detail="Room name already exists")
    return store.to_room(room)


@app.get("/api/rooms/{room_id}/messages", response_model=list[Message])
async def room_messages(room_id: str) -> list[Message]:
    room = store.get_room(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return [store.to_message(m) for m in store.get_messages(room_id)]


@app.post(
    "/api/rooms/{room_id}/messages", response_model=Message, status_code=201
)
async def send_message_rest(room_id: str, req: CreateMessageRequest) -> Message:
    room = store.get_room(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    msg = store.add_message(room_id, req.content, user=req.user)
    await manager.broadcast(room_id, _message_event(msg))
    return store.to_message(msg)


# --------------------------------------------------------------------------- #
# WebSocket                                                                   #
# --------------------------------------------------------------------------- #

@app.websocket("/ws/{room_id}")
async def websocket_endpoint(ws: WebSocket, room_id: str, user: str = Query(default="")):
    room = store.get_room(room_id)
    if room is None:
        await ws.close(code=4404)
        return

    name = " ".join(user.split())[:30] or "Anonymous"
    await manager.connect(room_id, ws)
    recent = deque()  # monotonic timestamps of this connection's "message" events
    try:
        if store.join(room_id, name):
            await manager.broadcast(room_id, {"type": "presence", "user": name, "online": True})
        # Tell the newcomer who is already here (latecomer snapshot).
        await ws.send_json(
            {"type": "hello", "user": name, "online_users": store.online_users(room_id)}
        )
        while True:
            try:
                data = await ws.receive_json()
            except WebSocketDisconnect:
                raise
            except Exception:
                # Undecodable payload: reject the connection.
                await ws.close(code=1003)
                break
            if not isinstance(data, dict):
                # Valid JSON, but not an object (e.g. [1,2] or "hi").
                await ws.close(code=1003)
                break
            kind = data.get("type")
            if kind == "message":
                now = time.monotonic()
                while recent and now - recent[0] >= RATE_LIMIT_WINDOW:
                    recent.popleft()
                if len(recent) >= RATE_LIMIT_MAX:
                    # Over the limit: drop the message, tell the sender only.
                    await ws.send_json({"type": "error", "code": "rate_limited"})
                    continue
                recent.append(now)
                content = str(data.get("content", "")).strip()[:2000]
                if not content:
                    continue
                msg = store.add_message(room_id, content, user=name)
                await manager.broadcast(room_id, _message_event(msg))
            elif kind == "typing":
                await manager.broadcast(room_id, {"type": "typing", "user": name})
    except WebSocketDisconnect:
        pass
    except Exception:
        # Client vanished mid-setup (e.g. closed before hello); just clean up.
        pass
    finally:
        await manager.disconnect(room_id, ws)
        if not store.leave(room_id, name):
            await manager.broadcast(
                room_id, {"type": "presence", "user": name, "online": False}
            )


def _message_event(msg) -> dict:
    return {"type": "message", "message": store.to_message(msg).model_dump()}
