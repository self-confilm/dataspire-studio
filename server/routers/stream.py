"""WebSocket Real-Time Telemetry Stream & Stream Control endpoints."""

from __future__ import annotations

import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from engine.protocol import StreamControlRequest
from server.deps import get_services

router = APIRouter(tags=["Real-Time Stream"])


@router.post("/api/stream/control")
def control_stream(req: StreamControlRequest):
    sim = get_services().simulator
    act = req.action.lower()
    if act == "play":
        sim.playing = True
    elif act == "pause":
        sim.playing = False
    elif act == "reset":
        sim.reset()
    elif act == "set_speed" and req.speed is not None:
        sim.speed = req.speed
    return {"playing": sim.playing, "speed": sim.speed, "total_emitted": sim.total_emitted}


@router.websocket("/ws/telemetry")
async def telemetry_websocket(websocket: WebSocket):
    await websocket.accept()
    sim = get_services().simulator
    try:
        while True:
            if sim.playing:
                event = sim.next_event()
                await websocket.send_json(event)
                await sim.sleep_interval()
            else:
                await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
        return
