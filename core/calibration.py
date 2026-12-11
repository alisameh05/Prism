"""Post-hoc probability calibration that never changes a model's predicted class.

Logistic Regression and the ANN divide their log-probabilities by one fitted temperature. The Decision Tree adds
a fitted pseudo-count to every class in a leaf before normalising, so a pure leaf stops reporting 1.00. Both maps
are monotonic in each class score, so the argmax and the ties are the ones the uncalibrated model produced.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

import numpy as np

from core.contracts import ArtifactValidationError, MODEL_IDS, is_exact_int

SUPPORTED_CALIBRATION_VERSION = 1
_TEMPERATURE_MODELS = ("logistic_regression", "ann")
_PROBABILITY_FLOOR = 1e-300
MAX_TEMPERATURE = 100.0
MAX_SMOOTHING = 1000.0


@dataclass(frozen=True)
class ModelCalibration:
    """One model's fitted calibration: a softmax temperature or a leaf pseudo-count."""

    temperature: float | None = None
    smoothing: float | None = None

    def apply_to_probabilities(self, probabilities: np.ndarray) -> np.ndarray:
        """Temper softmax probabilities of shape (C,) or (M, C). Equal to softmax(logits / T)."""

        if self.temperature is None:
            raise ValueError("This calibration has no temperature.")
        scaled = np.log(np.maximum(np.asarray(probabilities, dtype=np.float64), _PROBABILITY_FLOOR)) / self.temperature
        scaled -= np.max(scaled, axis=-1, keepdims=True)
        exponentials = np.exp(scaled)
        return exponentials / np.sum(exponentials, axis=-1, keepdims=True)


def temper(probabilities: np.ndarray, temperature: float) -> np.ndarray:
    return ModelCalibration(temperature=temperature).apply_to_probabilities(probabilities)


def smooth_leaf_counts(counts: np.ndarray, smoothing: float) -> np.ndarray:
    """Normalise leaf class counts after adding ``smoothing`` to every class."""

    adjusted = np.asarray(counts, dtype=np.float64) + smoothing
    return adjusted / np.sum(adjusted, axis=-1, keepdims=True)


@dataclass(frozen=True)
class BundleCalibration:
    """Validated calibration.json: per-model parameters plus the evidence that produced them."""

    models: Mapping[str, ModelCalibration]
    fit: Mapping[str, Any]

    def for_model(self, model_id: str) -> ModelCalibration | None:
        return self.models.get(model_id)

    def to_dict(self) -> dict[str, Any]:
        models: dict[str, Any] = {}
        for model_id, item in self.models.items():
            models[model_id] = {"temperature": item.temperature} if item.temperature is not None else {"smoothing": item.smoothing}
        return {"calibration_version": SUPPORTED_CALIBRATION_VERSION, "models": models, "fit": dict(self.fit)}

    @classmethod
    def from_dict(cls, payload: Any) -> BundleCalibration:
        if not isinstance(payload, Mapping):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration must be a JSON object.")
        version = payload.get("calibration_version")
        if not is_exact_int(version) or version != SUPPORTED_CALIBRATION_VERSION:
            raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Calibration version is not supported.")
        raw_models = payload.get("models")
        if not isinstance(raw_models, Mapping) or not raw_models:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration must list at least one model.")
        if set(raw_models) != set(MODEL_IDS):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration must cover exactly the three models.")
        models: dict[str, ModelCalibration] = {}
        for model_id, entry in raw_models.items():
            if model_id not in MODEL_IDS or not isinstance(entry, Mapping):
                raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration references an unknown model.")
            if model_id in _TEMPERATURE_MODELS:
                value = _finite_number(entry.get("temperature"), "Temperature")
                if set(entry) != {"temperature"} or not 0.0 < value <= MAX_TEMPERATURE:
                    raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration temperature is out of range.")
                models[model_id] = ModelCalibration(temperature=value)
            else:
                value = _finite_number(entry.get("smoothing"), "Smoothing")
                if set(entry) != {"smoothing"} or not 0.0 <= value <= MAX_SMOOTHING:
                    raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration smoothing is out of range.")
                models[model_id] = ModelCalibration(smoothing=value)
        fit = payload.get("fit", {})
        if not isinstance(fit, Mapping):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Calibration fit evidence must be an object.")
        return cls(models=models, fit=dict(fit))


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", f"{label} must be a finite number.")
    return float(value)
