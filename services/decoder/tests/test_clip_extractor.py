"""Unit tests for ClipExtractor.

Tests cover clip extraction with padding, boundary handling, unique ID
generation, WAV saving, format support, and edge cases.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from birdnet_shared.models import Detection
from decoder.clip_extractor import AudioClip, ClipExtractor, _SUPPORTED_FORMATS


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_detection(
    start_time: float = 1.0,
    end_time: float = 4.0,
    **kwargs,
) -> Detection:
    """Create a Detection with sensible defaults."""
    defaults = dict(
        listener_id="listener-01",
        species_code="AR",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=0.9,
        start_time=start_time,
        end_time=end_time,
    )
    defaults.update(kwargs)
    return Detection(**defaults)


def _make_audio(duration_seconds: float = 10.0, sample_rate: int = 48000) -> np.ndarray:
    """Create a sine-wave audio array for testing."""
    n_samples = int(duration_seconds * sample_rate)
    t = np.linspace(0, duration_seconds, n_samples, dtype=np.float32)
    return np.sin(2 * np.pi * 440 * t).astype(np.float32)


# ---------------------------------------------------------------------------
# ClipExtractor.__init__ tests
# ---------------------------------------------------------------------------


class TestClipExtractorInit:
    def test_default_format_wav(self):
        extractor = ClipExtractor()
        assert extractor.default_format == "wav"

    def test_custom_format(self):
        extractor = ClipExtractor(default_format="flac")
        assert extractor.default_format == "flac"

    def test_unsupported_format_raises(self):
        with pytest.raises(ValueError, match="Unsupported format"):
            ClipExtractor(default_format="ogg")


# ---------------------------------------------------------------------------
# extract_clip tests
# ---------------------------------------------------------------------------


class TestExtractClip:
    def test_basic_extraction_with_padding(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection(start_time=3.0, end_time=6.0)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=1.0)

        # Expected: 2.0s to 7.0s = 5.0s
        assert clip.clip_id  # non-empty
        assert clip.detection_id == detection.id
        assert clip.sample_rate == 48000
        expected_samples = int(5.0 * 48000)
        assert len(clip.audio_data) == expected_samples
        assert abs(clip.duration_seconds - 5.0) < 0.01

    def test_padding_clamped_at_start(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection(start_time=0.5, end_time=2.0)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=2.0)

        # start clamped to 0.0, end = 4.0 -> 4.0s
        expected_samples = int(4.0 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_padding_clamped_at_end(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection(start_time=8.0, end_time=9.5)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=2.0)

        # start = 6.0, end clamped to 10.0 -> 4.0s
        expected_samples = int(4.0 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_padding_clamped_both_ends(self):
        extractor = ClipExtractor()
        audio = _make_audio(3.0, 48000)
        detection = _make_detection(start_time=0.5, end_time=2.5)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=5.0)

        # Clamped to full audio: 0.0 to 3.0 -> 3.0s
        expected_samples = int(3.0 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_zero_padding(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection(start_time=2.0, end_time=5.0)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=0.0)

        expected_samples = int(3.0 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_zero_length_detection(self):
        """Detection where start_time == end_time (point detection)."""
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection(start_time=5.0, end_time=5.0)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=1.0)

        # 4.0 to 6.0 -> 2.0s
        expected_samples = int(2.0 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_very_short_audio(self):
        """Audio shorter than the detection range."""
        extractor = ClipExtractor()
        audio = _make_audio(0.5, 48000)
        detection = _make_detection(start_time=0.0, end_time=0.5)

        clip = extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=1.0)

        # Clamped to full audio
        expected_samples = int(0.5 * 48000)
        assert len(clip.audio_data) == expected_samples

    def test_negative_padding_raises(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection()

        with pytest.raises(ValueError, match="padding_seconds must be non-negative"):
            extractor.extract_clip(audio, detection, sample_rate=48000, padding_seconds=-1.0)

    def test_zero_sample_rate_raises(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection()

        with pytest.raises(ValueError, match="sample_rate must be positive"):
            extractor.extract_clip(audio, detection, sample_rate=0, padding_seconds=1.0)

    def test_clip_data_matches_source(self):
        """Extracted clip data should be a slice of the original audio."""
        extractor = ClipExtractor()
        sr = 48000
        audio = np.arange(sr * 10, dtype=np.float32)  # sequential values
        detection = _make_detection(start_time=2.0, end_time=3.0)

        clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=0.0)

        start_idx = int(2.0 * sr)
        end_idx = int(3.0 * sr)
        np.testing.assert_array_equal(clip.audio_data, audio[start_idx:end_idx])


# ---------------------------------------------------------------------------
# Unique ID generation tests
# ---------------------------------------------------------------------------


class TestUniqueIds:
    def test_clip_ids_are_unique(self):
        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection()

        ids = set()
        for _ in range(100):
            clip = extractor.extract_clip(audio, detection, sample_rate=48000)
            ids.add(clip.clip_id)

        assert len(ids) == 100

    def test_clip_id_is_valid_uuid(self):
        import uuid

        extractor = ClipExtractor()
        audio = _make_audio(10.0, 48000)
        detection = _make_detection()

        clip = extractor.extract_clip(audio, detection, sample_rate=48000)
        # Should not raise
        uuid.UUID(clip.clip_id)


# ---------------------------------------------------------------------------
# save_clip tests
# ---------------------------------------------------------------------------


class TestSaveClip:
    def test_save_wav_to_directory(self, tmp_path):
        extractor = ClipExtractor()
        audio = _make_audio(2.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=2.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        saved_path = extractor.save_clip(clip, str(tmp_path))

        assert Path(saved_path).exists()
        assert saved_path.endswith(".wav")
        assert clip.clip_id in saved_path

        # Verify WAV file is readable
        with wave.open(saved_path, "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 16000
            assert wf.getnframes() == len(clip.audio_data)

    def test_save_wav_to_explicit_path(self, tmp_path):
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        target = str(tmp_path / "my_clip.wav")
        saved_path = extractor.save_clip(clip, target)

        assert saved_path == target
        assert Path(saved_path).exists()

    def test_save_updates_clip_path(self, tmp_path):
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        assert clip.path is None
        extractor.save_clip(clip, str(tmp_path))
        assert clip.path is not None

    def test_save_with_format_override(self, tmp_path):
        """Saving with fmt='flac' should use .flac extension (fallback to WAV data)."""
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        saved_path = extractor.save_clip(clip, str(tmp_path), fmt="flac")

        assert saved_path.endswith(".flac")
        assert Path(saved_path).exists()

    def test_save_mp3_format(self, tmp_path):
        """MP3 save should produce a file (may fall back to WAV data)."""
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        saved_path = extractor.save_clip(clip, str(tmp_path), fmt="mp3")

        assert saved_path.endswith(".mp3")
        assert Path(saved_path).exists()
        assert Path(saved_path).stat().st_size > 0

    def test_save_unsupported_format_raises(self, tmp_path):
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        with pytest.raises(ValueError, match="Unsupported format"):
            extractor.save_clip(clip, str(tmp_path), fmt="ogg")

    def test_save_creates_parent_directories(self, tmp_path):
        extractor = ClipExtractor()
        audio = _make_audio(1.0, 16000)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=16000, padding_seconds=0.0)

        nested = tmp_path / "a" / "b" / "c" / "clip.wav"
        saved_path = extractor.save_clip(clip, str(nested))

        assert Path(saved_path).exists()

    def test_save_empty_clip(self, tmp_path):
        """Saving a clip with zero-length audio should still produce a valid WAV."""
        extractor = ClipExtractor()
        clip = AudioClip(
            clip_id="test-empty",
            detection_id="det-1",
            audio_data=np.array([], dtype=np.float32),
            sample_rate=16000,
            duration_seconds=0.0,
        )

        saved_path = extractor.save_clip(clip, str(tmp_path))
        assert Path(saved_path).exists()

        with wave.open(saved_path, "rb") as wf:
            assert wf.getnframes() == 0


# ---------------------------------------------------------------------------
# Format support tests
# ---------------------------------------------------------------------------


class TestFormatSupport:
    def test_supported_formats(self):
        assert "wav" in _SUPPORTED_FORMATS
        assert "mp3" in _SUPPORTED_FORMATS
        assert "flac" in _SUPPORTED_FORMATS

    def test_wav_roundtrip(self, tmp_path):
        """Write and read back a WAV file to verify data integrity."""
        extractor = ClipExtractor()
        sr = 16000
        audio = _make_audio(1.0, sr)
        detection = _make_detection(start_time=0.0, end_time=1.0)
        clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=0.0)

        saved_path = extractor.save_clip(clip, str(tmp_path))

        with wave.open(saved_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            read_data = np.frombuffer(frames, dtype=np.int16)

        # Compare with the same int16 conversion used by save
        expected = ClipExtractor._to_int16(audio[:sr])
        np.testing.assert_array_equal(read_data, expected)


# ---------------------------------------------------------------------------
# int16 conversion tests
# ---------------------------------------------------------------------------


class TestToInt16:
    def test_float_conversion(self):
        data = np.array([0.0, 0.5, -0.5, 1.0, -1.0], dtype=np.float32)
        result = ClipExtractor._to_int16(data)
        assert result.dtype == np.int16
        assert result[0] == 0
        assert result[3] == 32767
        assert result[4] == -32767

    def test_already_int16(self):
        data = np.array([0, 100, -100], dtype=np.int16)
        result = ClipExtractor._to_int16(data)
        np.testing.assert_array_equal(result, data)

    def test_empty_array(self):
        data = np.array([], dtype=np.float32)
        result = ClipExtractor._to_int16(data)
        assert len(result) == 0
        assert result.dtype == np.int16
