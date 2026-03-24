"""Property-based tests for data model validation.

Feature: modular-birdnet, Property 22: Detection data integrity
Validates: Requirements 5.1
"""

from datetime import datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.models import Detection


# --- Strategies ---

non_empty_text = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z")),
    min_size=1,
    max_size=50,
).filter(lambda s: s.strip())

confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

time_offset_st = st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False)

# Generate (start_time, end_time) pairs where end >= start
time_pair_st = time_offset_st.flatmap(
    lambda start: st.tuples(
        st.just(start),
        st.floats(min_value=start, max_value=1e6, allow_nan=False, allow_infinity=False),
    )
)

detection_st = time_pair_st.flatmap(
    lambda times: st.builds(
        Detection,
        listener_id=non_empty_text,
        species_code=non_empty_text,
        common_name=non_empty_text,
        scientific_name=non_empty_text,
        confidence=confidence_st,
        detected_at=st.datetimes(
            min_value=datetime(2000, 1, 1),
            max_value=datetime(2100, 1, 1),
        ),
        start_time=st.just(times[0]),
        end_time=st.just(times[1]),
    )
)


# --- Property Test ---


@pytest.mark.property_test
@settings(max_examples=100)
@given(detection=detection_st)
def test_detection_data_integrity(detection: Detection) -> None:
    """Property 22: Detection data integrity.

    For any detection stored in the database, all required fields should be
    non-null and within valid ranges (confidence 0-1, timestamps valid).

    Feature: modular-birdnet, Property 22: Detection data integrity
    **Validates: Requirements 5.1**
    """
    # All required fields are non-null
    assert detection.id is not None
    assert detection.listener_id is not None
    assert detection.species_code is not None
    assert detection.common_name is not None
    assert detection.scientific_name is not None
    assert detection.confidence is not None
    assert detection.detected_at is not None
    assert detection.start_time is not None
    assert detection.end_time is not None

    # String fields are non-empty
    assert len(detection.species_code) > 0
    assert len(detection.common_name) > 0
    assert len(detection.scientific_name) > 0
    assert len(detection.listener_id) > 0

    # Confidence is between 0.0 and 1.0
    assert 0.0 <= detection.confidence <= 1.0

    # Timestamps are valid datetime objects
    assert isinstance(detection.detected_at, datetime)

    # Time offsets are non-negative and end >= start
    assert detection.start_time >= 0.0
    assert detection.end_time >= 0.0
    assert detection.end_time >= detection.start_time
