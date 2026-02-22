"""Core data models for the BirdNET system."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class AudioSegment:
    """Audio segment captured by a listener."""

    listener_id: str
    timestamp: datetime
    sample_rate: int
    channels: int
    data: bytes
    format: str
    duration_seconds: float


@dataclass
class Detection:
    """Bird species detection result."""

    species_code: str
    common_name: str
    scientific_name: str
    confidence: float
    start_time: float
    end_time: float
    listener_id: Optional[str] = None
    detected_at: Optional[datetime] = None
    audio_clip_path: Optional[str] = None


@dataclass
class Listener:
    """Audio listener device information."""

    id: str
    location: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    registered_at: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    status: str = "active"


@dataclass
class Species:
    """Bird species information."""

    code: str
    common_name: str
    scientific_name: str
    taxonomy_order: Optional[int] = None


@dataclass
class BirdImage:
    """Bird species image metadata."""

    id: str
    species_code: str
    image_url: str
    cached_path: Optional[str] = None
    photographer: Optional[str] = None
    license: Optional[str] = None
    source: str = "unknown"
