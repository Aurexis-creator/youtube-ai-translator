"""The /ws endpoint: audio streaming + subtitle events."""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.services.manager import SessionManager
from backend.websocket.protocol import decode_json, encode_json

logger = logging.getLogger(__name__)
router = APIRouter()


def get_manager(app) -> SessionManager:
    return app.state.session_manager


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    manager: SessionManager = get_manager(websocket.app)
    session = None
    session_id: str | None = None

    try:
        # ---- handshake: first text frame must be a hello
        first = await websocket.receive()
        if first.get("text") is None:
            await websocket.send_text(encode_json(
                {"type": "error", "code": "handshake", "message": "expected a hello JSON message first"}
            ))
            await websocket.close(code=1008)
            return
        hello = decode_json(first["text"])
        if hello.get("type") != "hello":
            await websocket.send_text(encode_json(
                {"type": "error", "code": "handshake", "message": "first message must be of type 'hello'"}
            ))
            await websocket.close(code=1008)
            return

        async def send_json(payload: dict) -> None:
            await websocket.send_text(encode_json(payload))

        session, ack = manager.create(hello.get("config"), send=send_json)
        session_id = session.id
        await websocket.send_text(encode_json(ack))
        await manager.start(session)

        # ---- main loop: binary audio frames + JSON control messages
        while True:
            message = await websocket.receive()
            if message.get("bytes") is not None:
                session.enqueue_audio(message["bytes"], session.last_rate, session.last_video_time_ms)
                continue
            text = message.get("text")
            if text is None:
                break  # disconnect frame
            control = decode_json(text)
            kind = control.get("type")
            if kind == "timing":
                session.on_timing(
                    video_time_ms=float(control.get("videoTime", 0.0)),
                    rate=float(control.get("rate", 1.0)),
                    playing=bool(control.get("playing", True)),
                )
            elif kind == "video-event":
                if control.get("event") == "seek":
                    if getattr(session, "is_caption_session", False):
                        session.on_seek(float(control.get("videoTime", 0.0)))
                    else:
                        session.on_seek()
            elif kind == "load-video":
                if getattr(session, "is_caption_session", False):
                    session.request_video(str(control.get("videoId", "")))
            elif kind == "captions":
                # Captions fetched by the browser (avoids backend IP blocks).
                if getattr(session, "is_caption_session", False):
                    session.provide_cues(str(control.get("videoId", "")), control.get("cues"))
            elif kind == "ping":
                await websocket.send_text(encode_json({"type": "pong"}))
            elif kind == "stop":
                await websocket.send_text(encode_json({"type": "status", "state": "stopped"}))
                break
            else:
                await websocket.send_text(encode_json(
                    {"type": "error", "code": "unknown-message",
                     "message": f"unknown message type '{kind}'"}
                ))
    except WebSocketDisconnect:
        logger.info("client disconnected (session=%s)", session_id)
    except ValueError as exc:
        if session_id is None:
            await websocket.send_text(encode_json({"type": "error", "code": "bad-json", "message": str(exc)}))
            await websocket.close(code=1008)
    except Exception:  # noqa: BLE001 - keep the server alive no matter what
        logger.exception("unexpected websocket error (session=%s)", session_id)
    finally:
        if session_id:
            await manager.remove(session_id)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001 - already closed
            pass
