"""SQLAlchemy ORM models mapped to the tables defined in database.py.

Each model uses ``__table__`` to reference the existing ``Table`` objects from
*database.py*, keeping the schema source of truth in one place while adding
ORM relationships, defaults, and ``__repr__`` methods.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import event
from sqlalchemy.orm import Mapped, relationship

from api.database import (
    Base,
    api_keys,
    bird_images,
    detections,
    listeners,
    species,
    system_config,
    users,
)


def _uuid() -> str:
    """Generate a new UUID4 string for use as a default id value."""
    return str(uuid.uuid4())


def _uuid_init(target, _args, kwargs):
    """``init`` event that assigns a UUID to ``id`` when not provided."""
    if kwargs.get("id") is None:
        kwargs["id"] = _uuid()


# ---------------------------------------------------------------------------
# Listener
# ---------------------------------------------------------------------------


class ListenerModel(Base):
    __table__ = listeners

    id: Mapped[str]
    location: Mapped[str]
    latitude: Mapped[Optional[float]]
    longitude: Mapped[Optional[float]]
    registered_at: Mapped[Optional[datetime]]
    last_seen: Mapped[Optional[datetime]]
    status: Mapped[str]
    config: Mapped[Optional[dict]]

    detections: Mapped[List["DetectionModel"]] = relationship(
        back_populates="listener",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<ListenerModel id={self.id!r} location={self.location!r} status={self.status!r}>"


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------


class DetectionModel(Base):
    __table__ = detections

    id: Mapped[str]
    listener_id: Mapped[str]
    species_code: Mapped[str]
    common_name: Mapped[str]
    scientific_name: Mapped[str]
    confidence: Mapped[float]
    detected_at: Mapped[datetime]
    start_time: Mapped[float]
    end_time: Mapped[float]
    audio_clip_path: Mapped[Optional[str]]
    spectrogram_path: Mapped[Optional[str]]
    uploaded_to_birdweather: Mapped[Optional[bool]]
    created_at: Mapped[Optional[datetime]]

    listener: Mapped["ListenerModel"] = relationship(back_populates="detections")

    def __repr__(self) -> str:
        return (
            f"<DetectionModel id={self.id!r} species={self.common_name!r} "
            f"confidence={self.confidence!r}>"
        )


event.listen(DetectionModel, "init", _uuid_init)


# ---------------------------------------------------------------------------
# Species
# ---------------------------------------------------------------------------


class SpeciesModel(Base):
    __table__ = species

    code: Mapped[str]
    common_name: Mapped[str]
    scientific_name: Mapped[str]
    taxonomy_order: Mapped[Optional[int]]

    images: Mapped[List["BirdImageModel"]] = relationship(
        back_populates="species",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<SpeciesModel code={self.code!r} name={self.common_name!r}>"


# ---------------------------------------------------------------------------
# BirdImage
# ---------------------------------------------------------------------------


class BirdImageModel(Base):
    __table__ = bird_images

    id: Mapped[str]
    species_code: Mapped[str]
    image_url: Mapped[str]
    cached_path: Mapped[Optional[str]]
    photographer: Mapped[Optional[str]]
    license: Mapped[Optional[str]]
    source: Mapped[str]
    cached_at: Mapped[Optional[datetime]]

    species: Mapped["SpeciesModel"] = relationship(back_populates="images")

    def __repr__(self) -> str:
        return f"<BirdImageModel id={self.id!r} species={self.species_code!r}>"


event.listen(BirdImageModel, "init", _uuid_init)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class UserModel(Base):
    __table__ = users

    id: Mapped[str]
    username: Mapped[str]
    email: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[str]
    created_at: Mapped[Optional[datetime]]
    last_login: Mapped[Optional[datetime]]

    api_keys: Mapped[List["ApiKeyModel"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<UserModel id={self.id!r} username={self.username!r} role={self.role!r}>"


event.listen(UserModel, "init", _uuid_init)


# ---------------------------------------------------------------------------
# ApiKey
# ---------------------------------------------------------------------------


class ApiKeyModel(Base):
    __table__ = api_keys

    id: Mapped[str]
    user_id: Mapped[str]
    key_hash: Mapped[str]
    name: Mapped[str]
    created_at: Mapped[Optional[datetime]]
    expires_at: Mapped[Optional[datetime]]
    last_used: Mapped[Optional[datetime]]

    user: Mapped["UserModel"] = relationship(back_populates="api_keys")

    def __repr__(self) -> str:
        return f"<ApiKeyModel id={self.id!r} name={self.name!r}>"


event.listen(ApiKeyModel, "init", _uuid_init)


# ---------------------------------------------------------------------------
# SystemConfig
# ---------------------------------------------------------------------------


class SystemConfigModel(Base):
    __table__ = system_config

    key: Mapped[str]
    value: Mapped[dict]
    updated_at: Mapped[Optional[datetime]]

    def __repr__(self) -> str:
        return f"<SystemConfigModel key={self.key!r}>"
