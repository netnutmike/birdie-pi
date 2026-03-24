"""Tests for the live audio streaming endpoint.

Validates Requirements 11.1 (live audio stream endpoint) and 11.2 (multiple concurrent clients).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketState

from listener.streaming import StreamingServer, create_app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_audio_source(capturing: bool = True) -> MagicMock:
    """Return a mock that satisfies the AudioSource protocol."""
    source = MagicMock()
    source.is_capturing = capturing
    return source


# ---------------------------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------------------------

class TestHealthEndpoint:
    """GET /health returns listener status, audio device info, queue status."""

    def test_health_no_audio_source(self) -> None:
        app = create_app(audio_source=None, queue_connected=False)
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["audio"]["available"] is False
        assert body["audio"]["capturing"] is False
        assert body["queue"]["connected"] is False

    def test_health_with_audio_source_capturing(self) -> None:
        source = _make_audio_source(capturing=True)
        app = create_app(audio_source=source, queue_connected=True)
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["audio"]["available"] is True
        assert body["audio"]["capturing"] is True
        assert body["queue"]["connected"] is True

    def test_health_with_audio_source_not_capturing(self) -> None:
        source = _make_audio_source(capturing=False)
        app = create_app(audio_source=source, queue_connected=False)
        client = TestClient(app)
        resp = client.get("/health")
        body = resp.json()
        assert body["audio"]["available"] is True
        assert body["audio"]["capturing"] is False

    def test_health_reports_connected_clients(self) -> None:
        app = create_app()
        client = TestClient(app)
        resp = client.get("/health")
        body = resp.json()
        assert body["streaming"]["connected_clients"] == 0


# ---------------------------------------------------------------------------
# StreamingServer unit tests
# ---------------------------------------------------------------------------

class TestStreamingServer:
    """Unit tests for StreamingServer client management and broadcasting."""

    def test_initial_client_count_is_zero(self) -> None:
        server = StreamingServer()
        assert server.client_count == 0

    def test_disconnect_unknown_ws_is_safe(self) -> None:
        server = StreamingServer()
        fake_ws = MagicMock()
        server.disconnect(fake_ws)  # should not raise
        assert server.client_count == 0

    def test_health_info_defaults(self) -> None:
        server = StreamingServer()
        info = server.health_info()
        assert info["status"] == "ok"
        assert info["audio"]["available"] is False
        assert info["queue"]["connected"] is False

    def test_health_info_with_source(self) -> None:
        source = _make_audio_source(capturing=True)
        server = StreamingServer(audio_source=source, queue_connected=True)
        info = server.health_info()
        assert info["audio"]["available"] is True
        assert info["audio"]["capturing"] is True
        assert info["queue"]["connected"] is True

    @pytest.mark.asyncio
    async def test_broadcast_sends_to_all_clients(self) -> None:
        server = StreamingServer()
        ws1 = MagicMock()
        ws1.client_state = WebSocketState.CONNECTED
        ws1.send_bytes = AsyncMock()

        ws2 = MagicMock()
        ws2.client_state = WebSocketState.CONNECTED
        ws2.send_bytes = AsyncMock()

        server._clients = {ws1, ws2}

        await server.broadcast(b"audio-chunk")

        ws1.send_bytes.assert_called_once_with(b"audio-chunk")
        ws2.send_bytes.assert_called_once_with(b"audio-chunk")

    @pytest.mark.asyncio
    async def test_broadcast_removes_dead_clients(self) -> None:
        server = StreamingServer()
        alive = MagicMock()
        alive.client_state = WebSocketState.CONNECTED
        alive.send_bytes = AsyncMock()

        dead = MagicMock()
        dead.client_state = WebSocketState.DISCONNECTED

        server._clients = {alive, dead}

        await server.broadcast(b"data")

        assert dead not in server._clients
        assert alive in server._clients

    @pytest.mark.asyncio
    async def test_broadcast_removes_client_on_send_error(self) -> None:
        server = StreamingServer()

        async def _raise(*a: object, **kw: object) -> None:
            raise RuntimeError("connection lost")

        bad = MagicMock()
        bad.client_state = WebSocketState.CONNECTED
        bad.send_bytes = _raise

        server._clients = {bad}
        await server.broadcast(b"data")

        assert server.client_count == 0


# ---------------------------------------------------------------------------
# WebSocket endpoint integration tests
# ---------------------------------------------------------------------------

class TestWebSocketStream:
    """Integration tests for the /stream WebSocket endpoint."""

    def test_websocket_connect_and_disconnect(self) -> None:
        app = create_app()
        client = TestClient(app)
        with client.websocket_connect("/stream") as ws:
            # Connection established — server should track us
            server: StreamingServer = app.state.streaming_server
            assert server.client_count == 1
        # After context exit the client is disconnected
        assert server.client_count == 0

    def test_multiple_concurrent_clients(self) -> None:
        """Requirement 11.2: support multiple concurrent listeners to live streams."""
        app = create_app()
        client = TestClient(app)
        server: StreamingServer = app.state.streaming_server

        with client.websocket_connect("/stream"):
            assert server.client_count == 1
            with client.websocket_connect("/stream"):
                assert server.client_count == 2
            # Inner client disconnected
            assert server.client_count == 1
        assert server.client_count == 0

    def test_server_can_broadcast_to_connected_client(self) -> None:
        app = create_app()
        client = TestClient(app)
        server: StreamingServer = app.state.streaming_server

        audio_data = b"\x00\x01\x02\x03" * 256

        with client.websocket_connect("/stream") as ws:
            # Broadcast from the server side
            import asyncio

            loop = asyncio.new_event_loop()
            loop.run_until_complete(server.broadcast(audio_data))
            loop.close()

            data = ws.receive_bytes()
            assert data == audio_data
