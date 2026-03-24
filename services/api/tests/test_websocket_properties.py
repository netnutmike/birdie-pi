"""Property-based tests for real-time detection broadcasting.

Feature: modular-birdnet, Property 16: Real-time detection broadcasting
Validates: Requirements 3.6

Uses Hypothesis to verify that the ConnectionManager correctly broadcasts
messages to all connected WebSocket clients:
1. For any number of connected clients, a broadcast reaches ALL of them
2. Disconnected clients are cleaned up and don't receive messages
3. Messages are delivered with correct content (no corruption)
"""

from __future__ import annotations

import asyncio
import string
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from api.websocket import ConnectionManager

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Strategy for generating detection-like JSON messages
species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=2,
    max_size=6,
)

common_name_st = st.text(
    alphabet=string.ascii_letters + " -",
    min_size=1,
    max_size=50,
).filter(lambda s: s.strip())

confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

detection_message_st = st.fixed_dictionaries(
    {
        "type": st.just("new_detection"),
        "species_code": species_code_st,
        "common_name": common_name_st,
        "confidence": confidence_st,
    }
)

# Number of connected clients
num_clients_st = st.integers(min_value=0, max_value=20)

# Number of stale (disconnected) clients
num_stale_st = st.integers(min_value=0, max_value=10)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_mock_ws() -> AsyncMock:
    """Create a mock WebSocket that records sent messages."""
    ws = AsyncMock()
    ws.sent_messages: List[Dict[str, Any]] = []

    async def _send_json(data: Dict[str, Any]) -> None:
        ws.sent_messages.append(data)

    ws.send_json = AsyncMock(side_effect=_send_json)
    ws.accept = AsyncMock()
    return ws


def _make_stale_ws() -> AsyncMock:
    """Create a mock WebSocket that raises on send (simulating disconnect)."""
    ws = AsyncMock()
    ws.send_json = AsyncMock(side_effect=Exception("Connection closed"))
    ws.accept = AsyncMock()
    return ws


# ---------------------------------------------------------------------------
# Property Tests
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    num_clients=num_clients_st,
    message=detection_message_st,
)
@pytest.mark.asyncio
async def test_broadcast_reaches_all_connected_clients(num_clients, message):
    """Property 16: Real-time detection broadcasting – all clients receive.

    For any number of connected clients, a broadcast message should reach
    ALL connected clients.

    **Validates: Requirements 3.6**
    """
    manager = ConnectionManager()
    clients = []

    for _ in range(num_clients):
        ws = _make_mock_ws()
        await manager.connect(ws)
        clients.append(ws)

    await manager.broadcast(message)

    # Every connected client should have received exactly one message
    for i, ws in enumerate(clients):
        assert ws.send_json.call_count == 1, (
            f"Client {i} received {ws.send_json.call_count} messages, expected 1"
        )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    num_clients=num_clients_st,
    message=detection_message_st,
)
@pytest.mark.asyncio
async def test_broadcast_content_not_corrupted(num_clients, message):
    """Property 16: Real-time detection broadcasting – content integrity.

    For any broadcast message, every connected client should receive the
    exact same content without corruption.

    **Validates: Requirements 3.6**
    """
    manager = ConnectionManager()
    clients = []

    for _ in range(num_clients):
        ws = _make_mock_ws()
        await manager.connect(ws)
        clients.append(ws)

    await manager.broadcast(message)

    for i, ws in enumerate(clients):
        received = ws.sent_messages
        assert len(received) == 1, (
            f"Client {i} received {len(received)} messages, expected 1"
        )
        assert received[0] == message, (
            f"Client {i} received corrupted message: {received[0]} != {message}"
        )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    num_healthy=st.integers(min_value=1, max_value=10),
    num_stale=st.integers(min_value=1, max_value=10),
    message=detection_message_st,
)
@pytest.mark.asyncio
async def test_stale_clients_cleaned_up_after_broadcast(num_healthy, num_stale, message):
    """Property 16: Real-time detection broadcasting – stale cleanup.

    Disconnected clients should be removed from the active connections
    list after a broadcast, and should not prevent healthy clients from
    receiving messages.

    **Validates: Requirements 3.6**
    """
    manager = ConnectionManager()
    healthy_clients = []
    stale_clients = []

    for _ in range(num_healthy):
        ws = _make_mock_ws()
        await manager.connect(ws)
        healthy_clients.append(ws)

    for _ in range(num_stale):
        ws = _make_stale_ws()
        await manager.connect(ws)
        stale_clients.append(ws)

    assert len(manager.active_connections) == num_healthy + num_stale

    await manager.broadcast(message)

    # Stale clients should have been removed
    assert len(manager.active_connections) == num_healthy, (
        f"Expected {num_healthy} active connections after cleanup, "
        f"got {len(manager.active_connections)}"
    )

    # Healthy clients should have received the message
    for i, ws in enumerate(healthy_clients):
        assert ws.send_json.call_count == 1, (
            f"Healthy client {i} did not receive the broadcast"
        )

    # Stale clients should not be in active connections
    for ws in stale_clients:
        assert ws not in manager.active_connections


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    num_clients=st.integers(min_value=1, max_value=10),
    num_disconnect=st.integers(min_value=0, max_value=10),
    message=detection_message_st,
)
@pytest.mark.asyncio
async def test_disconnected_clients_dont_receive_messages(
    num_clients, num_disconnect, message
):
    """Property 16: Real-time detection broadcasting – no ghost delivery.

    Clients that have been explicitly disconnected before a broadcast
    should not receive any messages.

    **Validates: Requirements 3.6**
    """
    # Ensure we don't try to disconnect more than we connect
    num_disconnect = min(num_disconnect, num_clients)

    manager = ConnectionManager()
    clients = []

    for _ in range(num_clients):
        ws = _make_mock_ws()
        await manager.connect(ws)
        clients.append(ws)

    # Disconnect some clients
    disconnected = clients[:num_disconnect]
    remaining = clients[num_disconnect:]

    for ws in disconnected:
        manager.disconnect(ws)

    assert len(manager.active_connections) == len(remaining)

    await manager.broadcast(message)

    # Disconnected clients should NOT have received the message
    for i, ws in enumerate(disconnected):
        assert ws.send_json.call_count == 0, (
            f"Disconnected client {i} received a message"
        )

    # Remaining clients should have received the message
    for i, ws in enumerate(remaining):
        assert ws.send_json.call_count == 1, (
            f"Remaining client {i} did not receive the broadcast"
        )
