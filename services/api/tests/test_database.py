"""Tests for database setup using SQLite in-memory."""

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import Base, create_engine, create_session_factory


@pytest.fixture
async def engine():
    """Create an in-memory SQLite async engine and apply the schema."""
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


# ---- Engine / session creation ----


@pytest.mark.asyncio
async def test_engine_creates_successfully():
    eng = create_engine("sqlite+aiosqlite:///:memory:")
    assert eng is not None
    await eng.dispose()


@pytest.mark.asyncio
async def test_session_factory_yields_session(engine):
    factory = create_session_factory(engine)
    async with factory() as sess:
        assert isinstance(sess, AsyncSession)


# ---- Schema creation ----


@pytest.mark.asyncio
async def test_all_tables_created(engine):
    """All seven tables from the design doc must exist."""
    expected = {
        "listeners",
        "detections",
        "species",
        "bird_images",
        "users",
        "api_keys",
        "system_config",
    }
    async with engine.connect() as conn:
        table_names = await conn.run_sync(
            lambda sync_conn: set(inspect(sync_conn).get_table_names())
        )
    assert expected.issubset(table_names)


@pytest.mark.asyncio
async def test_listeners_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("listeners")}
        )
    expected = {
        "id", "location", "latitude", "longitude",
        "registered_at", "last_seen", "status", "config",
    }
    assert expected.issubset(cols)


@pytest.mark.asyncio
async def test_detections_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("detections")}
        )
    expected = {
        "id", "listener_id", "species_code", "common_name",
        "scientific_name", "confidence", "detected_at",
        "start_time", "end_time", "audio_clip_path",
        "spectrogram_path", "uploaded_to_birdweather", "created_at",
    }
    assert expected.issubset(cols)


@pytest.mark.asyncio
async def test_species_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("species")}
        )
    assert {"code", "common_name", "scientific_name", "taxonomy_order"}.issubset(cols)


@pytest.mark.asyncio
async def test_users_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("users")}
        )
    expected = {
        "id", "username", "email", "password_hash",
        "role", "created_at", "last_login",
    }
    assert expected.issubset(cols)


@pytest.mark.asyncio
async def test_api_keys_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("api_keys")}
        )
    expected = {
        "id", "user_id", "key_hash", "name",
        "created_at", "expires_at", "last_used",
    }
    assert expected.issubset(cols)


@pytest.mark.asyncio
async def test_system_config_columns(engine):
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("system_config")}
        )
    assert {"key", "value", "updated_at"}.issubset(cols)


# ---- Foreign key enforcement (SQLite) ----


@pytest.mark.asyncio
async def test_sqlite_foreign_keys_enabled(engine):
    """PRAGMA foreign_keys should be ON for SQLite connections."""
    async with engine.connect() as conn:
        result = await conn.execute(text("PRAGMA foreign_keys"))
        row = result.fetchone()
    assert row is not None and row[0] == 1


# ---- Basic CRUD round-trip ----


@pytest.mark.asyncio
async def test_insert_and_query_listener(session: AsyncSession):
    await session.execute(
        text(
            "INSERT INTO listeners (id, location, status) "
            "VALUES (:id, :loc, :status)"
        ),
        {"id": "pi-01", "loc": "Garden", "status": "active"},
    )
    await session.commit()

    result = await session.execute(
        text("SELECT id, location FROM listeners WHERE id = :id"),
        {"id": "pi-01"},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "pi-01"
    assert row[1] == "Garden"


@pytest.mark.asyncio
async def test_insert_and_query_system_config(session: AsyncSession):
    await session.execute(
        text(
            "INSERT INTO system_config (key, value) VALUES (:k, :v)"
        ),
        {"k": "theme", "v": '{"mode": "dark"}'},
    )
    await session.commit()

    result = await session.execute(
        text("SELECT key, value FROM system_config WHERE key = :k"),
        {"k": "theme"},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "theme"


# ---- build_url helper ----


def test_build_url_sqlite():
    from api.database import _build_url
    from unittest.mock import MagicMock

    settings = MagicMock()
    settings.type = "sqlite"
    settings.path = "/tmp/test.db"
    url = _build_url(settings)
    assert url == "sqlite+aiosqlite:////tmp/test.db"


def test_build_url_sqlite_memory():
    from api.database import _build_url
    from unittest.mock import MagicMock

    settings = MagicMock()
    settings.type = "sqlite"
    settings.path = None
    url = _build_url(settings)
    assert url == "sqlite+aiosqlite:///:memory:"


def test_build_url_postgresql():
    from api.database import _build_url
    from unittest.mock import MagicMock

    settings = MagicMock()
    settings.type = "postgresql"
    settings.username = "admin"
    settings.password = "secret"
    settings.host = "db.local"
    settings.port = 5432
    settings.database = "birds"
    url = _build_url(settings)
    assert url == "postgresql+asyncpg://admin:secret@db.local:5432/birds"
