"""WebSocket integration tests against the real FastAPI app (demo mode)."""

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "airouterConfigured" in data
    assert data["providers"]["transcription"] == ["airouter", "custom"]
    assert "gemini" not in str(data).lower()


def test_sessions_start_empty(client):
    assert client.get("/api/sessions").json() == {"active": 0}


def test_demo_session_streams_persian_subtitles(client):
    """Demo mode must deliver ordered Persian subtitles without any API key."""
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {"type": "hello", "config": {"demo": True, "demoInterval": 0.05, "demoCount": 3}}
        )
        ack = ws.receive_json()
        assert ack["type"] == "session"
        assert ack["demo"] is True
        assert ack["sessionId"]

        events = [ws.receive_json() for _ in range(4)]
        subtitles = [e for e in events if e["type"] == "subtitle"]
        assert len(subtitles) == 3
        # correct ordering: monotonic seq and non-overlapping times
        assert [s["seq"] for s in subtitles] == [0, 1, 2]
        assert all(s["startMs"] <= s["endMs"] for s in subtitles)
        assert all(s["translated"] for s in subtitles)
        assert subtitles[0]["startMs"] < subtitles[1]["startMs"] < subtitles[2]["startMs"]
        # final status after the scripted list is done
        assert events[-1]["type"] == "status"
        assert events[-1]["state"] == "demo-complete"

    # session cleaned up after disconnect
    assert client.get("/api/sessions").json() == {"active": 0}


def test_binary_before_hello_is_rejected(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_bytes(b"\x00\x01")
        error = ws.receive_json()
        assert error["type"] == "error"
        assert error["code"] == "handshake"


def test_non_hello_first_message_is_rejected(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "timing", "videoTime": 1.0})
        error = ws.receive_json()
        assert error["type"] == "error"
        assert error["code"] == "handshake"


def test_ping_pong_and_timing_after_hello(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "config": {"demo": True, "demoInterval": 60}})
        ack = ws.receive_json()
        assert ack["type"] == "session"

        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "pong"

        # audio before hello-free control: binary frames are accepted silently
        ws.send_bytes(b"\x00\x01" * 160)
        ws.send_json({"type": "timing", "videoTime": 12.5, "rate": 1.5, "playing": True})
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"


def test_stop_message_ends_session(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "config": {"demo": True, "demoInterval": 60}})
        ws.receive_json()  # session ack
        ws.send_json({"type": "stop"})
        status = ws.receive_json()
        assert status["type"] == "status"
        assert status["state"] == "stopped"


def test_reconnect_creates_fresh_session_and_cleans_old(client):
    """Client reconnect flow: drop the socket, reconnect, get a new session."""
    # first connection
    with client.websocket_connect("/ws") as ws1:
        ws1.send_json({"type": "hello", "config": {"demo": True, "demoInterval": 60}})
        ack1 = ws1.receive_json()
        assert ack1["type"] == "session"
        assert client.get("/api/sessions").json() == {"active": 1}
    # socket dropped: the old session must be removed immediately
    assert client.get("/api/sessions").json() == {"active": 0}

    # reconnect: new session id, server state fully rebuilt
    with client.websocket_connect("/ws") as ws2:
        ws2.send_json({"type": "hello", "config": {"demo": True, "demoInterval": 60}})
        ack2 = ws2.receive_json()
        assert ack2["type"] == "session"
        assert ack2["sessionId"] != ack1["sessionId"]
        assert client.get("/api/sessions").json() == {"active": 1}
