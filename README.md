# Mini Chat

A tiny real-time chat app: **FastAPI** backend + a **single-file** HTML frontend
with pure JavaScript. No build step, no frameworks, no CDN.

## Features

- **Lobby** — pick a display name (remembered in `localStorage`), browse rooms, create a room
- **Real-time messaging** over WebSockets — instant delivery, day dividers, timestamps
- **Presence** — "N online" counter in the header, join/leave system messages;
  extra tabs of the same user stay quiet (announced only on 0→1 / 1→0 transitions)
- **Typing indicator** with auto-expiry
- **Reconnect bar** when the connection drops — one click to reconnect and resync history
- **XSS-safe rendering** — messages are rendered as text nodes, never as HTML

## Quick start

Requires **Python 3.10+** (the models use `X | None` annotations; tested with 3.12).

With `uv`:

```bash
uv venv --python 3.12 .venv
uv pip install -p .venv/bin/python -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

…or with plain pip:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

Then open <http://localhost:8000> — ideally in **two browser windows or tabs**
with different display names so you can chat with yourself in real time.

## Project layout

```
app/main.py        FastAPI app: REST routes, WebSocket endpoint, serves the UI at /
app/models.py      Pydantic request/response models
app/storage.py     Thread-safe SQLite-backed room/message store (500-message cap per room)
app/ws.py          Per-room WebSocket connection manager (accept / disconnect / broadcast)
static/index.html  The entire frontend: markup + CSS + vanilla JS, one file
requirements.txt   fastapi, uvicorn[standard]
```

## API

REST:

| Method | Path                          | Description                                        |
| ------ | ----------------------------- | -------------------------------------------------- |
| GET    | `/api/health`                 | Liveness probe                                     |
| GET    | `/api/rooms`                  | List rooms (name, message count, online count)     |
| POST   | `/api/rooms`                  | Create a room — body `{"name": "..."}` → 201; 409 if the name already exists (case-insensitive) |
| GET    | `/api/rooms/{room_id}/messages` | Message history (oldest first)                  |
| POST   | `/api/rooms/{room_id}/messages` | Store + broadcast a message (body: `user`, `content`) |

WebSocket: `ws://host:port/ws/{room_id}?user=Name`

- Client → server: `{"type": "message", "content": "..."}` or `{"type": "typing"}`
- Server → client:
  - `{"type": "hello", "user", "online_users"}` — snapshot sent once, to the newcomer only
  - `{"type": "message", "message": {...}}` — broadcast to the whole room
  - `{"type": "presence", "user", "online"}` — broadcast only on 0→1 / 1→0 connection transitions
  - `{"type": "typing", "user"}` — broadcast to the whole room
  - `{"type": "error", "code": "rate_limited"}` — to the sender only: more than 5 messages within 3 seconds; the extra message is dropped, the connection stays open ("typing" events are not rate limited)

The UI keeps a message-id set so history reloads and live broadcasts never double-render.

## Notes

- **Storage** — rooms and messages persist in SQLite: file `mini_chat.db` in the
  server's working directory (override the path with the `MINI_CHAT_DB` env var).
  Live presence (who is online) is still in memory and resets when the server
  restarts.
- **Trust model** — display names are client-identified (it's a mini demo, not a
  secure product): anyone can join any room under any name.
- The whole UI is one self-contained file — inspect `static/index.html` for the
  lobby/chat views, the WS client, and the reconnect logic.
