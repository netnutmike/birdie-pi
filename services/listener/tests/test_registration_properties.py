"""Property-based tests for ListenerRegistration.

Feature: modular-birdnet
Property 1: Listener registration on startup
Validates: Requirements 1.2
"""

from __future__ import annotations

from unittest.mock import MagicMock

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from listener.registration import ListenerRegistration


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Valid listener IDs – non-empty printable strings
listener_id_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "Pd")),
    min_size=1,
    max_size=50,
)

# Human-readable location names
location_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "Zs")),
    min_size=1,
    max_size=100,
)

# Latitude: -90 to 90
latitude_st = st.floats(min_value=-90.0, max_value=90.0, allow_nan=False, allow_infinity=False)

# Longitude: -180 to 180
longitude_st = st.floats(min_value=-180.0, max_value=180.0, allow_nan=False, allow_infinity=False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_response(status_code: int) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    return resp


# ---------------------------------------------------------------------------
# Property 1: Listener registration on startup – success path
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    listener_id=listener_id_st,
    location=location_st,
    latitude=latitude_st,
    longitude=longitude_st,
)
def test_successful_registration_sets_registered(
    listener_id: str,
    location: str,
    latitude: float,
    longitude: float,
) -> None:
    """Property 1: Listener registration on startup (success).

    For any Listener_Service instance, when it starts, it should successfully
    register with the API_Backend and receive a confirmation.

    Feature: modular-birdnet, Property 1: Listener registration on startup
    **Validates: Requirements 1.2**
    """
    client = MagicMock(spec=httpx.Client)
    client.post.return_value = _mock_response(201)

    reg = ListenerRegistration(
        backend_url="http://api.local:8000",
        listener_id=listener_id,
        location=location,
        latitude=latitude,
        longitude=longitude,
        max_retries=1,
        base_delay=0.0,
        http_client=client,
    )

    result = reg.register()

    # Registration must succeed and flag must be set
    assert result is True
    assert reg.is_registered is True

    # Verify the correct payload was sent
    _, kwargs = client.post.call_args
    payload = kwargs["json"]
    assert payload["id"] == listener_id
    assert payload["location"] == location
    assert payload["latitude"] == latitude
    assert payload["longitude"] == longitude


# ---------------------------------------------------------------------------
# Property 1: Listener registration on startup – failure path
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    listener_id=listener_id_st,
    location=location_st,
    latitude=latitude_st,
    longitude=longitude_st,
)
def test_failed_registration_keeps_unregistered(
    listener_id: str,
    location: str,
    latitude: float,
    longitude: float,
) -> None:
    """Property 1: Listener registration on startup (failure).

    For any listener that fails registration (server error), is_registered
    should remain False.

    Feature: modular-birdnet, Property 1: Listener registration on startup
    **Validates: Requirements 1.2**
    """
    client = MagicMock(spec=httpx.Client)
    client.post.return_value = _mock_response(500)

    reg = ListenerRegistration(
        backend_url="http://api.local:8000",
        listener_id=listener_id,
        location=location,
        latitude=latitude,
        longitude=longitude,
        max_retries=1,
        base_delay=0.0,
        http_client=client,
    )

    result = reg.register()

    # Registration must fail and flag must stay False
    assert result is False
    assert reg.is_registered is False
