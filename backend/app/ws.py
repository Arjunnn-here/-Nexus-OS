"""Project event bus: persists events and broadcasts them over WebSockets."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket

from . import db


class ConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, project_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._rooms.setdefault(project_id, set()).add(websocket)

    async def disconnect(self, project_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            room = self._rooms.get(project_id)
            if room:
                room.discard(websocket)
                if not room:
                    self._rooms.pop(project_id, None)

    def counts(self) -> dict[str, int]:
        return {project: len(sockets) for project, sockets in self._rooms.items()}

    async def broadcast(self, project_id: str, message: dict[str, Any]) -> None:
        async with self._lock:
            sockets = list(self._rooms.get(project_id, ()))
        if not sockets:
            return
        payload = json.dumps(message, default=str)
        dead: list[WebSocket] = []
        for socket in sockets:
            try:
                await socket.send_text(payload)
            except Exception:  # noqa: BLE001 - a broken socket must not break the room
                dead.append(socket)
        if dead:
            async with self._lock:
                room = self._rooms.get(project_id)
                if room:
                    for socket in dead:
                        room.discard(socket)


manager = ConnectionManager()


def record_event(project_id: str, event_type: str, title: str, detail: str = "") -> dict:
    event = {
        "id": db.new_id("evt_"),
        "project_id": project_id,
        "type": event_type,
        "title": title,
        "detail": detail,
        "created_at": db.now(),
    }
    try:
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (event["id"], project_id, event_type, title, detail, event["created_at"]),
            )
    except Exception:  # noqa: BLE001 - event logging must never fail a request
        return event
    return event


async def emit(project_id: str, event_type: str, title: str, detail: str = "", payload: dict | None = None) -> None:
    event = record_event(project_id, event_type, title, detail)
    message = {"type": "event", "event": event}
    if payload:
        message["payload"] = payload
    await manager.broadcast(project_id, message)
