"""Tests for DetectionService – CRUD, filtering, pagination, and statistics.

Uses SQLite in-memory with async sessions (pytest-asyncio).
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import Base, create_engine, create_session_factory
from api.detection_service import DetectionService
from api.errors import NotFoundError, ValidationError
from api.models import DetectionModel, ListenerModel


# ---- Fixtures ---------------------------------------------------------------

@pytest.fixture
async def engine():
    eng = create_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine) -> AsyncSession:
    factory = create_session_factory(engine)
    async with factory() as sess:
        yield sess


@pytest.fixture
async def service(session) -> DetectionService:
    return DetectionService(session)


# ---- Helpers ----------------------------------------------------------------

_BASE = datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc)


def _listener(lid: str = "pi-01", **kw) -> ListenerModel:
    defaults = dict(
        id=lid,
        location="Garden",
        status="active",
        registered_at=_BASE,
        last_seen=_BASE,
    )
    defaults.update(kw)
    return ListenerModel(**defaults)


def _det_data(
    listener_id: str = "pi-01",
    species_code: str = "AMRO",
    common_name: str = "American Robin",
    scientific_name: str = "Turdus migratorius",
    confidence: float = 0.90,
    detected_at: datetime | None = None,
    **kw,
) -> dict:
    return {
        "listener_id": listener_id,
        "species_code": species_code,
        "common_name": common_name,
        "scientific_name": scientific_name,
        "confidence": confidence,
        "detected_at": detected_at or _BASE,
        "start_time": 1.0,
        "end_time": 4.0,
        **kw,
    }


async def _seed_listener(session: AsyncSession, lid: str = "pi-01"):
    session.add(_listener(lid))
    await session.flush()


# ---- Create -----------------------------------------------------------------

class TestCreateDetection:
    async def test_create_returns_model(self, session, service):
        await _seed_listener(session)
        det = await service.create_detection(_det_data())
        assert det.id is not None
        assert det.species_code == "AMRO"
        assert float(det.confidence) == pytest.approx(0.90, abs=0.01)

    async def test_create_persists(self, session, service):
        await _seed_listener(session)
        det = await service.create_detection(_det_data())
        await session.commit()

        result = await session.execute(
            select(DetectionModel).where(DetectionModel.id == det.id)
        )
        assert result.scalar_one() is not None

    async def test_create_missing_fields_raises(self, service):
        with pytest.raises(ValidationError, match="Missing required fields"):
            await service.create_detection({"listener_id": "pi-01"})

    async def test_create_invalid_confidence_raises(self, session, service):
        await _seed_listener(session)
        with pytest.raises(ValidationError, match="Confidence must be between"):
            await service.create_detection(_det_data(confidence=1.5))

    async def test_create_confidence_zero_ok(self, session, service):
        await _seed_listener(session)
        det = await service.create_detection(_det_data(confidence=0.0))
        assert float(det.confidence) == pytest.approx(0.0, abs=0.01)

    async def test_create_confidence_one_ok(self, session, service):
        await _seed_listener(session)
        det = await service.create_detection(_det_data(confidence=1.0))
        assert float(det.confidence) == pytest.approx(1.0, abs=0.01)


# ---- Get by ID --------------------------------------------------------------

class TestGetDetection:
    async def test_get_existing(self, session, service):
        await _seed_listener(session)
        created = await service.create_detection(_det_data())
        fetched = await service.get_detection(created.id)
        assert fetched.id == created.id

    async def test_get_not_found(self, service):
        with pytest.raises(NotFoundError, match="not found"):
            await service.get_detection("nonexistent-id")


# ---- List with filters ------------------------------------------------------

class TestListDetections:
    async def test_list_empty(self, service):
        items, total = await service.list_detections()
        assert items == []
        assert total == 0

    async def test_list_returns_all(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data())
        await service.create_detection(_det_data(species_code="NOCA", common_name="Northern Cardinal", scientific_name="Cardinalis cardinalis"))
        items, total = await service.list_detections()
        assert total == 2
        assert len(items) == 2

    async def test_filter_by_species(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data())
        await service.create_detection(_det_data(species_code="NOCA", common_name="Northern Cardinal", scientific_name="Cardinalis cardinalis"))
        items, total = await service.list_detections(species_code="AMRO")
        assert total == 1
        assert items[0].species_code == "AMRO"

    async def test_filter_by_listener(self, session, service):
        await _seed_listener(session, "pi-01")
        await _seed_listener(session, "pi-02")
        await service.create_detection(_det_data(listener_id="pi-01"))
        await service.create_detection(_det_data(listener_id="pi-02"))
        items, total = await service.list_detections(listener_id="pi-02")
        assert total == 1
        assert items[0].listener_id == "pi-02"

    async def test_filter_by_min_confidence(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data(confidence=0.5))
        await service.create_detection(_det_data(confidence=0.9))
        items, total = await service.list_detections(min_confidence=0.8)
        assert total == 1
        assert float(items[0].confidence) >= 0.8

    async def test_filter_by_time_range(self, session, service):
        await _seed_listener(session)
        t1 = _BASE
        t2 = _BASE + timedelta(hours=2)
        t3 = _BASE + timedelta(hours=5)
        await service.create_detection(_det_data(detected_at=t1))
        await service.create_detection(_det_data(detected_at=t2))
        await service.create_detection(_det_data(detected_at=t3))

        items, total = await service.list_detections(
            start_time=_BASE + timedelta(hours=1),
            end_time=_BASE + timedelta(hours=3),
        )
        assert total == 1
        # SQLite returns naive datetimes; compare without tzinfo
        assert items[0].detected_at.replace(tzinfo=None) == t2.replace(tzinfo=None)

    async def test_combined_filters(self, session, service):
        await _seed_listener(session, "pi-01")
        await _seed_listener(session, "pi-02")
        await service.create_detection(_det_data(listener_id="pi-01", confidence=0.9, species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(listener_id="pi-01", confidence=0.5, species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(listener_id="pi-02", confidence=0.9, species_code="NOCA", common_name="Northern Cardinal", scientific_name="Cardinalis cardinalis"))

        items, total = await service.list_detections(
            listener_id="pi-01", min_confidence=0.8, species_code="AMRO"
        )
        assert total == 1
        assert items[0].listener_id == "pi-01"
        assert float(items[0].confidence) >= 0.8


# ---- Pagination -------------------------------------------------------------

class TestPagination:
    async def test_offset_and_limit(self, session, service):
        await _seed_listener(session)
        for i in range(5):
            await service.create_detection(
                _det_data(detected_at=_BASE + timedelta(minutes=i))
            )

        items, total = await service.list_detections(offset=2, limit=2)
        assert total == 5
        assert len(items) == 2

    async def test_limit_capped_at_200(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data())
        items, total = await service.list_detections(limit=500)
        # Should not error; limit is internally capped
        assert total == 1

    async def test_offset_beyond_results(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data())
        items, total = await service.list_detections(offset=100)
        assert total == 1
        assert len(items) == 0

    async def test_ordered_by_detected_at_desc(self, session, service):
        await _seed_listener(session)
        t_old = _BASE
        t_new = _BASE + timedelta(hours=1)
        await service.create_detection(_det_data(detected_at=t_old))
        await service.create_detection(_det_data(detected_at=t_new))

        items, _ = await service.list_detections()
        # SQLite returns naive datetimes; compare without tzinfo
        assert items[0].detected_at.replace(tzinfo=None) == t_new.replace(tzinfo=None)
        assert items[1].detected_at.replace(tzinfo=None) == t_old.replace(tzinfo=None)


# ---- Delete -----------------------------------------------------------------

class TestDeleteDetection:
    async def test_delete_existing(self, session, service):
        await _seed_listener(session)
        det = await service.create_detection(_det_data())
        det_id = det.id
        await service.delete_detection(det_id)
        await session.commit()

        result = await session.execute(
            select(DetectionModel).where(DetectionModel.id == det_id)
        )
        assert result.scalar_one_or_none() is None

    async def test_delete_not_found(self, service):
        with pytest.raises(NotFoundError):
            await service.delete_detection("nonexistent")


# ---- Statistics -------------------------------------------------------------

class TestStatistics:
    async def test_empty_stats(self, service):
        stats = await service.get_statistics()
        assert stats["total_detections"] == 0
        assert stats["unique_species"] == 0
        assert stats["avg_confidence"] == 0.0
        assert stats["species_counts"] == []
        assert stats["hourly_activity"] == []

    async def test_total_and_unique(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data(species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(species_code="NOCA", common_name="Northern Cardinal", scientific_name="Cardinalis cardinalis"))

        stats = await service.get_statistics()
        assert stats["total_detections"] == 3
        assert stats["unique_species"] == 2

    async def test_avg_confidence(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data(confidence=0.8))
        await service.create_detection(_det_data(confidence=0.6))

        stats = await service.get_statistics()
        assert stats["avg_confidence"] == pytest.approx(0.7, abs=0.01)

    async def test_species_counts(self, session, service):
        await _seed_listener(session)
        await service.create_detection(_det_data(species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(species_code="AMRO", common_name="American Robin", scientific_name="Turdus migratorius"))
        await service.create_detection(_det_data(species_code="NOCA", common_name="Northern Cardinal", scientific_name="Cardinalis cardinalis"))

        stats = await service.get_statistics()
        sc = stats["species_counts"]
        assert len(sc) == 2
        # Ordered by count desc
        assert sc[0]["species_code"] == "AMRO"
        assert sc[0]["count"] == 2
        assert sc[1]["species_code"] == "NOCA"
        assert sc[1]["count"] == 1

    async def test_hourly_activity(self, session, service):
        await _seed_listener(session)
        # 10:00 and 10:30 → hour 10; 14:00 → hour 14
        await service.create_detection(_det_data(detected_at=datetime(2024, 6, 15, 10, 0, tzinfo=timezone.utc)))
        await service.create_detection(_det_data(detected_at=datetime(2024, 6, 15, 10, 30, tzinfo=timezone.utc)))
        await service.create_detection(_det_data(detected_at=datetime(2024, 6, 15, 14, 0, tzinfo=timezone.utc)))

        stats = await service.get_statistics()
        hourly = stats["hourly_activity"]
        assert len(hourly) == 2
        hour_map = {h["hour"]: h["count"] for h in hourly}
        assert hour_map[10] == 2
        assert hour_map[14] == 1

    async def test_stats_with_time_filter(self, session, service):
        await _seed_listener(session)
        t1 = datetime(2024, 6, 15, 8, 0, tzinfo=timezone.utc)
        t2 = datetime(2024, 6, 15, 12, 0, tzinfo=timezone.utc)
        await service.create_detection(_det_data(detected_at=t1))
        await service.create_detection(_det_data(detected_at=t2))

        stats = await service.get_statistics(
            start_time=datetime(2024, 6, 15, 10, 0, tzinfo=timezone.utc),
        )
        assert stats["total_detections"] == 1

    async def test_stats_with_listener_filter(self, session, service):
        await _seed_listener(session, "pi-01")
        await _seed_listener(session, "pi-02")
        await service.create_detection(_det_data(listener_id="pi-01"))
        await service.create_detection(_det_data(listener_id="pi-02"))

        stats = await service.get_statistics(listener_id="pi-01")
        assert stats["total_detections"] == 1
