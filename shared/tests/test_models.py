"""Tests for data models."""

from datetime import datetime

from birdnet_shared.models import AudioSegment, Detection, Listener, Species


def test_audio_segment_creation():
    """Test creating an AudioSegment instance."""
    segment = AudioSegment(
        listener_id="test-listener",
        timestamp=datetime.now(),
        sample_rate=48000,
        channels=1,
        data=b"test_audio_data",
        format="int16",
        duration_seconds=3.0,
    )
    assert segment.listener_id == "test-listener"
    assert segment.sample_rate == 48000
    assert segment.channels == 1


def test_detection_creation():
    """Test creating a Detection instance."""
    detection = Detection(
        species_code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=0.95,
        start_time=1.5,
        end_time=3.2,
    )
    assert detection.species_code == "AMRO"
    assert detection.confidence == 0.95
    assert detection.start_time == 1.5


def test_listener_creation():
    """Test creating a Listener instance."""
    listener = Listener(
        id="listener-01",
        location="backyard",
        latitude=40.7128,
        longitude=-74.0060,
        status="active",
    )
    assert listener.id == "listener-01"
    assert listener.location == "backyard"
    assert listener.status == "active"


def test_species_creation():
    """Test creating a Species instance."""
    species = Species(
        code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        taxonomy_order=1,
    )
    assert species.code == "AMRO"
    assert species.common_name == "American Robin"
