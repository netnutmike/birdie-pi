"""Property-based tests for DetectionService query filtering.

Feature: modular-birdnet, Property 14: Detection query filtering
Validates: Requirements 3.1

Uses Hypothesis to generate random sets of detections with varying species,
listeners, confidence, and timestamps, then verifies:
1. ALL returned results match the applied filter criteria
2. NO results that should match are excluded
3. Combinations of filters work correctly together
"""

import string
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from api.database import Base, create_engine, create_session_factory
from api.detection_service import DetectionService
from api.models import DetectionModel, ListenerModel


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

listener_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits,
    min_size=2,
    max_size=15,
).filter(lambda s: s.strip())

species_code_st = st.sampled_from(["AMRO", "NOCA", "BLJA", "EABL", "HOSP", "RWBL"])

common_names = {
    "AMRO": "American Robin",
    "NOCA": "Northern Cardinal",
    "BLJA": "Blue Jay",
    "EABL": "Eastern Bluebird",
    "HOSP": "House Sparrow",
    "RWBL": "Red-winged Blackbird",
}

scientific_names = {
    "AMRO": "Turdus migratorius",
    "NOCA": "Cardinalis cardinalis",
    "BLJA": "Cyanocitta cristata",
    "EABL": "Sialia sialis",
    "HOSP": "Passer domesticus",
    "RWBL": "Agelaius phoeniceus",
}

confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False).map(
    lambda x: round(x, 3)
)

# Generate datetimes within a 30-day window for realistic filtering
base_dt = datetime(2024, 6, 1, 0, 0, 0, tzinfo=timezone.utc)
detection_datetime_st = st.integers(min_value=0, max_value=30 * 24 * 60).map(
    lambda mins: base_dt + timedelta(minutes=mins)
)


@st.composite
def detection_data_st(draw):
    """Generate a single detection data dict."""
    species = draw(species_code_st)
    return {
        "species_code": species,
        "common_name": common_names[species],
        "scientific_name": scientific_names[species],
        "confidence": draw(confidence_st),
        "detected_at": draw(detection_datetime_st),
        "start_time": 1.0,
        "end_time": 4.0,
    }


# ---------------------------------------------------------------------------
# Helper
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
@settings(max_examples=50, deadline=None)
@given(
    listener_ids=st.lists(listener_id_st, min_size=1, max_size=3, unique=True),
    detections_per_listener=st.lists(
        st.lists(detection_data_st(), min_size=1, max_size=5),
        min_size=1,
        max_size=3,
    ),
    filter_species=st.one_of(st.none(), species_code_st),
    filter_min_confidence=st.one_of(
        st.none(),
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False).map(
            lambda x: round(x, 3)
        ),
    ),
)
@pytest.mark.asyncio
async def test_all_returned_results_match_filter_criteria(
    listener_ids,
    detections_per_listener,
    filter_species,
    filter_min_confidence,
):
    """Property 14: Detection query filtering – returned results match filters.

    For any combination of filters (species, min_confidence), ALL returned
    detections must satisfy every active filter criterion.

    **Validates: Requirements 3.1**
    """
    # Align list lengths
    det_lists = detections_per_listener[: len(listener_ids)]
    while len(det_lists) < len(listener_ids):
        det_lists.append(detections_per_listener[0])

    eng, session = await _make_session()
    try:
        async with session:
            # Seed listeners
            for lid in listener_ids:
                session.add(
                    ListenerModel(
                        id=lid,
                        location="Test",
                        status="active",
                        registered_at=base_dt,
                        last_seen=base_dt,
                    )
                )
            await session.flush()

            # Seed detections
            service = DetectionService(session)
            for lid, dets in zip(listener_ids, det_lists):
                for d in dets:
                    await service.create_detection({**d, "listener_id": lid})
            await session.flush()

            # Apply filters
            items, total = await service.list_detections(
                species_code=filter_species,
                min_confidence=filter_min_confidence,
                limit=200,
            )

            # Verify ALL returned items match the filter criteria
            for item in items:
                if filter_species is not None:
                    assert item.species_code == filter_species, (
                        f"Expected species {filter_species}, got {item.species_code}"
                    )
                if filter_min_confidence is not None:
                    assert float(item.confidence) >= filter_min_confidence - 1e-6, (
                        f"Expected confidence >= {filter_min_confidence}, "
                        f"got {float(item.confidence)}"
                    )

            assert len(items) == total
    finally:
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=50, deadline=None)
@given(
    listener_ids=st.lists(listener_id_st, min_size=2, max_size=3, unique=True),
    detections_per_listener=st.lists(
        st.lists(detection_data_st(), min_size=1, max_size=4),
        min_size=2,
        max_size=3,
    ),
)
@pytest.mark.asyncio
async def test_no_matching_results_excluded_by_listener_filter(
    listener_ids,
    detections_per_listener,
):
    """Property 14: Detection query filtering – no matching results excluded.

    For any listener_id filter, the result set must contain ALL detections
    belonging to that listener and NONE from other listeners.

    **Validates: Requirements 3.1**
    """
    det_lists = detections_per_listener[: len(listener_ids)]
    while len(det_lists) < len(listener_ids):
        det_lists.append(detections_per_listener[0])

    eng, session = await _make_session()
    try:
        async with session:
            for lid in listener_ids:
                session.add(
                    ListenerModel(
                        id=lid,
                        location="Test",
                        status="active",
                        registered_at=base_dt,
                        last_seen=base_dt,
                    )
                )
            await session.flush()

            service = DetectionService(session)
            all_created = {}  # listener_id -> list of detection ids
            for lid, dets in zip(listener_ids, det_lists):
                all_created[lid] = []
                for d in dets:
                    det = await service.create_detection({**d, "listener_id": lid})
                    all_created[lid].append(det.id)
            await session.flush()

            # Filter by the first listener
            target_lid = listener_ids[0]
            items, total = await service.list_detections(
                listener_id=target_lid, limit=200,
            )

            returned_ids = {item.id for item in items}
            expected_ids = set(all_created[target_lid])

            # All expected detections are returned
            assert expected_ids == returned_ids, (
                f"Expected {expected_ids}, got {returned_ids}"
            )
            # No detections from other listeners
            for item in items:
                assert item.listener_id == target_lid
    finally:
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=50, deadline=None)
@given(
    listener_ids=st.lists(listener_id_st, min_size=1, max_size=2, unique=True),
    detections=st.lists(detection_data_st(), min_size=2, max_size=8),
)
@pytest.mark.asyncio
async def test_time_range_filter_completeness(
    listener_ids,
    detections,
):
    """Property 14: Detection query filtering – time range completeness.

    For any time range filter, the result set must contain exactly the
    detections whose detected_at falls within [start_time, end_time).

    **Validates: Requirements 3.1**
    """
    eng, session = await _make_session()
    try:
        async with session:
            lid = listener_ids[0]
            session.add(
                ListenerModel(
                    id=lid,
                    location="Test",
                    status="active",
                    registered_at=base_dt,
                    last_seen=base_dt,
                )
            )
            await session.flush()

            service = DetectionService(session)
            created = []
            for d in detections:
                det = await service.create_detection({**d, "listener_id": lid})
                created.append((det.id, d["detected_at"]))
            await session.flush()

            # Pick a time range from the middle of the data
            all_times = sorted(t for _, t in created)
            if len(all_times) < 2:
                return

            # Use the 2nd earliest as start and 2nd latest as end
            start_time = all_times[len(all_times) // 3]
            end_time = all_times[2 * len(all_times) // 3] + timedelta(minutes=1)

            items, total = await service.list_detections(
                start_time=start_time,
                end_time=end_time,
                limit=200,
            )

            returned_ids = {item.id for item in items}

            # Compute expected: detected_at >= start_time AND detected_at < end_time
            expected_ids = set()
            for det_id, det_time in created:
                # Strip tzinfo for comparison since SQLite returns naive datetimes
                dt_naive = det_time.replace(tzinfo=None)
                st_naive = start_time.replace(tzinfo=None)
                et_naive = end_time.replace(tzinfo=None)
                if st_naive <= dt_naive < et_naive:
                    expected_ids.add(det_id)

            assert returned_ids == expected_ids, (
                f"Time range [{start_time}, {end_time}): "
                f"expected {expected_ids}, got {returned_ids}"
            )
    finally:
        await eng.dispose()


@pytest.mark.property_test
@settings(max_examples=50, deadline=None)
@given(
    listener_ids=st.lists(listener_id_st, min_size=2, max_size=3, unique=True),
    detections_per_listener=st.lists(
        st.lists(detection_data_st(), min_size=1, max_size=4),
        min_size=2,
        max_size=3,
    ),
    filter_min_confidence=st.floats(
        min_value=0.1, max_value=0.9, allow_nan=False, allow_infinity=False,
    ).map(lambda x: round(x, 3)),
    filter_species=species_code_st,
)
@pytest.mark.asyncio
async def test_combined_filters_correctness(
    listener_ids,
    detections_per_listener,
    filter_min_confidence,
    filter_species,
):
    """Property 14: Detection query filtering – combined filters.

    For any combination of listener_id, species_code, and min_confidence
    filters, the result set must contain exactly the detections matching
    ALL criteria simultaneously.

    **Validates: Requirements 3.1**
    """
    det_lists = detections_per_listener[: len(listener_ids)]
    while len(det_lists) < len(listener_ids):
        det_lists.append(detections_per_listener[0])

    eng, session = await _make_session()
    try:
        async with session:
            for lid in listener_ids:
                session.add(
                    ListenerModel(
                        id=lid,
                        location="Test",
                        status="active",
                        registered_at=base_dt,
                        last_seen=base_dt,
                    )
                )
            await session.flush()

            service = DetectionService(session)
            all_detections = []  # (id, listener_id, species_code, confidence)
            for lid, dets in zip(listener_ids, det_lists):
                for d in dets:
                    det = await service.create_detection({**d, "listener_id": lid})
                    all_detections.append(
                        (det.id, lid, d["species_code"], d["confidence"])
                    )
            await session.flush()

            target_lid = listener_ids[0]
            items, total = await service.list_detections(
                listener_id=target_lid,
                species_code=filter_species,
                min_confidence=filter_min_confidence,
                limit=200,
            )

            returned_ids = {item.id for item in items}

            # Compute expected set manually
            expected_ids = set()
            for det_id, lid, sp, conf in all_detections:
                if (
                    lid == target_lid
                    and sp == filter_species
                    and conf >= filter_min_confidence - 1e-6
                ):
                    expected_ids.add(det_id)

            assert returned_ids == expected_ids, (
                f"Combined filter (listener={target_lid}, species={filter_species}, "
                f"min_conf={filter_min_confidence}): "
                f"expected {len(expected_ids)} results, got {len(returned_ids)}"
            )

            # Double-check every returned item matches all filters
            for item in items:
                assert item.listener_id == target_lid
                assert item.species_code == filter_species
                assert float(item.confidence) >= filter_min_confidence - 1e-6
    finally:
        await eng.dispose()
