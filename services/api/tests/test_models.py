"""Tests for SQLAlchemy ORM models.

Uses SQLite in-memory with async sessions (pytest-asyncio).
"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import Base, create_engine, create_session_factory
from api.models import (
    ApiKeyModel,
    BirdImageModel,
    DetectionModel,
    ListenerModel,
    SpeciesModel,
    SystemConfigModel,
    UserModel,
)


# ---- Fixtures ----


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


# ---- Helpers ----

_NOW = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)


def _make_listener(**overrides) -> ListenerModel:
    defaults = dict(
        id="pi-01",
        location="Garden",
        status="active",
        registered_at=_NOW,
        last_seen=_NOW,
    )
    defaults.update(overrides)
    return ListenerModel(**defaults)


def _make_detection(listener_id: str = "pi-01", **overrides) -> DetectionModel:
    defaults = dict(
        listener_id=listener_id,
        species_code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=0.95,
        detected_at=_NOW,
        start_time=1.0,
        end_time=4.0,
        created_at=_NOW,
    )
    defaults.update(overrides)
    return DetectionModel(**defaults)


def _make_species(**overrides) -> SpeciesModel:
    defaults = dict(
        code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
    )
    defaults.update(overrides)
    return SpeciesModel(**defaults)


def _make_bird_image(species_code: str = "AMRO", **overrides) -> BirdImageModel:
    defaults = dict(
        species_code=species_code,
        image_url="https://example.com/robin.jpg",
        source="macaulay",
        cached_at=_NOW,
    )
    defaults.update(overrides)
    return BirdImageModel(**defaults)


def _make_user(**overrides) -> UserModel:
    defaults = dict(
        username="admin",
        email="admin@example.com",
        password_hash="hashed_pw",
        role="admin",
        created_at=_NOW,
    )
    defaults.update(overrides)
    return UserModel(**defaults)


def _make_api_key(user_id: str, **overrides) -> ApiKeyModel:
    defaults = dict(
        user_id=user_id,
        key_hash="abc123hash",
        name="default-key",
        created_at=_NOW,
    )
    defaults.update(overrides)
    return ApiKeyModel(**defaults)


# ---- Model creation and attribute access ----


class TestModelCreation:
    def test_listener_attributes(self):
        listener = _make_listener(latitude=40.7, longitude=-74.0, config={"gain": 5})
        assert listener.id == "pi-01"
        assert listener.location == "Garden"
        assert listener.status == "active"
        assert listener.config == {"gain": 5}

    def test_detection_uuid_default(self):
        det = _make_detection()
        assert det.id is not None
        uuid.UUID(det.id)  # validates format

    def test_detection_attributes(self):
        det = _make_detection()
        assert det.species_code == "AMRO"
        assert det.common_name == "American Robin"
        assert det.confidence == 0.95

    def test_species_attributes(self):
        sp = _make_species(taxonomy_order=42)
        assert sp.code == "AMRO"
        assert sp.taxonomy_order == 42

    def test_bird_image_uuid_default(self):
        img = _make_bird_image()
        assert img.id is not None
        uuid.UUID(img.id)

    def test_user_uuid_default(self):
        user = _make_user()
        assert user.id is not None
        uuid.UUID(user.id)
        assert user.role == "admin"

    def test_api_key_uuid_default(self):
        key = _make_api_key(user_id="u1")
        assert key.id is not None
        uuid.UUID(key.id)

    def test_system_config_attributes(self):
        cfg = SystemConfigModel(key="theme", value={"mode": "dark"}, updated_at=_NOW)
        assert cfg.key == "theme"
        assert cfg.value == {"mode": "dark"}


# ---- __repr__ ----


class TestRepr:
    def test_listener_repr(self):
        r = repr(_make_listener())
        assert "ListenerModel" in r
        assert "pi-01" in r

    def test_detection_repr(self):
        r = repr(_make_detection())
        assert "DetectionModel" in r
        assert "American Robin" in r

    def test_species_repr(self):
        r = repr(_make_species())
        assert "SpeciesModel" in r
        assert "AMRO" in r

    def test_bird_image_repr(self):
        r = repr(_make_bird_image())
        assert "BirdImageModel" in r

    def test_user_repr(self):
        r = repr(_make_user())
        assert "UserModel" in r
        assert "admin" in r

    def test_api_key_repr(self):
        r = repr(_make_api_key(user_id="u1"))
        assert "ApiKeyModel" in r

    def test_system_config_repr(self):
        r = repr(SystemConfigModel(key="k", value={}, updated_at=_NOW))
        assert "SystemConfigModel" in r


# ---- CRUD via ORM (async, SQLite in-memory) ----


class TestCRUD:
    @pytest.mark.asyncio
    async def test_create_and_read_listener(self, session: AsyncSession):
        listener = _make_listener()
        session.add(listener)
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        row = result.scalar_one()
        assert row.location == "Garden"
        assert row.status == "active"

    @pytest.mark.asyncio
    async def test_create_and_read_detection(self, session: AsyncSession):
        session.add(_make_listener())
        det = _make_detection()
        session.add(det)
        await session.commit()

        result = await session.execute(select(DetectionModel))
        row = result.scalar_one()
        assert row.species_code == "AMRO"
        assert float(row.confidence) == pytest.approx(0.95, abs=0.001)

    @pytest.mark.asyncio
    async def test_create_and_read_species(self, session: AsyncSession):
        session.add(_make_species(taxonomy_order=10))
        await session.commit()

        result = await session.execute(
            select(SpeciesModel).where(SpeciesModel.code == "AMRO")
        )
        row = result.scalar_one()
        assert row.common_name == "American Robin"
        assert row.taxonomy_order == 10

    @pytest.mark.asyncio
    async def test_create_and_read_bird_image(self, session: AsyncSession):
        session.add(_make_species())
        img = _make_bird_image()
        session.add(img)
        await session.commit()

        result = await session.execute(select(BirdImageModel))
        row = result.scalar_one()
        assert row.source == "macaulay"

    @pytest.mark.asyncio
    async def test_create_and_read_user(self, session: AsyncSession):
        session.add(_make_user())
        await session.commit()

        result = await session.execute(
            select(UserModel).where(UserModel.username == "admin")
        )
        row = result.scalar_one()
        assert row.email == "admin@example.com"

    @pytest.mark.asyncio
    async def test_create_and_read_api_key(self, session: AsyncSession):
        user = _make_user()
        session.add(user)
        await session.flush()

        key = _make_api_key(user_id=user.id)
        session.add(key)
        await session.commit()

        result = await session.execute(select(ApiKeyModel))
        row = result.scalar_one()
        assert row.name == "default-key"

    @pytest.mark.asyncio
    async def test_create_and_read_system_config(self, session: AsyncSession):
        cfg = SystemConfigModel(key="theme", value={"mode": "dark"}, updated_at=_NOW)
        session.add(cfg)
        await session.commit()

        result = await session.execute(
            select(SystemConfigModel).where(SystemConfigModel.key == "theme")
        )
        row = result.scalar_one()
        assert row.value == {"mode": "dark"}

    @pytest.mark.asyncio
    async def test_update_listener(self, session: AsyncSession):
        session.add(_make_listener())
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        listener = result.scalar_one()
        listener.status = "inactive"
        await session.commit()

        result2 = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        assert result2.scalar_one().status == "inactive"

    @pytest.mark.asyncio
    async def test_delete_listener(self, session: AsyncSession):
        session.add(_make_listener())
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        listener = result.scalar_one()
        await session.delete(listener)
        await session.commit()

        result2 = await session.execute(select(ListenerModel))
        assert result2.scalar_one_or_none() is None


# ---- Relationship navigation ----


class TestRelationships:
    @pytest.mark.asyncio
    async def test_listener_detections(self, session: AsyncSession):
        listener = _make_listener()
        det1 = _make_detection()
        det2 = _make_detection(species_code="NOCA", common_name="Northern Cardinal",
                               scientific_name="Cardinalis cardinalis")
        listener.detections.extend([det1, det2])
        session.add(listener)
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        loaded = result.scalar_one()
        assert len(loaded.detections) == 2

    @pytest.mark.asyncio
    async def test_detection_to_listener(self, session: AsyncSession):
        listener = _make_listener()
        det = _make_detection()
        listener.detections.append(det)
        session.add(listener)
        await session.commit()

        result = await session.execute(select(DetectionModel))
        loaded_det = result.scalar_one()
        assert loaded_det.listener.id == "pi-01"

    @pytest.mark.asyncio
    async def test_species_images(self, session: AsyncSession):
        sp = _make_species()
        img = _make_bird_image()
        sp.images.append(img)
        session.add(sp)
        await session.commit()

        result = await session.execute(
            select(SpeciesModel).where(SpeciesModel.code == "AMRO")
        )
        loaded = result.scalar_one()
        assert len(loaded.images) == 1
        assert loaded.images[0].source == "macaulay"

    @pytest.mark.asyncio
    async def test_bird_image_to_species(self, session: AsyncSession):
        sp = _make_species()
        img = _make_bird_image()
        sp.images.append(img)
        session.add(sp)
        await session.commit()

        result = await session.execute(select(BirdImageModel))
        loaded_img = result.scalar_one()
        assert loaded_img.species.code == "AMRO"

    @pytest.mark.asyncio
    async def test_user_api_keys(self, session: AsyncSession):
        user = _make_user()
        key = _make_api_key(user_id="placeholder")
        user.api_keys.append(key)
        session.add(user)
        await session.commit()

        result = await session.execute(
            select(UserModel).where(UserModel.username == "admin")
        )
        loaded = result.scalar_one()
        assert len(loaded.api_keys) == 1
        assert loaded.api_keys[0].name == "default-key"

    @pytest.mark.asyncio
    async def test_api_key_to_user(self, session: AsyncSession):
        user = _make_user()
        key = _make_api_key(user_id="placeholder")
        user.api_keys.append(key)
        session.add(user)
        await session.commit()

        result = await session.execute(select(ApiKeyModel))
        loaded_key = result.scalar_one()
        assert loaded_key.user.username == "admin"

    @pytest.mark.asyncio
    async def test_cascade_delete_listener_removes_detections(self, session: AsyncSession):
        listener = _make_listener()
        listener.detections.append(_make_detection())
        session.add(listener)
        await session.commit()

        result = await session.execute(
            select(ListenerModel).where(ListenerModel.id == "pi-01")
        )
        loaded = result.scalar_one()
        await session.delete(loaded)
        await session.commit()

        det_result = await session.execute(select(DetectionModel))
        assert det_result.scalar_one_or_none() is None
