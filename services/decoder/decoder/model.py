"""BirdNET model wrapper for bird species detection.

Loads a TFLite model and labels file, preprocesses audio, runs inference,
and optionally filters results by a configured species list.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

import numpy as np

from birdnet_shared.logging import get_logger
from birdnet_shared.models import Detection

logger = get_logger(__name__)

# BirdNET expects 3-second audio chunks at 48 kHz
_EXPECTED_SAMPLE_RATE = 48000
_EXPECTED_DURATION_S = 3.0
_EXPECTED_SAMPLES = int(_EXPECTED_SAMPLE_RATE * _EXPECTED_DURATION_S)


def _resample(audio: np.ndarray, orig_rate: int, target_rate: int) -> np.ndarray:
    """Resample *audio* from *orig_rate* to *target_rate* using linear interpolation."""
    if orig_rate == target_rate:
        return audio
    duration = len(audio) / orig_rate
    target_len = int(duration * target_rate)
    indices = np.linspace(0, len(audio) - 1, target_len)
    return np.interp(indices, np.arange(len(audio)), audio).astype(np.float32)


def _parse_label(line: str) -> tuple[str, str, str]:
    """Parse a single BirdNET label line.

    Expected format: ``scientific_name_common_name``
    e.g. ``Turdus migratorius_American Robin``

    Returns (species_code, common_name, scientific_name).
    The species code is derived from the common name (first letters of each word, uppercase).
    """
    line = line.strip()
    if "_" in line:
        scientific_name, _, common_name = line.partition("_")
    else:
        scientific_name = line
        common_name = line

    scientific_name = scientific_name.strip()
    common_name = common_name.strip()

    # Derive a short species code from the common name
    words = common_name.split()
    if len(words) >= 2:
        species_code = "".join(w[0] for w in words[:4]).upper()
    else:
        species_code = common_name[:4].upper()

    return species_code, common_name, scientific_name



class BirdNETModel:
    """Wrapper around the BirdNET TFLite model.

    The model is loaded once and cached in memory.  Thread-safety is ensured
    via a lock around the interpreter invocation.

    Parameters
    ----------
    confidence_threshold:
        Minimum confidence to include in results (0.0–1.0).
    sensitivity:
        Sigmoid sensitivity factor applied to raw logits.
    species_list_path:
        Optional path to a text file listing species codes to keep.
    """

    def __init__(
        self,
        confidence_threshold: float = 0.7,
        sensitivity: float = 1.0,
        species_list_path: Optional[str] = None,
    ) -> None:
        self._interpreter: object | None = None
        self._labels: list[tuple[str, str, str]] = []  # (code, common, scientific)
        self._input_details: list[dict] | None = None
        self._output_details: list[dict] | None = None
        self._lock = threading.Lock()
        self.confidence_threshold = confidence_threshold
        self.sensitivity = sensitivity
        self._species_set: set[str] | None = None

        if species_list_path:
            self._load_species_list(species_list_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load_model(self, model_path: str, labels_path: str) -> None:
        """Load TFLite model and labels file.

        The interpreter is allocated once and kept in memory for the
        lifetime of this object.
        """
        model_file = Path(model_path)
        labels_file = Path(labels_path)

        if not model_file.exists():
            raise FileNotFoundError(f"Model file not found: {model_path}")
        if not labels_file.exists():
            raise FileNotFoundError(f"Labels file not found: {labels_path}")

        # Import here so the rest of the module can be tested without
        # having tflite_runtime installed.
        try:
            from tflite_runtime.interpreter import Interpreter
        except ImportError:
            from tensorflow.lite.python.interpreter import Interpreter  # type: ignore[import-untyped]

        logger.info("loading_model", extra={"model_path": model_path, "labels_path": labels_path})

        self._interpreter = Interpreter(model_path=str(model_file))
        self._interpreter.allocate_tensors()
        self._input_details = self._interpreter.get_input_details()
        self._output_details = self._interpreter.get_output_details()

        self._labels = []
        for line in labels_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                self._labels.append(_parse_label(line))

        logger.info("model_loaded", extra={"num_labels": len(self._labels)})

    @property
    def is_loaded(self) -> bool:
        """Return True if the model has been loaded."""
        return self._interpreter is not None

    def predict(
        self,
        audio_data: np.ndarray,
        sample_rate: int,
        *,
        listener_id: str = "",
        start_time: float = 0.0,
    ) -> list[Detection]:
        """Run inference on *audio_data* and return detections.

        Audio is resampled to 48 kHz, converted to float32, and padded /
        truncated to exactly 3 seconds before being fed to the model.

        Parameters
        ----------
        audio_data:
            1-D numpy array of audio samples.
        sample_rate:
            Sample rate of *audio_data* in Hz.
        listener_id:
            Identifier of the source listener (passed through to Detection).
        start_time:
            Start-time offset in seconds for the segment.
        """
        if not self.is_loaded:
            raise RuntimeError("Model not loaded. Call load_model() first.")

        audio = self._preprocess(audio_data, sample_rate)
        raw_scores = self._run_inference(audio)
        return self._build_detections(raw_scores, listener_id, start_time)

    def filter_by_species_list(self, detections: list[Detection]) -> list[Detection]:
        """Filter *detections* to only those in the configured species list.

        If no species list is configured, all detections are returned.
        """
        if self._species_set is None:
            return detections
        return [d for d in detections if d.species_code in self._species_set]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_species_list(self, path: str) -> None:
        """Load species codes from a text file (one code per line)."""
        species_file = Path(path)
        if not species_file.exists():
            logger.warning("species_list_not_found", extra={"path": path})
            return
        codes: set[str] = set()
        for line in species_file.read_text(encoding="utf-8").splitlines():
            code = line.strip()
            if code:
                codes.add(code)
        self._species_set = codes if codes else None
        logger.info("species_list_loaded", extra={"count": len(codes)})

    def _preprocess(self, audio_data: np.ndarray, sample_rate: int) -> np.ndarray:
        """Resample, convert to float32, and pad/truncate to expected length."""
        # Ensure float32
        audio = audio_data.astype(np.float32)

        # Normalise int ranges to [-1, 1]
        if audio_data.dtype in (np.int16, np.int32):
            audio = audio / np.iinfo(audio_data.dtype).max

        # Resample to expected rate
        audio = _resample(audio, sample_rate, _EXPECTED_SAMPLE_RATE)

        # Pad or truncate to exactly _EXPECTED_SAMPLES
        if len(audio) < _EXPECTED_SAMPLES:
            audio = np.pad(audio, (0, _EXPECTED_SAMPLES - len(audio)))
        else:
            audio = audio[:_EXPECTED_SAMPLES]

        return audio

    def _run_inference(self, audio: np.ndarray) -> np.ndarray:
        """Feed preprocessed audio through the TFLite interpreter."""
        with self._lock:
            input_index = self._input_details[0]["index"]  # type: ignore[index]
            output_index = self._output_details[0]["index"]  # type: ignore[index]

            # Reshape to match model input (batch dimension)
            input_data = audio.reshape(1, -1).astype(np.float32)
            self._interpreter.set_tensor(input_index, input_data)  # type: ignore[union-attr]
            self._interpreter.invoke()  # type: ignore[union-attr]
            return self._interpreter.get_tensor(output_index)  # type: ignore[union-attr]

    def _build_detections(
        self,
        raw_scores: np.ndarray,
        listener_id: str,
        start_time: float,
    ) -> list[Detection]:
        """Convert raw model output to Detection objects."""
        scores = raw_scores.flatten()

        # Apply sigmoid with sensitivity
        scores = self._sigmoid(scores, self.sensitivity)

        detections: list[Detection] = []
        for idx, conf in enumerate(scores):
            if conf < self.confidence_threshold:
                continue
            if idx >= len(self._labels):
                continue
            code, common, scientific = self._labels[idx]
            detections.append(
                Detection(
                    listener_id=listener_id or "unknown",
                    species_code=code,
                    common_name=common,
                    scientific_name=scientific,
                    confidence=float(round(conf, 4)),
                    start_time=start_time,
                    end_time=start_time + _EXPECTED_DURATION_S,
                )
            )

        # Sort by confidence descending
        detections.sort(key=lambda d: d.confidence, reverse=True)
        return detections

    @staticmethod
    def _sigmoid(x: np.ndarray, sensitivity: float = 1.0) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-sensitivity * x))
