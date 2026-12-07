"""Pydantic models for the Mini Chat API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CreateRoomRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=40, description="Room name")


class CreateMessageRequest(BaseModel):
    user: str = Field(..., min_length=1, max_length=30, description="Display name")
    content: str = Field(..., min_length=1, max_length=2000, description="Message text")


class Message(BaseModel):
    id: str
    room_id: str
    user: str | None = None
    content: str
    created_at: str  # ISO-8601 UTC
    type: str = "message"  # "message" | "system"


class Room(BaseModel):
    id: str
    name: str
    created_at: str  # ISO-8601 UTC
    message_count: int = 0
    online_count: int = 0
