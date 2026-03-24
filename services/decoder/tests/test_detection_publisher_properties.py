"""Property-based tests for DetectionPublisher.

Feature: modular-birdnet
Property 8: Detection data completeness
Validates: Requirements 2.4
"""

from __future__ import annotations

import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.models import Detection
from decoder.detection_publisher import DetectionPublisher


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

listener_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=1,
    max_size=6,
)

name_st = st.text(
    alphabet=string.ascii_letters + " ",
    min_size=1,
    max_size=40,
).filter(lambda s: s.strip())

confidence_st = st.floats(
    min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False
)

time_st = st.floats(
    min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False
)


@st.composite
def detection_st(draw):
    """Generate a random Detection object."""
    start = draw(time_st)
    end = start + draw(
        st.floats(min_value=0.0, max_value=30.0, allow_nan=False, allow_infinity=False)
    )
    return Detection(
        listener_id=draw(listener_id_st),
        species_code=draw(species_code_st),
        common_name=draw(name_st),
        scientific_name=draw(name_st),
        confidence=draw(confidence_st),
        start_time=start,
        end_time=end,
    )


# ---------------------------------------------------------------------------
# Required metadata fields
# ---------------------------------------------------------------------------

REQUIRED_FIELDS = {
    "species_code",
    "common_name",
    "scientific_name",
    "confidence",
    "detected_at",
    "listener_id",
    "start_time",
    "end_time",
}


# ---------------------------------------------------------------------------
# Property 8: Detection data completeness
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(detection=detection_st(), listener_id=listener_id_st)
def test_metadata_contains_all_required_fields(
    detection: Detection, listener_id: str
) -> None:
    """Property 8: _build_metadata returns all required fields.

    For any stored detection, the metadata dict should include all
    required fields: species_code, common_name, scientific_name,
    confidence, timestamp (detected_at), listener_id, start_time, end_time.

    Feature: modular-birdnet, Property 8: Detection data completeness
    **Validates: Requirements 2.4**
    """
    metadata = DetectionPublisher._build_metadata(detection, listener_id)

    for field in REQUIRED_FIELDS:
        assert field in metadata, f"Required field '{field}' missing from metadata"


@pytest.mark.property_test
@settings(max_examples=100)
@given(detection=detection_st(), listener_id=listener_id_st)
def test_metadata_values_are_non_null(
    detection: Detection, listener_id: str
) -> None:
    """Property 8: All required metadata values are non-null.

    For any detection, every required field in the metadata dict
    should have a non-null value.

    Feature: modular-birdnet, Property 8: Detection data completeness
    **Validates: Requirements 2.4**
    """
    metadata = DetectionPublisher._build_metadata(detection, listener_id)

    for field in REQUIRED_FIELDS:
        assert metadata[field] is not None, (
            f"Required field '{field}' is None in metadata"
        )


@pytest.mark.property_test
@settings(max_examples=100)
@given(detection=detection_st(), listener_id=listener_id_st)
def test_metadata_values_match_detection(
    detection: Detection, listener_id: str
) -> None:
    """Property 8: Metadata values match the source detection's values.

    For any detection, the metadata dict values should correspond
    to the detection object's attributes.

    Feature: modular-birdnet, Property 8: Detection data completeness
    **Validates: Requirements 2.4**
    """
    metadata = DetectionPublisher._build_metadata(detection, listener_id)

    assert metadata["species_code"] == detection.species_code
    assert metadata["common_name"] == detection.common_name
    assert metadata["scientific_name"] == detection.scientific_name
    assert metadata["confidence"] == detection.confidence
    assert metadata["detected_at"] == detection.detected_at.isoformat()
    assert metadata["start_time"] == detection.start_time
    assert metadata["end_time"] == detection.end_time
    assert metadata["listener_id"] == listener_id


@pytest.mark.property_test
@settings(max_examples=100)
@given(detection=detection_st(), listener_id=listener_id_st)
def test_metadata_confidence_in_valid_range(
    detection: Detection, listener_id: str
) -> None:
    """Property 8: Confidence in metadata is within valid range (0-1).

    For any detection, the confidence value in the metadata dict
    should be between 0.0 and 1.0 inclusive.

    Feature: modular-birdnet, Property 8: Detection data completeness
    **Validates: Requirements 2.4**
    """
    metadata = DetectionPublisher._build_metadata(detection, listener_id)

    assert 0.0 <= metadata["confidence"] <= 1.0, (
        f"Confidence {metadata['confidence']} is outside valid range [0, 1]"
    )
