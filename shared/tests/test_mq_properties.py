"""Property-based tests for message queue persistence.

Feature: modular-birdnet
Property 38: Message persistence during decoder unavailability
Validates: Requirements 18.4
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.mq.redis_adapter import RedisPublisher


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Strategy for listener identifiers
listener_id_st = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

# Strategy for valid sample rates
sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000])

# Strategy for audio segment message payloads
@st.composite
def audio_segment_payload_st(draw):
    """Generate a realistic audio segment message payload."""
    return {
        "listener_id": draw(listener_id_st),
        "timestamp": draw(
            st.datetimes().map(lambda dt: dt.isoformat())
        ),
        "audio_data": draw(
            st.binary(min_size=100, max_size=5000).map(
                lambda b: b.hex()
            )
        ),
        "sample_rate": draw(sample_rate_st),
        "channels": draw(st.sampled_from([1, 2])),
        "format": "int16",
        "duration_seconds": draw(
            st.floats(min_value=0.5, max_value=10.0, allow_nan=False, allow_infinity=False)
        ),
    }


# ---------------------------------------------------------------------------
# Property 38: Message persistence during decoder unavailability
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(payload=audio_segment_payload_st())
@patch("birdnet_shared.mq.redis_adapter.redis.Redis")
def test_message_persistence_xadd_called(mock_redis_cls, payload: dict) -> None:
    """Property 38: Published messages are stored via xadd.

    For any audio segment message published when no decoders are available,
    the message should be stored in the Redis Stream (xadd is called with
    the correct serialised payload).

    Feature: modular-birdnet, Property 38: Message persistence during decoder unavailability
    **Validates: Requirements 18.4**
    """
    mock_client = MagicMock()
    mock_client.xadd.return_value = b"1234567890-0"
    mock_redis_cls.return_value = mock_client

    pub = RedisPublisher(host="localhost", port=6379, db=0, max_retries=1, base_delay=0.0)
    pub.connect()

    stream_name = "audio_segments"
    pub.publish(stream_name, payload)

    # xadd must have been called exactly once
    mock_client.xadd.assert_called_once()
    call_args = mock_client.xadd.call_args[0]
    assert call_args[0] == stream_name

    # The stored payload must round-trip back to the original dict
    stored_payload = call_args[1]["payload"]
    assert json.loads(stored_payload) == payload


@pytest.mark.property_test
@settings(max_examples=100)
@given(payload=audio_segment_payload_st())
@patch("birdnet_shared.mq.redis_adapter.redis.Redis")
def test_message_persists_without_consumer(mock_redis_cls, payload: dict) -> None:
    """Property 38: Messages persist in the stream when no consumer is active.

    For any audio segment message published when no decoders are available,
    the message should remain in the queue. We verify this by confirming
    that publishing does NOT trigger any consumer-side operations (xreadgroup,
    xack) — the message simply sits in the stream.

    Feature: modular-birdnet, Property 38: Message persistence during decoder unavailability
    **Validates: Requirements 18.4**
    """
    mock_client = MagicMock()
    mock_client.xadd.return_value = b"9999-0"
    mock_redis_cls.return_value = mock_client

    pub = RedisPublisher(host="localhost", port=6379, db=0, max_retries=1, base_delay=0.0)
    pub.connect()
    pub.publish("audio_segments", payload)

    # No consumer-side operations should have been triggered
    mock_client.xreadgroup.assert_not_called()
    mock_client.xack.assert_not_called()
    mock_client.xdel.assert_not_called()

    # The message was added to the stream (persisted)
    mock_client.xadd.assert_called_once()


@pytest.mark.property_test
@settings(max_examples=100)
@given(payload=audio_segment_payload_st())
@patch("birdnet_shared.mq.redis_adapter.redis.Redis")
def test_message_payload_round_trip(mock_redis_cls, payload: dict) -> None:
    """Property 38: Message payload can be deserialized back to original data.

    For any audio segment message, the JSON-serialised payload stored in
    the Redis Stream must deserialize back to the exact original dictionary,
    ensuring no data loss during persistence.

    Feature: modular-birdnet, Property 38: Message persistence during decoder unavailability
    **Validates: Requirements 18.4**
    """
    captured_payloads: list[str] = []

    mock_client = MagicMock()

    def capture_xadd(stream, fields, **kwargs):
        captured_payloads.append(fields["payload"])
        return b"1-0"

    mock_client.xadd.side_effect = capture_xadd
    mock_redis_cls.return_value = mock_client

    pub = RedisPublisher(host="localhost", port=6379, db=0, max_retries=1, base_delay=0.0)
    pub.connect()
    pub.publish("audio_segments", payload)

    assert len(captured_payloads) == 1
    deserialized = json.loads(captured_payloads[0])
    assert deserialized == payload


# ---------------------------------------------------------------------------
# Strategies for retry / dead letter queue tests
# ---------------------------------------------------------------------------

message_id_st = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789-",
    min_size=1,
    max_size=40,
).filter(lambda s: s.strip())

max_retries_st = st.integers(min_value=1, max_value=10)


# ---------------------------------------------------------------------------
# Property 39: Failed message retry and dead letter queue
# ---------------------------------------------------------------------------

from birdnet_shared.mq.retry import RetryHandler


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    message_id=message_id_st,
    max_retries=max_retries_st,
    failure_count=st.integers(min_value=0, max_value=20),
)
def test_should_retry_when_below_max(
    message_id: str, max_retries: int, failure_count: int
) -> None:
    """Property 39: Messages with fewer failures than max_retries can be retried.

    For any message that has failed fewer than max_retries times,
    should_retry returns True; once it reaches max_retries it returns False.

    Feature: modular-birdnet, Property 39: Failed message retry and dead letter queue
    **Validates: Requirements 18.7**
    """
    handler = RetryHandler(max_retries=max_retries)
    for _ in range(failure_count):
        handler.record_failure(message_id)

    if failure_count < max_retries:
        assert handler.should_retry(message_id) is True
    else:
        assert handler.should_retry(message_id) is False


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    message_id=message_id_st,
    max_retries=max_retries_st,
)
def test_dead_letter_after_max_retries(
    message_id: str, max_retries: int
) -> None:
    """Property 39: Messages become dead-lettered after exactly max_retries failures.

    For any message that fails exactly max_retries times,
    is_dead_letter returns True.

    Feature: modular-birdnet, Property 39: Failed message retry and dead letter queue
    **Validates: Requirements 18.7**
    """
    handler = RetryHandler(max_retries=max_retries)
    for _ in range(max_retries):
        handler.record_failure(message_id)

    assert handler.is_dead_letter(message_id) is True


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    data=st.data(),
    max_retries=max_retries_st,
)
def test_dead_letters_are_exactly_those_exceeding_max(
    data: st.DataObject, max_retries: int
) -> None:
    """Property 39: Dead letters are exactly the messages that exceeded max_retries.

    For any set of messages with varying failure counts, get_dead_letters()
    returns exactly those whose failure count >= max_retries.

    Feature: modular-birdnet, Property 39: Failed message retry and dead letter queue
    **Validates: Requirements 18.7**
    """
    # Draw a list of (message_id, failure_count) pairs with unique IDs
    entries = data.draw(
        st.lists(
            st.tuples(message_id_st, st.integers(min_value=0, max_value=20)),
            min_size=1,
            max_size=20,
            unique_by=lambda t: t[0],
        )
    )

    handler = RetryHandler(max_retries=max_retries)
    expected_dead: set[str] = set()

    for mid, failures in entries:
        for _ in range(failures):
            handler.record_failure(mid)
        if failures >= max_retries:
            expected_dead.add(mid)

    assert set(handler.get_dead_letters()) == expected_dead
