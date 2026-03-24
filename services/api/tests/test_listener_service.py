"""Tests for ListenerService – registration, heartbeat, status management.

Uses SQLite in-memory with async sessions (pytest-asyncio).
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import Base, create_engine, create_session_factory
from api.errors import NotFoundError, ValidationError
from api.listener_service import ListenerService
from api.models import ListenerModel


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
async def service(session) -> ListenerService:
    return ListenerService(session)


# ---- Helpers ----------------------------------------------------------------


def _listener_data(
    lid: str = "pi-01",
    location: str = "Garden",
    **kw,
) -> dict:
    return {"id": lid, "location": location, **kw}


# ---- Register ---------------------------------------------------------------


class TestRegisterListener:
    async def test_register_returns_model(self, service):
        listener = await service.register_listener(_listener_data())
        assert listener.id == "pi-01"
        assert listener.location == "Garden"
        assert listener.status == "active"
        assert listener.registered_at is not None
        assert listener.last_seen is not None

    async def test_register_persists(self, session, service):
        listener = await service.register_listener(_listener_data())
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == listener.id)
        )
        assert result.scalar_one() is not None

    async def test_register_with_coordinates(self, service):
        listener = await service.register_listener(
            _listener_data(latitude=40.7128, longitude=-74.0060)
        )
        assert float(listener.latitude) == pytest.approx(40.7128, abs=0.001)
        assert float(listener.longitude) == pytest.approx(-74.0060, abs=0.001)

    async def test_register_with_config(self, service):
        cfg = {"sample_rate": 48000, "channels": 1}
        listener = await service.register_listener(_listener_data(config=cfg))
        assert listener.config == cfg

    async def test_register_missing_id_raises(self, service):
        with pytest.raises(ValidationError, match="Missing required fields"):
            await service.register_listener({"location": "Garden"})

    async def test_register_missing_location_raises(self, service):
        with pytest.raises(ValidationError, match="Missing required fields"):
            await service.register_listener({"id": "pi-01"})

    async def test_register_invalid_latitude_raises(self, service):
        with pytest.raises(ValidationError, match="Latitude must be between"):
            await service.register_listener(_listener_data(latitude=91.0))

    async def test_register_invalid_latitude_negative_raises(self, service):
        with pytest.raises(ValidationError, match="Latitude must be between"):
            await service.register_listener(_listener_data(latitude=-91.0))

    async def test_register_invalid_longitude_raises(self, service):
        with pytest.raises(ValidationError, match="Longitude must be between"):
            await service.register_listener(_listener_data(longitude=181.0))

    async def test_register_boundary_coordinates_ok(self, service):
        listener = await service.register_listener(
            _listener_data(latitude=90.0, longitude=-180.0)
        )
        assert float(listener.latitude) == pytest.approx(90.0, abs=0.01)
        assert float(listener.longitude) == pytest.approx(-180.0, abs=0.01)


# ---- Get by ID --------------------------------------------------------------


class TestGetListener:
    async def test_get_existing(self, service):
        await service.register_listener(_listener_data())
        fetched = await service.get_listener("pi-01")
        assert fetched.id == "pi-01"

    async def test_get_not_found(self, service):
        with pytest.raises(NotFoundError, match="not found"):
            await service.get_listener("nonexistent-id")


# ---- List with filters ------------------------------------------------------


class TestListListeners:
    async def test_list_empty(self, service):
        items = await service.list_listeners()
        assert items == []

    async def test_list_returns_all(self, service):
        await service.register_listener(_listener_data("pi-01"))
        await service.register_listener(_listener_data("pi-02", location="Roof"))
        items = await service.list_listeners()
        assert len(items) == 2

    async def test_filter_by_status_active(self, session, service):
        await service.register_listener(_listener_data("pi-01"))
        await service.register_listener(_listener_data("pi-02", location="Roof"))
        # Manually set one to inactive
        listener = await service.get_listener("pi-02")
        listener.status = "inactive"
        await session.flush()

        items = await service.list_listeners(status="active")
        assert len(items) == 1
        assert items[0].id == "pi-01"

    async def test_filter_by_status_inactive(self, session, service):
        await service.register_listener(_listener_data("pi-01"))
        listener = await service.get_listener("pi-01")
        listener.status = "inactive"
        await session.flush()

        items = await service.list_listeners(status="inactive")
        assert len(items) == 1
        assert items[0].id == "pi-01"

    async def test_filter_no_match(self, service):
        await service.register_listener(_listener_data("pi-01"))
        items = await service.list_listeners(status="inactive")
        assert items == []


# ---- Heartbeat --------------------------------------------------------------


class TestUpdateHeartbeat:
    async def test_heartbeat_updates_last_seen(self, service):
        listener = await service.register_listener(_listener_data())
        original_last_seen = listener.last_seen

        # Small delay to ensure timestamp differs
        updated = await service.update_heartbeat("pi-01")
        assert updated.last_seen >= original_last_seen

    async def test_heartbeat_sets_status_active(self, session, service):
        await service.register_listener(_listener_data())
        listener = await service.get_listener("pi-01")
        listener.status = "inactive"
        await session.flush()

        updated = await service.update_heartbeat("pi-01")
        assert updated.status == "active"

    async def test_heartbeat_not_found(self, service):
        with pytest.raises(NotFoundError):
            await service.update_heartbeat("nonexistent")


# ---- Unregister / Delete ----------------------------------------------------


class TestUnregisterListener:
    async def test_unregister_existing(self, session, service):
        await service.register_listener(_listener_data())
        await service.unregister_listener("pi-01")
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        assert result.scalar_one_or_none() is None

    async def test_unregister_not_found(self, service):
        with pytest.raises(NotFoundError):
            await service.unregister_listener("nonexistent")


# ---- Mark inactive ----------------------------------------------------------


class TestMarkInactive:
    async def test_marks_stale_listeners(self, session, service):
        await service.register_listener(_listener_data("pi-01"))
        # Set last_seen to 10 minutes ago
        listener = await service.get_listener("pi-01")
        listener.last_seen = datetime.now(timezone.utc) - timedelta(minutes=10)
        await session.flush()

        count = await service.mark_inactive(threshold=timedelta(minutes=5))
        assert count == 1

        updated = await service.get_listener("pi-01")
        assert updated.status == "inactive"

    async def test_does_not_mark_recent_listeners(self, service):
        await service.register_listener(_listener_data("pi-01"))
        # Listener was just registered, last_seen is now
        count = await service.mark_inactive(threshold=timedelta(minutes=5))
        assert count == 0

        listener = await service.get_listener("pi-01")
        assert listener.status == "active"

    async def test_does_not_re_mark_already_inactive(self, session, service):
        await service.register_listener(_listener_data("pi-01"))
        listener = await service.get_listener("pi-01")
        listener.last_seen = datetime.now(timezone.utc) - timedelta(minutes=10)
        listener.status = "inactive"
        await session.flush()

        count = await service.mark_inactive(threshold=timedelta(minutes=5))
        assert count == 0

    async def test_mixed_listeners(self, session, service):
        await service.register_listener(_listener_data("pi-01"))
        await service.register_listener(_listener_data("pi-02", location="Roof"))
        await service.register_listener(_listener_data("pi-03", location="Pond"))

        # pi-01: stale, pi-02: recent, pi-03: stale
        l1 = await service.get_listener("pi-01")
        l1.last_seen = datetime.now(timezone.utc) - timedelta(minutes=10)
        l3 = await service.get_listener("pi-03")
        l3.last_seen = datetime.now(timezone.utc) - timedelta(minutes=10)
        await session.flush()

        count = await service.mark_inactive(threshold=timedelta(minutes=5))
        assert count == 2

        assert (await service.get_listener("pi-01")).status == "inactive"
        assert (await service.get_listener("pi-02")).status == "active"
        assert (await service.get_listener("pi-03")).status == "inactive"
