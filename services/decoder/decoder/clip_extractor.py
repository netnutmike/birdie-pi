"""Audio clip extraction around bird detections.

Extracts audio segments around detections with configurable padding,
generates unique clip identifiers, and saves clips in WAV, MP3, or FLAC format.
"""

from __future__ import annotations

import struct
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from birdnet_shared.logging import get_logger
from birdnet_shared.models import Detection

logger = get_logger(__name__)

AudioFormat = Literal["wav", "mp3", "flac"]

_SUPPORTED_FORMATS: set[AudioFormat] = {"wav", "mp3", "flac"}


@dataclass
class AudioClip:
    """Metadata and data for an extracted audio clip."""

    clip_id: str
    detection_id: str
    audio_data: np.ndarray
    sample_rate: int
    duration_seconds: float
    format: AudioFormat = "wav"
    path: str | None = None


class ClipExtractor:
    """Extract and save audio clips around bird detections.

    Parameters
    ----------
    default_format:
        Default output format when saving clips.
    """

    def __init__(self, default_format: AudioFormat = "wav") -> None:
        if default_format not in _SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{default_format}'. "
                f"Supported: {sorted(_SUPPORTED_FORMATS)}"
            )
        self.default_format = default_format

    def extract_clip(
        self,
        audio_data: np.ndarray,
        detection: Detection,
        sample_rate: int,
        padding_seconds: float = 2.0,
    ) -> AudioClip:
        """Extract an audio clip around *detection* with padding.

        The clip spans from ``detection.start_time - padding`` to
        ``detection.end_time + padding``, clamped to audio boundaries.

        Parameters
        ----------
        audio_data:
            1-D numpy array of audio samples.
        detection:
            Detection whose time range defines the clip centre.
        sample_rate:
            Sample rate of *audio_data* in Hz.
        padding_seconds:
            Seconds of padding before and after the detection.

        Returns
        -------
        AudioClip with extracted audio data and metadata.
        """
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if padding_seconds < 0:
            raise ValueError("padding_seconds must be non-negative")

        total_samples = len(audio_data)
        total_duration = total_samples / sample_rate

        # Compute padded boundaries, clamped to [0, total_duration]
        start_sec = max(0.0, detection.start_time - padding_seconds)
        end_sec = min(total_duration, detection.end_time + padding_seconds)

        start_sample = int(start_sec * sample_rate)
        end_sample = int(end_sec * sample_rate)

        # Clamp to valid sample range
        start_sample = max(0, min(start_sample, total_samples))
        end_sample = max(start_sample, min(end_sample, total_samples))

        clip_data = audio_data[start_sample:end_sample]
        duration = len(clip_data) / sample_rate if sample_rate > 0 else 0.0

        clip_id = self._generate_clip_id()

        logger.info(
            "clip_extracted",
            extra={
                "clip_id": clip_id,
                "detection_id": detection.id,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "duration": duration,
            },
        )

        return AudioClip(
            clip_id=clip_id,
            detection_id=detection.id,
            audio_data=clip_data,
            sample_rate=sample_rate,
            duration_seconds=duration,
            format=self.default_format,
        )

    def save_clip(
        self,
        clip: AudioClip,
        path: str,
        fmt: AudioFormat | None = None,
    ) -> str:
        """Save an audio clip to the file system.

        Parameters
        ----------
        clip:
            The AudioClip to save.
        path:
            Directory or full file path. If a directory, a filename is
            generated from the clip ID and format.
        fmt:
            Output format override. Defaults to the clip's format.

        Returns
        -------
        The absolute path of the saved file.
        """
        output_format = fmt or clip.format
        if output_format not in _SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{output_format}'. "
                f"Supported: {sorted(_SUPPORTED_FORMATS)}"
            )

        target = Path(path)
        if target.is_dir():
            target = target / f"{clip.clip_id}.{output_format}"
        else:
            # Ensure parent directory exists
            target.parent.mkdir(parents=True, exist_ok=True)

        if output_format == "wav":
            self._save_wav(clip, target)
        elif output_format == "flac":
            self._save_flac(clip, target)
        elif output_format == "mp3":
            self._save_mp3(clip, target)

        saved_path = str(target)
        clip.path = saved_path

        logger.info(
            "clip_saved",
            extra={"clip_id": clip.clip_id, "path": saved_path, "format": output_format},
        )
        return saved_path

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _generate_clip_id() -> str:
        """Generate a unique clip identifier."""
        return str(uuid.uuid4())

    @staticmethod
    def _to_int16(audio_data: np.ndarray) -> np.ndarray:
        """Convert audio data to int16 for WAV writing."""
        if audio_data.dtype == np.int16:
            return audio_data
        # Assume float data in [-1, 1] range
        float_data = audio_data.astype(np.float64)
        max_val = np.max(np.abs(float_data)) if len(float_data) > 0 else 1.0
        if max_val > 1.0:
            float_data = float_data / max_val
        return (float_data * 32767).astype(np.int16)

    @staticmethod
    def _save_wav(clip: AudioClip, path: Path) -> None:
        """Save clip as WAV using stdlib wave module."""
        int16_data = ClipExtractor._to_int16(clip.audio_data)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # 16-bit
            wf.setframerate(clip.sample_rate)
            wf.writeframes(int16_data.tobytes())

    @staticmethod
    def _save_flac(clip: AudioClip, path: Path) -> None:
        """Save clip as FLAC.

        Requires the ``soundfile`` package.  Falls back to WAV with a
        ``.flac`` extension if soundfile is not available.
        """
        try:
            import soundfile as sf

            int16_data = ClipExtractor._to_int16(clip.audio_data)
            sf.write(str(path), int16_data, clip.sample_rate, format="FLAC")
        except ImportError:
            logger.warning(
                "soundfile_not_available",
                extra={"fallback": "wav-as-flac"},
            )
            # Fallback: write WAV data with .flac extension
            ClipExtractor._save_wav(clip, path)

    @staticmethod
    def _save_mp3(clip: AudioClip, path: Path) -> None:
        """Save clip as MP3.

        Requires the ``pydub`` package (with ffmpeg).  Falls back to WAV
        with a ``.mp3`` extension if pydub is not available.
        """
        try:
            from pydub import AudioSegment as PydubSegment

            int16_data = ClipExtractor._to_int16(clip.audio_data)
            segment = PydubSegment(
                data=int16_data.tobytes(),
                sample_width=2,
                frame_rate=clip.sample_rate,
                channels=1,
            )
            segment.export(str(path), format="mp3")
        except ImportError:
            logger.warning(
                "pydub_not_available",
                extra={"fallback": "wav-as-mp3"},
            )
            # Fallback: write WAV data with .mp3 extension
            ClipExtractor._save_wav(clip, path)
