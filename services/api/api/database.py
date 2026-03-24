"""Database engine setup, session factory, and declarative base.

Supports both PostgreSQL (production) and SQLite (development/testing).
Uses SQLAlchemy 2.0 async style.
"""

from typing import AsyncGenerator

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    event,
    text,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import JSON


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


metadata = Base.metadata

# ---------------------------------------------------------------------------
# Table definitions (schema source of truth)
# ---------------------------------------------------------------------------

listeners = Table(
    "listeners",
    metadata,
    Column("id", String(50), primary_key=True),
    Column("location", String(100), nullable=False),
    Column("latitude", Numeric(9, 6), nullable=True),
    Column("longitude", Numeric(9, 6), nullable=True),
    Column("registered_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("last_seen", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("status", String(20), nullable=False, server_default="active"),
    Column("config", JSON, nullable=True),
)

species = Table(
    "species",
    metadata,
    Column("code", String(10), primary_key=True),
    Column("common_name", String(100), nullable=False),
    Column("scientific_name", String(100), nullable=False),
    Column("taxonomy_order", Integer, nullable=True),
    Index("idx_species_common_name", "common_name"),
)

detections = Table(
    "detections",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("listener_id", String(50), ForeignKey("listeners.id"), nullable=False),
    Column("species_code", String(10), nullable=False),
    Column("common_name", String(100), nullable=False),
    Column("scientific_name", String(100), nullable=False),
    Column("confidence", Numeric(4, 3), nullable=False),
    Column("detected_at", DateTime, nullable=False),
    Column("start_time", Numeric(10, 3), nullable=False),
    Column("end_time", Numeric(10, 3), nullable=False),
    Column("audio_clip_path", String(500), nullable=True),
    Column("spectrogram_path", String(500), nullable=True),
    Column("uploaded_to_birdweather", Boolean, nullable=True, server_default=text("0")),
    Column("created_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Index("idx_detections_detected_at", "detected_at"),
    Index("idx_detections_species_code", "species_code"),
    Index("idx_detections_listener_id", "listener_id"),
    Index("idx_detections_confidence", "confidence"),
)

bird_images = Table(
    "bird_images",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("species_code", String(10), ForeignKey("species.code"), nullable=False),
    Column("image_url", String(500), nullable=False),
    Column("cached_path", String(500), nullable=True),
    Column("photographer", String(100), nullable=True),
    Column("license", String(50), nullable=True),
    Column("source", String(50), nullable=False),
    Column("cached_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Index("idx_bird_images_species_code", "species_code"),
)

users = Table(
    "users",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("username", String(50), unique=True, nullable=False),
    Column("email", String(100), unique=True, nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("role", String(20), nullable=False, server_default="user"),
    Column("created_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("last_login", DateTime, nullable=True),
)

api_keys = Table(
    "api_keys",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("user_id", String(36), ForeignKey("users.id"), nullable=False),
    Column("key_hash", String(255), nullable=False),
    Column("name", String(100), nullable=False),
    Column("created_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
    Column("expires_at", DateTime, nullable=True),
    Column("last_used", DateTime, nullable=True),
    Index("idx_api_keys_user_id", "user_id"),
)

system_config = Table(
    "system_config",
    metadata,
    Column("key", String(100), primary_key=True),
    Column("value", JSON, nullable=False),
    Column("updated_at", DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")),
)


def _build_url(db_settings) -> str:
    """Build a SQLAlchemy database URL from DatabaseSettings.

    Args:
        db_settings: A DatabaseSettings pydantic model (from shared config).

    Returns:
        Async-compatible database URL string.
    """
    if db_settings.type == "sqlite":
        path = db_settings.path or ":memory:"
        return f"sqlite+aiosqlite:///{path}"

    # PostgreSQL
    user = db_settings.username or "postgres"
    password = db_settings.password or ""
    host = db_settings.host or "localhost"
    port = db_settings.port or 5432
    database = db_settings.database or "birdnet"
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{database}"


def create_engine(database_url: str, **kwargs):
    """Create an async SQLAlchemy engine.

    For SQLite, enables WAL mode and foreign key enforcement.
    For PostgreSQL, configures connection pool defaults.

    Args:
        database_url: Async database URL.
        **kwargs: Extra keyword arguments forwarded to create_async_engine.

    Returns:
        An AsyncEngine instance.
    """
    connect_args = {}
    is_sqlite = database_url.startswith("sqlite")

    if is_sqlite:
        connect_args["check_same_thread"] = False
        kwargs.setdefault("pool_pre_ping", False)
    else:
        kwargs.setdefault("pool_size", 5)
        kwargs.setdefault("max_overflow", 10)
        kwargs.setdefault("pool_pre_ping", True)

    engine = create_async_engine(
        database_url,
        connect_args=connect_args,
        echo=kwargs.pop("echo", False),
        **kwargs,
    )

    if is_sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to *engine*."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    """Dependency-injection helper that yields a session and closes it afterwards."""
    async with session_factory() as session:
        yield session
