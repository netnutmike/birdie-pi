"""Core data models for the BirdNET system.

Pydantic v2 models with validation rules and field constraints.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


class AudioSegment(BaseModel):
    """Audio segment captured by a listener.

    Represents a chunk of audio data captured by a listener device,
    ready to be transmitted to the message queue for processing.
    """

    listener_id: str = Field(..., min_length=1, description="Identifier of the source listener")
    timestamp: datetime = Field(..., description="When the audio was captured")
    sample_rate: int = Field(..., gt=0, description="Audio sample rate in Hz")
    channels: int = Field(..., description="Number of audio channels (1=mono, 2=stereo)")
    data: bytes = Field(..., description="Raw audio data")
    format: str = Field(..., min_length=1, description="Audio format (e.g. int16, float32)")
    duration_seconds: float = Field(0.0, ge=0.0, description="Duration of the segment in seconds")

    @field_validator("channels")
    @classmethod
    def channels_must_be_1_or_2(cls, v: int) -> int:
        if v not in (1, 2):
            raise ValueError("channels must be 1 (mono) or 2 (stereo)")
        return v

    model_config = {"frozen": False}


class Detection(BaseModel):
    """Bird species detection result.

    Represents a single bird detection event produced by the decoder service.
    """

    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique detection identifier")
    listener_id: str = Field(..., min_length=1, description="Identifier of the source listener")
    species_code: str = Field(..., min_length=1, description="Species code (e.g. AMRO)")
    common_name: str = Field(..., min_length=1, description="Common species name")
    scientific_name: str = Field(..., min_length=1, description="Scientific species name")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Detection confidence (0.0 to 1.0)")
    detected_at: datetime = Field(
        default_factory=datetime.now, description="When the detection occurred"
    )
    start_time: float = Field(..., ge=0.0, description="Start time offset in seconds")
    end_time: float = Field(..., ge=0.0, description="End time offset in seconds")
    audio_clip_path: Optional[str] = Field(None, description="Path to extracted audio clip")
    spectrogram_path: Optional[str] = Field(None, description="Path to spectrogram image")
    uploaded_to_birdweather: bool = Field(
        False, description="Whether detection was uploaded to BirdWeather"
    )

    @model_validator(mode="after")
    def end_time_after_start_time(self) -> "Detection":
        if self.end_time < self.start_time:
            raise ValueError("end_time must be >= start_time")
        return self

    model_config = {"frozen": False}


class Listener(BaseModel):
    """Audio listener device information.

    Represents a registered audio capture device in the system.
    """

    id: str = Field(..., min_length=1, description="Unique listener identifier")
    location: str = Field(..., min_length=1, description="Human-readable location name")
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0, description="GPS latitude")
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0, description="GPS longitude")
    registered_at: datetime = Field(
        default_factory=datetime.now, description="When the listener was registered"
    )
    last_seen: datetime = Field(
        default_factory=datetime.now, description="Last heartbeat timestamp"
    )
    status: str = Field("active", description="Listener status: active, inactive, or error")
    config: dict[str, Any] = Field(default_factory=dict, description="Listener configuration")

    @field_validator("status")
    @classmethod
    def status_must_be_valid(cls, v: str) -> str:
        allowed = {"active", "inactive", "error"}
        if v not in allowed:
            raise ValueError(f"status must be one of {allowed}")
        return v

    model_config = {"frozen": False}


class Species(BaseModel):
    """Bird species information.

    Represents a bird species from the BirdNET taxonomy.
    """

    code: str = Field(..., min_length=1, description="Species code (e.g. AMRO)")
    common_name: str = Field(..., min_length=1, description="Common species name")
    scientific_name: str = Field(..., min_length=1, description="Scientific species name")
    taxonomy_order: int = Field(..., ge=0, description="Order in taxonomy")

    model_config = {"frozen": False}


class BirdImage(BaseModel):
    """Bird species image metadata.

    Represents an image of a bird species, potentially cached locally.
    """

    id: str = Field(default_factory=lambda: str(uuid4()), description="Unique image identifier")
    species_code: str = Field(..., min_length=1, description="Species code this image belongs to")
    image_url: str = Field(..., min_length=1, description="URL of the image")
    cached_path: Optional[str] = Field(None, description="Local cache path for the image")
    photographer: Optional[str] = Field(None, description="Photographer name")
    license: Optional[str] = Field(None, description="Image license")
    source: str = Field(..., min_length=1, description="Image source (e.g. ebird, macaulay)")

    model_config = {"frozen": False}
