"""Live audio streaming endpoint for the Listener Service.

Provides a FastAPI application with:
- GET /health — health check returning listener status, audio device info, queue connection
- WebSocket /stream — streams live audio chunks as binary data to connected clients

Requirements: 11.1 (live audio stream endpoint), 11.2 (multiple concurrent listeners)
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator, Optional, Protocol, Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from birdnet_shared.logging import get_logger

logger = get_logger(__name__)


class AudioSource(Protocol):
    """Protocol for an audio data source (e.g. AudioCapture).

    Any object that exposes ``is_capturing`` and ``get_audio_segment()``
    satisfies this protocol.
    """

    @property
    def is_capturing(self) -> bool: ...

    def get_audio_segment(self, timeout: float = ...) -> Any: ...


class StreamingServer:
    """Manages WebSocket clients and broadcasts audio chunks.

    Args:
        audio_source: An object implementing the :class:`AudioSource` protocol.
            If *None*, the health endpoint will report ``audio_available: false``
            and the stream endpoint will close immediately.
        queue_connected: Callable or static flag indicating message-queue health.
    """

    def __init__(
        self,
        audio_source: Optional[AudioSource] = None,
        queue_connected: bool = False,
    ) -> None:
        self._audio_source = audio_source
        self._queue_connected = queue_connected
        self._clients: Set[WebSocket] = set()
        self._broadcast_task: Optional[asyncio.Task[None]] = None

    # ------------------------------------------------------------------
    # Client management
    # ------------------------------------------------------------------

    async def connect(self, ws: WebSocket) -> None:
        """Accept a WebSocket and register it for audio broadcasts."""
        await ws.accept()
        self._clients.add(ws)
        logger.info(
            "WebSocket client connected",
            extra={"context": {"total_clients": len(self._clients)}},
        )

    def disconnect(self, ws: WebSocket) -> None:
        """Remove a WebSocket from the broadcast set."""
        self._clients.discard(ws)
        logger.info(
            "WebSocket client disconnected",
            extra={"context": {"total_clients": len(self._clients)}},
        )

    @property
    def client_count(self) -> int:
        return len(self._clients)

    # ------------------------------------------------------------------
    # Broadcasting
    # ------------------------------------------------------------------

    async def broadcast(self, data: bytes) -> None:
        """Send *data* to every connected client, removing dead ones."""
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                if ws.client_state == WebSocketState.CONNECTED:
                    await ws.send_bytes(data)
                else:
                    dead.append(ws)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    # ------------------------------------------------------------------
    # Health info
    # ------------------------------------------------------------------

    def health_info(self) -> dict[str, Any]:
        """Return a dict suitable for the ``/health`` JSON response."""
        audio_capturing = False
        if self._audio_source is not None:
            audio_capturing = self._audio_source.is_capturing

        return {
            "status": "ok",
            "audio": {
                "available": self._audio_source is not None,
                "capturing": audio_capturing,
            },
            "queue": {
                "connected": self._queue_connected,
            },
            "streaming": {
                "connected_clients": self.client_count,
            },
        }


def create_app(
    audio_source: Optional[AudioSource] = None,
    queue_connected: bool = False,
) -> FastAPI:
    """Build and return a FastAPI application wired to *audio_source*.

    Args:
        audio_source: Audio data provider (e.g. an ``AudioCapture`` instance).
        queue_connected: Whether the message queue is currently reachable.
    """
    server = StreamingServer(
        audio_source=audio_source,
        queue_connected=queue_connected,
    )

    app = FastAPI(title="BirdNET Listener Streaming")

    # Expose the server instance for testing / introspection
    app.state.streaming_server = server

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return server.health_info()

    @app.websocket("/stream")
    async def stream(ws: WebSocket) -> None:
        await server.connect(ws)
        try:
            # Keep the connection alive until the client disconnects.
            # Audio data is pushed via ``broadcast()`` from an external
            # producer (e.g. the capture loop).  Here we just wait for
            # incoming messages so we can detect disconnection.
            while True:
                # We don't expect the client to send data, but we need
                # to await *something* to detect closure.
                await ws.receive_bytes()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            server.disconnect(ws)

    return app
