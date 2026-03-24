"""WebSocket endpoint for real-time detection broadcasting.

Provides a ConnectionManager singleton that tracks active WebSocket
connections and broadcasts new detections to all connected clients.
Authentication is performed via query parameters (token or api_key).

Validates: Requirements 3.6
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from jose import JWTError

from birdnet_shared.logging import get_logger

from api.auth import JWT_ALGORITHM, JWT_SECRET_KEY, decode_access_token, verify_api_key
from api.errors import AuthenticationError

logger = get_logger(__name__)

router = APIRouter(tags=["websocket"])


class ConnectionManager:
    """Manages active WebSocket connections and broadcasts messages."""

    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket connection."""
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(
            "WebSocket client connected",
            extra={"context": {"total_connections": len(self.active_connections)}},
        )

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket connection from the active list."""
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        logger.info(
            "WebSocket client disconnected",
            extra={"context": {"total_connections": len(self.active_connections)}},
        )

    async def broadcast(self, message: Dict[str, Any]) -> None:
        """Send a JSON message to all connected clients.

        Disconnected clients are silently removed.
        """
        stale: List[WebSocket] = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                stale.append(connection)
        for ws in stale:
            self.disconnect(ws)


async def _authenticate_websocket(
    websocket: WebSocket,
    token: str | None,
    api_key: str | None,
) -> bool:
    """Authenticate a WebSocket connection via query parameters.

    Supports JWT token or API key authentication.
    Returns True if authentication succeeds, False otherwise.
    """
    # Try JWT token
    if token:
        try:
            decode_access_token(token)
            return True
        except (AuthenticationError, Exception):
            return False

    # Try API key – look up stored keys from the database via app state
    if api_key:
        try:
            from sqlalchemy import select
            from api.models import ApiKeyModel

            session_factory = websocket.app.state.session_factory
            async with session_factory() as session:
                result = await session.execute(select(ApiKeyModel))
                all_keys = result.scalars().all()
                for ak in all_keys:
                    if verify_api_key(api_key, ak.key_hash):
                        return True
        except Exception:
            return False

    return False


@router.websocket("/api/v1/ws/detections")
async def websocket_detections(
    websocket: WebSocket,
    token: str | None = Query(None),
    api_key: str | None = Query(None),
) -> None:
    """WebSocket endpoint for real-time detection updates.

    Authenticate via query parameter ``token`` (JWT) or ``api_key``.
    Once connected, the server pushes new detections as JSON messages.
    """
    # Authenticate
    authenticated = await _authenticate_websocket(websocket, token, api_key)
    if not authenticated:
        await websocket.close(code=1008, reason="Authentication failed")
        return

    manager: ConnectionManager = websocket.app.state.ws_manager
    await manager.connect(websocket)
    try:
        # Keep the connection alive – wait for client messages (e.g. pings)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
