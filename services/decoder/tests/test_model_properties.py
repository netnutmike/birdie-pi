"""Property-based tests for BirdNET model species filtering.

Feature: modular-birdnet
Property 11: Species list filtering
Validates: Requirements 20.1
"""

from __future__ import annotations

import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.models import Detection
from decoder.model import BirdNETModel


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Strategy for species codes: 1-6 uppercase letters
species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=1,
    max_size=6,
)

# Strategy for non-empty human-readable names
name_st = st.text(
    alphabet=string.ascii_letters + " ",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

# Strategy for confidence values
confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

# Strategy for time offsets
time_st = st.floats(min_value=0.0, max_value=10000.0, allow_nan=False, allow_infinity=False)


@st.composite
def detection_st(draw, species_code=None):
    """Generate a random Detection with an optional fixed species_code."""
    code = species_code if species_code is not None else draw(species_code_st)
    start = draw(time_st)
    end = start + draw(st.floats(min_value=0.0, max_value=30.0, allow_nan=False, allow_infinity=False))
    return Detection(
        listener_id=draw(st.text(alphabet=string.ascii_lowercase + string.digits, min_size=1, max_size=10)),
        species_code=code,
        common_name=draw(name_st),
        scientific_name=draw(name_st),
        confidence=draw(confidence_st),
        start_time=start,
        end_time=end,
    )


detection_list_st = st.lists(detection_st(), min_size=0, max_size=20)

species_set_st = st.frozensets(species_code_st, min_size=1, max_size=10)


# ---------------------------------------------------------------------------
# Property 11: Species list filtering
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(detections=detection_list_st, species_set=species_set_st)
def test_filtered_detections_only_contain_allowed_species(
    detections: list[Detection], species_set: frozenset[str]
) -> None:
    """Property 11: All returned detections have species_code in the species set.

    For any configured species list, every detection returned by
    filter_by_species_list must have its species_code in the allowed set.

    Feature: modular-birdnet, Property 11: Species list filtering
    **Validates: Requirements 20.1**
    """
    model = BirdNETModel()
    model._species_set = set(species_set)

    result = model.filter_by_species_list(detections)

    for d in result:
        assert d.species_code in species_set, (
            f"Detection with species_code={d.species_code!r} not in allowed set {species_set}"
        )


@pytest.mark.property_test
@settings(max_examples=100)
@given(detections=detection_list_st, species_set=species_set_st)
def test_no_matching_detection_is_excluded(
    detections: list[Detection], species_set: frozenset[str]
) -> None:
    """Property 11: No detection with species_code in the set is excluded.

    For any configured species list, every input detection whose species_code
    is in the allowed set must appear in the output.

    Feature: modular-birdnet, Property 11: Species list filtering
    **Validates: Requirements 20.1**
    """
    model = BirdNETModel()
    model._species_set = set(species_set)

    result = model.filter_by_species_list(detections)
    result_ids = {d.id for d in result}

    for d in detections:
        if d.species_code in species_set:
            assert d.id in result_ids, (
                f"Detection id={d.id} with species_code={d.species_code!r} "
                f"should be in result but was excluded"
            )


@pytest.mark.property_test
@settings(max_examples=100)
@given(detections=detection_list_st)
def test_none_species_set_returns_all(detections: list[Detection]) -> None:
    """Property 11: When species_set is None, all detections are returned.

    When no species list is configured (_species_set is None), the filter
    should return all detections unchanged.

    Feature: modular-birdnet, Property 11: Species list filtering
    **Validates: Requirements 20.1**
    """
    model = BirdNETModel()
    assert model._species_set is None  # default

    result = model.filter_by_species_list(detections)

    assert len(result) == len(detections)
    for original, returned in zip(detections, result):
        assert original.id == returned.id
