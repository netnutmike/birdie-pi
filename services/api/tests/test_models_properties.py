"""Property-based tests for ORM model referential integrity.

Feature: modular-birdnet, Property 23: Referential integrity
Validates: Requirements 5.6

Uses Hypothesis to generate random listener IDs and detection data, then verifies:
1. Inserting a detection with a valid listener_id succeeds
2. Inserting a detection with a non-existent listener_id fails (FK violation)
3. When audio_clip_path is set, the model stores it correctly
"""

import string
from datetime import datetime, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.database import Base, create_engine, create_session_factory
from api.models import DetectionModel, ListenerModel


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

listener_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

location_st = st.text(
    alphabet=string.ascii_letters + string.digits + " -",
    min_size=1,
    max_size=50,
).filter(lambda s: s.strip())

species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=2,
    max_size=6,
)

common_name_st = st.text(
    alphabet=string.ascii_letters + " ",
    min_size=2,
    max_size=50,
).filter(lambda s: s.strip())

confidence_st = st.floats(
    min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False,
)

time_offset_st = st.floats(
    min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False,
)

audio_clip_path_st = st.one_of(
    st.none(),
    st.text(
        alphabet=string.ascii_letters + string.digits + "/-_.",
        min_size=5,
        max_size=100,
    ).map(lambda s: f"/data/clips/{s}.wav"),
)

detection_datetime_st = st.datetimes(
    min_value=datetime(2020, 1, 1),
    max_value=datetime(2030, 1, 1),
    timezones=st.just(timezone.utc),
)


# ---------------------------------------------------------------------------
# Helper: create a fresh in-memory engine + session per test invocation
# ---------------------------------------------------------------------------

async def _make_session():
    """Create a fresh in-memory SQLite engine and return (engine, session)."""
    eng = create_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(eng)
    session = factory()
    return eng, session


# ---------------------------------------------------------------------------
# Property Tests
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    listener_id=listener_id_st,
    location=location_st,
    species_code=species_code_st,
    common_name=common_name_st,
    scientific_name=common_name_st,
    confidence=confidence_st,
    detected_at=detection_datetime_st,
    start_time=time_offset_st,
    end_time=time_offset_st,
    audio_clip_path=audio_clip_path_st,
)
@pytest.mark.asyncio
async def test_detection_with_valid_listener_succeeds(
    listener_id,
    location,
    species_code,
    common_name,
    scientific_name,
    confidence,
    detected_at,
    start_time,
    end_time,
    audio_clip_path,
):
    """Property 23: Referential integrity – valid listener_id.

    For any detection record with a listener_id that exists in the listeners
    table, the insert should succeed and the referenced listener should be
    retrievable via the relationship.

    Feature: modular-birdnet, Property 23: Referential integrity
    **Validates: Requirements 5.6**
    """
    s_time = min(start_time, end_time)
    e_time = max(start_time, end_time)

    eng, session = await _make_session()
    try:
        async with session:
            # Create the listener first
            listener = ListenerModel(
                id=listener_id,
                location=location,
                status="active",
                registered_at=detected_at,
                last_seen=detected_at,
            )
            session.add(listener)
            await session.flush()

            # Create a detection referencing the valid listener
            detection = DetectionModel(
                listener_id=listener_id,
                species_code=species_code,
                common_name=common_name,
                scientific_name=scientific_name,
                confidence=confidence,
                detected_at=detected_at,
                start_time=s_time,
                end_time=e_time,
                audio_clip_path=audio_clip_path,
                created_at=detected_at,
            )
            session.add(detection)
            await session.commit()

            # Verify the detection was stored and FK relationship holds
            result = await session.execute(
                select(DetectionModel).where(DetectionModel.id == detection.id)
            )
            stored = result.scalar_one()
            assert stored.listener_id == listener_id
            assert stored.listener.id == listener_id

            # Verify audio_clip_path is stored correctly
            assert stored.audio_clip_path == audio_clip_path
    finally:
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    valid_listener_id=listener_id_st,
    bogus_listener_id=listener_id_st,
    location=location_st,
    species_code=species_code_st,
    common_name=common_name_st,
    scientific_name=common_name_st,
    confidence=confidence_st,
    detected_at=detection_datetime_st,
    start_time=time_offset_st,
    end_time=time_offset_st,
)
@pytest.mark.asyncio
async def test_detection_with_invalid_listener_fails(
    valid_listener_id,
    bogus_listener_id,
    location,
    species_code,
    common_name,
    scientific_name,
    confidence,
    detected_at,
    start_time,
    end_time,
):
    """Property 23: Referential integrity – invalid listener_id.

    For any detection record whose listener_id does NOT exist in the listeners
    table, the insert should fail with an IntegrityError (FK violation).

    Feature: modular-birdnet, Property 23: Referential integrity
    **Validates: Requirements 5.6**
    """
    s_time = min(start_time, end_time)
    e_time = max(start_time, end_time)

    # Ensure the bogus id differs from the valid one
    if bogus_listener_id == valid_listener_id:
        bogus_listener_id = bogus_listener_id + "-x"

    eng, session = await _make_session()
    try:
        async with session:
            # Insert a listener so the table isn't empty, but use a different id
            listener = ListenerModel(
                id=valid_listener_id,
                location=location,
                status="active",
                registered_at=detected_at,
                last_seen=detected_at,
            )
            session.add(listener)
            await session.flush()

            # Attempt to insert a detection with a non-existent listener_id
            detection = DetectionModel(
                listener_id=bogus_listener_id,
                species_code=species_code,
                common_name=common_name,
                scientific_name=scientific_name,
                confidence=confidence,
                detected_at=detected_at,
                start_time=s_time,
                end_time=e_time,
                created_at=detected_at,
            )
            session.add(detection)

            with pytest.raises(IntegrityError):
                await session.flush()

            await session.rollback()
    finally:
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    listener_id=listener_id_st,
    location=location_st,
    species_code=species_code_st,
    common_name=common_name_st,
    scientific_name=common_name_st,
    confidence=confidence_st,
    detected_at=detection_datetime_st,
    start_time=time_offset_st,
    end_time=time_offset_st,
    audio_clip_path=st.text(
        alphabet=string.ascii_letters + string.digits + "/-_.",
        min_size=5,
        max_size=100,
    ).map(lambda s: f"/data/clips/{s}.wav"),
)
@pytest.mark.asyncio
async def test_audio_clip_path_stored_correctly(
    listener_id,
    location,
    species_code,
    common_name,
    scientific_name,
    confidence,
    detected_at,
    start_time,
    end_time,
    audio_clip_path,
):
    """Property 23: Referential integrity – audio_clip_path storage.

    When audio_clip_path is set on a detection, the model should store the
    exact path value and it should be retrievable after commit.

    Feature: modular-birdnet, Property 23: Referential integrity
    **Validates: Requirements 5.6**
    """
    s_time = min(start_time, end_time)
    e_time = max(start_time, end_time)

    eng, session = await _make_session()
    try:
        async with session:
            listener = ListenerModel(
                id=listener_id,
                location=location,
                status="active",
                registered_at=detected_at,
                last_seen=detected_at,
            )
            session.add(listener)
            await session.flush()

            detection = DetectionModel(
                listener_id=listener_id,
                species_code=species_code,
                common_name=common_name,
                scientific_name=scientific_name,
                confidence=confidence,
                detected_at=detected_at,
                start_time=s_time,
                end_time=e_time,
                audio_clip_path=audio_clip_path,
                created_at=detected_at,
            )
            session.add(detection)
            await session.commit()

            result = await session.execute(
                select(DetectionModel).where(DetectionModel.id == detection.id)
            )
            stored = result.scalar_one()

            # The stored path must match exactly what was provided
            assert stored.audio_clip_path == audio_clip_path
            assert stored.audio_clip_path is not None
            assert len(stored.audio_clip_path) > 0
    finally:
        await eng.dispose()
