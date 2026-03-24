"""Unit tests for ListenerRegistration.

Uses unittest.mock to mock httpx responses so no real HTTP calls are made.
"""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock, patch

import httpx
import pytest

from listener.registration import ListenerRegistration


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_registration(
    backend_url: str = "http://api.local:8000",
    listener_id: str = "listener-01",
    location: str = "backyard",
    latitude: float = 40.7,
    longitude: float = -74.0,
    interval: int = 60,
    max_retries: int = 3,
    base_delay: float = 0.0,  # zero delay for fast tests
    http_client: httpx.Client | None = None,
) -> ListenerRegistration:
    return ListenerRegistration(
        backend_url=backend_url,
        listener_id=listener_id,
        location=location,
        latitude=latitude,
        longitude=longitude,
        registration_interval_seconds=interval,
        max_retries=max_retries,
        base_delay=base_delay,
        http_client=http_client or MagicMock(spec=httpx.Client),
    )


def _mock_response(status_code: int = 200) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    return resp


# ---------------------------------------------------------------------------
# Registration tests
# ---------------------------------------------------------------------------


class TestRegister:
    def test_register_success_200(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(200)
        reg = _make_registration(http_client=client)

        assert reg.register() is True
        assert reg.is_registered is True
        client.post.assert_called_once()
        call_kwargs = client.post.call_args
        assert "/api/v1/listeners" in call_kwargs.args[0]

    def test_register_success_201(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        reg = _make_registration(http_client=client)

        assert reg.register() is True
        assert reg.is_registered is True

    def test_register_sends_correct_payload(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        reg = _make_registration(
            http_client=client,
            listener_id="test-01",
            location="garden",
            latitude=51.5,
            longitude=-0.1,
        )
        reg.register()

        _, kwargs = client.post.call_args
        payload = kwargs["json"]
        assert payload["id"] == "test-01"
        assert payload["location"] == "garden"
        assert payload["latitude"] == 51.5
        assert payload["longitude"] == -0.1

    def test_register_failure_retries(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(500)
        reg = _make_registration(http_client=client, max_retries=3)

        assert reg.register() is False
        assert reg.is_registered is False
        assert client.post.call_count == 3

    def test_register_network_error_retries(self):
        client = MagicMock(spec=httpx.Client)
        client.post.side_effect = httpx.ConnectError("connection refused")
        reg = _make_registration(http_client=client, max_retries=2)

        assert reg.register() is False
        assert client.post.call_count == 2

    def test_register_succeeds_after_retry(self):
        client = MagicMock(spec=httpx.Client)
        client.post.side_effect = [
            httpx.ConnectError("connection refused"),
            _mock_response(201),
        ]
        reg = _make_registration(http_client=client, max_retries=3)

        assert reg.register() is True
        assert reg.is_registered is True
        assert client.post.call_count == 2

    def test_register_trailing_slash_stripped(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(200)
        reg = _make_registration(backend_url="http://api.local:8000/", http_client=client)
        reg.register()

        url = client.post.call_args.args[0]
        assert url == "http://api.local:8000/api/v1/listeners"


# ---------------------------------------------------------------------------
# Heartbeat tests
# ---------------------------------------------------------------------------


class TestHeartbeat:
    def test_heartbeat_success_200(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(200)
        reg = _make_registration(http_client=client, listener_id="l-01")

        assert reg.heartbeat() is True
        client.put.assert_called_once()
        assert "/api/v1/listeners/l-01/heartbeat" in client.put.call_args.args[0]

    def test_heartbeat_success_204(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(204)
        reg = _make_registration(http_client=client)

        assert reg.heartbeat() is True

    def test_heartbeat_failure(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(500)
        reg = _make_registration(http_client=client)

        assert reg.heartbeat() is False

    def test_heartbeat_network_error(self):
        client = MagicMock(spec=httpx.Client)
        client.put.side_effect = httpx.ConnectError("timeout")
        reg = _make_registration(http_client=client)

        assert reg.heartbeat() is False


# ---------------------------------------------------------------------------
# Unregister tests
# ---------------------------------------------------------------------------


class TestUnregister:
    def test_unregister_success(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        client.delete.return_value = _mock_response(200)
        reg = _make_registration(http_client=client, listener_id="l-01")
        reg.register()
        assert reg.is_registered is True

        reg.unregister()
        assert reg.is_registered is False
        assert "/api/v1/listeners/l-01" in client.delete.call_args.args[0]

    def test_unregister_204(self):
        client = MagicMock(spec=httpx.Client)
        client.delete.return_value = _mock_response(204)
        reg = _make_registration(http_client=client)
        reg._registered = True

        reg.unregister()
        assert reg.is_registered is False

    def test_unregister_failure_still_clears_flag(self):
        client = MagicMock(spec=httpx.Client)
        client.delete.return_value = _mock_response(500)
        reg = _make_registration(http_client=client)
        reg._registered = True

        reg.unregister()
        assert reg.is_registered is False

    def test_unregister_network_error_still_clears_flag(self):
        client = MagicMock(spec=httpx.Client)
        client.delete.side_effect = httpx.ConnectError("gone")
        reg = _make_registration(http_client=client)
        reg._registered = True

        reg.unregister()
        assert reg.is_registered is False


# ---------------------------------------------------------------------------
# Heartbeat thread tests
# ---------------------------------------------------------------------------


class TestHeartbeatThread:
    def test_start_and_stop_heartbeat(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(200)
        reg = _make_registration(http_client=client, interval=1)

        reg.start_heartbeat()
        assert reg._heartbeat_thread is not None
        assert reg._heartbeat_thread.is_alive()

        reg.stop_heartbeat()
        assert reg._heartbeat_thread is None

    def test_heartbeat_thread_sends_heartbeats(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(200)
        # Use a very short interval so the test completes quickly
        reg = _make_registration(http_client=client, interval=0)

        reg.start_heartbeat()
        # Give the thread time to fire at least one heartbeat
        time.sleep(0.3)
        reg.stop_heartbeat()

        assert client.put.call_count >= 1

    def test_double_start_is_safe(self):
        client = MagicMock(spec=httpx.Client)
        client.put.return_value = _mock_response(200)
        reg = _make_registration(http_client=client, interval=60)

        reg.start_heartbeat()
        thread1 = reg._heartbeat_thread
        reg.start_heartbeat()  # should not create a second thread
        thread2 = reg._heartbeat_thread
        reg.stop_heartbeat()

        assert thread1 is thread2

    def test_stop_without_start_is_safe(self):
        reg = _make_registration()
        reg.stop_heartbeat()  # should not raise


# ---------------------------------------------------------------------------
# Close / cleanup tests
# ---------------------------------------------------------------------------


class TestClose:
    def test_close_stops_heartbeat_and_closes_owned_client(self):
        reg = ListenerRegistration(
            backend_url="http://localhost:8000",
            listener_id="l-01",
            location="test",
        )
        # Replace the real client with a mock after construction
        mock_client = MagicMock(spec=httpx.Client)
        mock_client.put.return_value = _mock_response(200)
        reg._client = mock_client
        reg._owns_client = True

        reg.start_heartbeat()
        reg.close()

        assert reg._heartbeat_thread is None
        mock_client.close.assert_called_once()

    def test_close_does_not_close_injected_client(self):
        client = MagicMock(spec=httpx.Client)
        reg = _make_registration(http_client=client)

        reg.close()
        client.close.assert_not_called()
