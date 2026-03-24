"""Unit tests for BirdNETModel.

All TFLite / model operations are mocked — no real model files are needed.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch, mock_open

import numpy as np
import pytest

from birdnet_shared.models import Detection
from decoder.model import (
    BirdNETModel,
    _parse_label,
    _resample,
    _EXPECTED_SAMPLE_RATE,
    _EXPECTED_SAMPLES,
    _EXPECTED_DURATION_S,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_LABELS = (
    "Turdus migratorius_American Robin\n"
    "Cyanocitta cristata_Blue Jay\n"
    "Cardinalis cardinalis_Northern Cardinal\n"
)


def _mock_interpreter(num_labels: int = 3):
    """Return a mock TFLite interpreter that produces *num_labels* output scores."""
    interp = MagicMock()
    interp.get_input_details.return_value = [{"index": 0}]
    interp.get_output_details.return_value = [{"index": 1}]
    # Default: return zeros (no detections above threshold)
    interp.get_tensor.return_value = np.zeros((1, num_labels), dtype=np.float32)
    return interp


def _build_model(
    labels_text: str = SAMPLE_LABELS,
    confidence_threshold: float = 0.7,
    sensitivity: float = 1.0,
    species_list_path: str | None = None,
    num_labels: int | None = None,
) -> BirdNETModel:
    """Build a BirdNETModel with a mocked interpreter already loaded."""
    model = BirdNETModel(
        confidence_threshold=confidence_threshold,
        sensitivity=sensitivity,
    )
    if species_list_path is not None:
        model._species_set = set()
        p = Path(species_list_path)
        if p.exists():
            for line in p.read_text().splitlines():
                code = line.strip()
                if code:
                    model._species_set.add(code)

    # Parse labels
    labels = []
    for line in labels_text.strip().splitlines():
        line = line.strip()
        if line:
            labels.append(_parse_label(line))
    model._labels = labels

    n = num_labels if num_labels is not None else len(labels)
    interp = _mock_interpreter(n)
    model._interpreter = interp
    model._input_details = interp.get_input_details()
    model._output_details = interp.get_output_details()
    return model


# ---------------------------------------------------------------------------
# _parse_label tests
# ---------------------------------------------------------------------------


class TestParseLabel:
    def test_standard_format(self):
        code, common, scientific = _parse_label("Turdus migratorius_American Robin")
        assert common == "American Robin"
        assert scientific == "Turdus migratorius"
        assert code == "AR"

    def test_no_underscore(self):
        code, common, scientific = _parse_label("SomeSpecies")
        assert common == "SomeSpecies"
        assert scientific == "SomeSpecies"

    def test_multi_word_common_name(self):
        code, common, scientific = _parse_label("Baeolophus bicolor_Tufted Titmouse")
        assert common == "Tufted Titmouse"
        assert scientific == "Baeolophus bicolor"
        assert code == "TT"

    def test_whitespace_stripped(self):
        code, common, scientific = _parse_label("  Corvus corax_Common Raven  \n")
        assert common == "Common Raven"
        assert scientific == "Corvus corax"


# ---------------------------------------------------------------------------
# _resample tests
# ---------------------------------------------------------------------------


class TestResample:
    def test_same_rate_returns_same(self):
        audio = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        result = _resample(audio, 48000, 48000)
        np.testing.assert_array_equal(result, audio)

    def test_upsample_doubles_length(self):
        audio = np.array([0.0, 1.0], dtype=np.float32)
        result = _resample(audio, 24000, 48000)
        assert len(result) == 4  # 2 samples at 24k -> 4 at 48k

    def test_downsample_halves_length(self):
        audio = np.ones(48000, dtype=np.float32)
        result = _resample(audio, 48000, 24000)
        assert len(result) == 24000


# ---------------------------------------------------------------------------
# BirdNETModel.load_model tests
# ---------------------------------------------------------------------------


def _patch_tflite_import(mock_interp):
    """Context manager that makes ``from tflite_runtime.interpreter import Interpreter``
    resolve to a factory returning *mock_interp*."""
    import sys
    import types

    fake_tflite = types.ModuleType("tflite_runtime")
    fake_interp_mod = types.ModuleType("tflite_runtime.interpreter")
    fake_interp_mod.Interpreter = lambda **kwargs: mock_interp  # type: ignore[attr-defined]
    fake_tflite.interpreter = fake_interp_mod  # type: ignore[attr-defined]

    return patch.dict(
        sys.modules,
        {"tflite_runtime": fake_tflite, "tflite_runtime.interpreter": fake_interp_mod},
    )


class TestLoadModel:
    def test_load_model_success(self, tmp_path):
        model_file = tmp_path / "model.tflite"
        model_file.write_bytes(b"fake-model")
        labels_file = tmp_path / "labels.txt"
        labels_file.write_text(SAMPLE_LABELS)

        model = BirdNETModel()
        interp = _mock_interpreter(3)

        with _patch_tflite_import(interp):
            model.load_model(str(model_file), str(labels_file))

        assert model.is_loaded
        assert len(model._labels) == 3

    def test_load_model_missing_model_file(self, tmp_path):
        labels = tmp_path / "labels.txt"
        labels.write_text(SAMPLE_LABELS)
        model = BirdNETModel()

        with pytest.raises(FileNotFoundError, match="Model file not found"):
            model.load_model(str(tmp_path / "missing.tflite"), str(labels))

    def test_load_model_missing_labels_file(self, tmp_path):
        model_file = tmp_path / "model.tflite"
        model_file.write_bytes(b"fake")
        model = BirdNETModel()
        interp = _mock_interpreter()

        with _patch_tflite_import(interp):
            with pytest.raises(FileNotFoundError, match="Labels file not found"):
                model.load_model(str(model_file), str(tmp_path / "missing.txt"))


# ---------------------------------------------------------------------------
# BirdNETModel.predict tests
# ---------------------------------------------------------------------------


class TestPredict:
    def test_predict_not_loaded_raises(self):
        model = BirdNETModel()
        audio = np.zeros(48000, dtype=np.float32)
        with pytest.raises(RuntimeError, match="Model not loaded"):
            model.predict(audio, 48000)

    def test_predict_no_detections_below_threshold(self):
        model = _build_model(confidence_threshold=0.7)
        # Interpreter returns zeros -> sigmoid(0) = 0.5 < 0.7
        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.float32)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE)
        assert detections == []

    def test_predict_returns_detections_above_threshold(self):
        model = _build_model(confidence_threshold=0.5)
        # Set interpreter to return high logits for first label
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.float32)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")

        assert len(detections) == 1
        assert detections[0].common_name == "American Robin"
        assert detections[0].listener_id == "l-01"
        assert detections[0].confidence > 0.5
        assert detections[0].start_time == 0.0
        assert detections[0].end_time == _EXPECTED_DURATION_S

    def test_predict_sorted_by_confidence_descending(self):
        model = _build_model(confidence_threshold=0.5)
        # Two labels above threshold, second higher
        scores = np.array([[2.0, 5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.float32)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")

        assert len(detections) == 2
        assert detections[0].confidence >= detections[1].confidence
        assert detections[0].common_name == "Blue Jay"

    def test_predict_with_different_sample_rate(self):
        """Audio at a different sample rate should be resampled."""
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        # 3 seconds at 16 kHz
        audio = np.zeros(16000 * 3, dtype=np.float32)
        detections = model.predict(audio, 16000, listener_id="l-01")

        assert len(detections) == 1
        # Verify the interpreter received correctly shaped input
        call_args = model._interpreter.set_tensor.call_args
        input_data = call_args[0][1]
        assert input_data.shape == (1, _EXPECTED_SAMPLES)

    def test_predict_with_int16_audio(self):
        """int16 audio should be normalised to float32."""
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.int16)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")
        assert len(detections) == 1

    def test_predict_pads_short_audio(self):
        """Audio shorter than 3 seconds should be zero-padded."""
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        # Only 1 second of audio
        audio = np.zeros(_EXPECTED_SAMPLE_RATE, dtype=np.float32)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")

        assert len(detections) == 1
        call_args = model._interpreter.set_tensor.call_args
        input_data = call_args[0][1]
        assert input_data.shape == (1, _EXPECTED_SAMPLES)

    def test_predict_truncates_long_audio(self):
        """Audio longer than 3 seconds should be truncated."""
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        # 5 seconds of audio
        audio = np.zeros(_EXPECTED_SAMPLE_RATE * 5, dtype=np.float32)
        detections = model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")

        assert len(detections) == 1
        call_args = model._interpreter.set_tensor.call_args
        input_data = call_args[0][1]
        assert input_data.shape == (1, _EXPECTED_SAMPLES)

    def test_predict_start_time_offset(self):
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.float32)
        detections = model.predict(
            audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01", start_time=6.0
        )

        assert detections[0].start_time == 6.0
        assert detections[0].end_time == 6.0 + _EXPECTED_DURATION_S


# ---------------------------------------------------------------------------
# BirdNETModel.filter_by_species_list tests
# ---------------------------------------------------------------------------


class TestFilterBySpeciesList:
    def test_no_species_list_returns_all(self):
        model = BirdNETModel()
        detections = [
            Detection(
                listener_id="l-01",
                species_code="AR",
                common_name="American Robin",
                scientific_name="Turdus migratorius",
                confidence=0.9,
                start_time=0.0,
                end_time=3.0,
            ),
        ]
        result = model.filter_by_species_list(detections)
        assert result == detections

    def test_species_list_filters_correctly(self):
        model = BirdNETModel()
        model._species_set = {"AR"}

        d1 = Detection(
            listener_id="l-01",
            species_code="AR",
            common_name="American Robin",
            scientific_name="Turdus migratorius",
            confidence=0.9,
            start_time=0.0,
            end_time=3.0,
        )
        d2 = Detection(
            listener_id="l-01",
            species_code="BJ",
            common_name="Blue Jay",
            scientific_name="Cyanocitta cristata",
            confidence=0.8,
            start_time=0.0,
            end_time=3.0,
        )
        result = model.filter_by_species_list([d1, d2])
        assert result == [d1]

    def test_species_list_empty_set_returns_none(self):
        model = BirdNETModel()
        model._species_set = set()

        d = Detection(
            listener_id="l-01",
            species_code="AR",
            common_name="American Robin",
            scientific_name="Turdus migratorius",
            confidence=0.9,
            start_time=0.0,
            end_time=3.0,
        )
        result = model.filter_by_species_list([d])
        assert result == []


# ---------------------------------------------------------------------------
# Species list loading tests
# ---------------------------------------------------------------------------


class TestSpeciesListLoading:
    def test_load_species_list_from_file(self, tmp_path):
        species_file = tmp_path / "species.txt"
        species_file.write_text("AR\nBJ\nNC\n")

        model = BirdNETModel()
        model._load_species_list(str(species_file))

        assert model._species_set == {"AR", "BJ", "NC"}

    def test_load_species_list_missing_file(self):
        model = BirdNETModel()
        model._load_species_list("/nonexistent/species.txt")
        assert model._species_set is None

    def test_load_species_list_empty_file(self, tmp_path):
        species_file = tmp_path / "species.txt"
        species_file.write_text("\n\n")

        model = BirdNETModel()
        model._load_species_list(str(species_file))
        assert model._species_set is None

    def test_load_species_list_strips_whitespace(self, tmp_path):
        species_file = tmp_path / "species.txt"
        species_file.write_text("  AR  \n  BJ  \n")

        model = BirdNETModel()
        model._load_species_list(str(species_file))
        assert model._species_set == {"AR", "BJ"}


# ---------------------------------------------------------------------------
# Model caching / is_loaded tests
# ---------------------------------------------------------------------------


class TestModelCaching:
    def test_not_loaded_initially(self):
        model = BirdNETModel()
        assert model.is_loaded is False

    def test_loaded_after_load_model(self):
        model = _build_model()
        assert model.is_loaded is True

    def test_interpreter_reused_across_predictions(self):
        model = _build_model(confidence_threshold=0.5)
        scores = np.array([[5.0, -5.0, -5.0]], dtype=np.float32)
        model._interpreter.get_tensor.return_value = scores

        audio = np.zeros(_EXPECTED_SAMPLES, dtype=np.float32)
        model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")
        model.predict(audio, _EXPECTED_SAMPLE_RATE, listener_id="l-01")

        # Same interpreter object used both times
        assert model._interpreter.invoke.call_count == 2


# ---------------------------------------------------------------------------
# Sensitivity / sigmoid tests
# ---------------------------------------------------------------------------


class TestSensitivity:
    def test_sigmoid_default_sensitivity(self):
        result = BirdNETModel._sigmoid(np.array([0.0]), sensitivity=1.0)
        assert abs(result[0] - 0.5) < 1e-6

    def test_sigmoid_high_positive(self):
        result = BirdNETModel._sigmoid(np.array([10.0]), sensitivity=1.0)
        assert result[0] > 0.99

    def test_sigmoid_high_negative(self):
        result = BirdNETModel._sigmoid(np.array([-10.0]), sensitivity=1.0)
        assert result[0] < 0.01

    def test_higher_sensitivity_steeper(self):
        x = np.array([1.0])
        low = BirdNETModel._sigmoid(x, sensitivity=0.5)
        high = BirdNETModel._sigmoid(x, sensitivity=2.0)
        # Higher sensitivity pushes positive values closer to 1
        assert high[0] > low[0]
