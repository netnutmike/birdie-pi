"""Tests for Pydantic data models."""

from datetime import datetime

import pytest
from pydantic import ValidationError

from birdnet_shared.models import AudioSegment, BirdImage, Detection, Listener, Species


class TestAudioSegment:
    """Tests for AudioSegment model."""

    def test_valid_creation(self):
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

    def test_invalid_sample_rate_zero(self):
        with pytest.raises(ValidationError, match="sample_rate"):
            AudioSegment(
                listener_id="l1",
                timestamp=datetime.now(),
                sample_rate=0,
                channels=1,
                data=b"x",
                format="int16",
            )

    def test_invalid_channels(self):
        with pytest.raises(ValidationError, match="channels"):
            AudioSegment(
                listener_id="l1",
                timestamp=datetime.now(),
                sample_rate=48000,
                channels=3,
                data=b"x",
                format="int16",
            )

    def test_empty_listener_id_rejected(self):
        with pytest.raises(ValidationError, match="listener_id"):
            AudioSegment(
                listener_id="",
                timestamp=datetime.now(),
                sample_rate=48000,
                channels=1,
                data=b"x",
                format="int16",
            )

    def test_serialization_roundtrip(self):
        segment = AudioSegment(
            listener_id="l1",
            timestamp=datetime(2024, 1, 15, 10, 30),
            sample_rate=44100,
            channels=2,
            data=b"audio",
            format="float32",
            duration_seconds=5.0,
        )
        data = segment.model_dump()
        restored = AudioSegment.model_validate(data)
        assert restored.listener_id == segment.listener_id
        assert restored.sample_rate == segment.sample_rate
        assert restored.channels == segment.channels


class TestDetection:
    """Tests for Detection model."""

    def test_valid_creation(self):
        detection = Detection(
            listener_id="listener-01",
            species_code="AMRO",
            common_name="American Robin",
            scientific_name="Turdus migratorius",
            confidence=0.95,
            start_time=1.5,
            end_time=3.2,
        )
        assert detection.species_code == "AMRO"
        assert detection.confidence == 0.95
        assert detection.id  # auto-generated UUID

    def test_confidence_out_of_range(self):
        with pytest.raises(ValidationError, match="confidence"):
            Detection(
                listener_id="l1",
                species_code="AMRO",
                common_name="American Robin",
                scientific_name="Turdus migratorius",
                confidence=1.5,
                start_time=0.0,
                end_time=1.0,
            )

    def test_confidence_negative(self):
        with pytest.raises(ValidationError, match="confidence"):
            Detection(
                listener_id="l1",
                species_code="AMRO",
                common_name="American Robin",
                scientific_name="Turdus migratorius",
                confidence=-0.1,
                start_time=0.0,
                end_time=1.0,
            )

    def test_end_time_before_start_time(self):
        with pytest.raises(ValidationError, match="end_time"):
            Detection(
                listener_id="l1",
                species_code="AMRO",
                common_name="American Robin",
                scientific_name="Turdus migratorius",
                confidence=0.5,
                start_time=3.0,
                end_time=1.0,
            )

    def test_empty_species_code_rejected(self):
        with pytest.raises(ValidationError, match="species_code"):
            Detection(
                listener_id="l1",
                species_code="",
                common_name="American Robin",
                scientific_name="Turdus migratorius",
                confidence=0.5,
                start_time=0.0,
                end_time=1.0,
            )

    def test_boundary_confidence_values(self):
        d0 = Detection(
            listener_id="l1",
            species_code="AMRO",
            common_name="Robin",
            scientific_name="Turdus",
            confidence=0.0,
            start_time=0.0,
            end_time=1.0,
        )
        d1 = Detection(
            listener_id="l1",
            species_code="AMRO",
            common_name="Robin",
            scientific_name="Turdus",
            confidence=1.0,
            start_time=0.0,
            end_time=1.0,
        )
        assert d0.confidence == 0.0
        assert d1.confidence == 1.0

    def test_serialization_roundtrip(self):
        detection = Detection(
            listener_id="l1",
            species_code="NOCA",
            common_name="Northern Cardinal",
            scientific_name="Cardinalis cardinalis",
            confidence=0.88,
            detected_at=datetime(2024, 6, 1, 8, 0),
            start_time=1.0,
            end_time=4.0,
            uploaded_to_birdweather=True,
        )
        data = detection.model_dump()
        restored = Detection.model_validate(data)
        assert restored.species_code == detection.species_code
        assert restored.confidence == detection.confidence
        assert restored.uploaded_to_birdweather is True


class TestListener:
    """Tests for Listener model."""

    def test_valid_creation(self):
        listener = Listener(
            id="listener-01",
            location="backyard",
            latitude=40.7128,
            longitude=-74.0060,
        )
        assert listener.id == "listener-01"
        assert listener.status == "active"
        assert listener.config == {}

    def test_invalid_status(self):
        with pytest.raises(ValidationError, match="status"):
            Listener(id="l1", location="yard", status="broken")

    def test_latitude_out_of_range(self):
        with pytest.raises(ValidationError, match="latitude"):
            Listener(id="l1", location="yard", latitude=91.0)

    def test_longitude_out_of_range(self):
        with pytest.raises(ValidationError, match="longitude"):
            Listener(id="l1", location="yard", longitude=181.0)

    def test_serialization_roundtrip(self):
        listener = Listener(
            id="l1",
            location="garden",
            latitude=51.5,
            longitude=-0.1,
            config={"sample_rate": 48000},
        )
        data = listener.model_dump()
        restored = Listener.model_validate(data)
        assert restored.id == listener.id
        assert restored.config == {"sample_rate": 48000}


class TestSpecies:
    """Tests for Species model."""

    def test_valid_creation(self):
        species = Species(
            code="AMRO",
            common_name="American Robin",
            scientific_name="Turdus migratorius",
            taxonomy_order=1,
        )
        assert species.code == "AMRO"
        assert species.common_name == "American Robin"

    def test_empty_code_rejected(self):
        with pytest.raises(ValidationError, match="code"):
            Species(code="", common_name="Robin", scientific_name="Turdus", taxonomy_order=1)

    def test_negative_taxonomy_order(self):
        with pytest.raises(ValidationError, match="taxonomy_order"):
            Species(code="AMRO", common_name="Robin", scientific_name="Turdus", taxonomy_order=-1)

    def test_serialization_roundtrip(self):
        species = Species(
            code="NOCA",
            common_name="Northern Cardinal",
            scientific_name="Cardinalis cardinalis",
            taxonomy_order=42,
        )
        data = species.model_dump()
        restored = Species.model_validate(data)
        assert restored.code == species.code
        assert restored.taxonomy_order == 42


class TestBirdImage:
    """Tests for BirdImage model."""

    def test_valid_creation(self):
        img = BirdImage(
            species_code="AMRO",
            image_url="https://example.com/robin.jpg",
            source="ebird",
        )
        assert img.species_code == "AMRO"
        assert img.id  # auto-generated UUID
        assert img.cached_path is None

    def test_empty_source_rejected(self):
        with pytest.raises(ValidationError, match="source"):
            BirdImage(
                species_code="AMRO",
                image_url="https://example.com/robin.jpg",
                source="",
            )

    def test_serialization_roundtrip(self):
        img = BirdImage(
            species_code="NOCA",
            image_url="https://example.com/cardinal.jpg",
            cached_path="/cache/cardinal.jpg",
            photographer="Jane Doe",
            license="CC-BY-4.0",
            source="macaulay",
        )
        data = img.model_dump()
        restored = BirdImage.model_validate(data)
        assert restored.species_code == img.species_code
        assert restored.photographer == "Jane Doe"
        assert restored.license == "CC-BY-4.0"
