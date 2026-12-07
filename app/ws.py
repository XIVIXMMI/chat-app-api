"""WebSocket connection manager: tracks live sockets per room and broadcasts."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[str, list[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, room_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.setdefault(room_id, []).append(ws)

    async def disconnect(self, room_id: str, ws: WebSocket) -> None:
        async with self._lock:
            conns = self._connections.get(room_id)
            if conns and ws in conns:
                conns.remove(ws)
            if conns is not None and not conns:
                self._connections.pop(room_id, None)

    async def broadcast(self, room_id: str, payload: dict[str, Any]) -> None:
        async with self._lock:
            conns = list(self._connections.get(room_id, []))
        dead: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.disconnect(room_id, ws)

    def online_count(self, room_id: str) -> int:
        return len(self._connections.get(room_id, []))
