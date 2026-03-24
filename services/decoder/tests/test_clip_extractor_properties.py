"""Property-based tests for ClipExtractor.

Feature: modular-birdnet
Property 7: Detection clip extraction
Property 12: Audio clip format conversion
Property 13: Unique clip identifiers
Validates: Requirements 2.3, 21.2, 21.3, 21.6
"""

from __future__ import annotations

import string
import tempfile
import wave
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.models import Detection
from decoder.clip_extractor import ClipExtractor


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000])

padding_st = st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False)

name_st = st.text(
    alphabet=string.ascii_letters + " ",
    min_size=1,
    max_size=20,
).filter(lambda s: s.strip())

species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=1,
    max_size=6,
)

confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)


@st.composite
def audio_and_detection_st(draw):
    """Generate a random audio array and a detection that fits within it."""
    sr = draw(sample_rate_st)
    duration = draw(st.floats(min_value=0.5, max_value=30.0, allow_nan=False, allow_infinity=False))
    n_samples = int(duration * sr)
    audio = np.random.default_rng(draw(st.integers(0, 2**32 - 1))).uniform(
        -1.0, 1.0, size=n_samples
    ).astype(np.float32)

    start_time = draw(
        st.floats(min_value=0.0, max_value=max(duration - 0.01, 0.0), allow_nan=False, allow_infinity=False)
    )
    end_time = draw(
        st.floats(min_value=start_time, max_value=duration, allow_nan=False, allow_infinity=False)
    )

    detection = Detection(
        listener_id=draw(st.text(alphabet=string.ascii_lowercase + string.digits, min_size=1, max_size=8)),
        species_code=draw(species_code_st),
        common_name=draw(name_st),
        scientific_name=draw(name_st),
        confidence=draw(confidence_st),
        start_time=start_time,
        end_time=end_time,
    )
    return audio, detection, sr


# ---------------------------------------------------------------------------
# Property 7: Detection clip extraction
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(data=audio_and_detection_st(), padding=padding_st)
def test_clip_duration_matches_expected_range(
    data: tuple[np.ndarray, Detection, int],
    padding: float,
) -> None:
    """Property 7: Extracted clip duration ≈ (end - start + 2*padding), clamped to audio bounds.

    For any detection, the extracted clip duration should be approximately
    (end_time - start_time + 2*padding), clamped to the audio boundaries.

    Feature: modular-birdnet, Property 7: Detection clip extraction
    **Validates: Requirements 2.3, 21.2**
    """
    audio, detection, sr = data
    extractor = ClipExtractor()

    clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=padding)

    total_duration = len(audio) / sr
    expected_start = max(0.0, detection.start_time - padding)
    expected_end = min(total_duration, detection.end_time + padding)
    expected_duration = expected_end - expected_start

    # Allow tolerance of 1 sample worth of time on each boundary
    tolerance = 2.0 / sr
    assert clip.duration_seconds >= 0.0
    assert abs(clip.duration_seconds - expected_duration) <= tolerance, (
        f"clip.duration_seconds={clip.duration_seconds}, expected≈{expected_duration} "
        f"(start={detection.start_time}, end={detection.end_time}, padding={padding}, "
        f"audio_dur={total_duration})"
    )


@pytest.mark.property_test
@settings(max_examples=100)
@given(data=audio_and_detection_st(), padding=padding_st)
def test_clip_is_clamped_to_audio_boundaries(
    data: tuple[np.ndarray, Detection, int],
    padding: float,
) -> None:
    """Property 7: Clip never extends beyond the source audio.

    For any detection and padding, the extracted clip length in samples
    must not exceed the total audio length.

    Feature: modular-birdnet, Property 7: Detection clip extraction
    **Validates: Requirements 2.3, 21.2**
    """
    audio, detection, sr = data
    extractor = ClipExtractor()

    clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=padding)

    assert len(clip.audio_data) <= len(audio)
    assert clip.sample_rate == sr
    assert clip.detection_id == detection.id


# ---------------------------------------------------------------------------
# Property 12: Audio clip format conversion
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50)
@given(data=audio_and_detection_st())
def test_saved_wav_is_valid(
    data: tuple[np.ndarray, Detection, int],
) -> None:
    """Property 12: WAV clips saved are valid audio files readable by the wave module.

    For any extracted clip saved in WAV format, the resulting file should be
    a valid WAV file with correct sample rate and channel count.

    Feature: modular-birdnet, Property 12: Audio clip format conversion
    **Validates: Requirements 21.3**
    """
    audio, detection, sr = data
    extractor = ClipExtractor(default_format="wav")

    clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=1.0)

    with tempfile.TemporaryDirectory() as tmp_dir:
        saved_path = extractor.save_clip(clip, tmp_dir, fmt="wav")

        # The file must exist and be readable as WAV
        assert Path(saved_path).exists()
        with wave.open(saved_path, "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2  # 16-bit
            assert wf.getframerate() == sr
            assert wf.getnframes() == len(clip.audio_data)


# ---------------------------------------------------------------------------
# Property 13: Unique clip identifiers
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    count=st.integers(min_value=2, max_value=50),
    sr=sample_rate_st,
)
def test_all_clip_ids_are_unique(count: int, sr: int) -> None:
    """Property 13: All clip identifiers across multiple extractions are unique.

    For any set of extracted audio clips, all clip_id values must be distinct.

    Feature: modular-birdnet, Property 13: Unique clip identifiers
    **Validates: Requirements 21.6**
    """
    extractor = ClipExtractor()
    audio = np.zeros(sr * 5, dtype=np.float32)  # 5 seconds of silence
    detection = Detection(
        listener_id="test",
        species_code="TST",
        common_name="Test Bird",
        scientific_name="Testus birdus",
        confidence=0.9,
        start_time=1.0,
        end_time=2.0,
    )

    clip_ids: list[str] = []
    for _ in range(count):
        clip = extractor.extract_clip(audio, detection, sample_rate=sr, padding_seconds=0.5)
        clip_ids.append(clip.clip_id)

    assert len(set(clip_ids)) == len(clip_ids), (
        f"Expected {len(clip_ids)} unique IDs but got {len(set(clip_ids))}"
    )
