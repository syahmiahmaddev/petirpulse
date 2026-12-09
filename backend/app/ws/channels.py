"""Shared WebSocket loop for the three event channels (EIR-04, TR-INT-02).

Every frame is ``{"v": 1, "type": ..., "data": ...}`` (``backend.app.events``).
A client that disconnects simply stops receiving; the hub drops its queue.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect


async def serve_channel(websocket: WebSocket, channel: str) -> None:
    """Stream one hub channel to one socket until the client goes away."""
    from backend.app.events import HUB

    await websocket.accept()
    try:
        async with HUB.subscribe(channel) as queue:
            while True:
                frame = await queue.get()
                await websocket.send_text(json.dumps(frame, default=str))
    except WebSocketDisconnect:
        return
    except RuntimeError:
        # The socket closed while a frame was being written.
        return


def channel_router(path: str, channel: str) -> APIRouter:
    router = APIRouter()

    @router.websocket(path)
    async def _socket(websocket: WebSocket) -> None:
        await serve_channel(websocket, channel)

    return router
